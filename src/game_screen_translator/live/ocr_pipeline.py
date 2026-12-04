"""OCR completion, line tracking, and layout arbitration."""

from __future__ import annotations

import asyncio
import sys
import time
from collections import Counter
from concurrent.futures import Future
from dataclasses import replace
from typing import Sequence

from game_screen_translator.live.models import (
    _CompletedOcrScan,
    _LayoutArbitrationSubmission,
    _LayoutResult,
    _OcrLatencyOrigin,
    _OcrTaskResult,
    _SourceLatencyOrigin,
)
from game_screen_translator.live.tracker import TrackedText, TrackerUpdate
from game_screen_translator.ocr.arbitration import (
    LayoutArbitrationKey,
    LayoutArbitrationRequest,
)
from game_screen_translator.ocr.contextual_roi import ContextualRoiPlan
from game_screen_translator.ocr.grouping import (
    HorizontalMergeAmbiguity,
    HorizontalPartition,
)
from game_screen_translator.ocr.roi_scheduler import (
    LatestFrameRoiScheduler,
    ScheduledRoiScan,
)
from game_screen_translator.ocr.text_filter import RejectedOcrText

_ROI_INITIAL_RETRY_SECONDS = 1.0
_LAYOUT_ARBITRATION_MAX_OUTPUT_TOKENS = 256
_LAYOUT_ARBITRATION_CACHE_LIMIT = 128


class _OcrPipeline:
    """Apply OCR results and arbitrate the translation layout."""

    def _build_translation_layout(
        self,
        lines: Sequence[TrackedText],
        *,
        accept_arbitrated: bool = False,
    ) -> _LayoutResult:
        from game_screen_translator.live import runtime

        arbitration_enabled = (
            self._config.ocr.text_merge_enabled
            and self._config.ocr.text_merge_llm_arbitration_enabled
        )
        grouping_ambiguities: list[HorizontalMergeAmbiguity] | None = (
            [] if arbitration_enabled else None
        )
        candidate_groups = runtime.build_translation_groups(
            lines,
            source_language=self._config.ocr.language,
            merge_enabled=self._config.ocr.text_merge_enabled,
            ambiguities=grouping_ambiguities,
        )
        unresolved_requests: list[LayoutArbitrationRequest] = []
        active_requests: dict[LayoutArbitrationKey, LayoutArbitrationRequest] = {}
        for ambiguity in grouping_ambiguities or ():
            request = runtime.LayoutArbitrationRequest.from_ambiguity(
                ambiguity,
                lines,
                source_language=self._config.ocr.language,
            )
            active_requests[request.key] = request
            partition = self._layout_arbitration_cache.get(request.key)
            if partition is None:
                unresolved_requests.append(request)
                continue
            try:
                candidate_groups = runtime.apply_horizontal_arbitration(
                    candidate_groups,
                    ambiguity,
                    partition,
                )
            except ValueError:
                # Geometry can change without changing OCR text revisions.  A
                # cached partition that no longer fits the closed block is not
                # reusable and must be arbitrated again.
                self._layout_arbitration_cache.pop(request.key, None)
                unresolved_requests.append(request)

        self._active_layout_arbitration_keys = set(active_requests)
        self._prune_layout_arbitration_work()
        for request in unresolved_requests:
            self._queue_layout_arbitration(request)
        blocked_member_ids = {
            member_id
            for request in unresolved_requests
            for member_id in request.member_ids
        }
        self._layout_arbitration_blocked_member_ids = blocked_member_ids
        candidate_observations = tuple(
            group.observation for group in candidate_groups
        )
        filtered = self._text_filter.apply(candidate_observations)
        accepted_observation_ids = {
            id(observation) for observation in filtered.accepted
        }
        accepted_groups = tuple(
            group
            for group, observation in zip(
                candidate_groups,
                candidate_observations,
                strict=True,
            )
            if id(observation) in accepted_observation_ids
        )
        if self._config.ocr.text_merge_enabled:
            stable_groups = (
                self._layout_stabilizer.accept(accepted_groups)
                if accept_arbitrated
                else self._layout_stabilizer.update(accepted_groups)
            )
        else:
            self._layout_stabilizer.reset()
            stable_groups = accepted_groups
        return _LayoutResult(
            tuple(group.observation for group in stable_groups),
            filtered.rejected,
            len(candidate_groups),
            len(stable_groups),
            self._layout_stabilizer.has_pending,
            tuple(sorted(blocked_member_ids)),
            len(unresolved_requests),
        )

    def _collect_ocr(self, *, advance_processing: bool = True) -> None:
        future = self._ocr_future
        if future is None or not future.done():
            return
        scan = self._detach_completed_scan()
        if scan.epoch != self._session_epoch:
            try:
                future.result()
            except Exception:
                pass
            return

        now = time.monotonic()
        self._record_ocr_completion(scan, now)
        try:
            task_result = future.result()
        except Exception as exc:
            self._handle_ocr_scan_failure(scan, now, exc)
            return

        if self._snapshot_mode and not self._snapshot_request_is_current():
            self._invalidate_snapshot()
            return

        ocr_seconds = max(0.0, task_result.completed_at - task_result.started_at)
        roi_target_count, empty_roi_retry_requested = self._apply_ocr_result(
            scan,
            task_result,
            now,
            advance_processing=advance_processing,
        )

        follow_up = None
        scheduler = None if self._snapshot_mode else self._roi_scheduler
        if scheduler is not None:
            self._record_roi_scan_cost(scheduler, scan, task_result, now, ocr_seconds)
            follow_up = self._complete_roi_scan(
                scheduler,
                scan,
                now,
                roi_target_count=roi_target_count,
                has_observations=bool(task_result.observations),
                empty_roi_retry_requested=empty_roi_retry_requested,
            )
        self._record_ocr_latency(scan.latency_origin, task_result, now, ocr_seconds)
        self._schedule_ocr_follow_up(scan, follow_up, now)

    def _detach_completed_scan(self) -> _CompletedOcrScan:
        scan = _CompletedOcrScan(
            frame=self._active_ocr_frame,
            epoch=self._active_ocr_epoch,
            frame_generation=self._active_ocr_frame_generation,
            roi_job=self._active_roi_job,
            scheduler_was_primed=(
                not self._snapshot_mode
                and self._roi_scheduler is not None
                and self._roi_scheduler.primed
            ),
            roi_plan=self._active_roi_plan,
            roi_anchors=self._active_roi_anchors,
            roi_empty_retry=self._active_roi_empty_retry,
            cost=self._active_ocr_cost,
            latency_origin=self._active_ocr_latency_origin,
        )
        self._ocr_future = None
        self._active_ocr_frame = None
        self._active_ocr_epoch = None
        self._active_ocr_frame_generation = None
        self._active_roi_job = None
        self._active_roi_plan = None
        self._active_roi_anchors = ()
        self._active_roi_empty_retry = False
        self._active_ocr_cost = None
        self._active_ocr_latency_origin = None
        return scan

    def _record_ocr_completion(self, scan: _CompletedOcrScan, now: float) -> None:
        self._next_ocr_allowed = now + self._config.live.ocr_cooldown_ms / 1000
        # Failed scans also start the idle retry interval.
        self._last_ocr_completed = now
        if scan.cost is not None:
            self._ocr_cost_stats.record(
                scan.cost, is_dynamic_roi=scan.roi_plan is not None,
            )
            set_cost_status = getattr(self._control, "set_cost_status", None)
            if callable(set_cost_status):
                set_cost_status(self._ocr_cost_stats.render())

    def _handle_ocr_scan_failure(
        self,
        scan: _CompletedOcrScan,
        now: float,
        exc: Exception,
    ) -> None:
        from game_screen_translator.live import runtime

        follow_up: ScheduledRoiScan | None = None
        if scan.roi_job is not None:
            scheduler = self._roi_scheduler
            assert scheduler is not None
            follow_up = scheduler.complete(
                scan.roi_job,
                accepted=False,
                completed_at_s=now,
            )
            retry_hint = "动态 ROI 已保留最新变化，等待空闲扫描槽重试"
        elif (
            not self._snapshot_mode
            and self._roi_scheduler is not None
            and not self._roi_scheduler.primed
        ):
            self._next_ocr_allowed = max(
                self._next_ocr_allowed,
                now + runtime._ROI_INITIAL_RETRY_SECONDS,
            )
            retry_hint = "首次全帧 OCR 将在 1 秒后重试"
        else:
            retry_hint = "等待画面变化或定时复查后重试"
        self._control.set_status(f"OCR 暂时失败，{retry_hint}", str(exc))
        print(f"OCR 错误：{exc}", file=sys.stderr)
        if self._snapshot_mode:
            self._snapshot_error = f"OCR 失败：{exc}"
        self._schedule_ocr_follow_up(scan, follow_up, now)

    def _apply_ocr_result(
        self,
        scan: _CompletedOcrScan,
        task_result: _OcrTaskResult,
        now: float,
        *,
        advance_processing: bool,
    ) -> tuple[int | None, bool]:
        from game_screen_translator.live import runtime

        raw_count = len(task_result.observations)
        line_selection = self._text_filter.select_layout_candidates(
            task_result.observations,
            merge_enabled=self._config.ocr.text_merge_enabled,
        )
        line_observations = line_selection.accepted
        roi_target_count = None
        partial_update = None
        roi_plan = scan.roi_plan
        if roi_plan is not None:
            contextual_update = runtime.build_contextual_ocr_update(
                roi_plan, line_observations, scan.roi_anchors
            )
            roi_target_count = sum(
                len(group.targets) for group in contextual_update.context_groups
            )
            self._record_roi_scan_scope(roi_plan, scan.roi_job)
            if not roi_plan.fallback_full_frame:
                partial_update = contextual_update

        empty_roi_retry_requested = self._should_retry_empty_roi(
            raw_count=raw_count,
            job=scan.roi_job,
            plan=roi_plan,
            already_retrying=scan.roi_empty_retry,
        )
        if empty_roi_retry_requested:
            self._pending_roi_empty_retry = True
            self._roi_empty_retry_count += 1
        elif scan.roi_empty_retry and raw_count > 0:
            self._roi_empty_retry_recovered_count += 1

        if partial_update is not None:
            line_observations = partial_update.observations
            self._ocr_line_tracker.observe_partial(
                line_observations, now, replace_track_ids=partial_update.replace_track_ids
            )
        else:
            self._ocr_line_tracker.observe(line_observations, now)

        active_lines = self._active_ocr_lines()
        layout_result = self._build_translation_layout(active_lines)
        self._report_ocr_filtering(
            raw_count,
            len(active_lines),
            layout_result,
            line_selection.rejected + layout_result.rejected,
        )
        self._ocr_scan_count += 1
        # Lines outside a local ROI stay in the tracker, so this layout covers
        # the whole scene after both local and full-frame scans.
        update = self._observe_translation_layout(
            layout_result,
            now,
            default_origin=_SourceLatencyOrigin(
                pipeline_started_at=(
                    scan.latency_origin.change_started_at
                    if scan.latency_origin is not None
                    else task_result.triggered_at
                ),
                first_recognized_at=task_result.completed_at,
            ),
            advance_processing=advance_processing,
        )
        self._restore_widespread_hidden_lines(line_observations, scan.frame_generation)
        self._update_continuous_track_expiry(update, publish_removal=True)
        return roi_target_count, empty_roi_retry_requested

    def _record_roi_scan_scope(
        self,
        roi_plan: ContextualRoiPlan,
        roi_job: ScheduledRoiScan | None,
    ) -> None:
        self._roi_scan_count += 1
        if roi_plan.fallback_full_frame:
            self._roi_full_fallback_count += 1
            self._roi_fallback_reasons[roi_plan.reason] += 1
            if roi_job is not None:
                self._roi_fallback_peak_changed_fraction = max(
                    self._roi_fallback_peak_changed_fraction,
                    roi_job.proposal.changed_fraction,
                )
            self._roi_fallback_peak_candidate_coverage = max(
                self._roi_fallback_peak_candidate_coverage,
                roi_plan.candidate_coverage_fraction,
            )
            self._roi_fallback_peak_candidate_regions = max(
                self._roi_fallback_peak_candidate_regions,
                roi_plan.candidate_region_count,
            )

    def _report_ocr_filtering(
        self,
        raw_count: int,
        active_line_count: int,
        layout_result: _LayoutResult,
        rejected: Sequence[RejectedOcrText],
    ) -> None:
        self._ocr_text_count += raw_count
        self._filtered_text_count += len(rejected)
        set_filter_status = getattr(self._control, "set_filter_status", None)
        if callable(set_filter_status):
            reason_counts = Counter(item.reason for item in rejected)
            reason_detail = "、".join(
                f"{reason} {count}" for reason, count in reason_counts.items()
            )
            reason_suffix = f"（{reason_detail}）" if reason_detail else ""
            pending_suffix = (
                f"，分组确认中/沿用 {layout_result.stable_count} 组"
                if layout_result.pending
                else ""
            )
            arbitration_suffix = (
                f"，LLM 分组仲裁排队 {layout_result.arbitration_pending_count} 块"
                if layout_result.arbitration_pending_count
                else ""
            )
            scan_summary = (
                f"本轮检测 {raw_count} 框，当前 {active_line_count} 行/"
                f"候选 {layout_result.candidate_count} 组"
                f"{pending_suffix}{arbitration_suffix}"
            )
            set_filter_status(
                f"文字过滤：{scan_summary}，保留 {len(layout_result.observations)} 条，"
                f"过滤 {len(rejected)} 条{reason_suffix} · "
                f"累计过滤 {self._filtered_text_count} 条"
            )

    def _record_roi_scan_cost(
        self,
        scheduler: LatestFrameRoiScheduler,
        scan: _CompletedOcrScan,
        task_result: _OcrTaskResult,
        now: float,
        ocr_seconds: float,
    ) -> None:
        ocr_latency_origin = scan.latency_origin
        if ocr_latency_origin is None:
            return
        estimate_recorded_at = time.monotonic()
        if scan.roi_job is not None:
            scheduler.record_scan_outcome(
                scan.roi_job,
                ocr_latency_origin.scan_kind,
            )
        scheduler.record_scan_cost(
            ocr_latency_origin.scan_kind,
            max(
                0.0,
                ocr_latency_origin.executor_submitted_at
                - ocr_latency_origin.scheduler_dispatched_at,
            )
            + max(
                0.0,
                task_result.started_at
                - ocr_latency_origin.executor_submitted_at,
            )
            + ocr_seconds
            + max(0.0, now - task_result.completed_at)
            + max(0.0, estimate_recorded_at - now),
        )

    def _complete_roi_scan(
        self,
        scheduler: LatestFrameRoiScheduler,
        scan: _CompletedOcrScan,
        now: float,
        *,
        roi_target_count: int | None,
        has_observations: bool,
        empty_roi_retry_requested: bool,
    ) -> ScheduledRoiScan | None:
        roi_job = scan.roi_job
        if roi_job is None:
            if not scheduler.primed:
                if scan.frame is None:
                    raise RuntimeError("首次动态 ROI OCR 缺少基准帧")
                scheduler.prime(scan.frame, now)
            return None

        # Successful OCR consumes the changed pixels even when text or layout
        # still needs confirmation. This lets static frames settle.
        accepted = not empty_roi_retry_requested
        empty_retry_exhausted = scan.roi_empty_retry and not has_observations
        confirmation_requested = (
            accepted
            and not empty_retry_exhausted
            and not roi_job.is_confirmation
            and (
                self._tracker.has_pending_revisions
                or self._layout_stabilizer.has_pending
            )
        )
        return scheduler.complete(
            roi_job,
            accepted=accepted,
            completed_at_s=now,
            target_count=roi_target_count if accepted else None,
            confirmation_requested=confirmation_requested,
            dispatch_follow_up=not empty_roi_retry_requested,
        )

    def _record_ocr_latency(
        self,
        ocr_latency_origin: _OcrLatencyOrigin | None,
        task_result: _OcrTaskResult,
        now: float,
        ocr_seconds: float,
    ) -> None:
        processed_at = time.monotonic()
        if ocr_latency_origin is not None:
            self._latency_stats.record_ocr_pipeline(
                scan_kind=ocr_latency_origin.scan_kind,
                scan_label=ocr_latency_origin.scan_label,
                change_activity_seconds=max(
                    0.0,
                    ocr_latency_origin.last_changed_at
                    - ocr_latency_origin.change_started_at,
                ),
                scheduling_seconds=max(
                    0.0,
                    ocr_latency_origin.scheduler_dispatched_at
                    - ocr_latency_origin.last_changed_at,
                ),
                preparation_seconds=max(
                    0.0,
                    ocr_latency_origin.executor_submitted_at
                    - ocr_latency_origin.scheduler_dispatched_at,
                ),
                worker_queue_seconds=max(
                    0.0,
                    task_result.started_at
                    - ocr_latency_origin.executor_submitted_at,
                ),
                ocr_seconds=ocr_seconds,
                collection_seconds=max(0.0, now - task_result.completed_at),
                processing_seconds=max(0.0, processed_at - now),
            )
        else:
            self._latency_stats.record_ocr(ocr_seconds)
        self._refresh_latency_display()

    def _schedule_ocr_follow_up(
        self,
        scan: _CompletedOcrScan,
        follow_up: ScheduledRoiScan | None,
        now: float,
    ) -> None:
        if self._finalizing:
            return
        if follow_up is not None:
            self._submit_roi_ocr(follow_up)
        elif scan.roi_job is None and scan.scheduler_was_primed:
            self._observe_latest_dynamic_roi_frame(now, evidence_frame=scan.frame)

    def _observe_translation_layout(
        self,
        layout_result: _LayoutResult,
        now: float,
        *,
        default_origin: _SourceLatencyOrigin,
        advance_processing: bool = True,
    ) -> TrackerUpdate:
        previous_keys = {
            (track.track_id, track.revision) for track in self._tracker.visible_tracks
        }
        update = self._tracker.observe(
            layout_result.observations,
            now,
            continuous_matching=not self._snapshot_mode and self._mouse_dwell_gate is None,
        )
        current_keys: set[tuple[str, int]] = set()
        visible_by_key: dict[tuple[str, int], TrackedText] = {}
        for track in update.visible_tracks:
            key = (track.track_id, track.revision)
            current_keys.add(key)
            visible_by_key[key] = track
            if key not in previous_keys or key not in self._source_latency_origins:
                self._source_latency_origins[key] = default_origin
        self._source_latency_origins = {
            key: origin
            for key, origin in self._source_latency_origins.items()
            if key in current_keys
        }
        translatable_sources = tuple(
            source
            for source in update.stable_sources
            if not self._track_waits_for_layout_arbitration(
                visible_by_key[(source.track_id, source.revision)]
            )
        )
        if translatable_sources and not self._finalizing and advance_processing:
            self._submit_translations(translatable_sources)
        if not self._finalizing and advance_processing:
            self._dispatch_translation_work()
        return update

    def _queue_layout_arbitration(self, request: LayoutArbitrationRequest) -> None:
        key = request.key
        if key in self._layout_arbitration_cache:
            return
        if any(item.request.key == key for item in self._pending_layout_arbitrations):
            return
        if any(item.request.key == key for item in self._layout_arbitration_futures.values()):
            return
        now = time.monotonic()
        self._pending_layout_arbitrations.append(
            _LayoutArbitrationSubmission(
                request,
                now,
                now,
                self._session_epoch,
            )
        )

    def _prune_layout_arbitration_work(self) -> None:
        active = self._active_layout_arbitration_keys
        self._pending_layout_arbitrations = [
            submission
            for submission in self._pending_layout_arbitrations
            if submission.session_epoch == self._session_epoch
            and submission.request.key in active
        ]
        for future, submission in tuple(self._layout_arbitration_futures.items()):
            if (
                submission.session_epoch == self._session_epoch
                and submission.request.key in active
            ):
                continue
            if future.done() or future.running() or not future.cancel():
                continue
            self._layout_arbitration_futures.pop(future, None)
            self._layout_arbitration_stale_count += 1

    def _remember_layout_arbitration(
        self,
        key: LayoutArbitrationKey,
        partition: HorizontalPartition,
    ) -> None:
        from game_screen_translator.live import runtime

        self._layout_arbitration_cache.pop(key, None)
        self._layout_arbitration_cache[key] = partition
        while len(self._layout_arbitration_cache) > runtime._LAYOUT_ARBITRATION_CACHE_LIMIT:
            oldest_key = next(iter(self._layout_arbitration_cache))
            self._layout_arbitration_cache.pop(oldest_key)

    def _collect_layout_arbitrations(self, *, advance_processing: bool = True) -> None:
        completed_current: list[_LayoutArbitrationSubmission] = []
        active_lines = self._active_ocr_lines()
        for future in tuple(self._layout_arbitration_futures):
            if not future.done():
                continue
            submission = self._layout_arbitration_futures.pop(future)
            if self._accept_layout_arbitration(future, submission, active_lines):
                completed_current.append(submission)

        if not completed_current:
            if not self._finalizing and advance_processing:
                self._dispatch_translation_work()
            return
        # The revision and active-key checks above ensure this rebuild cannot
        # apply a decision to a newer OCR snapshot.  LLM arbitration itself is
        # the extra confirmation, so do not add another two-scan topology wait.
        layout_result = self._build_translation_layout(
            active_lines,
            accept_arbitrated=True,
        )
        update = self._observe_translation_layout(
            layout_result,
            time.monotonic(),
            default_origin=_SourceLatencyOrigin(
                min(item.pipeline_started_at for item in completed_current),
                min(item.first_recognized_at for item in completed_current),
            ),
            advance_processing=advance_processing,
        )
        self._update_continuous_track_expiry(update)
        # If the arbiter kept (or fell back to) the rule topology, those tracks
        # were already stable before the request and will not emit stable_sources
        # a second time.  Queue them explicitly now that the block is unblocked.
        if advance_processing:
            self._queue_untranslated_visible_sources()
            if not self._finalizing:
                self._dispatch_translation_work()
        if self._latest_frame is not None:
            self._publish_scene(self._latest_frame, self._tracker.visible_tracks)

    def _accept_layout_arbitration(
        self,
        future: Future[HorizontalPartition | None],
        submission: _LayoutArbitrationSubmission,
        active_lines: Sequence[TrackedText],
    ) -> bool:
        request = submission.request
        current = (
            submission.session_epoch == self._session_epoch
            and request.key in self._active_layout_arbitration_keys
            and request.is_current(active_lines)
        )
        rule_partition = request.ambiguity.rule_partition
        try:
            partition = future.result()
        except Exception as exc:
            if not current:
                self._layout_arbitration_stale_count += 1
                return False
            partition = rule_partition
            self._layout_arbitration_fallback_count += 1
            print(f"版面仲裁失败，沿用规则结果：{exc}", file=sys.stderr)
        else:
            if not current:
                self._layout_arbitration_stale_count += 1
                return False
            if partition is None:
                partition = rule_partition
                self._layout_arbitration_fallback_count += 1
            elif partition != rule_partition:
                self._layout_arbitration_change_count += 1
        self._remember_layout_arbitration(request.key, partition)
        return True

    def _arbitrate_layout_blocking(
        self,
        request: LayoutArbitrationRequest,
    ) -> HorizontalPartition | None:
        from game_screen_translator.live import runtime

        async def arbitrate() -> HorizontalPartition | None:
            arbitration_config = replace(
                self._config.translation,
                temperature=0.0,
                top_p=1.0,
                max_output_tokens=runtime._LAYOUT_ARBITRATION_MAX_OUTPUT_TOKENS,
            )
            async with self._create_translation_transport(arbitration_config) as transport:
                content = await transport.complete(
                    runtime.build_layout_arbitration_prompt(request)
                )
                return runtime.parse_layout_arbitration_response(content, request)

        return asyncio.run(arbitrate())

    def _dispatch_pending_layout_arbitrations(self) -> None:
        concurrency = self._config.translation.max_concurrency
        self._prune_layout_arbitration_work()
        while (
            self._pending_layout_arbitrations
            and self._active_llm_work_count() < concurrency
        ):
            submission = self._pending_layout_arbitrations.pop(0)
            if (
                submission.session_epoch != self._session_epoch
                or submission.request.key not in self._active_layout_arbitration_keys
            ):
                continue
            future = self._translation_executor.submit(
                self._arbitrate_layout_blocking,
                submission.request,
            )
            self._layout_arbitration_futures[future] = submission
            self._layout_arbitration_request_count += 1
            self._worker_completion.watch(future)

    def _track_waits_for_layout_arbitration(self, track: TrackedText) -> bool:
        return bool(
            self._layout_arbitration_blocked_member_ids
            & set(track.source_track_ids)
        )
