"""Translation queue admission, concurrent dispatch, and retries."""

from __future__ import annotations

import asyncio
import sys
import time
from dataclasses import replace
from itertools import chain
from typing import Sequence

from game_screen_translator.domain import (
    ContextPair,
    SourceText,
    TranslationBatch,
)
from game_screen_translator.live.models import (
    _PendingTranslationRetry,
    _TranslationSubmission,
    _TranslationWorkerResult,
)
from game_screen_translator.live.tracker import (
    Bounds,
    TrackedText,
)
from game_screen_translator.translation.cached import CachedTranslationOutcome

_MAX_TRANSLATION_ATTEMPTS = 3
_TRANSLATION_RETRY_BASE_SECONDS = 0.35
_PENDING_TRANSLATION_BATCHES_PER_WORKER = 2


class _TranslationScheduler:
    """Admit, coalesce, dispatch, and retry translation batches."""

    def _submit_translations(
        self,
        sources: Sequence[SourceText],
        *,
        dispatch: bool = True,
    ) -> None:
        if not sources:
            return
        batch_size = self._config.live.max_batch_size
        visible_by_key = {
            (track.track_id, track.revision): track
            for track in self._tracker.visible_tracks
        }
        ordered_sources = tuple(
            sorted(
                sources,
                key=lambda source: (
                    (
                        visible_by_key[(source.track_id, source.revision)].bounds[1],
                        visible_by_key[(source.track_id, source.revision)].bounds[0],
                    )
                    if (source.track_id, source.revision) in visible_by_key
                    else (sys.maxsize, sys.maxsize)
                ),
            )
        )
        queued_sources = self._coalesce_pending_translations(
            ordered_sources,
            visible_by_key,
        )
        self._prune_obsolete_pending_translations()
        if dispatch:
            self._dispatch_translation_work()
        scheduled_keys = self._scheduled_translation_keys()
        queued_sources = tuple(
            source
            for source in queued_sources
            if (source.track_id, source.revision) not in scheduled_keys
            and (source.track_id, source.revision)
            not in self._translation_exhausted_keys
        )
        if not queued_sources:
            if dispatch:
                self._dispatch_translation_work()
            return

        context = self._context_snapshot()
        order_group = self._next_translation_order_group
        self._next_translation_order_group += 1
        admission_limit = self._max_pending_translation_batches + max(
            0,
            self._config.translation.max_concurrency
            - self._active_llm_work_count(),
        )
        for batch_index, offset in enumerate(range(0, len(queued_sources), batch_size)):
            if len(self._pending_translations) >= admission_limit:
                break
            batch = TranslationBatch(
                tuple(queued_sources[offset : offset + batch_size])
            )
            origins = tuple(
                self._source_latency_origins.get((source.track_id, source.revision))
                for source in batch.items
            )
            known_origins = tuple(origin for origin in origins if origin is not None)
            now = time.monotonic()
            pipeline_started_at = (
                min(origin.pipeline_started_at for origin in known_origins)
                if known_origins
                else now
            )
            first_recognized_at = (
                min(origin.first_recognized_at for origin in known_origins)
                if known_origins
                else now
            )
            source_bounds = tuple(
                (
                    visible_by_key[(source.track_id, source.revision)].bounds
                    if (source.track_id, source.revision) in visible_by_key
                    else None
                )
                for source in batch.items
            )
            queued_at = time.monotonic()
            self._pending_translations.append(
                _TranslationSubmission(
                    batch,
                    context,
                    order_group,
                    (0, batch_index),
                    queued_at,
                    pipeline_started_at,
                    first_recognized_at,
                    source_bounds,
                    self._session_epoch,
                    1,
                )
            )
        if dispatch:
            self._dispatch_translation_work()
        self._translation_queue_peak = max(
            self._translation_queue_peak,
            len(self._pending_translations),
        )

    def _coalesce_pending_translations(
        self,
        sources: Sequence[SourceText],
        visible_by_key: dict[tuple[str, int], TrackedText],
    ) -> tuple[SourceText, ...]:
        replacements = {source.track_id: source for source in sources}
        if not replacements or not self._pending_translations:
            return tuple(sources)

        coalesced: list[_TranslationSubmission] = []
        for submission in self._pending_translations:
            items: list[SourceText] = []
            bounds: list[Bounds | None] = []
            changed = False
            for source, source_bounds in zip(
                submission.batch.items,
                submission.source_bounds,
                strict=True,
            ):
                replacement = replacements.pop(source.track_id, None)
                if replacement is None:
                    items.append(source)
                    bounds.append(source_bounds)
                    continue
                items.append(replacement)
                track = visible_by_key.get((replacement.track_id, replacement.revision))
                bounds.append(track.bounds if track is not None else source_bounds)
                if replacement.revision != source.revision or replacement.text != source.text:
                    self._translation_coalesced_count += 1
                    changed = True
            coalesced.append(
                replace(
                    submission,
                    batch=TranslationBatch(tuple(items)),
                    source_bounds=tuple(bounds),
                )
                if changed
                else submission
            )
        self._pending_translations = coalesced
        return tuple(
            source for source in sources if source.track_id in replacements
        )

    def _prune_obsolete_pending_translations(self) -> None:
        current: list[_TranslationSubmission] = []
        for submission in self._pending_translations:
            batch, source_bounds = self._rebind_visible_sources(
                submission.batch,
                submission.source_bounds,
            )
            if batch is None:
                self._cancelled_stale_count += len(submission.batch.items)
                continue
            removed = len(submission.batch.items) - len(batch.items)
            self._cancelled_stale_count += removed
            current.append(
                replace(
                    submission,
                    batch=batch,
                    source_bounds=source_bounds,
                )
            )
        self._pending_translations = current

    def _scheduled_translation_keys(self) -> set[tuple[str, int]]:
        scheduled: set[tuple[str, int]] = set()
        for submission in self._pending_translations:
            scheduled.update(
                (source.track_id, source.revision) for source in submission.batch.items
            )
        for submission in self._translation_futures.values():
            scheduled.update(
                (source.track_id, source.revision) for source in submission.batch.items
            )
        for retry in self._translation_retries:
            scheduled.update(
                (source.track_id, source.revision) for source in retry.batch.items
            )
        for completed in self._completed_translations.values():
            scheduled.update(
                (source.track_id, source.revision)
                for source in completed.submission.batch.items
            )
        return scheduled

    def _first_unfinished_translation_paths(self) -> dict[int, tuple[int, ...]]:
        """Return the earliest queued, in-flight, or retry path in each order group."""
        first_paths: dict[int, tuple[int, ...]] = {}
        for work in chain(
            self._pending_translations,
            self._translation_futures.values(),
            self._translation_retries,
        ):
            group, path = work.order_group, work.order_path
            first_paths[group] = min(path, first_paths.get(group, path))
        return first_paths

    def _queue_untranslated_visible_sources(self, *, dispatch: bool = True) -> None:
        if self._finalizing:
            return
        visible = self._tracker.visible_tracks
        visible_keys = {
            (track.track_id, track.revision) for track in visible
        }
        self._translation_exhausted_keys.intersection_update(visible_keys)
        scheduled = self._scheduled_translation_keys()
        deferred = tuple(
            track.source(self._tracker.zone_id)
            for track in visible
            if track.stable_emitted
            and track.missing_since is None
            and not track.translation_suppressed
            and not self._track_waits_for_layout_arbitration(track)
            and track.translated_text is None
            and (track.track_id, track.revision) not in scheduled
            and (track.track_id, track.revision)
            not in self._translation_exhausted_keys
        )
        if deferred:
            self._submit_translations(deferred, dispatch=dispatch)

    def _dispatch_translation_work(self) -> None:
        self._dispatch_pending_layout_arbitrations()
        self._dispatch_ready_translation_retries()
        self._dispatch_pending_translations()

    def _active_llm_work_count(self) -> int:
        return len(self._layout_arbitration_futures) + len(self._translation_futures)

    def _dispatch_pending_translations(self) -> None:
        concurrency = self._config.translation.max_concurrency
        while (
            self._pending_translations
            and self._active_llm_work_count() < concurrency
        ):
            submission = self._pending_translations.pop(0)
            batch, source_bounds = self._rebind_visible_sources(
                submission.batch,
                submission.source_bounds,
                skip_active=True,
            )
            if batch is None:
                self._cancelled_stale_count += len(submission.batch.items)
                continue
            self._start_translation_submission(
                replace(
                    submission,
                    batch=batch,
                    source_bounds=source_bounds,
                )
            )

    def _start_translation_submission(
        self,
        submission: _TranslationSubmission,
    ) -> None:
        arguments: tuple[object, ...] = (
            submission.batch,
            submission.context,
        )
        if submission.quality_retry_count:
            arguments += (submission.quality_retry_count,)
        future = self._translation_executor.submit(
            self._translate_blocking_timed,
            *arguments,
        )
        self._translation_futures[future] = submission
        self._worker_completion.watch(future)

    def _translate_blocking(
        self,
        batch: TranslationBatch,
        context: tuple[ContextPair, ...],
    ) -> CachedTranslationOutcome:
        return self._translate_blocking_timed(batch, context).cached_outcome

    def _translate_blocking_timed(
        self,
        batch: TranslationBatch,
        context: tuple[ContextPair, ...],
        quality_retry_count: int = 0,
    ) -> _TranslationWorkerResult:
        from game_screen_translator.live import runtime

        started_at = time.monotonic()

        async def translate() -> tuple[CachedTranslationOutcome, float | None]:
            async with self._create_translation_transport(self._config.translation) as transport:
                prompt_builder = runtime.HyMtPromptBuilder(
                    self._config.translation.target_language,
                    custom_prompt=(
                        self._profile.custom_prompt
                        if self._profile is not None
                        else ""
                    ),
                )
                service = runtime.TranslationService(
                    transport,
                    prompt_builder=prompt_builder,
                    revisions=self._revisions,
                )
                cached_service = runtime.CachedTranslationService(
                    service,
                    profile=self._profile,
                    source_language=self._config.ocr.language,
                    target_language=self._config.translation.target_language,
                    model=self._config.translation.model,
                    prompt_version=prompt_builder.prompt_version,
                )
                cached_outcome = await cached_service.translate(
                    batch,
                    context=context,
                    retry_count=quality_retry_count,
                )
                durations = transport.completion_durations
                return cached_outcome, (sum(durations) if durations else None)

        cached_outcome, llm_seconds = asyncio.run(translate())
        return _TranslationWorkerResult(
            cached_outcome,
            started_at,
            llm_seconds,
        )

    def _cancel_obsolete_translation_futures(self) -> None:
        visible = self._tracker.visible_tracks
        for future, submission in tuple(self._translation_futures.items()):
            if future.done() or future.running():
                continue
            relevant = any(
                self._matching_visible_track(source, bounds, visible, set()) is not None
                for source, bounds in zip(
                    submission.batch.items,
                    submission.source_bounds,
                    strict=True,
                )
            )
            if relevant or not future.cancel():
                continue
            self._translation_futures.pop(future, None)
            self._cancelled_stale_count += len(submission.batch.items)

    def _handle_translation_failure(
        self,
        submission: _TranslationSubmission,
        error: Exception,
    ) -> bool:
        from game_screen_translator.live import runtime

        if not isinstance(
            error, (runtime.TranslationProtocolError, runtime.TranslationTransportError)
        ):
            self._translation_failure_count += len(submission.batch.items)
            self._translation_exhausted_keys.update(
                (source.track_id, source.revision) for source in submission.batch.items
            )
            return False

        rebound_batch, rebound_bounds = self._rebind_visible_sources(
            submission.batch,
            submission.source_bounds,
        )
        if rebound_batch is None:
            self._cancelled_stale_count += len(submission.batch.items)
            return False

        if isinstance(error, runtime.TranslationProtocolError) and len(rebound_batch.items) > 1:
            midpoint = len(rebound_batch.items) // 2
            slices = (slice(0, midpoint), slice(midpoint, None))
            for child_index, item_slice in enumerate(slices):
                self._schedule_translation_retry(
                    TranslationBatch(rebound_batch.items[item_slice]),
                    context=submission.context,
                    order_group=submission.order_group,
                    order_path=submission.order_path + (child_index,),
                    pipeline_started_at=submission.pipeline_started_at,
                    first_recognized_at=submission.first_recognized_at,
                    source_bounds=rebound_bounds[item_slice],
                    attempt=1,
                    quality_retry_count=submission.quality_retry_count,
                    delay_seconds=0.0,
                )
            return True

        if (
            isinstance(error, runtime.TranslationTransportError)
            and "HTTP 500" in str(error)
            and submission.attempt == 2
            and len(rebound_batch.items) > 1
        ):
            midpoint = len(rebound_batch.items) // 2
            slices = (slice(0, midpoint), slice(midpoint, None))
            for child_index, item_slice in enumerate(slices):
                self._schedule_translation_retry(
                    TranslationBatch(rebound_batch.items[item_slice]),
                    context=submission.context,
                    order_group=submission.order_group,
                    order_path=submission.order_path + (child_index,),
                    pipeline_started_at=submission.pipeline_started_at,
                    first_recognized_at=submission.first_recognized_at,
                    source_bounds=rebound_bounds[item_slice],
                    attempt=runtime._MAX_TRANSLATION_ATTEMPTS,
                    quality_retry_count=submission.quality_retry_count,
                    delay_seconds=runtime._TRANSLATION_RETRY_BASE_SECONDS,
                )
            return True

        if submission.attempt >= runtime._MAX_TRANSLATION_ATTEMPTS:
            self._translation_failure_count += len(rebound_batch.items)
            self._translation_exhausted_keys.update(
                (source.track_id, source.revision) for source in rebound_batch.items
            )
            return False

        delay = runtime._TRANSLATION_RETRY_BASE_SECONDS * (2 ** (submission.attempt - 1))
        self._schedule_translation_retry(
            rebound_batch,
            context=submission.context,
            order_group=submission.order_group,
            order_path=submission.order_path,
            pipeline_started_at=submission.pipeline_started_at,
            first_recognized_at=submission.first_recognized_at,
            source_bounds=rebound_bounds,
            attempt=submission.attempt + 1,
            quality_retry_count=submission.quality_retry_count,
            delay_seconds=delay,
        )
        return True

    def _schedule_quality_correction(
        self,
        submission: _TranslationSubmission,
        suspected: tuple[SourceText, ...],
    ) -> None:
        suspected_ids = {source.wire_id for source in suspected}
        retry_items: list[SourceText] = []
        retry_bounds: list[Bounds | None] = []
        for source, bounds in zip(
            submission.batch.items,
            submission.source_bounds,
            strict=True,
        ):
            if source.wire_id not in suspected_ids:
                continue
            retry_items.append(source)
            retry_bounds.append(bounds)
        if not retry_items:
            return

        next_retry_count = submission.quality_retry_count + 1
        now = time.monotonic()
        self._pending_translations.append(
            _TranslationSubmission(
                TranslationBatch(tuple(retry_items)),
                submission.context,
                submission.order_group,
                (next_retry_count,) + submission.order_path[1:],
                now,
                now,
                now,
                tuple(retry_bounds),
                submission.session_epoch,
                1,
                next_retry_count,
            )
        )
        self._translation_queue_peak = max(
            self._translation_queue_peak,
            len(self._pending_translations),
        )

    def _schedule_translation_retry(
        self,
        batch: TranslationBatch,
        *,
        context: tuple[ContextPair, ...],
        order_group: int,
        order_path: tuple[int, ...],
        pipeline_started_at: float,
        first_recognized_at: float,
        source_bounds: tuple[Bounds | None, ...],
        attempt: int,
        quality_retry_count: int,
        delay_seconds: float,
    ) -> None:
        self._translation_retries.append(
            _PendingTranslationRetry(
                batch,
                context,
                order_group,
                order_path,
                time.monotonic() + delay_seconds,
                pipeline_started_at,
                first_recognized_at,
                source_bounds,
                attempt,
                quality_retry_count,
            )
        )
        self._translation_retry_count += 1

    def _submit_ready_translation_retries(self) -> None:
        self._dispatch_translation_work()

    def _dispatch_ready_translation_retries(self) -> None:
        now = time.monotonic()
        concurrency = self._config.translation.max_concurrency
        while self._active_llm_work_count() < concurrency:
            retry_index = next(
                (
                    index
                    for index, item in enumerate(self._translation_retries)
                    if item.ready_at <= now
                ),
                None,
            )
            if retry_index is None:
                break
            retry = self._translation_retries.pop(retry_index)
            batch, source_bounds = self._rebind_visible_sources(
                retry.batch,
                retry.source_bounds,
                skip_active=True,
            )
            if batch is None:
                self._cancelled_stale_count += len(retry.batch.items)
                continue
            self._start_translation_submission(
                _TranslationSubmission(
                    batch,
                    retry.context,
                    retry.order_group,
                    retry.order_path,
                    now,
                    retry.pipeline_started_at,
                    retry.first_recognized_at,
                    source_bounds,
                    self._session_epoch,
                    retry.attempt,
                    retry.quality_retry_count,
                )
            )
