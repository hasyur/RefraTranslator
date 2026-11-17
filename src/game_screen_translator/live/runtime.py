from __future__ import annotations

import asyncio
import ctypes
import os
import re
import sys
import time
from collections import Counter, deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Sequence

import numpy as np

from game_screen_translator.branding import LIVE_PROCESS_NAME, PRODUCT_NAME
from game_screen_translator.capture.dxcam_capture import DxcamCapture
from game_screen_translator.config import AppConfig
from game_screen_translator.domain import (
    ContextPair,
    RevisionRegistry,
    SourceText,
    TranslationBatch,
    TranslationResult,
)
from game_screen_translator.gui.theme import (
    GuiPreferences,
    GuiSettingsError,
    THEME_DARK,
    effective_theme,
    load_gui_preferences,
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
    ProcessingItemSnapshot,
    ProcessingSnapshot,
    ProcessingStatistics,
)
from game_screen_translator.live.snapshot import (
    CacheHit,
    MAX_SNAPSHOT_ENTRIES,
    SnapshotEntry,
    new_snapshot,
    save_snapshot,
)
from game_screen_translator.live.tracker import (
    Bounds,
    StableTextTracker,
    TrackedText,
    normalize_text,
)
from game_screen_translator.ocr.arbitration import (
    LayoutArbitrationKey,
    LayoutArbitrationRequest,
    build_layout_arbitration_prompt,
    parse_layout_arbitration_response,
)
from game_screen_translator.ocr.contextual_roi import (
    ContextualRoiPlan,
    ContextualRoiPlanner,
    build_contextual_ocr_update,
)
from game_screen_translator.ocr.cost import (
    OcrComputeEstimate,
    OcrComputeStats,
    estimate_ocr_compute_cost,
)
from game_screen_translator.ocr.dynamic_roi import FullScreenRoiDetector
from game_screen_translator.ocr.grouping import (
    HorizontalMergeAmbiguity,
    HorizontalPartition,
    TranslationGroupStabilizer,
    apply_horizontal_arbitration,
    build_translation_groups,
)
from game_screen_translator.ocr.paddle import PaddleOcrEngine
from game_screen_translator.ocr.pixel_evidence import (
    confidently_blank_after_change,
)
from game_screen_translator.ocr.roi import OcrRoi, recognize_ocr_rois
from game_screen_translator.ocr.roi_scheduler import (
    LatestFrameRoiScheduler,
    ScheduledRoiScan,
)
from game_screen_translator.ocr.text_filter import OcrTextFilter, RejectedOcrText
from game_screen_translator.ocr.types import OcrText
from game_screen_translator.overlay.browser import BrowserOverlayServer
from game_screen_translator.overlay.window import (
    OverlayStyle,
    RoiDebugSnapshot,
    TranslationOverlay,
    exclude_window_from_capture,
)
from game_screen_translator.profiles import GameProfile
from game_screen_translator.translation.cached import (
    CachedTranslationOutcome,
    CachedTranslationService,
)
from game_screen_translator.translation.hy_mt import (
    HyMtPromptBuilder,
    TranslationProtocolError,
)
from game_screen_translator.translation.local_backend import managed_translation_backend
from game_screen_translator.translation.service import TranslationService
from game_screen_translator.translation.transport import (
    OpenAICompatibleTransport,
    TranslationTransportError,
)

try:
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QCursor, QFont, QFontMetrics
    from PySide6.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover - exercised only without GUI extra
    raise RuntimeError("尚未安装 GUI 依赖。请运行：.\\bootstrap.ps1 -WithGui") from exc


BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
_MAX_TRANSLATION_ATTEMPTS = 3
_TRANSLATION_RETRY_BASE_SECONDS = 0.35
_PENDING_TRANSLATION_BATCHES_PER_WORKER = 2
_ROI_INITIAL_RETRY_SECONDS = 1.0
_ROI_INTERNAL_EDGE_MARGIN = 12
_ROI_INTERNAL_MIN_OCR_INTERVAL_S = 0.1
_ROI_INTERNAL_SETTLE_INTERVAL_S = 0.05
_ROI_EMPTY_RETRY_MAX_CHANGED_FRACTION = 0.01
_COMPLETION_POLL_INTERVAL_MS = 25
_CAPTURE_STALL_MIN_SECONDS = 1.0
_CAPTURE_STALL_FRAME_PERIODS = 3
_LAYOUT_ARBITRATION_MAX_OUTPUT_TOKENS = 256
_LAYOUT_ARBITRATION_CACHE_LIMIT = 128

_HUD_REFERENCE_SCREEN_WIDTH = 1920
_HUD_BASE_WIDTH = 1080
_HUD_BASE_HEIGHT = 20
_HUD_BASE_FONT_PIXELS = 16
_HUD_COLUMN_WIDTHS = (
    108,  # status
    220,  # profile
    72,  # covered
    42,  # recent heading
    94,  # recent OCR
    94,  # recent LLM
    110,  # recent total
    42,  # peak heading
    94,  # peak OCR
    94,  # peak LLM
    110,  # peak total
)
_HUD_LATENCY_PATTERN = re.compile(
    r"^\s*最近\s+OCR\s+(?P<recent_ocr>\S+)\s+·\s*"
    r"LLM\s+(?P<recent_llm>\S+)\s+·\s*"
    r"总延迟\s+(?P<recent_total>\S+)\s+峰值\s+OCR\s+(?P<peak_ocr>\S+)\s+·\s*"
    r"LLM\s+(?P<peak_llm>\S+)\s+·\s*"
    r"总延迟\s+(?P<peak_total>\S+)\s*$"
)


def _live_message(message: str) -> None:
    print(f"[{PRODUCT_NAME} Live] {message}", flush=True)


def _bounds_distance_squared(first: Bounds | None, second: Bounds) -> float:
    if first is None:
        return 0.0
    first_x = (first[0] + first[2]) / 2
    first_y = (first[1] + first[3]) / 2
    second_x = (second[0] + second[2]) / 2
    second_y = (second[1] + second[3]) / 2
    return (first_x - second_x) ** 2 + (first_y - second_y) ** 2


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


def _create_roi_scheduler(config: AppConfig) -> LatestFrameRoiScheduler | None:
    if not config.live.dynamic_roi_enabled:
        return None
    response_target_s = config.live.dynamic_roi_response_target_ms / 1000
    return LatestFrameRoiScheduler(
        FullScreenRoiDetector(),
        min_ocr_interval_s=_ROI_INTERNAL_MIN_OCR_INTERVAL_S,
        settle_interval_s=_ROI_INTERNAL_SETTLE_INTERVAL_S,
        max_coalesce_s=response_target_s,
        response_target_s=response_target_s,
    )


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


def prefer_game_process_priority() -> bool:
    """Lower only this translator process so the game wins CPU contention."""
    if os.name != "nt":
        return False
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_current_process = kernel32.GetCurrentProcess
        get_current_process.argtypes = ()
        get_current_process.restype = wintypes.HANDLE
        set_priority_class = kernel32.SetPriorityClass
        set_priority_class.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        set_priority_class.restype = wintypes.BOOL
        return bool(
            set_priority_class(get_current_process(), BELOW_NORMAL_PRIORITY_CLASS)
        )
    except (AttributeError, OSError, ValueError):
        return False


def _read_live_theme(config_path: Path, app: QApplication) -> str:
    """Read the GUI preference once for this live-process session."""

    try:
        preference = load_gui_preferences(config_path).theme
    except (GuiSettingsError, OSError):
        # A malformed or unavailable optional GUI preference must not prevent
        # the already-valid translation path from starting.
        preference = GuiPreferences().theme
    try:
        return effective_theme(preference, app)
    except (GuiSettingsError, OSError, RuntimeError, TypeError, ValueError):
        return THEME_DARK


class LiveControlWindow(QWidget):
    def __init__(
        self,
        stop_callback: Callable[[], None],
        *,
        profile_name: str = "",
        theme: str = THEME_DARK,
    ) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        # Native WM_CLOSE and the existing parent-GUI stop path share this
        # callback. Qt may deliver more than one close event while the process
        # is exiting, so the callback remains one-shot.
        self._normal_exit_callback = stop_callback
        self._close_requested = False
        self._profile_name = profile_name or "会话模式"
        self._coverage_count = 0
        self._last_detail = ""
        self._last_filter_status = ""
        self._last_cost_status = ""
        self._theme = theme if theme in {"dark", "light"} else THEME_DARK
        self.setWindowTitle(PRODUCT_NAME)

        self._surface = QFrame(self)
        self._surface.setObjectName("hudSurface")
        surface_layout = QHBoxLayout(self._surface)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        surface_layout.setSpacing(0)

        self._status_cell = QFrame(self._surface)
        self._status_cell.setObjectName("hudStatusCell")
        status_row = QHBoxLayout(self._status_cell)
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(4)
        self._status_indicator = QLabel("●", self._status_cell)
        self._status_indicator.setObjectName("hudStatusIndicator")
        self._status_indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status = QLabel("初始化", self._status_cell)
        self._status.setObjectName("hudStatus")
        self._status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        status_row.addWidget(self._status_indicator)
        status_row.addWidget(self._status)
        surface_layout.addWidget(self._status_cell)

        self._status_detail = QLabel(self)
        self._status_detail.setObjectName("hudStatusDetail")
        self._status_detail.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._status_detail.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self._status_detail.setTextFormat(Qt.TextFormat.PlainText)
        self._status_detail.setWordWrap(True)
        self._status_detail.setVisible(False)

        self._profile = self._new_hud_label(self._profile_name, "hudProfile")
        self._profile.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._profile.setToolTip(self._profile_name)
        surface_layout.addWidget(self._profile)

        self._coverage = self._new_hud_label("0 条", "hudCoverage")
        self._coverage.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        surface_layout.addWidget(self._coverage)

        self._recent_heading = self._new_hud_label("最近", "hudLatencyGroup")
        self._recent_heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        surface_layout.addWidget(self._recent_heading)
        (
            self._recent_ocr_cell,
            self._recent_ocr_title,
            self._recent_ocr,
        ) = self._new_metric_cell("OCR")
        (
            self._recent_llm_cell,
            self._recent_llm_title,
            self._recent_llm,
        ) = self._new_metric_cell("LLM")
        (
            self._recent_total_cell,
            self._recent_total_title,
            self._recent_total,
        ) = self._new_metric_cell("总延迟")
        for cell in (
            self._recent_ocr_cell,
            self._recent_llm_cell,
            self._recent_total_cell,
        ):
            surface_layout.addWidget(cell)

        self._peak_heading = self._new_hud_label("峰值", "hudLatencyGroup")
        self._peak_heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        surface_layout.addWidget(self._peak_heading)
        (
            self._peak_ocr_cell,
            self._peak_ocr_title,
            self._peak_ocr,
        ) = self._new_metric_cell("OCR")
        (
            self._peak_llm_cell,
            self._peak_llm_title,
            self._peak_llm,
        ) = self._new_metric_cell("LLM")
        (
            self._peak_total_cell,
            self._peak_total_title,
            self._peak_total,
        ) = self._new_metric_cell("总延迟", object_name="hudLatencyMetricLast")
        for cell in (
            self._peak_ocr_cell,
            self._peak_llm_cell,
            self._peak_total_cell,
        ):
            surface_layout.addWidget(cell)

        self._hud_columns = (
            self._status_cell,
            self._profile,
            self._coverage,
            self._recent_heading,
            self._recent_ocr_cell,
            self._recent_llm_cell,
            self._recent_total_cell,
            self._peak_heading,
            self._peak_ocr_cell,
            self._peak_llm_cell,
            self._peak_total_cell,
        )
        self._latency_fields = {
            "recent_ocr": self._recent_ocr,
            "recent_llm": self._recent_llm,
            "recent_total": self._recent_total,
            "peak_ocr": self._peak_ocr,
            "peak_llm": self._peak_llm,
            "peak_total": self._peak_total,
        }
        self._latency_cells = {
            "recent_ocr": self._recent_ocr_cell,
            "recent_llm": self._recent_llm_cell,
            "recent_total": self._recent_total_cell,
            "peak_ocr": self._peak_ocr_cell,
            "peak_llm": self._peak_llm_cell,
            "peak_total": self._peak_total_cell,
        }
        self._latency_titles = {
            "recent_ocr": self._recent_ocr_title,
            "recent_llm": self._recent_llm_title,
            "recent_total": self._recent_total_title,
            "peak_ocr": self._peak_ocr_title,
            "peak_llm": self._peak_llm_title,
            "peak_total": self._peak_total_title,
        }
        self._latency_title_widths = {
            "recent_ocr": 30,
            "recent_llm": 30,
            "recent_total": 46,
            "peak_ocr": 30,
            "peak_llm": 30,
            "peak_total": 46,
        }
        self._latency_tooltips = {
            "recent_ocr": "最近 OCR",
            "recent_llm": "最近 LLM",
            "recent_total": "最近总延迟",
            "peak_ocr": "峰值 OCR",
            "peak_llm": "峰值 LLM",
            "peak_total": "峰值总延迟",
        }

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._surface)
        root_layout.addWidget(self._status_detail)

        self._apply_hud_scale(1.0)

    @staticmethod
    def _new_hud_label(text: str, object_name: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName(object_name)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        label.setWordWrap(False)
        return label

    def _new_metric_cell(
        self,
        title: str,
        *,
        object_name: str = "hudLatencyMetric",
    ) -> tuple[QFrame, QLabel, QLabel]:
        cell = QFrame(self._surface)
        cell.setObjectName(object_name)
        layout = QHBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        title_label = self._new_hud_label(title, "hudLatencyTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        value_label = self._new_hud_label("—", "hudLatencyValue")
        value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(title_label)
        layout.addWidget(value_label, 1)
        return cell, title_label, value_label

    def _apply_hud_scale(self, scale: float, width: int | None = None) -> None:
        scale = max(0.01, float(scale))
        target_width = max(
            1,
            int(round(_HUD_BASE_WIDTH * scale)) if width is None else int(width),
        )
        height = max(1, int(round(_HUD_BASE_HEIGHT * scale)))
        font_pixels = max(1, int(round(_HUD_BASE_FONT_PIXELS * scale)))
        column_widths = [
            max(1, int(round(column_width * scale)))
            for column_width in _HUD_COLUMN_WIDTHS
        ]
        if target_width >= len(column_widths):
            column_widths[-1] += target_width - sum(column_widths)
        self._hud_scale = scale
        self._hud_font_pixels = font_pixels
        self._hud_column_widths = tuple(column_widths)
        self.setFixedSize(target_width, height)
        self._surface.setFixedSize(target_width, height)
        for column, column_width in zip(self._hud_columns, column_widths):
            column.setFixedSize(column_width, height)

        indicator_width = max(1, int(round(18 * scale)))
        status_spacing = max(0, int(round(4 * scale)))
        status_padding = max(0, int(round(4 * scale)))
        status_layout = self._status_cell.layout()
        if status_layout is not None:
            status_layout.setContentsMargins(status_padding, 0, status_padding, 0)
            status_layout.setSpacing(status_spacing)
        self._status_indicator.setFixedSize(indicator_width, height)
        self._status.setFixedSize(
            max(
                1,
                column_widths[0]
                - indicator_width
                - status_spacing
                - 2 * status_padding,
            ),
            height,
        )
        detail_padding = max(0, int(round(4 * scale)))
        self._status_detail.setContentsMargins(
            detail_padding,
            detail_padding,
            detail_padding,
            detail_padding,
        )
        self._status_detail.setFixedWidth(target_width)
        label_padding = max(0, int(round(4 * scale)))
        for label in (
            self._profile,
            self._coverage,
            self._recent_heading,
            self._peak_heading,
        ):
            label.setContentsMargins(label_padding, 0, label_padding, 0)

        self.setStyleSheet(
            "QFrame#hudSurface {"
            "background-color: #000000; border: none; }"
            "QFrame#hudStatusCell, QLabel#hudProfile, QLabel#hudCoverage, "
            "QLabel#hudLatencyGroup, QFrame#hudLatencyMetric {"
            "border-right: 1px solid #3b82f6; }"
            "QFrame#hudLatencyMetricLast { border-right: none; }"
            "QLabel#hudStatus, QLabel#hudStatusIndicator, QLabel#hudProfile, "
            "QLabel#hudCoverage, QLabel#hudLatencyGroup, QLabel#hudLatencyTitle, "
            "QLabel#hudLatencyValue, QLabel#hudStatusDetail {"
            "font-family: 'Segoe UI Variable', 'Microsoft YaHei UI'; "
            "font-weight: 500; }"
            "QLabel#hudStatus, QLabel#hudStatusIndicator { color: #22d3ee; }"
            "QLabel#hudStatusDetail { color: #f472b6; background-color: #000000; }"
            "QLabel#hudProfile { color: #4c8dff; }"
            "QLabel#hudCoverage { color: #f472b6; }"
            "QLabel#hudLatencyGroup, QLabel#hudLatencyTitle, "
            "QLabel#hudLatencyValue { color: #3b82f6; }"
        )
        for label in (
            self._status_indicator,
            self._status,
            self._status_detail,
            self._profile,
            self._coverage,
            self._recent_heading,
            self._recent_ocr_title,
            self._recent_ocr,
            self._recent_llm_title,
            self._recent_llm,
            self._recent_total_title,
            self._recent_total,
            self._peak_heading,
            self._peak_ocr_title,
            self._peak_ocr,
            self._peak_llm_title,
            self._peak_llm,
            self._peak_total_title,
            self._peak_total,
        ):
            font = QFont(label.font())
            font.setPixelSize(font_pixels)
            label.setFont(font)
        for field, cell in self._latency_cells.items():
            title = self._latency_titles[field]
            value = self._latency_fields[field]
            metric_spacing = max(0, int(round(4 * scale)))
            metric_padding = max(0, int(round(4 * scale)))
            content_width = max(1, cell.contentsRect().width())
            value_width = QFontMetrics(value.font()).horizontalAdvance("999ms")
            title_width = max(
                int(round(self._latency_title_widths[field] * scale)),
                QFontMetrics(title.font()).horizontalAdvance(title.text()),
            )
            title_width = min(
                title_width,
                max(1, content_width - min(value_width, content_width - 1)),
            )
            remaining_width = max(0, content_width - title_width - value_width)
            metric_padding = min(metric_padding, remaining_width // 2)
            metric_spacing = min(
                metric_spacing,
                remaining_width - 2 * metric_padding,
            )
            metric_layout = cell.layout()
            if metric_layout is not None:
                metric_layout.setContentsMargins(
                    metric_padding,
                    0,
                    metric_padding,
                    0,
                )
                metric_layout.setSpacing(metric_spacing)
            title_width = min(
                title_width,
                max(1, content_width - metric_spacing - 2 * metric_padding - 1),
            )
            title.setFixedSize(max(1, title_width), height)
            value.setFixedSize(
                max(
                    1,
                    content_width
                    - title_width
                    - metric_spacing
                    - 2 * metric_padding,
                ),
                height,
            )
        self._resize_status_detail(target_width, height)
        self._refresh_profile_text()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt callback name
        super().showEvent(event)
        if not exclude_window_from_capture(int(self.winId()), click_through=True):
            print("警告：Windows 未能将控制窗口排除出屏幕采集。")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt callback name
        event.accept()
        if self._close_requested:
            return
        self._close_requested = True
        self._normal_exit_callback()

    def set_status(self, status: str, detail: str = "") -> None:
        display_status = self._compact_status(status)
        self._status.setText(display_status)
        self._last_detail = detail
        if display_status == "异常":
            detail_parts = [status]
            if detail:
                detail_parts.append(detail)
            self._status_detail.setText("\n".join(detail_parts))
            self._status_detail.setVisible(True)
        else:
            self._status_detail.clear()
            self._status_detail.setVisible(False)
        if display_status == "异常":
            color = "#f472b6"
        elif display_status in {"停止", "恢复", "警告"}:
            color = "#4c8dff"
        else:
            color = "#22d3ee"
        self._status_indicator.setStyleSheet(f"color: {color};")
        self._status.setStyleSheet(f"color: {color};")
        self._status.setToolTip(detail)
        self._status_indicator.setToolTip(detail)
        self._resize_status_detail(
            max(1, self.width()),
            max(1, int(round(_HUD_BASE_HEIGHT * getattr(self, "_hud_scale", 1.0)))),
        )
        self._refresh_tooltip()

    def set_profile_name(self, profile_name: str) -> None:
        self._profile_name = profile_name or "会话模式"
        self._refresh_profile_text()

    def set_coverage_count(self, count: int) -> None:
        self._coverage_count = max(0, int(count))
        self._coverage.setText(f"{self._coverage_count} 条")

    def set_latency(self, summary: str) -> None:
        match = _HUD_LATENCY_PATTERN.match(summary)
        values = (
            match.groupdict()
            if match is not None
            else {field: "—" for field in self._latency_fields}
        )
        for field, label in self._latency_fields.items():
            label.setText(values[field])
        self._refresh_tooltip()

    @staticmethod
    def _compact_status(status: str) -> str:
        if status == "实时翻译运行中":
            return ""
        if "初始化" in status:
            return "初始化"
        if any(token in status for token in ("失败", "错误", "异常")):
            return "异常"
        if "停止" in status:
            return "停止"
        if "恢复" in status:
            return "恢复"
        if "警告" in status:
            return "警告"
        return status

    def _resize_status_detail(self, width: int, surface_height: int) -> None:
        width = max(1, int(width))
        surface_height = max(1, int(surface_height))
        self._status_detail.setFixedWidth(width)
        if self._status_detail.isHidden() or not self._status_detail.text():
            self._status_detail.setFixedHeight(0)
            self.setFixedSize(width, surface_height)
            return

        margins = self._status_detail.contentsMargins()
        text_width = max(1, width - margins.left() - margins.right())
        text_rect = QFontMetrics(self._status_detail.font()).boundingRect(
            0,
            0,
            text_width,
            1000000,
            int(Qt.TextFlag.TextWordWrap),
            self._status_detail.text(),
        )
        detail_height = max(
            1,
            text_rect.height() + margins.top() + margins.bottom(),
        )
        self._status_detail.setFixedHeight(detail_height)
        self.setFixedSize(width, surface_height + detail_height)

    def _refresh_profile_text(self) -> None:
        padding = max(1, int(round(8 * getattr(self, "_hud_scale", 1.0))))
        available_width = max(1, self._profile.width() - padding)
        metrics = QFontMetrics(self._profile.font())
        self._profile.setText(
            metrics.elidedText(
                self._profile_name,
                Qt.TextElideMode.ElideRight,
                available_width,
            )
        )
        self._profile.setToolTip(self._profile_name)

    def set_filter_status(self, summary: str) -> None:
        self._last_filter_status = summary
        self._refresh_tooltip()

    def set_cost_status(self, summary: str) -> None:
        self._last_cost_status = summary
        self._refresh_tooltip()

    def _refresh_tooltip(self) -> None:
        details = tuple(
            value
            for value in (
                self._last_detail,
                self._last_filter_status,
                self._last_cost_status,
            )
            if value
        )
        for field, label in self._latency_fields.items():
            label.setToolTip("\n".join((self._latency_tooltips[field], *details)))


class LiveController:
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
        self._roi_scheduler = _create_roi_scheduler(config)
        self._roi_planner = (
            ContextualRoiPlanner() if self._roi_scheduler is not None else None
        )
        self._tracker = StableTextTracker(
            "live-zone-1",
            stable_observations=config.live.stable_observations,
            stable_seconds=config.live.stable_ms / 1000,
            clear_after_seconds=config.live.clear_after_ms / 1000,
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
        # OCR and translation completion used to be observed only by the
        # change-detection timer.  At 6 Hz that added about half a tick of
        # avoidable latency after native work had already finished.  Keep a
        # cheap, independent completion poll so lowering the heatmap cadence
        # does not also delay completed results.
        self._completion_timer = QTimer()
        self._completion_timer.setInterval(_COMPLETION_POLL_INTERVAL_MS)
        self._completion_timer.timeout.connect(self._collect_completed_work)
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
        if self._mouse_dwell_gate is None:
            self._completion_timer.start()
        self._timer.start()

    def close(self) -> None:
        if self._shutting_down:
            return
        self._timer.stop()
        self._completion_timer.stop()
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
        if self._roi_scheduler is not None:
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
                self._roi_scheduler.empty_result_count
                + self._roi_scheduler.productive_result_count
            )
            if feedback_count:
                print(
                    "动态 ROI 自适应：有目标 "
                    f"{self._roi_scheduler.productive_result_count} 次/"
                    f"无目标 {self._roi_scheduler.empty_result_count} 次，"
                    "当前/峰值 OCR 间隔 "
                    f"{round(self._roi_scheduler.effective_min_ocr_interval_s * 1000)} ms/"
                    f"{round(self._roi_scheduler.peak_adaptive_ocr_interval_s * 1000)} ms"
                )
            roi_samples, full_samples = (
                self._roi_scheduler.remaining_cost_sample_counts
            )
            print(
                "动态 ROI 响应预算：目标 "
                f"{self._config.live.dynamic_roi_response_target_ms} ms，"
                "预测提交后成本 局部/整帧 "
                f"{round(self._roi_scheduler.predicted_roi_remaining_s * 1000)} ms/"
                f"{round(self._roi_scheduler.predicted_full_remaining_s * 1000)} ms"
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

    def _tick_mouse_dwell(
        self,
        position: tuple[float, float] | None = None,
    ) -> None:
        gate = self._mouse_dwell_gate
        if gate is None or self._shutting_down:
            return
        if position is None:
            cursor = QCursor.pos()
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
        self._tracker.clear()
        self._ocr_line_tracker.clear()
        self._layout_stabilizer.reset()
        self._detector.reset()
        self._roi_scheduler = _create_roi_scheduler(self._config)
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

        self._last_effective_entries = ()
        self._last_effective_canvas_size = None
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

    def _collect_completed_work(self, *, advance_processing: bool = True) -> None:
        if self._shutting_down:
            return
        if advance_processing and not self._finalizing:
            self._advance_processing_transaction()
            return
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
        if snapshot_active and self._snapshot_is_current is not None:
            try:
                current = self._snapshot_is_current()
            except Exception:
                current = False
            if not current:
                self._invalidate_snapshot()

        # The live completion timer, live capture tick, and frozen-frame timer
        # all collect work through this same transaction pass. Frame/ROI
        # scheduling remains in _tick; transaction progress never depends on
        # a new frame arriving.
        self._observe_capture_geometry()
        self._collect_ocr(advance_processing=False)
        self._collect_layout_arbitrations(advance_processing=False)
        self._collect_translations(advance_processing=False)

        if snapshot_active and self._snapshot_stale:
            if not self._snapshot_has_pending_work():
                self._snapshot_running = False
                self._completion_timer.stop()
            return

        if snapshot_active and self._snapshot_error is not None:
            self._translation_exhausted_keys.update(
                (track.track_id, track.revision)
                for track in self._tracker.visible_tracks
                if track.missing_since is None and track.display_translation is None
            )
            # Work admitted before the OCR error can still complete; keep
            # collecting it, but do not admit new source or confirmation work.
            self._dispatch_translation_work()
            if not self._snapshot_has_pending_work():
                self._snapshot_running = False
                self._completion_timer.stop()
            return

        # A moved mouse invalidates the frozen input. Drain already-started
        # work by epoch, but do not admit more OCR, ROI confirmation, or retry
        # work from that obsolete frame.
        if dwell_active and self._dwell_invalidated:
            if not self._snapshot_has_pending_work():
                self._finish_mouse_dwell()
            return

        # Both live and frozen-frame processing pass through this admission
        # and dispatch path. Capacity-limited batches are refilled whenever
        # completed work is collected, even if no new capture frame arrives.
        self._dispatch_translation_work()
        self._queue_untranslated_visible_sources(dispatch=False)
        self._dispatch_translation_work()

        if dwell_active:
            frame = self._dwell_frame
            scheduler = self._roi_scheduler
            if frame is not None and scheduler is not None:
                self._force_full_scan = False
                self._tick_dynamic_roi(frame, time.monotonic())
            self._publish_dwell_scene_if_current()

        if not snapshot_active and not dwell_active:
            return
        scheduler_pending = dwell_active and self._dwell_scheduler_has_pending_work()
        if not self._processing_has_pending_work() and not scheduler_pending:
            if snapshot_active:
                self._snapshot_running = False
            if dwell_active:
                self._finish_mouse_dwell()
            else:
                self._completion_timer.stop()
            return
        if self._snapshot_has_pending_work():
            return
        if scheduler_pending:
            return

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
        if needs_confirmation and not arbitration_in_flight:
            frame = self._snapshot_frame if snapshot_active else self._dwell_frame
            if frame is not None and time.monotonic() >= self._next_ocr_allowed:
                if snapshot_active:
                    self._snapshot_confirmation_count += 1
                self._submit_ocr(
                    frame,
                    triggered_at=time.monotonic(),
                    change_started_at=time.monotonic(),
                    scan_label=(
                        "冻结帧确认" if snapshot_active else "停稳帧确认"
                    ),
                )
                return
            return

        # A frozen input can provide the same frame for its necessary layout
        # and revision confirmation. Live mode leaves that choice to its
        # existing capture/ROI schedulers.
        # Any pending item not represented by asynchronous work or a required
        # confirmation remains pending. Do not turn it into a false terminal.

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
        self._roi_scheduler = _create_roi_scheduler(self._config)
        self._roi_planner = (
            ContextualRoiPlanner() if self._roi_scheduler is not None else None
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
        self._tracker = StableTextTracker(
            "live-zone-1",
            stable_observations=self._config.live.stable_observations,
            stable_seconds=self._config.live.stable_ms / 1000,
            clear_after_seconds=self._config.live.clear_after_ms / 1000,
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
                if confidently_blank_after_change(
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
                normalize_text(observation.text) == text
                for observation in region_observations
            ):
                self._suppressed_ocr_lines.pop(source_track_id, None)
                continue

            line = line_tracks.get(source_track_id)
            if (
                line is None
                or line.text == text
                or not any(
                    normalize_text(observation.text) == line.text
                    for observation in region_observations
                )
            ):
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
        self._active_ocr_cost = estimate_ocr_compute_cost(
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

    def _submit_roi_ocr(self, job: ScheduledRoiScan) -> None:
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
        self._active_ocr_cost = estimate_ocr_compute_cost(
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

    def _publish_roi_debug(
        self,
        job: ScheduledRoiScan,
        plan: ContextualRoiPlan,
        executed_rois: tuple[OcrRoi, ...],
        *,
        frame_size: tuple[int, int],
    ) -> None:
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
        snapshot = RoiDebugSnapshot(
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
        print(f"动态 ROI 已自动重置：{reason}", file=sys.stderr)
        self._active_roi_empty_retry = False
        self._pending_roi_empty_retry = False
        self._roi_scheduler = _create_roi_scheduler(self._config)
        self._roi_planner = (
            ContextualRoiPlanner()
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
        started_at = time.monotonic()
        observations = (
            tuple(self._ocr.recognize_frame(frame))
            if rois is None
            else recognize_ocr_rois(
                self._ocr,
                frame,
                rois,
                edge_margin=_ROI_INTERNAL_EDGE_MARGIN,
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
            <= _ROI_EMPTY_RETRY_MAX_CHANGED_FRACTION
        )

    def _build_translation_layout(
        self,
        lines: Sequence[TrackedText],
        *,
        accept_arbitrated: bool = False,
    ) -> _LayoutResult:
        arbitration_enabled = (
            self._config.ocr.text_merge_enabled
            and self._config.ocr.text_merge_llm_arbitration_enabled
        )
        grouping_ambiguities: list[HorizontalMergeAmbiguity] | None = (
            [] if arbitration_enabled else None
        )
        candidate_groups = build_translation_groups(
            lines,
            source_language=self._config.ocr.language,
            merge_enabled=self._config.ocr.text_merge_enabled,
            ambiguities=grouping_ambiguities,
        )
        unresolved_requests: list[LayoutArbitrationRequest] = []
        active_requests: dict[LayoutArbitrationKey, LayoutArbitrationRequest] = {}
        for ambiguity in grouping_ambiguities or ():
            request = LayoutArbitrationRequest.from_ambiguity(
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
                candidate_groups = apply_horizontal_arbitration(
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
        active_frame = self._active_ocr_frame
        active_epoch = self._active_ocr_epoch
        active_ocr_frame_generation = self._active_ocr_frame_generation
        roi_job = self._active_roi_job
        scheduler_was_primed = (
            not self._snapshot_mode
            and
            self._roi_scheduler is not None and self._roi_scheduler.primed
        )
        roi_plan = self._active_roi_plan
        roi_anchors = self._active_roi_anchors
        roi_empty_retry = self._active_roi_empty_retry
        ocr_cost = self._active_ocr_cost
        ocr_latency_origin = self._active_ocr_latency_origin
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
        if active_epoch != self._session_epoch:
            try:
                future.result()
            except Exception:
                pass
            return
        now = time.monotonic()
        self._next_ocr_allowed = (
            now + self._config.live.ocr_cooldown_ms / 1000
        )
        # A failed OCR attempt also starts the idle retry interval. Otherwise a
        # static frame could wait forever after the settle retry is exhausted.
        self._last_ocr_completed = now
        if ocr_cost is not None:
            self._ocr_cost_stats.record(
                ocr_cost,
                is_dynamic_roi=roi_plan is not None,
            )
            set_cost_status = getattr(self._control, "set_cost_status", None)
            if callable(set_cost_status):
                set_cost_status(self._ocr_cost_stats.render())
        try:
            task_result = future.result()
        except Exception as exc:
            follow_up: ScheduledRoiScan | None = None
            if roi_job is not None:
                scheduler = self._roi_scheduler
                assert scheduler is not None
                follow_up = scheduler.complete(
                    roi_job,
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
                    now + _ROI_INITIAL_RETRY_SECONDS,
                )
                retry_hint = "首次全帧 OCR 将在 1 秒后重试"
            else:
                retry_hint = "等待画面变化或定时复查后重试"
            self._control.set_status(f"OCR 暂时失败，{retry_hint}", str(exc))
            print(f"OCR 错误：{exc}", file=sys.stderr)
            if self._snapshot_mode:
                self._snapshot_error = f"OCR 失败：{exc}"
            if follow_up is not None and not self._finalizing:
                self._submit_roi_ocr(follow_up)
            elif (
                roi_job is None
                and scheduler_was_primed
                and not self._finalizing
            ):
                self._observe_latest_dynamic_roi_frame(
                    now,
                    evidence_frame=active_frame,
                )
            return

        if self._snapshot_mode and self._snapshot_is_current is not None:
            try:
                snapshot_is_current = self._snapshot_is_current()
            except Exception:
                snapshot_is_current = False
            if not snapshot_is_current:
                self._invalidate_snapshot()
                return

        raw_observations = task_result.observations
        raw_count = len(raw_observations)
        line_selection = self._text_filter.select_layout_candidates(
            raw_observations,
            merge_enabled=self._config.ocr.text_merge_enabled,
        )
        line_observations = line_selection.accepted
        contextual_update = None
        roi_target_count: int | None = None
        if roi_plan is not None:
            contextual_update = build_contextual_ocr_update(
                roi_plan,
                line_observations,
                roi_anchors,
            )
            roi_target_count = sum(
                len(group.targets) for group in contextual_update.context_groups
            )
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
        empty_roi_retry_requested = self._should_retry_empty_roi(
            raw_count=raw_count,
            job=roi_job,
            plan=roi_plan,
            already_retrying=roi_empty_retry,
        )
        if empty_roi_retry_requested:
            self._pending_roi_empty_retry = True
            self._roi_empty_retry_count += 1
        elif roi_empty_retry and raw_count > 0:
            self._roi_empty_retry_recovered_count += 1

        line_tracker_observations: Sequence[OcrText]
        if (
            contextual_update is not None
            and not roi_plan.fallback_full_frame
        ):
            line_tracker_observations = contextual_update.observations
            self._ocr_line_tracker.observe_partial(
                line_tracker_observations,
                now,
                replace_track_ids=contextual_update.replace_track_ids,
            )
        elif contextual_update is None or roi_plan.fallback_full_frame:
            line_tracker_observations = line_observations
            self._ocr_line_tracker.observe(line_observations, now)

        active_lines = self._active_ocr_lines()
        layout_result = self._build_translation_layout(active_lines)
        observations = layout_result.observations
        rejected = line_selection.rejected + layout_result.rejected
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
                f"本轮检测 {raw_count} 框，当前 {len(active_lines)} 行/"
                f"候选 {layout_result.candidate_count} 组"
                f"{pending_suffix}{arbitration_suffix}"
            )
            set_filter_status(
                f"文字过滤：{scan_summary}，保留 {len(observations)} 条，"
                f"过滤 {len(rejected)} 条{reason_suffix} · "
                f"累计过滤 {self._filtered_text_count} 条"
            )
        ocr_seconds = max(0.0, task_result.completed_at - task_result.started_at)
        self._ocr_scan_count += 1
        # Atomic OCR lines outside a local ROI remain in the line tracker, so
        # this is a complete translation-layout snapshot after every scan.
        self._observe_translation_layout(
            layout_result,
            now,
            default_origin=_SourceLatencyOrigin(
                pipeline_started_at=(
                    ocr_latency_origin.change_started_at
                    if ocr_latency_origin is not None
                    else task_result.triggered_at
                ),
                first_recognized_at=task_result.completed_at,
            ),
            advance_processing=advance_processing,
        )
        self._restore_widespread_hidden_lines(
            line_tracker_observations,
            active_ocr_frame_generation,
        )

        scheduler = None if self._snapshot_mode else self._roi_scheduler
        if scheduler is not None and ocr_latency_origin is not None:
            estimate_recorded_at = time.monotonic()
            if roi_job is not None:
                scheduler.record_scan_outcome(
                    roi_job,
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

        follow_up = None
        if scheduler is not None:
            if roi_job is not None:
                # OCR success consumes the pixels even when text or layout
                # still needs one confirmation.  Keeping those concerns
                # separate prevents a static scene from being compared with
                # the pre-change image forever.
                accepted = not empty_roi_retry_requested
                empty_retry_exhausted = roi_empty_retry and raw_count == 0
                confirmation_requested = (
                    accepted
                    and not empty_retry_exhausted
                    and not roi_job.is_confirmation
                    and (
                        self._tracker.has_pending_revisions
                        or self._layout_stabilizer.has_pending
                    )
                )
                follow_up = scheduler.complete(
                    roi_job,
                    accepted=accepted,
                    completed_at_s=now,
                    target_count=roi_target_count if accepted else None,
                    confirmation_requested=confirmation_requested,
                    dispatch_follow_up=not empty_roi_retry_requested,
                )
            elif not scheduler.primed:
                if active_frame is None:
                    raise RuntimeError("首次动态 ROI OCR 缺少基准帧")
                scheduler.prime(active_frame, now)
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
            self._refresh_latency_display()
        else:
            self._latency_stats.record_ocr(ocr_seconds)
            self._refresh_latency_display()
        if follow_up is not None and not self._finalizing:
            self._submit_roi_ocr(follow_up)
        elif (
            roi_job is None
            and scheduler_was_primed
            and not self._finalizing
        ):
            self._observe_latest_dynamic_roi_frame(
                now,
                evidence_frame=active_frame,
            )

    def _observe_translation_layout(
        self,
        layout_result: _LayoutResult,
        now: float,
        *,
        default_origin: _SourceLatencyOrigin,
        advance_processing: bool = True,
    ) -> None:
        previous_keys = {
            (track.track_id, track.revision) for track in self._tracker.visible_tracks
        }
        update = self._tracker.observe(layout_result.observations, now)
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
        self._layout_arbitration_cache.pop(key, None)
        self._layout_arbitration_cache[key] = partition
        while len(self._layout_arbitration_cache) > _LAYOUT_ARBITRATION_CACHE_LIMIT:
            oldest_key = next(iter(self._layout_arbitration_cache))
            self._layout_arbitration_cache.pop(oldest_key)

    def _collect_layout_arbitrations(self, *, advance_processing: bool = True) -> None:
        completed_current: list[_LayoutArbitrationSubmission] = []
        active_lines = self._active_ocr_lines()
        for future in tuple(self._layout_arbitration_futures):
            if not future.done():
                continue
            submission = self._layout_arbitration_futures.pop(future)
            request = submission.request
            current = (
                submission.session_epoch == self._session_epoch
                and request.key in self._active_layout_arbitration_keys
                and request.is_current(active_lines)
            )
            try:
                partition = future.result()
            except Exception as exc:
                if not current:
                    self._layout_arbitration_stale_count += 1
                    continue
                partition = request.ambiguity.rule_partition
                self._layout_arbitration_fallback_count += 1
                print(f"版面仲裁失败，沿用规则结果：{exc}", file=sys.stderr)
            else:
                if not current:
                    self._layout_arbitration_stale_count += 1
                    continue
                if partition is None:
                    partition = request.ambiguity.rule_partition
                    self._layout_arbitration_fallback_count += 1
                elif partition != request.ambiguity.rule_partition:
                    self._layout_arbitration_change_count += 1
            self._remember_layout_arbitration(request.key, partition)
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
        self._observe_translation_layout(
            layout_result,
            time.monotonic(),
            default_origin=_SourceLatencyOrigin(
                min(item.pipeline_started_at for item in completed_current),
                min(item.first_recognized_at for item in completed_current),
            ),
            advance_processing=advance_processing,
        )
        # If the arbiter kept (or fell back to) the rule topology, those tracks
        # were already stable before the request and will not emit stable_sources
        # a second time.  Queue them explicitly now that the block is unblocked.
        if advance_processing:
            self._queue_untranslated_visible_sources()
            if not self._finalizing:
                self._dispatch_translation_work()
        if self._latest_frame is not None:
            self._publish_scene(self._latest_frame, self._tracker.visible_tracks)

    def _arbitrate_layout_blocking(
        self,
        request: LayoutArbitrationRequest,
    ) -> HorizontalPartition | None:
        async def arbitrate() -> HorizontalPartition | None:
            arbitration_config = replace(
                self._config.translation,
                temperature=0.0,
                top_p=1.0,
                max_output_tokens=_LAYOUT_ARBITRATION_MAX_OUTPUT_TOKENS,
            )
            async with OpenAICompatibleTransport(arbitration_config) as transport:
                content = await transport.complete(
                    build_layout_arbitration_prompt(request)
                )
                return parse_layout_arbitration_response(content, request)

        return asyncio.run(arbitrate())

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

    def _context_snapshot(self) -> tuple[ContextPair, ...]:
        limit = self._config.live.context_pairs
        if limit <= 0:
            return ()
        combined = list(self._context)
        for (order_group, _), pairs in self._early_context.items():
            if order_group >= self._latest_context_order_group:
                combined.extend(pairs)
        return tuple(combined[-limit:])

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
        started_at = time.monotonic()

        async def translate() -> tuple[CachedTranslationOutcome, float | None]:
            async with OpenAICompatibleTransport(self._config.translation) as transport:
                prompt_builder = HyMtPromptBuilder(
                    self._config.translation.target_language,
                    custom_prompt=(
                        self._profile.custom_prompt
                        if self._profile is not None
                        else ""
                    ),
                )
                service = TranslationService(
                    transport,
                    prompt_builder=prompt_builder,
                    revisions=self._revisions,
                )
                cached_service = CachedTranslationService(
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

    def _collect_translations(self, *, advance_processing: bool = True) -> None:
        self._cancel_obsolete_translation_futures()
        for future in tuple(self._translation_futures):
            if not future.done():
                continue
            submission = self._translation_futures.pop(future)
            stale_session = submission.session_epoch != self._session_epoch
            try:
                worker_result = future.result()
            except Exception as exc:
                if stale_session:
                    continue
                if self._finalizing:
                    # Final drain must never create delayed retry work after
                    # the executor has been shut down. Mark this batch spent
                    # so later completed order groups can still publish.
                    self._translation_failure_count += len(submission.batch.items)
                    self._translation_exhausted_keys.update(
                        (source.track_id, source.revision)
                        for source in submission.batch.items
                    )
                    continue
                retry_scheduled = self._handle_translation_failure(submission, exc)
                if retry_scheduled:
                    if isinstance(exc, TranslationProtocolError):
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
                continue
            if stale_session:
                continue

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

        self._publish_ready_translations()
        if not self._finalizing and advance_processing:
            self._dispatch_translation_work()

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

    def _publish_ready_translations(self) -> None:
        scene_changed = False
        while True:
            order_key = self._next_publishable_translation_key()
            if order_key is None:
                break
            completed = self._completed_translations.pop(order_key)
            self._early_context.pop(order_key, None)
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
                scene_changed = True
        if scene_changed and self._latest_frame is not None:
            self._publish_scene(self._latest_frame, self._tracker.visible_tracks)

    def _next_publishable_translation_key(
        self,
    ) -> tuple[int, tuple[int, ...]] | None:
        """Return a buffered result whose earlier screen batches are resolved.

        Completed results become temporary prompt context immediately, while
        publication remains ordered only inside one OCR update.  A slow stale
        update therefore cannot block text found by a later OCR pass.
        """
        first_path_by_group: dict[int, tuple[int, ...]] = {}
        for submission in self._pending_translations:
            current = first_path_by_group.get(submission.order_group)
            if current is None or submission.order_path < current:
                first_path_by_group[submission.order_group] = submission.order_path
        for submission in self._translation_futures.values():
            current = first_path_by_group.get(submission.order_group)
            if current is None or submission.order_path < current:
                first_path_by_group[submission.order_group] = submission.order_path
        for retry in self._translation_retries:
            current = first_path_by_group.get(retry.order_group)
            if current is None or retry.order_path < current:
                first_path_by_group[retry.order_group] = retry.order_path
        for order_group, order_path in self._completed_translations:
            current = first_path_by_group.get(order_group)
            if current is None or order_path < current:
                first_path_by_group[order_group] = order_path

        candidates = [
            order_key
            for order_key in self._completed_translations
            if order_key[1] == first_path_by_group.get(order_key[0])
        ]
        if not candidates:
            return None
        return min(candidates)

    def _expire_missing_tracks(self, now: float) -> None:
        self._ocr_line_tracker.expire_missing(now)
        expired = self._tracker.expire_missing(now)
        self._prune_widespread_hidden_lines()
        if not expired.removed_track_ids:
            return
        current_keys = {
            (track.track_id, track.revision) for track in expired.visible_tracks
        }
        self._source_latency_origins = {
            key: origin
            for key, origin in self._source_latency_origins.items()
            if key in current_keys
        }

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
        if not isinstance(error, (TranslationProtocolError, TranslationTransportError)):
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

        if isinstance(error, TranslationProtocolError) and len(rebound_batch.items) > 1:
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
            isinstance(error, TranslationTransportError)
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
                    attempt=_MAX_TRANSLATION_ATTEMPTS,
                    quality_retry_count=submission.quality_retry_count,
                    delay_seconds=_TRANSLATION_RETRY_BASE_SECONDS,
                )
            return True

        if submission.attempt >= _MAX_TRANSLATION_ATTEMPTS:
            self._translation_failure_count += len(rebound_batch.items)
            self._translation_exhausted_keys.update(
                (source.track_id, source.revision) for source in rebound_batch.items
            )
            return False

        delay = _TRANSLATION_RETRY_BASE_SECONDS * (2 ** (submission.attempt - 1))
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

        normalized = normalize_text(source.text)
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
                _bounds_distance_squared(source_bounds, track.bounds),
                track.bounds[1],
                track.bounds[0],
            ),
        )

    def _track_waits_for_layout_arbitration(self, track: TrackedText) -> bool:
        return bool(
            self._layout_arbitration_blocked_member_ids
            & set(track.source_track_ids)
        )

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
            if frame is not None and frame.ndim >= 2:
                height, width = frame.shape[:2]
                if width > 0 and height > 0:
                    self._last_effective_canvas_size = int(width), int(height)
        self._overlay.set_scene(frame, visible_tracks)
        if self._browser_overlay is not None:
            self._browser_overlay.publish(visible_tracks)

    def _fatal(self, message: str) -> None:
        self._fatal_error = True
        print(message, file=sys.stderr)
        self._control.set_status("实时翻译已停止", message)
        self._timer.stop()
        self._completion_timer.stop()
        if self._browser_overlay is not None:
            self._browser_overlay.close()
        self._capture.close()


def _overlay_geometry(app: QApplication, capture: DxcamCapture, config: AppConfig):
    screens = app.screens()
    if config.live.monitor_index >= len(screens):
        raise RuntimeError(
            f"Qt 只发现 {len(screens)} 个显示器，无法选择 monitor_index={config.live.monitor_index}"
        )
    if capture.output_size is None or capture.region is None:
        raise RuntimeError("采集器没有返回显示器尺寸或区域")
    screen = screens[config.live.monitor_index]
    geometry = screen.geometry()
    output_width, output_height = capture.output_size
    left, top, right, bottom = capture.region
    scale_x = geometry.width() / output_width
    scale_y = geometry.height() / output_height
    return screen, (
        geometry.x() + round(left * scale_x),
        geometry.y() + round(top * scale_y),
        max(1, round((right - left) * scale_x)),
        max(1, round((bottom - top) * scale_y)),
    )


def _resize_live_control(control: LiveControlWindow, screen) -> None:
    screen_geometry = screen.geometry()
    screen_width = max(1, int(screen_geometry.width()))
    scale = screen_width / _HUD_REFERENCE_SCREEN_WIDTH
    hud_width = int(round(_HUD_BASE_WIDTH * scale))
    control._apply_hud_scale(scale, hud_width)
    control.move(
        screen_geometry.x() + max(0, (screen_width - control.width()) // 2),
        screen_geometry.y(),
    )


def _position_live_control(control: LiveControlWindow, screen) -> None:
    """Place the HUD and follow geometry/DPI changes for the selected screen."""

    if getattr(control, "_hud_screen", None) is not screen:
        for signal, callback in getattr(control, "_hud_screen_bindings", ()):
            try:
                signal.disconnect(callback)
            except (AttributeError, RuntimeError, TypeError):
                pass

        def reposition(*_args) -> None:
            _resize_live_control(control, screen)

        bindings = []
        for signal_name in ("geometryChanged", "logicalDotsPerInchChanged"):
            signal = getattr(screen, signal_name, None)
            connect = getattr(signal, "connect", None)
            if not callable(connect):
                continue
            try:
                connect(reposition)
            except (AttributeError, RuntimeError, TypeError):
                continue
            bindings.append((signal, reposition))
        control._hud_screen = screen
        control._hud_screen_bindings = tuple(bindings)
        control._hud_screen_reposition = reposition

    _resize_live_control(control, screen)


def run_live(
    config: AppConfig,
    config_path: Path,
    *,
    duration_seconds: float | None = None,
    debug_border: bool | None = None,
    test_source: Path | None = None,
    profile: GameProfile | None = None,
) -> int:
    if debug_border is None:
        debug_border = config.live.debug_border
    if not prefer_game_process_priority():
        print("警告：未能将翻译器进程调整为低于游戏的 CPU 优先级。")
    _live_message("creating QApplication")
    app = QApplication.instance() or QApplication([LIVE_PROCESS_NAME])
    app.setApplicationName(PRODUCT_NAME)
    app.setApplicationDisplayName(PRODUCT_NAME)
    app.setQuitOnLastWindowClosed(False)

    _live_message(f"initializing OCR on {config.ocr.device}")
    ocr = PaddleOcrEngine(
        language=config.ocr.language,
        min_score=config.ocr.min_score,
        cache_dir=(config_path.resolve().parent / config.ocr.cache_dir),
        detection_model=config.ocr.detection_model,
        recognition_model=config.ocr.recognition_model,
        model_source=config.ocr.model_source,
        device=config.ocr.device,
        detection_max_side=config.ocr.detection_max_side,
    )
    _live_message(f"OCR ready: {ocr.runtime_description}")
    if config.translation.backend == "builtin":
        _live_message(
            f"starting managed local model: {config.translation.builtin_model}"
        )
    with managed_translation_backend(config, config_path) as runtime_config:
        if config.translation.backend == "builtin":
            _live_message(
                f"managed local model ready: {runtime_config.translation.model}"
            )
        return _run_live_ready(
            runtime_config,
            config_path,
            app=app,
            ocr=ocr,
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
    _live_message(
        f"starting capture: monitor={config.live.monitor_index} "
        f"fps={config.live.capture_fps} "
        f"region_ratio={config.live.region_ratio} "
        f"mode={config.live.trigger_mode}"
    )
    capture = DxcamCapture(
        monitor_index=config.live.monitor_index,
        region_ratio=config.live.region_ratio,
        target_fps=config.live.capture_fps,
        backend=config.live.capture_backend,
        continuous=config.live.trigger_mode != "mouse_dwell",
    )
    capture.start()
    _live_message(f"capture ready: backend={capture.active_backend}")
    screen, geometry = _overlay_geometry(app, capture, config)
    browser_overlay = None
    if config.recording.browser_overlay_enabled:
        if capture.output_size is None or capture.region is None:
            capture.close()
            raise RuntimeError("采集器没有返回 OBS Browser Source 所需的画布信息")
        browser_overlay = BrowserOverlayServer(
            canvas_size=capture.output_size,
            capture_region=capture.region,
            port=config.recording.browser_overlay_port,
        )
        try:
            browser_overlay.start()
        except OSError as exc:
            capture.close()
            raise RuntimeError(
                "无法启动 OBS Browser Source："
                f"{config.recording.browser_overlay_url}（{exc}）。"
                "请更换 recording.browser_overlay_port 或关闭该功能。"
            ) from exc
        _live_message(f"browser overlay ready: {browser_overlay.url}")
    test_window = None
    if test_source is not None:
        from PySide6.QtGui import QPixmap

        source_path = test_source.resolve()
        pixmap = QPixmap(str(source_path))
        if pixmap.isNull():
            capture.close()
            raise FileNotFoundError(f"无法加载实时测试图片：{source_path}")
        test_window = QLabel()
        test_window.setWindowTitle(f"{PRODUCT_NAME} Live Test Source")
        test_window.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        scaled = pixmap.scaled(
            geometry[2],
            geometry[3],
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        test_window.setPixmap(scaled)
        test_window.setFixedSize(scaled.size())
        test_window.move(geometry[0], geometry[1])
        test_window.show()
    overlay = TranslationOverlay(
        geometry=geometry,
        style=OverlayStyle(
            blur_radius=config.preview.blur_radius,
            overlay_opacity=config.preview.overlay_opacity,
            font_path=config.preview.font_path,
        ),
        debug_border=debug_border,
    )
    control = LiveControlWindow(
        app.quit,
        profile_name=profile.display_name if profile is not None else "会话模式",
        theme=_read_live_theme(config_path, app),
    )
    _position_live_control(control, screen)
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=control,
        app=app,
        browser_overlay=browser_overlay,
        profile=profile,
        debug=debug_border,
    )
    app.aboutToQuit.connect(controller.close)
    _live_message("showing overlay and control windows")
    overlay.show()
    control.show()
    controller.start()
    _live_message("ready")
    if duration_seconds is not None:
        if duration_seconds <= 0:
            raise ValueError("--duration 必须大于 0")
        QTimer.singleShot(round(duration_seconds * 1000), app.quit)
    exit_code = app.exec()
    if test_window is not None:
        test_window.close()
    return exit_code
