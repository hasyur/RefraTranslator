"""Live session controller and compatibility entry point.

Imports with explicit aliases retain names from the original runtime module.
The controller holds the state shared by the capture, completion, and LLM stages.
"""

from __future__ import annotations

import asyncio as asyncio
import ctypes as ctypes
import math
import os as os
import re as re
import sys
import time
from collections import Counter, deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass as dataclass, replace as replace
from pathlib import Path as Path
from typing import Callable, Sequence

import numpy as np

from game_screen_translator.branding import (
    LIVE_PROCESS_NAME as LIVE_PROCESS_NAME,
    PRODUCT_NAME as PRODUCT_NAME,
)
from game_screen_translator.capture.dxcam_capture import DxcamCapture
from game_screen_translator.config import AppConfig, TranslationConfig
from game_screen_translator.domain import (
    ContextPair,
    RevisionRegistry,
    SourceText as SourceText,
    TranslationBatch as TranslationBatch,
    TranslationResult as TranslationResult,
)
from game_screen_translator.gui.theme import (
    THEME_DARK as THEME_DARK,
    GuiPreferences as GuiPreferences,
    GuiSettingsError as GuiSettingsError,
    effective_theme as effective_theme,
    load_gui_preferences as load_gui_preferences,
)
from game_screen_translator.live.change_detector import FrameChangeDetector
from game_screen_translator.live.latency import LiveLatencyStats
from game_screen_translator.live.mouse_dwell import (
    MOUSE_DWELL_POLL_INTERVAL_MS,
    MouseDwellGate,
    MouseDwellRequest,
)
from game_screen_translator.live.processing_session import (
    LiveProcessingSession,
    ProcessingItemSnapshot as ProcessingItemSnapshot,
    ProcessingSnapshot as ProcessingSnapshot,
    ProcessingStatistics as ProcessingStatistics,
)
from game_screen_translator.live.snapshot import (
    MAX_SNAPSHOT_ENTRIES,
    CacheHit,
    SnapshotCaptureGeometry,
    SnapshotEntry,
    SnapshotError,
    new_snapshot,
    save_snapshot,
)
from game_screen_translator.live.tracker import (
    Bounds,
    StableTextTracker,
    TrackedText,
    TrackerUpdate,
    normalize_text as normalize_text,
)
from game_screen_translator.ocr.arbitration import (
    LayoutArbitrationKey,
    LayoutArbitrationRequest as LayoutArbitrationRequest,
    build_layout_arbitration_prompt as build_layout_arbitration_prompt,
    parse_layout_arbitration_response as parse_layout_arbitration_response,
)
from game_screen_translator.ocr.contextual_roi import (
    ContextualRoiPlan,
    ContextualRoiPlanner,
    build_contextual_ocr_update as build_contextual_ocr_update,
)
from game_screen_translator.ocr.cost import (
    OcrComputeEstimate,
    OcrComputeStats,
    estimate_ocr_compute_cost as estimate_ocr_compute_cost,
)
from game_screen_translator.ocr.dynamic_roi import (
    FullScreenRoiDetector as FullScreenRoiDetector,
)
from game_screen_translator.ocr.grouping import (
    HorizontalMergeAmbiguity as HorizontalMergeAmbiguity,
    HorizontalPartition,
    TranslationGroupStabilizer,
    apply_horizontal_arbitration as apply_horizontal_arbitration,
    build_translation_groups as build_translation_groups,
)
from game_screen_translator.ocr.paddle import PaddleOcrEngine
from game_screen_translator.ocr.pixel_evidence import (
    confidently_blank_after_change as confidently_blank_after_change,
)
from game_screen_translator.ocr.roi import (
    OcrRoi as OcrRoi,
    recognize_ocr_rois as recognize_ocr_rois,
)
from game_screen_translator.ocr.roi_scheduler import (
    LatestFrameRoiScheduler,
    ScheduledRoiScan,
)
from game_screen_translator.ocr.text_filter import (
    OcrTextFilter,
    RejectedOcrText as RejectedOcrText,
)
from game_screen_translator.ocr.types import OcrText as OcrText
from game_screen_translator.overlay.browser import BrowserOverlayServer
from game_screen_translator.overlay.window import (
    OverlayStyle as OverlayStyle,
    RoiDebugSnapshot as RoiDebugSnapshot,
    TranslationOverlay,
    exclude_window_from_capture as exclude_window_from_capture,
)
from game_screen_translator.profiles import GameProfile
from game_screen_translator.translation.cached import (
    CachedTranslationOutcome as CachedTranslationOutcome,
    CachedTranslationService as CachedTranslationService,
)
from game_screen_translator.translation.hy_mt import (
    HyMtPromptBuilder as HyMtPromptBuilder,
    TranslationProtocolError as TranslationProtocolError,
)
from game_screen_translator.translation.local_backend import (
    managed_translation_backend as managed_translation_backend,
)
from game_screen_translator.translation.service import (
    TranslationService as TranslationService,
)
from game_screen_translator.translation.transport import (
    OpenAICompatibleTransport,
    TranslationTransportError as TranslationTransportError,
)

try:
    from PySide6.QtCore import QObject, Qt as Qt, QTimer, Signal, Slot
    from PySide6.QtGui import QCursor, QFont as QFont, QFontMetrics as QFontMetrics
    from PySide6.QtWidgets import (
        QApplication,
        QFrame as QFrame,
        QHBoxLayout as QHBoxLayout,
        QLabel as QLabel,
        QVBoxLayout as QVBoxLayout,
        QWidget as QWidget,
    )
except ImportError as exc:  # pragma: no cover - exercised only without GUI extra
    raise RuntimeError("尚未安装 GUI 依赖。请运行：.\\bootstrap.ps1 -WithGui") from exc


# Import the live components after checking the optional Qt dependency.
from game_screen_translator.live import control_window, launch
from game_screen_translator.live.control_window import (
    _HUD_BASE_FONT_PIXELS as _HUD_BASE_FONT_PIXELS,
    _HUD_BASE_HEIGHT as _HUD_BASE_HEIGHT,
    _HUD_BASE_WIDTH as _HUD_BASE_WIDTH,
    _HUD_COLUMN_WIDTHS as _HUD_COLUMN_WIDTHS,
    _HUD_LATENCY_PATTERN as _HUD_LATENCY_PATTERN,
    _HUD_REFERENCE_SCREEN_WIDTH as _HUD_REFERENCE_SCREEN_WIDTH,
    _resize_live_control as _resize_live_control,
)
from game_screen_translator.live.launch import (
    BELOW_NORMAL_PRIORITY_CLASS as BELOW_NORMAL_PRIORITY_CLASS,
    _live_message,
    _overlay_geometry,
    prefer_game_process_priority as prefer_game_process_priority,
)
from game_screen_translator.live.models import (
    _CompletedTranslation,
    _LayoutArbitrationSubmission,
    _LayoutResult as _LayoutResult,
    _OcrLatencyOrigin,
    _OcrTaskResult,
    _PendingTranslationRetry,
    _SourceLatencyOrigin,
    _TranslationSubmission,
    _TranslationWorkerResult,
)
from game_screen_translator.live.ocr_capture import (
    _ROI_EMPTY_RETRY_MAX_CHANGED_FRACTION as _ROI_EMPTY_RETRY_MAX_CHANGED_FRACTION,
    _ROI_INTERNAL_EDGE_MARGIN as _ROI_INTERNAL_EDGE_MARGIN,
    _ROI_INTERNAL_MIN_OCR_INTERVAL_S as _ROI_INTERNAL_MIN_OCR_INTERVAL_S,
    _ROI_INTERNAL_SETTLE_INTERVAL_S as _ROI_INTERNAL_SETTLE_INTERVAL_S,
    _create_roi_scheduler,
    _OcrCapture,
)
from game_screen_translator.live.ocr_pipeline import (
    _LAYOUT_ARBITRATION_CACHE_LIMIT as _LAYOUT_ARBITRATION_CACHE_LIMIT,
    _LAYOUT_ARBITRATION_MAX_OUTPUT_TOKENS as _LAYOUT_ARBITRATION_MAX_OUTPUT_TOKENS,
    _ROI_INITIAL_RETRY_SECONDS as _ROI_INITIAL_RETRY_SECONDS,
    _OcrPipeline,
)
from game_screen_translator.live.processing_transaction import _ProcessingTransaction
from game_screen_translator.live.translation_results import (
    _bounds_distance_squared as _bounds_distance_squared,
    _TranslationResults,
)
from game_screen_translator.live.translation_scheduler import (
    _MAX_TRANSLATION_ATTEMPTS as _MAX_TRANSLATION_ATTEMPTS,
    _PENDING_TRANSLATION_BATCHES_PER_WORKER,
    _TRANSLATION_RETRY_BASE_SECONDS as _TRANSLATION_RETRY_BASE_SECONDS,
    _TranslationScheduler,
)

_DEFERRED_PROCESSING_INTERVAL_MS = 25
_CAPTURE_STALL_MIN_SECONDS = 1.0
_CAPTURE_STALL_FRAME_PERIODS = 3


def run_live(
    config: AppConfig,
    config_path: Path,
    *,
    duration_seconds: float | None = None,
    debug_border: bool | None = None,
    test_source: Path | None = None,
    profile: GameProfile | None = None,
) -> int:
    # Keep the historical runtime hooks replaceable while assembling the live process.
    return launch.run_live(
        sys.modules[__name__],
        config,
        config_path,
        duration_seconds=duration_seconds,
        debug_border=debug_border,
        test_source=test_source,
        profile=profile,
    )


def _run_live_ready(
    config: AppConfig,
    config_path: Path,
    *,
    app: QApplication,
    ocr: PaddleOcrEngine,
    duration_seconds: float | None = None,
    debug_border: bool = False,
    test_source: Path | None = None,
    profile: GameProfile | None = None,
) -> int:
    return launch._run_live_ready(
        sys.modules[__name__],
        config,
        config_path,
        app=app,
        ocr=ocr,
        duration_seconds=duration_seconds,
        debug_border=debug_border,
        test_source=test_source,
        profile=profile,
    )


def _read_live_theme(config_path: Path, app: QApplication) -> str:
    return control_window._read_live_theme(
        config_path, app, load_preferences=load_gui_preferences, resolve_theme=effective_theme
    )


def _position_live_control(control: control_window.LiveControlWindow, screen) -> None:
    def resize(window, selected_screen) -> None:
        _resize_live_control(window, selected_screen)

    control_window._position_live_control(control, screen, resize=resize)


class LiveControlWindow(control_window.LiveControlWindow):
    def _exclude_from_capture(self, hwnd: int) -> bool:
        return exclude_window_from_capture(hwnd, click_through=True)


def _capture_geometry_value(value: object) -> object:
    if value is None:
        return None
    try:
        return tuple(int(item) for item in value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return value


def _capture_geometry_token(capture: object) -> tuple[object, ...]:
    generation = getattr(capture, "geometry_generation", None)
    if generation is not None:
        try:
            generation = int(generation)
        except (TypeError, ValueError):
            pass
        return ("generation", generation)
    return (
        "state",
        _capture_geometry_value(getattr(capture, "output_size", None)),
        _capture_geometry_value(getattr(capture, "region", None)),
    )


class _WorkerCompletion(QObject):
    """Wake the controller on its Qt thread when a worker finishes."""

    ready = Signal()

    def __init__(self, collect: Callable[[], None]) -> None:
        super().__init__()
        self._collect = collect
        self.ready.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def watch(self, future: Future) -> None:
        future.add_done_callback(self._notify)

    def _notify(self, _future: Future) -> None:
        self.ready.emit()

    @Slot()
    def _deliver(self) -> None:
        self._collect()


class LiveController(
    _ProcessingTransaction,
    _OcrCapture,
    _OcrPipeline,
    _TranslationScheduler,
    _TranslationResults,
):
    """Own the session state shared by capture, OCR, and translation stages."""

    def __init__(
        self,
        config: AppConfig,
        *,
        capture: DxcamCapture,
        ocr: PaddleOcrEngine,
        overlay: TranslationOverlay,
        control: LiveControlWindow,
        app: QApplication,
        browser_overlay: BrowserOverlayServer | None = None,
        profile: GameProfile | None = None,
        debug: bool = False,
    ) -> None:
        self._config = config
        self._capture = capture
        self._ocr = ocr
        self._overlay = overlay
        self._browser_overlay = browser_overlay
        self._control = control
        self._app = app
        self._profile = profile
        self._debug = debug
        self._detector = FrameChangeDetector(config.live.change_threshold)
        self._roi_scheduler = self._new_roi_scheduler()
        self._roi_planner = (
            ContextualRoiPlanner() if self._roi_scheduler is not None else None
        )
        self._tracker = StableTextTracker(
            "live-zone-1",
            stable_observations=config.live.stable_observations,
            stable_seconds=config.live.stable_ms / 1000,
            clear_after_seconds=config.live.clear_after_ms / 1000,
            subtitle_recheck_percent=config.live.subtitle_recheck_percent,
        )
        self._ocr_line_tracker = StableTextTracker(
            "live-ocr-lines",
            stable_observations=1,
            stable_seconds=0,
            clear_after_seconds=config.live.clear_after_ms / 1000,
        )
        self._layout_stabilizer = TranslationGroupStabilizer(confirmations=2)
        self._text_filter = OcrTextFilter(
            config.ocr.language,
            enabled=config.ocr.text_filter_enabled,
            translate_latin=config.ocr.translate_latin,
            translate_han_only=config.ocr.translate_han_only,
        )
        self._context: deque[ContextPair] = deque(maxlen=config.live.context_pairs)
        self._revisions = RevisionRegistry()
        self._ocr_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr")
        self._translation_executor = ThreadPoolExecutor(
            max_workers=config.translation.max_concurrency,
            thread_name_prefix="translation",
        )
        self._ocr_future: Future[_OcrTaskResult] | None = None
        self._active_ocr_epoch: int | None = None
        self._active_ocr_frame: np.ndarray | None = None
        self._active_ocr_frame_generation: int | None = None
        self._active_roi_job: ScheduledRoiScan | None = None
        self._active_roi_plan: ContextualRoiPlan | None = None
        self._active_roi_anchors: tuple[TrackedText, ...] = ()
        self._active_roi_empty_retry = False
        self._pending_roi_empty_retry = False
        self._active_ocr_cost: OcrComputeEstimate | None = None
        self._active_ocr_latency_origin: _OcrLatencyOrigin | None = None
        self._translation_futures: dict[
            Future[_TranslationWorkerResult], _TranslationSubmission
        ] = {}
        self._layout_arbitration_futures: dict[
            Future[HorizontalPartition | None], _LayoutArbitrationSubmission
        ] = {}
        self._pending_layout_arbitrations: list[_LayoutArbitrationSubmission] = []
        self._layout_arbitration_cache: dict[
            LayoutArbitrationKey, HorizontalPartition
        ] = {}
        self._active_layout_arbitration_keys: set[LayoutArbitrationKey] = set()
        self._layout_arbitration_blocked_member_ids: set[str] = set()
        self._pending_translations: list[_TranslationSubmission] = []
        self._max_pending_translation_batches = max(
            1,
            config.translation.max_concurrency
            * _PENDING_TRANSLATION_BATCHES_PER_WORKER,
        )
        self._translation_retries: list[_PendingTranslationRetry] = []
        self._completed_translations: dict[
            tuple[int, tuple[int, ...]], _CompletedTranslation
        ] = {}
        self._early_context: dict[
            tuple[int, tuple[int, ...]], tuple[ContextPair, ...]
        ] = {}
        self._next_translation_order_group = 0
        self._latest_context_order_group = -1
        self._pending_ocr_frame: np.ndarray | None = None
        self._pending_ocr_triggered_at: float | None = None
        self._pending_ocr_change_started_at: float | None = None
        self._latest_frame: np.ndarray | None = None
        self._handled_widespread_change_generation = 0
        self._suppressed_ocr_lines: dict[
            str, tuple[int, str, Bounds]
        ] = {}
        self._last_effective_entries: tuple[SnapshotEntry, ...] = ()
        self._last_effective_canvas_size: tuple[int, int] | None = None
        self._last_effective_capture_geometry: SnapshotCaptureGeometry | None = None
        self._source_latency_origins: dict[
            tuple[str, int], _SourceLatencyOrigin
        ] = {}
        self._latency_stats = LiveLatencyStats()
        self._ocr_cost_stats = OcrComputeStats()
        self._last_ocr_completed = 0.0
        self._next_ocr_allowed = 0.0
        self._settle_rescan_due: float | None = None
        self._settle_rescan_triggered_at: float | None = None
        self._session_epoch = 0
        self._capture_geometry_token = _capture_geometry_token(capture)
        self._capture_frame_size: tuple[int, int] | None = None
        self._overlay_geometry_pending = False
        self._overlay_window_geometry: tuple[int, int, int, int] | None = None
        self._force_full_scan = False
        self._capture_wait_started_at: float | None = None
        self._capture_stalled = False
        self._capture_stall_timeout_s = max(
            _CAPTURE_STALL_MIN_SECONDS,
            _CAPTURE_STALL_FRAME_PERIODS / config.live.capture_fps,
        )
        self._running_detail = ""
        self._shutting_down = False
        self._finalizing = False
        self._fatal_error = False
        self._translated_count = 0
        self._manual_hit_count = 0
        self._cache_hit_count = 0
        self._cache_hit_ranking: Counter[str] = Counter()
        self._inflight_reuse_count = 0
        self._model_result_count = 0
        self._ocr_scan_count = 0
        self._roi_scan_count = 0
        self._roi_full_fallback_count = 0
        self._roi_fallback_reasons: Counter[str] = Counter()
        self._roi_fallback_peak_changed_fraction = 0.0
        self._roi_fallback_peak_candidate_coverage = 0.0
        self._roi_fallback_peak_candidate_regions = 0
        self._roi_empty_retry_count = 0
        self._roi_empty_retry_recovered_count = 0
        self._ocr_text_count = 0
        self._filtered_text_count = 0
        self._stale_result_count = 0
        self._translation_retry_count = 0
        self._translation_failure_count = 0
        self._translation_coalesced_count = 0
        self._translation_queue_peak = 0
        self._translation_exhausted_keys: set[tuple[str, int]] = set()
        self._cancelled_stale_count = 0
        self._reattached_result_count = 0
        self._layout_arbitration_request_count = 0
        self._layout_arbitration_change_count = 0
        self._layout_arbitration_fallback_count = 0
        self._layout_arbitration_stale_count = 0
        self._snapshot_mode = False
        self._snapshot_running = False
        self._snapshot_request_id: str | int | None = None
        self._snapshot_frame: np.ndarray | None = None
        self._snapshot_is_current: Callable[[], bool] | None = None
        self._snapshot_error: str | None = None
        self._snapshot_stale = False
        self._snapshot_confirmation_count = 0
        self._mouse_dwell_gate = (
            MouseDwellGate(config.live.mouse_dwell_ms)
            if config.live.trigger_mode == "mouse_dwell"
            else None
        )
        self._dwell_request: MouseDwellRequest | None = None
        self._dwell_invalidated = False
        self._dwell_frame: np.ndarray | None = None
        self._dwell_published_items_key: tuple[object, ...] | None = None
        self._timer = QTimer()
        timer_interval = (
            MOUSE_DWELL_POLL_INTERVAL_MS
            if self._mouse_dwell_gate is not None
            else max(10, round(1000 / config.live.change_poll_fps))
        )
        self._timer.setInterval(timer_interval)
        self._timer.timeout.connect(self._tick)
        self._worker_completion = _WorkerCompletion(self._collect_completed_work)
        # Time-based retries and frozen-frame confirmations still need a wakeup
        # when no worker is scheduled to finish.
        self._completion_timer = QTimer()
        self._completion_timer.setInterval(_DEFERRED_PROCESSING_INTERVAL_MS)
        self._completion_timer.timeout.connect(self._collect_completed_work)
        self._track_expiry_timer = QTimer()
        self._track_expiry_timer.setSingleShot(True)
        self._track_expiry_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._track_expiry_timer.timeout.connect(self._on_track_expiry)
        set_coverage_count = getattr(self._control, "set_coverage_count", None)
        if callable(set_coverage_count):
            set_coverage_count(0)
        self._control.set_latency(self._latency_stats.render_hud())
        self.processing_session = LiveProcessingSession(self)

    def start(self) -> None:
        region = self._capture.region
        profile_label = (
            f"Profile：{self._profile.display_name}"
            if self._profile is not None
            else "会话模式（不持久化）"
        )
        output_size = self._capture.output_size
        full_screen = (
            output_size is not None
            and region == (0, 0, output_size[0], output_size[1])
        )
        if full_screen and self._roi_scheduler is not None:
            region_hint = " · 整屏热图按变化区域调用 OCR"
        elif full_screen:
            region_hint = " · 当前为整屏 OCR，框选字幕区域可继续降载"
        else:
            region_hint = ""
        ocr_runtime = self._config.ocr.device
        if self._mouse_dwell_gate is not None:
            scheduling = (
                f"鼠标停稳 {self._config.live.mouse_dwell_ms} ms 后按动态 ROI 处理"
            )
        else:
            scheduling = (
                "实验性动态 ROI：热图 "
                f"{self._config.live.change_poll_fps} Hz / 画面响应目标 "
                f"{self._config.live.dynamic_roi_response_target_ms} ms / "
                "按局部与整帧实测成本分配等待 / "
                f"连续空目标最高退避至 "
                f"{round(self._roi_scheduler.max_adaptive_ocr_interval_s * 1000)} ms"
                if self._roi_scheduler is not None
                else f"{self._config.live.change_poll_fps} 次/秒检测变化 · "
                f"静态复查 {self._config.live.idle_rescan_ms / 1000:g} 秒"
            )
        arbitration_enabled = (
            self._config.ocr.text_merge_enabled
            and self._config.ocr.text_merge_llm_arbitration_enabled
        )
        browser_overlay_hint = (
            f" · OBS Browser Source：{self._browser_overlay.url}"
            if self._browser_overlay is not None
            else ""
        )
        capture_detail = (
            "触发时单帧采集 · "
            if self._mouse_dwell_gate is not None
            else f"{self._config.live.capture_fps} FPS · "
        )
        self._running_detail = (
            f"捕获：{self._capture.active_backend} {region} · {capture_detail}"
            f"{scheduling} · "
            f"LLM 并发 {self._config.translation.max_concurrency} · "
            f"OCR {ocr_runtime} / 过滤"
            f"{'开' if self._config.ocr.text_filter_enabled else '关'} / 最长边 "
            f"{self._config.ocr.detection_max_side} / 合并"
            f"{'开' if self._config.ocr.text_merge_enabled else '关'} · "
            f"歧义仲裁"
            f"{'开' if arbitration_enabled else '关'} · "
            f"{profile_label}{region_hint}{browser_overlay_hint}"
        )
        status = (
            "鼠标触发待机"
            if self._mouse_dwell_gate is not None
            else "实时翻译运行中"
        )
        self._control.set_status(status, self._running_detail)
        self._timer.start()

    def close(self) -> None:
        if self._shutting_down:
            return
        self._timer.stop()
        self._completion_timer.stop()
        self._track_expiry_timer.stop()
        self._finalizing = True
        # Queued/retry work cannot be started after shutdown.  Remove those
        # ordering barriers before draining futures that are already complete,
        # so a later safe result can still be published during finalization.
        self._pending_translations.clear()
        self._translation_retries.clear()
        if self._browser_overlay is not None:
            self._browser_overlay.close()
        self._capture.close()
        self._ocr_executor.shutdown(wait=True, cancel_futures=True)
        self._translation_executor.shutdown(wait=True, cancel_futures=True)
        # Executors have now finished all work that can still publish. Drain
        # those completed futures once before taking the bounded snapshot.
        self._collect_completed_work(advance_processing=False)
        self._shutting_down = True
        self._snapshot_running = False
        if not self._fatal_error:
            self._save_last_run_snapshot()
        print(
            f"实时统计：OCR {self._ocr_scan_count} 次/识别 {self._ocr_text_count} 条，"
            f"过滤 {self._filtered_text_count} 条，覆盖 {self._translated_count} 条，"
            f"人工修订 {self._manual_hit_count} 条，缓存 {self._cache_hit_count} 条，"
            f"在途复用 {self._inflight_reuse_count} 条，"
            f"模型 {self._model_result_count} 条，重试 {self._translation_retry_count} 次，"
            f"最终失败 {self._translation_failure_count} 条，"
            f"合并过期排队 {self._translation_coalesced_count} 条，"
            f"排队峰值 {self._translation_queue_peak} 批，"
            f"丢弃过期译文 {self._stale_result_count} 条，"
            f"取消过期排队 {self._cancelled_stale_count} 条，"
            f"接回晚到译文 {self._reattached_result_count} 条，"
            f"分组仲裁 {self._layout_arbitration_request_count} 次/"
            f"改判 {self._layout_arbitration_change_count} 次/"
            f"回退 {self._layout_arbitration_fallback_count} 次/"
            f"过期 {self._layout_arbitration_stale_count} 次"
        )
        self._report_dynamic_roi_statistics()
        if self._ocr_cost_stats.latest is not None:
            print(self._ocr_cost_stats.summary())
        if self._ocr_scan_count:
            print("延迟统计：" + self._latency_stats.render().replace("\n", "；"))
            print(self._latency_stats.render_ocr_summary())

    def _tick(self) -> None:
        if self._shutting_down:
            return
        if self._mouse_dwell_gate is not None:
            self._tick_mouse_dwell()
            return
        now = time.monotonic()
        try:
            frame = self._capture.latest_frame()
        except Exception as exc:
            self._fatal(f"屏幕采集失败：{exc}")
            return
        self._observe_capture_geometry(frame)
        self._sync_overlay_geometry()
        self._expire_missing_tracks(now)
        if frame is None:
            self._advance_processing_transaction()
            now = time.monotonic()
            self._mark_capture_waiting(now)
            self._publish_scene(self._latest_frame, self._tracker.visible_tracks)
            self._tick_dynamic_roi_without_frame(now)
            return

        previous_frame = None if self._capture_stalled else self._latest_frame
        self._mark_capture_resumed(now)
        self._latest_frame = frame
        self._advance_processing_transaction()
        # Collecting completed OCR can update the ROI scheduler with a later
        # monotonic timestamp, so schedule the next capture scan using a fresh
        # clock reading from after that collection.
        now = time.monotonic()
        if self._force_full_scan:
            if self._ocr_future is None:
                self._force_full_scan = False
                self._submit_ocr(frame, triggered_at=now)
            self._publish_scene(frame, self._tracker.visible_tracks)
            return
        if self._roi_scheduler is not None:
            self._tick_dynamic_roi(
                frame,
                now,
                previous_frame=previous_frame,
            )
        else:
            self._tick_legacy_ocr(frame, now)

        self._publish_scene(frame, self._tracker.visible_tracks)

    def _observe_capture_geometry(self, frame: np.ndarray | None = None) -> bool:
        token = _capture_geometry_token(self._capture)
        changed = token != self._capture_geometry_token
        if frame is not None and frame.ndim >= 2:
            frame_size = (int(frame.shape[1]), int(frame.shape[0]))
            if self._capture_frame_size is not None:
                changed = changed or frame_size != self._capture_frame_size
            self._capture_frame_size = frame_size
        if not changed:
            self._capture_geometry_token = token
            return False

        self._capture_geometry_token = token
        self._capture_frame_size = None
        self._reset_capture_geometry()
        return True

    def _reset_capture_geometry(self) -> None:
        self._session_epoch += 1
        self._track_expiry_timer.stop()
        self._tracker.clear()
        self._ocr_line_tracker.clear()
        self._layout_stabilizer.reset()
        self._detector.reset()
        self._roi_scheduler = self._new_roi_scheduler()
        self._roi_planner = (
            ContextualRoiPlanner() if self._roi_scheduler is not None else None
        )

        self._pending_ocr_frame = None
        self._pending_ocr_triggered_at = None
        self._pending_ocr_change_started_at = None
        self._settle_rescan_due = None
        self._settle_rescan_triggered_at = None
        self._next_ocr_allowed = 0.0
        self._last_ocr_completed = 0.0
        self._force_full_scan = True
        self._capture_wait_started_at = None
        self._capture_stalled = False
        self._latest_frame = None
        self._clear_widespread_hidden_lines()
        self._source_latency_origins.clear()
        self._translation_exhausted_keys.clear()

        self._pending_translations.clear()
        self._translation_retries.clear()
        self._completed_translations.clear()
        self._early_context.clear()
        self._pending_layout_arbitrations.clear()
        self._active_layout_arbitration_keys.clear()
        self._layout_arbitration_blocked_member_ids.clear()
        self._layout_arbitration_cache.clear()
        self._cancel_obsolete_translation_futures()
        self._prune_layout_arbitration_work()

        ocr_future = self._ocr_future
        if ocr_future is None:
            self._active_ocr_frame = None
            self._active_ocr_epoch = None
            self._active_ocr_frame_generation = None
            self._active_roi_job = None
            self._active_roi_plan = None
            self._active_roi_anchors = ()
            self._active_roi_empty_retry = False
            self._pending_roi_empty_retry = False
            self._active_ocr_cost = None
            self._active_ocr_latency_origin = None
        elif ocr_future.cancel():
            self._ocr_future = None
            self._active_ocr_frame = None
            self._active_ocr_epoch = None
            self._active_ocr_frame_generation = None
            self._active_roi_job = None
            self._active_roi_plan = None
            self._active_roi_anchors = ()
            self._active_roi_empty_retry = False
            self._pending_roi_empty_retry = False
            self._active_ocr_cost = None
            self._active_ocr_latency_origin = None

        # Normal shutdown can still save the last published scene with its
        # original geometry while the live overlays await the next frame.
        self._overlay_geometry_pending = True
        self._overlay.set_scene(None, ())
        if self._browser_overlay is not None:
            self._browser_overlay.publish(())

    def _sync_overlay_geometry(self) -> None:
        set_geometry = getattr(self._overlay, "setGeometry", None)
        if not callable(set_geometry):
            return
        try:
            _screen, geometry = _overlay_geometry(
                self._app,
                self._capture,
                self._config,
            )
        except (AttributeError, IndexError, RuntimeError, TypeError, ValueError):
            return
        if (
            self._overlay_geometry_pending
            or geometry != self._overlay_window_geometry
        ):
            set_geometry(*geometry)
        self._overlay_window_geometry = geometry
        self._overlay_geometry_pending = False

    def _mark_capture_waiting(self, now: float) -> None:
        if self._capture_wait_started_at is None:
            self._capture_wait_started_at = now
            return
        if (
            self._capture_stalled
            or now - self._capture_wait_started_at < self._capture_stall_timeout_s
        ):
            return
        self._capture_stalled = True
        detail = (
            f"超过 {self._capture_stall_timeout_s:g} 秒没有收到新画面；"
            "采集线程仍在后台等待显示输出恢复，界面和已完成的翻译不会被阻塞。"
        )
        self._control.set_status("屏幕采集恢复中", detail)
        _live_message(detail)

    def _mark_capture_resumed(self, now: float) -> None:
        wait_started_at = self._capture_wait_started_at
        was_stalled = self._capture_stalled
        self._capture_wait_started_at = None
        self._capture_stalled = False
        if not was_stalled:
            return
        self._force_full_scan = True
        stalled_seconds = (
            max(0.0, now - wait_started_at) if wait_started_at is not None else 0.0
        )
        detail = f"屏幕采集已恢复（中断 {stalled_seconds:.1f} 秒），正在重新识别当前画面。"
        self._control.set_status(
            "实时翻译运行中",
            self._running_detail or detail,
        )
        _live_message(detail)

    def _expire_missing_tracks(self, now: float) -> TrackerUpdate:
        self._ocr_line_tracker.expire_missing(now)
        expired = self._tracker.expire_missing(now)
        self._prune_widespread_hidden_lines()
        if not expired.removed_track_ids:
            return expired
        current_keys = {
            (track.track_id, track.revision) for track in expired.visible_tracks
        }
        self._source_latency_origins = {
            key: origin
            for key, origin in self._source_latency_origins.items()
            if key in current_keys
        }
        return expired

    def _on_track_expiry(self) -> None:
        expired = self._expire_missing_tracks(time.monotonic())
        self._update_continuous_track_expiry(expired, publish_removal=True)

    def _update_continuous_track_expiry(
        self, update: TrackerUpdate, *, publish_removal: bool = False
    ) -> None:
        if (
            self._mouse_dwell_gate is not None
            or self._snapshot_mode
            or self._finalizing
            or self._fatal_error
        ):
            return

        if publish_removal and (update.removed_track_ids or update.replaced_track_ids):
            self._publish_scene(self._latest_frame, update.visible_tracks)

        # Missing text keeps its OCR grace period, independently of capture ticks.
        oldest_missing = min(
            (
                track.missing_since
                for track in update.visible_tracks
                if track.missing_since is not None
            ),
            default=None,
        )
        if oldest_missing is None:
            self._track_expiry_timer.stop()
            return

        remaining_ms = (oldest_missing + self._tracker.clear_after_seconds - time.monotonic()) * 1000
        # QTimer accepts a signed 32-bit millisecond interval.
        self._track_expiry_timer.start(max(1, math.ceil(min(remaining_ms, 2**31 - 1))))

    def _refresh_latency_display(self) -> None:
        self._control.set_latency(self._latency_stats.render_hud())

    def _save_last_run_snapshot(self) -> None:
        """Persist one bounded view of the last successfully published scene."""

        if self._profile is None:
            return
        entries = self._last_effective_entries
        if not entries:
            entries = self._entries_from_tracks(self._tracker.visible_tracks)
        if len(entries) > MAX_SNAPSHOT_ENTRIES:
            entries = tuple(
                sorted(entries, key=lambda entry: (entry.bounds[1], entry.bounds[0]))[
                    :MAX_SNAPSHOT_ENTRIES
                ]
            )
        # A run with no final translated item is not a valid result and must
        # leave the previous Profile snapshot untouched.
        if not entries:
            return
        cache_hits = tuple(
            CacheHit(source_text=text, hits=hits)
            for text, hits in sorted(
                self._cache_hit_ranking.items(),
                key=lambda item: (-item[1], item[0]),
            )[:5]
        )
        peaks = self._latency_stats.peaks
        try:
            save_snapshot(
                self._profile.directory,
                new_snapshot(
                    entries,
                    cache_hits,
                    ocr_peak_seconds=peaks.ocr_seconds,
                    llm_peak_seconds=peaks.llm_seconds,
                    canvas_size=(
                        self._last_effective_canvas_size
                        or self._snapshot_canvas_size()
                    ),
                    capture_geometry=self._last_effective_capture_geometry,
                ),
            )
        except (OSError, ValueError) as exc:
            # A diagnostic snapshot must never turn a successful live close
            # into a failed process or alter the existing cache/log contract.
            print(f"上次运行快照保存失败：{exc}", file=sys.stderr)

    def _snapshot_canvas_size(self) -> tuple[int, int] | None:
        if self._latest_frame is not None and self._latest_frame.ndim >= 2:
            height, width = self._latest_frame.shape[:2]
            if width > 0 and height > 0:
                return int(width), int(height)
        region = getattr(self._capture, "region", None)
        if region is not None and len(region) == 4:
            left, top, right, bottom = map(int, region)
            if right > left and bottom > top:
                return right - left, bottom - top
        return None

    def _snapshot_capture_geometry(
        self, canvas_size: tuple[int, int],
    ) -> SnapshotCaptureGeometry | None:
        screen_size = getattr(self._capture, "output_size", None)
        region = getattr(self._capture, "region", None)
        if screen_size is None or region is None:
            return None
        try:
            geometry = SnapshotCaptureGeometry(screen_size=screen_size, region=region)
        except SnapshotError:
            return None
        return geometry if geometry.canvas_size == canvas_size else None

    @staticmethod
    def _entries_from_tracks(
        tracks: Sequence[TrackedText],
    ) -> tuple[SnapshotEntry, ...]:
        entries = tuple(
            SnapshotEntry(
                track_id=track.track_id,
                revision=track.revision,
                source_text=track.text,
                translated_text=translation,
                confidence=track.confidence,
                bounds=track.bounds,
            )
            for track in tracks
            if track.missing_since is None
            and (translation := track.display_translation)
        )
        if len(entries) > MAX_SNAPSHOT_ENTRIES:
            return tuple(
                sorted(entries, key=lambda entry: (entry.bounds[1], entry.bounds[0]))[
                    :MAX_SNAPSHOT_ENTRIES
                ]
            )
        return entries

    def _publish_scene(
        self,
        frame: np.ndarray | None,
        tracks: Sequence[TrackedText],
    ) -> None:
        hidden_source_ids = set(self._suppressed_ocr_lines)
        visible_tracks = tuple(
            track
            for track in tracks
            if not hidden_source_ids.intersection(track.source_track_ids)
        )
        entries = self._entries_from_tracks(visible_tracks)
        if entries:
            self._last_effective_entries = entries
            self._last_effective_canvas_size = None
            self._last_effective_capture_geometry = None
            if frame is not None and frame.ndim >= 2:
                height, width = frame.shape[:2]
                if width > 0 and height > 0:
                    self._last_effective_canvas_size = int(width), int(height)
                    self._last_effective_capture_geometry = self._snapshot_capture_geometry(
                        self._last_effective_canvas_size,
                    )
        if isinstance(self._overlay, TranslationOverlay) and any(
            track.display_translation and track.source_track_ids for track in visible_tracks
        ):
            self._overlay.set_scene(
                frame,
                visible_tracks,
                ocr_observed_at={line.track_id: line.last_seen for line in self._active_ocr_lines()},
            )
        else:
            self._overlay.set_scene(frame, visible_tracks)
        if self._browser_overlay is not None:
            self._browser_overlay.publish(visible_tracks)

    def _fatal(self, message: str) -> None:
        self._fatal_error = True
        print(message, file=sys.stderr)
        self._control.set_status("实时翻译已停止", message)
        self._timer.stop()
        self._completion_timer.stop()
        self._track_expiry_timer.stop()
        if self._browser_overlay is not None:
            self._browser_overlay.close()
        self._capture.close()

    # Resolve replaceable runtime dependencies at the point of use.
    def _new_roi_scheduler(self) -> LatestFrameRoiScheduler | None:
        return _create_roi_scheduler(self._config)

    @staticmethod
    def _cursor_position():
        return QCursor.pos()

    @staticmethod
    def _create_translation_transport(config: TranslationConfig) -> OpenAICompatibleTransport:
        return OpenAICompatibleTransport(config)
