"""The live HUD, theme selection, and monitor placement."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from game_screen_translator.branding import PRODUCT_NAME
from game_screen_translator.gui.theme import (
    THEME_DARK,
    GuiPreferences,
    GuiSettingsError,
)
from game_screen_translator.overlay.window import exclude_window_from_capture

try:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QFontMetrics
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


def _read_live_theme(
    config_path: Path,
    app: QApplication,
    *,
    load_preferences: Callable[[Path], GuiPreferences],
    resolve_theme: Callable[[str, QApplication], str],
) -> str:
    """Read the GUI preference once for this live-process session."""

    try:
        preference = load_preferences(config_path).theme
    except (GuiSettingsError, OSError):
        # A malformed or unavailable optional GUI preference must not prevent
        # the already-valid translation path from starting.
        preference = GuiPreferences().theme
    try:
        return resolve_theme(preference, app)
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
        if not self._exclude_from_capture(int(self.winId())):
            print("警告：Windows 未能将控制窗口排除出屏幕采集。")

    def _exclude_from_capture(self, hwnd: int) -> bool:
        return exclude_window_from_capture(hwnd, click_through=True)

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


def _position_live_control(
    control: LiveControlWindow, screen, *, resize: Callable[[LiveControlWindow, object], None]
) -> None:
    """Place the HUD and follow geometry/DPI changes for the selected screen."""

    if getattr(control, "_hud_screen", None) is not screen:
        for signal, callback in getattr(control, "_hud_screen_bindings", ()):
            try:
                signal.disconnect(callback)
            except (AttributeError, RuntimeError, TypeError):
                pass

        def reposition(*_args) -> None:
            resize(control, screen)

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

    resize(control, screen)
