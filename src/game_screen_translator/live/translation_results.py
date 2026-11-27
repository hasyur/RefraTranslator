"""Translation outcome collection, track rebinding, and ordered publication."""

from __future__ import annotations

import sys
import time
from concurrent.futures import Future
from typing import Sequence

from game_screen_translator.domain import (
    ContextPair,
    SourceText,
    TranslationBatch,
    TranslationResult,
)
from game_screen_translator.live.models import (
    _CompletedTranslation,
    _TranslationSubmission,
    _TranslationWorkerResult,
)
from game_screen_translator.live.tracker import (
    Bounds,
    TrackedText,
)
from game_screen_translator.translation.cached import CachedTranslationOutcome


def _bounds_distance_squared(first: Bounds | None, second: Bounds) -> float:
    if first is None:
        return 0.0
    first_x = (first[0] + first[2]) / 2
    first_y = (first[1] + first[3]) / 2
    second_x = (second[0] + second[2]) / 2
    second_y = (second[1] + second[3]) / 2
    return (first_x - second_x) ** 2 + (first_y - second_y) ** 2


class _TranslationResults:
    """Collect worker results and publish translations in order."""

    def _context_snapshot(self) -> tuple[ContextPair, ...]:
        limit = self._config.live.context_pairs
        if limit <= 0:
            return ()
        combined = list(self._context)
        for (order_group, _), pairs in self._early_context.items():
            if order_group >= self._latest_context_order_group:
                combined.extend(pairs)
        return tuple(combined[-limit:])

    def _collect_translations(self, *, advance_processing: bool = True) -> None:
        self._cancel_obsolete_translation_futures()
        for future in tuple(self._translation_futures):
            if not future.done():
                continue
            submission = self._translation_futures.pop(future)
            self._collect_translation_result(future, submission)

        self._publish_ready_translations()
        if not self._finalizing and advance_processing:
            self._dispatch_translation_work()

    def _collect_translation_result(
        self,
        future: Future[_TranslationWorkerResult],
        submission: _TranslationSubmission,
    ) -> None:
        stale_session = submission.session_epoch != self._session_epoch
        try:
            worker_result = future.result()
        except Exception as exc:
            if not stale_session:
                self._report_translation_failure(submission, exc)
            return
        if not stale_session:
            self._stage_translation_result(submission, worker_result)

    def _report_translation_failure(
        self, submission: _TranslationSubmission, exc: Exception,
    ) -> None:
        from game_screen_translator.live import runtime

        if self._finalizing:
            # Final drain must never create delayed retry work after
            # the executor has been shut down. Mark this batch spent
            # so later completed order groups can still publish.
            self._translation_failure_count += len(submission.batch.items)
            self._translation_exhausted_keys.update(
                (source.track_id, source.revision)
                for source in submission.batch.items
            )
            return
        retry_scheduled = self._handle_translation_failure(submission, exc)
        if retry_scheduled:
            if isinstance(exc, runtime.TranslationProtocolError):
                status = "翻译格式异常，正在自动恢复"
                error_label = "翻译协议偏差，正在自动恢复"
            else:
                status = "翻译请求失败，正在自动重试"
                error_label = "翻译请求异常，正在自动重试"
        else:
            status = "翻译服务异常，屏幕保留原文"
            error_label = "翻译错误"
        self._control.set_status(status, str(exc))
        print(f"{error_label}：{exc}", file=sys.stderr)

    def _stage_translation_result(
        self, submission: _TranslationSubmission, worker_result: _TranslationWorkerResult,
    ) -> None:
        cached_outcome = worker_result.cached_outcome
        suspected = cached_outcome.outcome.suspected_untranslated
        if suspected:
            if submission.quality_retry_count < 2 and not self._finalizing:
                self._schedule_quality_correction(submission, suspected)
            else:
                # A final quality-gate failure is deliberately not
                # published and must not be resubmitted on every live
                # tick. A newer track revision gets a fresh attempt.
                self._translation_exhausted_keys.update(
                    (source.track_id, source.revision) for source in suspected
                )
        stability_seconds = max(
            0.0, submission.queued_at - submission.first_recognized_at
        )
        queue_seconds = max(
            0.0, worker_result.started_at - submission.queued_at
        )
        total_seconds = max(
            0.0, time.monotonic() - submission.pipeline_started_at
        )
        self._latency_stats.record_translation(
            stability_seconds=stability_seconds,
            queue_seconds=queue_seconds,
            llm_seconds=worker_result.llm_seconds,
            total_seconds=total_seconds,
            batch_size=len(submission.batch.items),
        )
        self._refresh_latency_display()

        order_key = (submission.order_group, submission.order_path)
        accepted_with_origins, _ = self._accept_current_results(
            submission,
            cached_outcome,
        )
        self._early_context[order_key] = tuple(
            ContextPair(result.source.text, result.translated_text)
            for result, _ in accepted_with_origins
        )
        self._completed_translations[order_key] = _CompletedTranslation(
            submission,
            cached_outcome,
        )

    def _publish_ready_translations(self) -> None:
        scene_changed = False
        while True:
            order_key = self._next_publishable_translation_key()
            if order_key is None:
                break
            completed = self._completed_translations.pop(order_key)
            self._early_context.pop(order_key, None)
            if self._publish_translation(completed):
                scene_changed = True
        if scene_changed and self._latest_frame is not None:
            self._publish_scene(self._latest_frame, self._tracker.visible_tracks)

    def _publish_translation(self, completed: _CompletedTranslation) -> bool:
        submission = completed.submission
        cached_outcome = completed.cached_outcome
        outcome = cached_outcome.outcome
        accepted_with_origins, reattached = self._accept_current_results(
            submission,
            cached_outcome,
        )
        accepted = tuple(result for result, _ in accepted_with_origins)
        suspected_ids = {
            source.wire_id for source in outcome.suspected_untranslated
        }
        publishable_result_count = sum(
            result.source.wire_id not in suspected_ids
            for result in outcome.results
        )
        self._stale_result_count += (
            len(outcome.discarded_stale)
            + publishable_result_count
            - len(accepted)
        )
        self._reattached_result_count += reattached
        self._tracker.apply_translations(accepted)
        if accepted and submission.order_group >= self._latest_context_order_group:
            for result in accepted:
                self._context.append(
                    ContextPair(result.source.text, result.translated_text)
                )
            self._latest_context_order_group = submission.order_group
        for result, origin in accepted_with_origins:
            if origin == "manual":
                self._manual_hit_count += 1
            elif origin == "automatic":
                self._cache_hit_count += 1
                self._cache_hit_ranking[result.source.text] += 1
            elif origin == "inflight":
                self._inflight_reuse_count += 1
            else:
                self._model_result_count += 1
        self._translated_count += len(accepted)
        set_coverage_count = getattr(self._control, "set_coverage_count", None)
        if callable(set_coverage_count):
            set_coverage_count(self._translated_count)
        if accepted:
            profile_label = (
                f" · Profile {self._profile.profile_id}"
                if self._profile is not None
                else ""
            )
            self._control.set_status(
                "实时翻译运行中",
                f"已覆盖 {self._translated_count} 条 · "
                f"当前上下文 {len(self._context_snapshot())} 条{profile_label}",
            )
        return bool(accepted)

    def _next_publishable_translation_key(
        self,
    ) -> tuple[int, tuple[int, ...]] | None:
        """Return a buffered result whose earlier screen batches are resolved.

        Completed results become temporary prompt context immediately, while
        publication remains ordered only inside one OCR update.  A slow stale
        update therefore cannot block text found by a later OCR pass.
        """
        unfinished_paths = self._first_unfinished_translation_paths()
        return min(
            (
                (group, path)
                for group, path in self._completed_translations
                if path <= unfinished_paths.get(group, path)
            ),
            default=None,
        )

    def _rebind_visible_sources(
        self,
        batch: TranslationBatch,
        source_bounds: tuple[Bounds | None, ...],
        *,
        skip_active: bool = False,
    ) -> tuple[TranslationBatch | None, tuple[Bounds | None, ...]]:
        visible = self._tracker.visible_tracks
        active_keys = (
            {
                (source.track_id, source.revision)
                for submission in self._translation_futures.values()
                for source in submission.batch.items
            }
            if skip_active
            else set()
        )
        assigned: set[tuple[str, int]] = set()
        rebound: list[SourceText] = []
        rebound_bounds: list[Bounds | None] = []
        for source, bounds in zip(batch.items, source_bounds, strict=True):
            track = self._matching_visible_track(source, bounds, visible, assigned)
            if track is None:
                continue
            key = (track.track_id, track.revision)
            if key in active_keys or (skip_active and track.translated_text is not None):
                continue
            assigned.add(key)
            rebound.append(track.source(self._tracker.zone_id))
            rebound_bounds.append(track.bounds)
        if not rebound:
            return None, ()
        return TranslationBatch(tuple(rebound)), tuple(rebound_bounds)

    def _accept_current_results(
        self,
        submission: _TranslationSubmission,
        cached_outcome: CachedTranslationOutcome,
    ) -> tuple[tuple[tuple[TranslationResult, str], ...], int]:
        visible = self._tracker.visible_tracks
        bounds_by_key = {
            (source.track_id, source.revision): bounds
            for source, bounds in zip(
                submission.batch.items,
                submission.source_bounds,
                strict=True,
            )
        }
        assigned: set[tuple[str, int]] = set()
        accepted: list[tuple[TranslationResult, str]] = []
        reattached = 0
        suspected_ids = {
            source.wire_id
            for source in cached_outcome.outcome.suspected_untranslated
        }
        for result, origin in zip(
            cached_outcome.outcome.results,
            cached_outcome.origins,
            strict=True,
        ):
            if result.source.wire_id in suspected_ids:
                continue
            source_key = (result.source.track_id, result.source.revision)
            track = self._matching_visible_track(
                result.source,
                bounds_by_key.get(source_key),
                visible,
                assigned,
            )
            if track is None:
                continue
            track_key = (track.track_id, track.revision)
            assigned.add(track_key)
            if track_key == source_key:
                accepted_result = result
            else:
                accepted_result = TranslationResult(
                    track.source(self._tracker.zone_id),
                    result.translated_text,
                )
                reattached += 1
            accepted.append((accepted_result, origin))
        return tuple(accepted), reattached

    def _matching_visible_track(
        self,
        source: SourceText,
        source_bounds: Bounds | None,
        visible: Sequence[TrackedText],
        assigned: set[tuple[str, int]],
    ) -> TrackedText | None:
        from game_screen_translator.live import runtime

        source_key = (source.track_id, source.revision)
        for track in visible:
            track_key = (track.track_id, track.revision)
            if (
                track_key == source_key
                and track_key not in assigned
                and track.missing_since is None
                and not track.translation_suppressed
                and not self._track_waits_for_layout_arbitration(track)
            ):
                return track

        normalized = runtime.normalize_text(source.text)
        candidates = [
            track
            for track in visible
            if track.text == normalized
            and track.missing_since is None
            and not track.translation_suppressed
            and not self._track_waits_for_layout_arbitration(track)
            and (track.track_id, track.revision) not in assigned
        ]
        if not candidates:
            return None
        return min(
            candidates,
            key=lambda track: (
                track.translated_text is not None,
                runtime._bounds_distance_squared(source_bounds, track.bounds),
                track.bounds[1],
                track.bounds[0],
            ),
        )
