"""Capture-driven OCR scheduling and worker submission."""

from __future__ import annotations

import sys
import time
from dataclasses import replace
from typing import Sequence

import numpy as np

from game_screen_translator.config import AppConfig
from game_screen_translator.live.models import (
    _OcrLatencyOrigin,
    _OcrTaskResult,
)
from game_screen_translator.live.tracker import (
    Bounds,
    TrackedText,
    within_subtitle_tolerance,
)
from game_screen_translator.ocr.contextual_roi import ContextualRoiPlan
from game_screen_translator.ocr.roi import OcrRoi
from game_screen_translator.ocr.roi_scheduler import (
    LatestFrameRoiScheduler,
    ScheduledRoiScan,
)
from game_screen_translator.ocr.types import OcrText

_ROI_INTERNAL_EDGE_MARGIN = 12
_ROI_INTERNAL_MIN_OCR_INTERVAL_S = 0.1
_ROI_INTERNAL_SETTLE_INTERVAL_S = 0.05
_ROI_EMPTY_RETRY_MAX_CHANGED_FRACTION = 0.01


def _create_roi_scheduler(config: AppConfig) -> LatestFrameRoiScheduler | None:
    from game_screen_translator.live import runtime

    if not config.live.dynamic_roi_enabled:
        return None
    response_target_s = config.live.dynamic_roi_response_target_ms / 1000
    return runtime.LatestFrameRoiScheduler(
        runtime.FullScreenRoiDetector(),
        min_ocr_interval_s=runtime._ROI_INTERNAL_MIN_OCR_INTERVAL_S,
        settle_interval_s=runtime._ROI_INTERNAL_SETTLE_INTERVAL_S,
        max_coalesce_s=response_target_s,
        response_target_s=response_target_s,
    )


class _OcrCapture:
    """Schedule OCR scans for dynamic ROI and legacy frame detection."""

    def _tick_dynamic_roi(
        self,
        frame: np.ndarray,
        now: float,
        *,
        previous_frame: np.ndarray | None = None,
    ) -> None:
        scheduler = self._roi_scheduler
        assert scheduler is not None
        if not scheduler.primed:
            if self._ocr_future is None and now >= self._next_ocr_allowed:
                self._submit_ocr(frame, triggered_at=now)
            return

        # A full-frame OCR task is outside the ROI scheduler's in-flight
        # slot. Keep observing real captures so a widespread-change signal
        # and its pixels are not lost, while leaving dispatch to the occupied
        # full-frame OCR slot.
        if self._ocr_future is not None and self._active_roi_job is None:
            if not scheduler.busy:
                scheduler.observe(frame, now, dispatch=False)
                self._handle_widespread_change_pixels(
                    previous_frame,
                    frame,
                )
            return

        job = scheduler.observe(frame, now)
        self._handle_widespread_change_pixels(previous_frame, frame)
        if job is not None:
            self._submit_roi_ocr(job)
        elif (
            self._pending_roi_empty_retry
            and not scheduler.busy
            and not scheduler.has_pending
            and self._ocr_future is None
        ):
            # Preserve the one confirmation requested by the empty ROI result
            # even when Latest Wins drops its pixel work at the accepted baseline.
            self._submit_ocr(frame, triggered_at=now)

    def _observe_latest_dynamic_roi_frame(
        self,
        now: float,
        *,
        evidence_frame: np.ndarray | None = None,
    ) -> None:
        scheduler = self._roi_scheduler
        frame = self._latest_frame
        if (
            self._finalizing
            or self._shutting_down
            or scheduler is None
            or not scheduler.primed
            or frame is None
            or self._ocr_future is not None
            or self._active_roi_job is not None
            or scheduler.busy
        ):
            return
        job = scheduler.observe(frame, now)
        self._handle_widespread_change_pixels(evidence_frame, frame)
        if job is not None:
            self._submit_roi_ocr(job)

    def _tick_dynamic_roi_without_frame(self, now: float) -> None:
        scheduler = self._roi_scheduler
        frame = self._latest_frame
        if (
            self._finalizing
            or self._shutting_down
            or scheduler is None
            or not scheduler.primed
            or frame is None
            or self._ocr_future is not None
            or self._active_roi_job is not None
            or scheduler.busy
        ):
            return

        if self._pending_roi_empty_retry:
            self._observe_latest_dynamic_roi_frame(now)
            if (
                self._ocr_future is not None
                or scheduler.busy
                or scheduler.has_pending
            ):
                return
            self._submit_ocr(frame, triggered_at=now)
            return
        if scheduler.has_pending:
            job = scheduler.poll(now)
            if job is not None:
                self._submit_roi_ocr(job)

    def _clear_widespread_hidden_lines(self) -> None:
        self._suppressed_ocr_lines.clear()
        scheduler = self._roi_scheduler
        self._handled_widespread_change_generation = (
            scheduler.latest_generation if scheduler is not None else 0
        )

    def _handle_widespread_change_pixels(
        self,
        previous_frame: np.ndarray | None,
        current_frame: np.ndarray,
    ) -> None:
        from game_screen_translator.live import runtime

        scheduler = self._roi_scheduler
        if scheduler is None:
            return
        generation = scheduler.widespread_change_generation
        if (
            generation is None
            or generation <= self._handled_widespread_change_generation
        ):
            return
        self._handled_widespread_change_generation = generation
        if previous_frame is None:
            return

        line_tracks = {
            track.track_id: track
            for track in self._ocr_line_tracker.visible_tracks
        }
        for translation in self._tracker.visible_tracks:
            if (
                translation.display_translation is None
                or not translation.source_track_ids
            ):
                continue
            for source_track_id in translation.source_track_ids:
                line = line_tracks.get(source_track_id)
                if line is None:
                    continue
                if runtime.confidently_blank_after_change(
                    previous_frame,
                    current_frame,
                    line.bounds,
                ):
                    self._suppressed_ocr_lines[source_track_id] = (
                        generation,
                        line.text,
                        line.bounds,
                    )

    def _restore_widespread_hidden_lines(
        self,
        observations: Sequence[OcrText],
        frame_generation: int | None,
    ) -> None:
        from game_screen_translator.live import runtime

        if frame_generation is None or not self._suppressed_ocr_lines:
            return
        line_tracks = {
            track.track_id: track
            for track in self._ocr_line_tracker.visible_tracks
        }
        for source_track_id, (hidden_generation, text, bounds) in tuple(
            self._suppressed_ocr_lines.items()
        ):
            if frame_generation < hidden_generation:
                continue
            region_observations = tuple(
                observation
                for observation in observations
                if source_track_id in observation.source_track_ids
                or self._observation_overlaps_source_region(
                    bounds,
                    observation.bounds,
                )
            )
            if any(
                runtime.normalize_text(observation.text) == text
                for observation in region_observations
            ):
                self._suppressed_ocr_lines.pop(source_track_id, None)
                continue

            line = line_tracks.get(source_track_id)
            if (
                line is None
                or line.text == text
                or not any(
                    runtime.normalize_text(observation.text) == line.text
                    for observation in region_observations
                )
            ):
                continue
            # A tolerated return can keep the accepted translation without a
            # revision. Releasing a pixel-confirmed mask still requires this
            # active atomic source, fresh OCR in the same region and a current
            # translation group whose membership is settled.
            if (
                not self._snapshot_mode
                and self._mouse_dwell_gate is None
                and not self._layout_stabilizer.has_pending
                and line.missing_since is None
                and within_subtitle_tolerance(text, line.text, self._tracker.subtitle_recheck_percent)
                and any(
                    runtime.normalize_text(observation.text) == line.text
                    and self._observation_overlaps_source_region(bounds, observation.bounds)
                    and self._observation_overlaps_source_region(line.bounds, observation.bounds)
                    and (not observation.source_track_ids or source_track_id in observation.source_track_ids)
                    for observation in region_observations
                )
                and any(
                    source_track_id in track.source_track_ids
                    and track.missing_since is None
                    and not track.translation_suppressed
                    for track in self._tracker.visible_tracks
                )
            ):
                self._suppressed_ocr_lines.pop(source_track_id, None)
                continue
            # A different string at the old coordinates is not enough. Wait
            # until this atomic source ID also changes the main translated
            # track through its normal revision/suppression path.
            accepted_revision = any(
                source_track_id in track.source_track_ids
                and track.display_translation is None
                for track in self._tracker.visible_tracks
            )
            if accepted_revision:
                self._suppressed_ocr_lines.pop(source_track_id, None)

    def _prune_widespread_hidden_lines(self) -> None:
        if not self._suppressed_ocr_lines:
            return
        visible_source_ids = {
            source_track_id
            for track in self._tracker.visible_tracks
            for source_track_id in track.source_track_ids
        }
        for source_track_id in tuple(self._suppressed_ocr_lines):
            if source_track_id not in visible_source_ids:
                self._suppressed_ocr_lines.pop(source_track_id, None)

    @staticmethod
    def _observation_overlaps_source_region(
        expected: Bounds,
        observed: Bounds,
    ) -> bool:
        left = max(expected[0], observed[0])
        top = max(expected[1], observed[1])
        right = min(expected[2], observed[2])
        bottom = min(expected[3], observed[3])
        intersection = max(0, right - left) * max(0, bottom - top)
        expected_area = max(1, expected[2] - expected[0]) * max(
            1,
            expected[3] - expected[1],
        )
        observed_area = max(1, observed[2] - observed[0]) * max(
            1,
            observed[3] - observed[1],
        )
        return intersection / min(expected_area, observed_area) >= 0.25

    def _tick_legacy_ocr(self, frame: np.ndarray, now: float) -> None:
        changed = self._detector.changed(frame)
        if changed and self._config.live.settle_rescan_ms > 0:
            self._settle_rescan_due = (
                now + self._config.live.settle_rescan_ms / 1000
            )
            self._settle_rescan_triggered_at = now
        settle_rescan_due = (
            self._settle_rescan_due is not None
            and now >= self._settle_rescan_due
        )
        idle_rescan_due = (
            self._config.live.idle_rescan_ms > 0
            and self._ocr_future is None
            and self._last_ocr_completed > 0
            and now - self._last_ocr_completed
            >= self._config.live.idle_rescan_ms / 1000
        )
        needs_stability_scan = (
            self._tracker.has_pending_revisions
            or self._layout_stabilizer.has_pending
            or any(
                not track.stable_emitted or track.missing_since is not None
                for track in self._tracker.visible_tracks
            )
        ) and now - self._last_ocr_completed >= self._config.live.stable_ms / 1000

        if changed or needs_stability_scan or settle_rescan_due or idle_rescan_due:
            if self._pending_ocr_change_started_at is None:
                self._pending_ocr_change_started_at = (
                    now
                    if changed
                    else self._settle_rescan_triggered_at
                    if settle_rescan_due
                    and self._settle_rescan_triggered_at is not None
                    else now
                )
            self._pending_ocr_frame = frame
            if changed:
                self._pending_ocr_triggered_at = now
            elif self._pending_ocr_triggered_at is None:
                self._pending_ocr_triggered_at = (
                    self._settle_rescan_triggered_at
                    if settle_rescan_due
                    else now
                )
        if settle_rescan_due:
            self._settle_rescan_due = None
            self._settle_rescan_triggered_at = None
        if (
            self._ocr_future is None
            and self._pending_ocr_frame is not None
            and now >= self._next_ocr_allowed
        ):
            pending = self._pending_ocr_frame
            triggered_at = self._pending_ocr_triggered_at
            change_started_at = self._pending_ocr_change_started_at
            self._pending_ocr_frame = None
            self._pending_ocr_triggered_at = None
            self._pending_ocr_change_started_at = None
            self._submit_ocr(
                pending,
                triggered_at=triggered_at,
                change_started_at=change_started_at,
                scan_label="整帧扫描",
            )

    def _submit_ocr(
        self,
        frame: np.ndarray,
        *,
        triggered_at: float | None = None,
        change_started_at: float | None = None,
        scan_label: str = "整帧扫描",
    ) -> None:
        from game_screen_translator.live import runtime

        scheduler_dispatched_at = time.monotonic()
        trigger = time.monotonic() if triggered_at is None else triggered_at
        change_start = trigger if change_started_at is None else change_started_at
        self._active_ocr_frame = frame
        self._active_ocr_epoch = self._session_epoch
        scheduler = self._roi_scheduler
        self._active_ocr_frame_generation = (
            scheduler.latest_generation
            if scheduler is not None and scheduler.primed
            else None
        )
        self._active_roi_job = None
        self._active_roi_plan = None
        self._active_roi_anchors = ()
        self._active_roi_empty_retry = False
        self._pending_roi_empty_retry = False
        frame_height, frame_width = frame.shape[:2]
        self._active_ocr_cost = runtime.estimate_ocr_compute_cost(
            (frame_width, frame_height),
            detection_max_side=self._config.ocr.detection_max_side,
            executed_rois=None,
        )
        executor_submitted_at = time.monotonic()
        self._active_ocr_latency_origin = _OcrLatencyOrigin(
            "full",
            scan_label,
            min(change_start, trigger),
            trigger,
            max(trigger, scheduler_dispatched_at),
            max(scheduler_dispatched_at, executor_submitted_at),
        )
        self._ocr_future = self._ocr_executor.submit(
            self._run_ocr,
            frame,
            trigger,
        )
        self._worker_completion.watch(self._ocr_future)

    def _submit_roi_ocr(self, job: ScheduledRoiScan) -> None:
        from game_screen_translator.live import runtime

        if self._ocr_future is not None:
            raise RuntimeError("已有 OCR 任务运行时不能提交新的 ROI 任务")
        planner = self._roi_planner
        if planner is None:
            raise RuntimeError("动态 ROI 规划器未初始化")
        scheduler = self._roi_scheduler
        if scheduler is None:
            raise RuntimeError("动态 ROI 调度器未初始化")
        empty_retry = (
            self._pending_roi_empty_retry
            and not job.proposal.fallback_full_frame
        )
        anchors = (
            self._ocr_line_tracker.visible_tracks
            if empty_retry
            else self._active_ocr_lines()
        )
        frame_height, frame_width = job.frame.shape[:2]
        change_rois = job.proposal.change_rois or job.proposal.rois
        detector_candidates = scheduler.detector.candidate_rois_for_changes(
            change_rois,
            frame_size=(frame_width, frame_height),
        )
        planning_proposal = job.proposal
        if not job.proposal.fallback_full_frame:
            detector_coverage = sum(
                width * height for _, _, width, height in detector_candidates
            ) / (frame_width * frame_height)
            planning_proposal = replace(
                job.proposal,
                rois=detector_candidates,
                candidate_coverage_fraction=detector_coverage,
                candidate_region_count=len(detector_candidates),
            )
        try:
            plan = planner.plan_proposal(
                planning_proposal,
                anchors,
                frame_size=(frame_width, frame_height),
                expand_candidate_rois_for_all=empty_retry,
            )
        except Exception as exc:
            self._recover_empty_roi_job(f"ROI 规划异常：{exc}")
            return
        if not plan.regions:
            self._recover_empty_roi_job("动态 ROI 调度产生了空 OCR 计划")
            return
        planned_rois = tuple(region.roi for region in plan.regions)
        rois: tuple[OcrRoi, ...] | None = (
            None
            if plan.fallback_full_frame
            else planned_rois
        )
        if self._debug:
            self._publish_roi_debug(
                job,
                plan,
                planned_rois,
                frame_size=(frame_width, frame_height),
            )
        self._pending_roi_empty_retry = False
        self._active_ocr_frame = job.frame
        self._active_ocr_epoch = self._session_epoch
        self._active_ocr_frame_generation = job.generation
        self._active_roi_job = job
        self._active_roi_plan = plan
        self._active_roi_anchors = anchors
        self._active_roi_empty_retry = empty_retry
        self._active_ocr_cost = runtime.estimate_ocr_compute_cost(
            (frame_width, frame_height),
            detection_max_side=self._config.ocr.detection_max_side,
            executed_rois=rois,
            candidate_rois=plan.candidate_rois or planned_rois,
        )
        executor_submitted_at = time.monotonic()
        self._active_ocr_latency_origin = _OcrLatencyOrigin(
            "full" if plan.fallback_full_frame else "roi",
            "整帧回退" if plan.fallback_full_frame else "局部 ROI",
            min(job.change_started_at_s, job.observed_at_s),
            job.last_changed_at_s,
            max(job.observed_at_s, job.dispatched_at_s),
            max(job.dispatched_at_s, executor_submitted_at),
        )
        self._ocr_future = self._ocr_executor.submit(
            self._run_ocr,
            job.frame,
            job.observed_at_s,
            rois=rois,
        )
        self._worker_completion.watch(self._ocr_future)

    def _publish_roi_debug(
        self,
        job: ScheduledRoiScan,
        plan: ContextualRoiPlan,
        executed_rois: tuple[OcrRoi, ...],
        *,
        frame_size: tuple[int, int],
    ) -> None:
        from game_screen_translator.live import runtime

        proposal = job.proposal
        change_rois = proposal.change_rois or proposal.rois
        detector_candidates: tuple[OcrRoi, ...] = ()
        if self._roi_scheduler is not None:
            detector_candidates = (
                self._roi_scheduler.detector.candidate_rois_for_changes(
                    change_rois,
                    frame_size=frame_size,
                )
            )
        if not detector_candidates and not proposal.fallback_full_frame:
            detector_candidates = proposal.rois
        candidate_rois = (
            plan.candidate_rois
            if plan.fallback_full_frame and not proposal.fallback_full_frame
            else detector_candidates or plan.candidate_rois
        )
        snapshot = runtime.RoiDebugSnapshot(
            job.job_id,
            frame_size,
            change_rois,
            candidate_rois,
            executed_rois,
            plan.fallback_full_frame,
            plan.reason,
        )
        self._overlay.set_roi_debug_snapshot(snapshot)

    def _recover_empty_roi_job(self, reason: str) -> None:
        """Release a pre-submit ROI dead end by rebuilding from a full scan."""
        from game_screen_translator.live import runtime

        print(f"动态 ROI 已自动重置：{reason}", file=sys.stderr)
        self._active_roi_empty_retry = False
        self._pending_roi_empty_retry = False
        self._roi_scheduler = self._new_roi_scheduler()
        self._roi_planner = (
            runtime.ContextualRoiPlanner()
            if self._roi_scheduler is not None
            else None
        )
        self._force_full_scan = True
        self._control.set_status(
            "动态 ROI 已自动恢复",
            f"{reason}；正在安排一次整帧复查。",
        )

    def _run_ocr(
        self,
        frame: np.ndarray,
        triggered_at: float,
        *,
        rois: Sequence[OcrRoi] | None = None,
    ) -> _OcrTaskResult:
        from game_screen_translator.live import runtime

        started_at = time.monotonic()
        observations = (
            tuple(self._ocr.recognize_frame(frame))
            if rois is None
            else runtime.recognize_ocr_rois(
                self._ocr,
                frame,
                rois,
                edge_margin=runtime._ROI_INTERNAL_EDGE_MARGIN,
            )
        )
        completed_at = time.monotonic()
        return _OcrTaskResult(
            observations,
            triggered_at,
            started_at,
            completed_at,
        )

    def _active_ocr_lines(self) -> tuple[TrackedText, ...]:
        return tuple(
            track
            for track in self._ocr_line_tracker.visible_tracks
            if track.missing_since is None
        )

    @staticmethod
    def _should_retry_empty_roi(
        *,
        raw_count: int,
        job: ScheduledRoiScan | None,
        plan: ContextualRoiPlan | None,
        already_retrying: bool,
    ) -> bool:
        from game_screen_translator.live import runtime

        if (
            raw_count > 0
            or already_retrying
            or job is None
            or plan is None
            or plan.fallback_full_frame
        ):
            return False
        return (
            plan.affected_track_count > 0
            or job.proposal.changed_fraction
            <= runtime._ROI_EMPTY_RETRY_MAX_CHANGED_FRACTION
        )

    def _report_dynamic_roi_statistics(self) -> None:
        scheduler = self._roi_scheduler
        if scheduler is None:
            return
        print(
            f"动态 ROI：局部/回退扫描 {self._roi_scan_count} 次/"
            f"整帧回退 {self._roi_full_fallback_count} 次"
        )
        if self._roi_empty_retry_count:
            print(
                "动态 ROI 空识别补扫：安排 "
                f"{self._roi_empty_retry_count} 次/"
                f"恢复 {self._roi_empty_retry_recovered_count} 次"
            )
        feedback_count = (
            scheduler.empty_result_count
            + scheduler.productive_result_count
        )
        if feedback_count:
            print(
                "动态 ROI 自适应：有目标 "
                f"{scheduler.productive_result_count} 次/"
                f"无目标 {scheduler.empty_result_count} 次，"
                "当前/峰值 OCR 间隔 "
                f"{round(scheduler.effective_min_ocr_interval_s * 1000)} ms/"
                f"{round(scheduler.peak_adaptive_ocr_interval_s * 1000)} ms"
            )
        roi_samples, full_samples = (
            scheduler.remaining_cost_sample_counts
        )
        print(
            "动态 ROI 响应预算：目标 "
            f"{self._config.live.dynamic_roi_response_target_ms} ms，"
            "预测提交后成本 局部/整帧 "
            f"{round(scheduler.predicted_roi_remaining_s * 1000)} ms/"
            f"{round(scheduler.predicted_full_remaining_s * 1000)} ms"
            f"（样本 {roi_samples}/{full_samples}）"
        )
        if self._roi_fallback_reasons:
            reasons = "、".join(
                f"{reason} {count} 次"
                for reason, count in self._roi_fallback_reasons.most_common()
            )
            print(
                f"动态 ROI 回退诊断：{reasons}；峰值变化 "
                f"{self._roi_fallback_peak_changed_fraction:.1%} / "
                f"候选覆盖 {self._roi_fallback_peak_candidate_coverage:.1%} / "
                f"候选区域 {self._roi_fallback_peak_candidate_regions} 个"
            )
