"""Shared completion pass for continuous capture, mouse dwell, and snapshots."""

from __future__ import annotations

import time
from typing import Callable

import numpy as np

from game_screen_translator.domain import RevisionRegistry
from game_screen_translator.live.latency import LiveLatencyStats
from game_screen_translator.live.processing_session import (
    ProcessingItemSnapshot,
    ProcessingSnapshot,
    ProcessingStatistics,
)
from game_screen_translator.live.tracker import StableTextTracker
from game_screen_translator.ocr.cost import OcrComputeStats
from game_screen_translator.ocr.grouping import TranslationGroupStabilizer


class _ProcessingTransaction:
    """Drive completion and frozen-frame processing on the controller thread."""

    def _tick_mouse_dwell(
        self,
        position: tuple[float, float] | None = None,
    ) -> None:
        gate = self._mouse_dwell_gate
        if gate is None or self._shutting_down:
            return
        if position is None:
            cursor = self._cursor_position()
            position = (float(cursor.x()), float(cursor.y()))
        request = gate.poll(
            position,
            time.monotonic(),
            ready=self._dwell_request is None,
        )
        if request is None:
            return
        try:
            frame = self._capture.capture_once()
        except Exception as exc:
            gate.complete(request, successful=False)
            self._fatal(f"停稳触发的屏幕采集失败：{exc}")
            return
        if frame is None:
            gate.complete(request, successful=False)
            self._control.set_status("等待屏幕帧", self._running_detail)
            return

        self._observe_capture_geometry(frame)
        self._sync_overlay_geometry()
        self._latest_frame = frame
        self._dwell_request = request
        self._dwell_invalidated = False
        self._dwell_frame = frame
        self._control.set_status("鼠标触发处理中", self._running_detail)
        self._publish_dwell_scene_if_current()
        self._completion_timer.start()
        self._advance_processing_transaction()

    def _collect_completed_work(self, *, advance_processing: bool = True) -> None:
        if self._shutting_down:
            return
        if advance_processing and not self._finalizing:
            if not self._fatal_error:
                self._advance_processing_transaction()
            return
        self._collect_finished_work()

    def _collect_finished_work(self) -> None:
        self._observe_capture_geometry()
        self._collect_ocr(advance_processing=False)
        self._collect_layout_arbitrations(advance_processing=False)
        self._collect_translations(advance_processing=False)

    def _submit_snapshot_frame(
        self,
        frame: np.ndarray,
        *,
        request_id: str | int,
        is_current: Callable[[], bool] | None,
    ) -> None:
        if self._shutting_down or self._finalizing:
            raise RuntimeError("LiveController 已在关闭")
        if self._snapshot_running:
            raise RuntimeError("当前冻结帧处理尚未结束")
        if frame is None or getattr(frame, "ndim", 0) < 2:
            raise ValueError("冻结帧必须是二维或三维图像")
        self._track_expiry_timer.stop()
        self._snapshot_mode = True
        self._snapshot_running = True
        self._snapshot_request_id = request_id
        self._snapshot_frame = frame
        self._snapshot_is_current = is_current
        self._snapshot_error = None
        self._snapshot_stale = False
        self._latest_frame = frame
        self._snapshot_confirmation_count = 0
        self._submit_ocr(frame, triggered_at=time.monotonic(), scan_label="停留触发")
        self._completion_timer.start()

    def _advance_processing_transaction(self) -> None:
        if self._finalizing or self._shutting_down:
            return

        snapshot_active = self._snapshot_mode and self._snapshot_running
        dwell_active = self._dwell_request is not None
        if dwell_active and not self._dwell_request_is_current():
            self._invalidate_mouse_dwell_request()
        if snapshot_active and not self._snapshot_request_is_current():
            self._invalidate_snapshot()

        # Worker notifications and timed wakeups collect results between
        # capture frames. Capture-driven OCR scheduling stays in the tick.
        self._collect_finished_work()

        if snapshot_active and self._snapshot_stale:
            self._finish_snapshot_when_drained()
            return
        if snapshot_active and self._snapshot_error is not None:
            self._drain_failed_snapshot()
            return
        if dwell_active and self._dwell_invalidated:
            # Drain already-started work by epoch after the mouse moves.
            if not self._snapshot_has_pending_work():
                self._finish_mouse_dwell()
            return

        # Refill capacity whenever work completes, including between frames.
        self._dispatch_translation_work()
        self._queue_untranslated_visible_sources(dispatch=False)
        self._dispatch_translation_work()

        # Dispatch can discard stale work that was blocking an already
        # completed translation without starting a worker to wake us again.
        if self._completed_translations:
            self._publish_ready_translations()

        if dwell_active:
            self._advance_dwell_frame()
        if snapshot_active or dwell_active:
            self._advance_frozen_frame(snapshot_active, dwell_active)
        elif not self._translation_retries:
            self._completion_timer.stop()
        elif not self._completion_timer.isActive():
            self._completion_timer.start()

    def _snapshot_request_is_current(self) -> bool:
        is_current = self._snapshot_is_current
        if is_current is None:
            return True
        try:
            return is_current()
        except Exception:
            return False

    def _finish_snapshot_when_drained(self) -> None:
        if not self._snapshot_has_pending_work():
            self._snapshot_running = False
            self._completion_timer.stop()

    def _drain_failed_snapshot(self) -> None:
        self._translation_exhausted_keys.update(
            (track.track_id, track.revision)
            for track in self._tracker.visible_tracks
            if track.missing_since is None and track.display_translation is None
        )
        # Continue work admitted before the OCR error while ignoring new
        # source and confirmation work.
        self._dispatch_translation_work()
        self._finish_snapshot_when_drained()

    def _advance_dwell_frame(self) -> None:
        frame = self._dwell_frame
        if frame is not None and self._roi_scheduler is not None:
            self._force_full_scan = False
            self._tick_dynamic_roi(frame, time.monotonic())
        self._publish_dwell_scene_if_current()

    def _advance_frozen_frame(self, snapshot_active: bool, dwell_active: bool) -> None:
        scheduler_pending = dwell_active and self._dwell_scheduler_has_pending_work()
        if not self._processing_has_pending_work() and not scheduler_pending:
            if snapshot_active:
                self._snapshot_running = False
            if dwell_active:
                self._finish_mouse_dwell()
            else:
                self._completion_timer.stop()
            return
        if self._snapshot_has_pending_work() or scheduler_pending:
            return
        self._submit_frozen_confirmation(snapshot_active)

    def _submit_frozen_confirmation(self, snapshot_active: bool) -> None:
        tracks = self._tracker.visible_tracks
        needs_confirmation = (
            self._tracker.has_pending_revisions
            or self._layout_stabilizer.has_pending
            or any(
                track.missing_since is None and not track.stable_emitted
                for track in tracks
            )
        )
        arbitration_in_flight = bool(
            self._pending_layout_arbitrations
            or self._layout_arbitration_futures
            or self._layout_arbitration_blocked_member_ids
        )
        if not needs_confirmation or arbitration_in_flight:
            return

        # A frozen input can reuse its frame for layout/revision confirmation.
        frame = self._snapshot_frame if snapshot_active else self._dwell_frame
        if frame is not None and time.monotonic() >= self._next_ocr_allowed:
            if snapshot_active:
                self._snapshot_confirmation_count += 1
            self._submit_ocr(
                frame,
                triggered_at=time.monotonic(),
                change_started_at=time.monotonic(),
                scan_label="冻结帧确认" if snapshot_active else "停稳帧确认",
            )

    def _dwell_scheduler_has_pending_work(self) -> bool:
        if self._pending_roi_empty_retry:
            return True
        scheduler = self._roi_scheduler
        return bool(
            scheduler is not None
            and (not scheduler.primed or scheduler.busy or scheduler.has_pending)
        )

    def _finish_mouse_dwell(self) -> None:
        request = self._dwell_request
        gate = self._mouse_dwell_gate
        if request is None or gate is None:
            return
        self._expire_missing_tracks(time.monotonic())
        self._publish_dwell_scene_if_current()
        self._dwell_request = None
        self._dwell_invalidated = False
        self._dwell_frame = None
        self._dwell_published_items_key = None
        self._completion_timer.stop()
        gate.complete(request, successful=True)
        self._control.set_status("鼠标触发待机", self._running_detail)

    def _publish_dwell_scene_if_current(self) -> None:
        request = self._dwell_request
        gate = self._mouse_dwell_gate
        frame = self._dwell_frame
        if (
            request is None
            or gate is None
            or frame is None
            or not gate.request_is_current(request)
        ):
            return
        items_key = tuple(
            (
                item.source.track_id,
                item.source.revision,
                item.translated_text,
                item.state,
                item.bounds,
            )
            for item in self._processing_snapshot().items
        )
        if items_key == self._dwell_published_items_key:
            return
        self._publish_scene(frame, self._tracker.visible_tracks)
        self._dwell_published_items_key = items_key

    def _processing_has_pending_work(self) -> bool:
        if (
            self._snapshot_has_pending_work()
            or self._tracker.has_pending_revisions
            or self._layout_stabilizer.has_pending
            or self._layout_arbitration_blocked_member_ids
        ):
            return True
        for track in self._tracker.visible_tracks:
            if track.missing_since is not None:
                continue
            key = (track.track_id, track.revision)
            if not track.stable_emitted or track.translation_suppressed:
                return True
            if (
                track.display_translation is None
                and key not in self._translation_exhausted_keys
                and not self._track_waits_for_layout_arbitration(track)
            ):
                return True
        return False

    def _invalidate_snapshot(self) -> None:
        if self._snapshot_stale:
            return
        self._snapshot_stale = True
        self._stale_result_count += 1
        self._session_epoch += 1
        self._tracker.clear()
        self._ocr_line_tracker.clear()
        self._clear_widespread_hidden_lines()
        self._layout_stabilizer.reset()
        self._revisions = RevisionRegistry()
        self._context.clear()
        self._pending_translations.clear()
        self._translation_retries.clear()
        self._completed_translations.clear()
        self._early_context.clear()
        self._pending_layout_arbitrations.clear()
        self._active_layout_arbitration_keys.clear()
        self._layout_arbitration_blocked_member_ids.clear()
        self._translation_exhausted_keys.clear()
        self._pending_ocr_frame = None
        self._pending_ocr_triggered_at = None
        self._pending_ocr_change_started_at = None

    def _dwell_request_is_current(self) -> bool:
        request = self._dwell_request
        gate = self._mouse_dwell_gate
        return bool(
            request is not None
            and gate is not None
            and gate.request_is_current(request)
        )

    def _invalidate_mouse_dwell_request(self) -> None:
        from game_screen_translator.live import runtime

        if self._dwell_invalidated:
            return
        self._dwell_invalidated = True
        self._stale_result_count += 1
        self._session_epoch += 1
        self._tracker.clear()
        self._ocr_line_tracker.clear()
        self._clear_widespread_hidden_lines()
        self._layout_stabilizer.reset()
        self._revisions = RevisionRegistry()
        self._context.clear()
        self._source_latency_origins.clear()
        self._pending_translations.clear()
        self._translation_retries.clear()
        self._completed_translations.clear()
        self._early_context.clear()
        self._pending_layout_arbitrations.clear()
        self._active_layout_arbitration_keys.clear()
        self._layout_arbitration_blocked_member_ids.clear()
        self._translation_exhausted_keys.clear()
        self._pending_ocr_frame = None
        self._pending_ocr_triggered_at = None
        self._pending_ocr_change_started_at = None
        self._pending_roi_empty_retry = False
        self._last_effective_entries = ()
        self._last_effective_canvas_size = None
        self._last_effective_capture_geometry = None
        self._roi_scheduler = self._new_roi_scheduler()
        self._roi_planner = (
            runtime.ContextualRoiPlanner() if self._roi_scheduler is not None else None
        )
        self._clear_widespread_hidden_lines()
        self._dwell_published_items_key = None

    def _snapshot_has_pending_work(self) -> bool:
        return bool(
            self._ocr_future is not None
            or self._pending_ocr_frame is not None
            or self._translation_futures
            or self._pending_translations
            or self._translation_retries
            or self._completed_translations
            or self._layout_arbitration_futures
            or self._pending_layout_arbitrations
        )

    def _processing_snapshot(self) -> ProcessingSnapshot:
        items: list[ProcessingItemSnapshot] = []
        for track in self._tracker.visible_tracks:
            source = track.source(self._tracker.zone_id)
            key = (source.track_id, source.revision)
            translation = track.display_translation
            if track.missing_since is not None:
                state = "stale"
            elif translation:
                state = "translated"
            elif key in self._translation_exhausted_keys:
                state = "failed"
            elif track.translation_suppressed or not track.stable_emitted:
                state = "pending"
            elif self._track_waits_for_layout_arbitration(track):
                state = "pending"
            else:
                state = "pending"
            items.append(
                ProcessingItemSnapshot(
                    source=source,
                    translated_text=translation,
                    bounds=track.bounds,
                    state=state,
                )
            )
        items.sort(key=lambda item: (item.bounds[1], item.bounds[0]))
        pending = self._processing_has_pending_work() or self._snapshot_running
        dwell_stale = False
        if self._dwell_request is not None and self._mouse_dwell_gate is not None:
            pending = pending or self._dwell_request is not None
            pending = pending or self._dwell_scheduler_has_pending_work()
            dwell_stale = not self._mouse_dwell_gate.request_is_current(
                self._dwell_request
            )
        if self._shutting_down:
            pending = False
        terminal = not pending
        return ProcessingSnapshot(
            request_id=self._snapshot_request_id,
            items=tuple(items),
            pending=pending,
            terminal=terminal,
            error=self._snapshot_error,
            stale=self._snapshot_stale or dwell_stale,
            statistics=ProcessingStatistics(
                ocr_scans=self._ocr_scan_count,
                model_results=self._model_result_count,
                cache_hits=self._cache_hit_count,
                retries=self._translation_retry_count,
                failures=self._translation_failure_count,
                stale_results=self._stale_result_count,
            ),
        )

    def _reset_processing_attempt(self) -> None:
        if self._shutting_down or self._finalizing:
            raise RuntimeError("关闭中的 LiveController 不能重置")
        if self._snapshot_running:
            raise RuntimeError("冻结帧处理尚未结束，不能重置本次尝试")
        self._collect_completed_work()
        if (
            self._ocr_future is not None
            or self._translation_futures
            or self._layout_arbitration_futures
        ):
            raise RuntimeError("处理工作仍在运行，不能重置本次尝试")

        self._session_epoch += 1
        self._track_expiry_timer.stop()
        self._tracker = StableTextTracker(
            "live-zone-1",
            stable_observations=self._config.live.stable_observations,
            stable_seconds=self._config.live.stable_ms / 1000,
            clear_after_seconds=self._config.live.clear_after_ms / 1000,
            subtitle_recheck_percent=self._config.live.subtitle_recheck_percent,
        )
        self._ocr_line_tracker = StableTextTracker(
            "live-ocr-lines",
            stable_observations=1,
            stable_seconds=0,
            clear_after_seconds=self._config.live.clear_after_ms / 1000,
        )
        self._clear_widespread_hidden_lines()
        self._layout_stabilizer = TranslationGroupStabilizer(confirmations=2)
        self._revisions = RevisionRegistry()
        self._context.clear()
        self._source_latency_origins.clear()
        self._pending_translations.clear()
        self._translation_retries.clear()
        self._completed_translations.clear()
        self._early_context.clear()
        self._pending_layout_arbitrations.clear()
        self._layout_arbitration_cache.clear()
        self._active_layout_arbitration_keys.clear()
        self._layout_arbitration_blocked_member_ids.clear()
        self._translation_exhausted_keys.clear()
        self._next_translation_order_group = 0
        self._latest_context_order_group = -1
        self._last_effective_entries = ()
        self._last_effective_canvas_size = None
        self._last_effective_capture_geometry = None
        self._snapshot_request_id = None
        self._snapshot_frame = None
        self._snapshot_is_current = None
        self._snapshot_error = None
        self._snapshot_stale = False
        self._snapshot_running = False
        self._snapshot_confirmation_count = 0
        self._ocr_scan_count = 0
        self._model_result_count = 0
        self._cache_hit_count = 0
        self._translation_retry_count = 0
        self._translation_failure_count = 0
        self._stale_result_count = 0
        self._cancelled_stale_count = 0
        self._layout_arbitration_stale_count = 0
        self._translated_count = 0
        self._manual_hit_count = 0
        self._inflight_reuse_count = 0
        self._cache_hit_ranking.clear()
        self._latency_stats = LiveLatencyStats()
        self._ocr_cost_stats = OcrComputeStats()
        self._control.set_latency(self._latency_stats.render_hud())
        self._overlay.set_scene(None, ())
