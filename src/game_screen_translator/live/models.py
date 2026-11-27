"""Value objects passed between live OCR, layout, and translation stages."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from game_screen_translator.domain import ContextPair, TranslationBatch
from game_screen_translator.live.tracker import Bounds, TrackedText
from game_screen_translator.ocr.arbitration import LayoutArbitrationRequest
from game_screen_translator.ocr.contextual_roi import ContextualRoiPlan
from game_screen_translator.ocr.cost import OcrComputeEstimate
from game_screen_translator.ocr.roi_scheduler import ScheduledRoiScan
from game_screen_translator.ocr.text_filter import RejectedOcrText
from game_screen_translator.ocr.types import OcrText
from game_screen_translator.translation.cached import CachedTranslationOutcome


@dataclass(frozen=True, slots=True)
class _OcrTaskResult:
    observations: tuple[OcrText, ...]
    triggered_at: float
    started_at: float
    completed_at: float


@dataclass(frozen=True, slots=True)
class _OcrLatencyOrigin:
    scan_kind: str
    scan_label: str
    change_started_at: float
    last_changed_at: float
    scheduler_dispatched_at: float
    executor_submitted_at: float


@dataclass(frozen=True, slots=True)
class _CompletedOcrScan:
    """Metadata detached from the controller before handling a finished future."""

    frame: np.ndarray | None
    epoch: int | None
    frame_generation: int | None
    roi_job: ScheduledRoiScan | None
    scheduler_was_primed: bool
    roi_plan: ContextualRoiPlan | None
    roi_anchors: tuple[TrackedText, ...]
    roi_empty_retry: bool
    cost: OcrComputeEstimate | None
    latency_origin: _OcrLatencyOrigin | None


@dataclass(frozen=True, slots=True)
class _LayoutResult:
    observations: tuple[OcrText, ...]
    rejected: tuple[RejectedOcrText, ...]
    candidate_count: int
    stable_count: int
    pending: bool
    arbitration_pending_member_ids: tuple[str, ...] = ()
    arbitration_pending_count: int = 0


@dataclass(frozen=True, slots=True)
class _SourceLatencyOrigin:
    pipeline_started_at: float
    first_recognized_at: float


@dataclass(frozen=True, slots=True)
class _TranslationSubmission:
    batch: TranslationBatch
    context: tuple[ContextPair, ...]
    order_group: int
    order_path: tuple[int, ...]
    queued_at: float
    pipeline_started_at: float
    first_recognized_at: float
    source_bounds: tuple[Bounds | None, ...]
    session_epoch: int
    attempt: int = 1
    quality_retry_count: int = 0


@dataclass(frozen=True, slots=True)
class _PendingTranslationRetry:
    batch: TranslationBatch
    context: tuple[ContextPair, ...]
    order_group: int
    order_path: tuple[int, ...]
    ready_at: float
    pipeline_started_at: float
    first_recognized_at: float
    source_bounds: tuple[Bounds | None, ...]
    attempt: int
    quality_retry_count: int = 0


@dataclass(frozen=True, slots=True)
class _TranslationWorkerResult:
    cached_outcome: CachedTranslationOutcome
    started_at: float
    llm_seconds: float | None


@dataclass(frozen=True, slots=True)
class _LayoutArbitrationSubmission:
    request: LayoutArbitrationRequest
    pipeline_started_at: float
    first_recognized_at: float
    session_epoch: int


@dataclass(frozen=True, slots=True)
class _CompletedTranslation:
    submission: _TranslationSubmission
    cached_outcome: CachedTranslationOutcome
