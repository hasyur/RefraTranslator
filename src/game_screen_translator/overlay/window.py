from __future__ import annotations

import ctypes
import os
from collections.abc import Mapping
from ctypes import wintypes
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Sequence

import numpy as np

from game_screen_translator.background import render_background_patch
from game_screen_translator.branding import PRODUCT_NAME
from game_screen_translator.config import (
    DEFAULT_OVERLAY_OUTLINE_COLOR,
    DEFAULT_OVERLAY_TEXT_COLOR,
)
from game_screen_translator.live.tracker import Bounds, TrackedText
from game_screen_translator.overlay.fonts import (
    OverlayFontFace,
    default_overlay_font_family,
    legacy_overlay_font_family,
    make_overlay_font,
    overlay_font_file_face,
)


if TYPE_CHECKING:
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QLabel


WDA_EXCLUDEFROMCAPTURE = 0x00000011
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

# Sampling every sixth source pixel reduces live Gaussian-blur work to about
# 1/36 of the original pixel count. QPainter scales the cached patch smoothly
# over the native OCR bounds during composition.
_LIVE_BLUR_SAMPLE_STEP = 6
_TRACK_PADDING = 4
# Allow a clipped leading or trailing glyph to recover on later OCR scans.
_RESIZE_MIN_OBSERVATIONS = 3
_RESIZE_MIN_SECONDS = 0.65


@dataclass(frozen=True, slots=True)
class OverlayStyle:
    blur_radius: float = 8.0
    overlay_opacity: float = 0.0
    font_path: str = ""
    inline_font_path: str | None = None
    text_color: str = DEFAULT_OVERLAY_TEXT_COLOR
    outline_enabled: bool = True
    outline_color: str = DEFAULT_OVERLAY_OUTLINE_COLOR

    def __post_init__(self) -> None:
        if self.blur_radius < 0:
            raise ValueError("blur_radius 不能为负数")
        if not 0 <= self.overlay_opacity <= 1:
            raise ValueError("overlay_opacity 必须在 0 到 1 之间")


@dataclass(frozen=True, slots=True)
class RoiDebugSnapshot:
    """One dispatched dynamic-ROI decision shown on the excluded overlay."""

    job_id: int
    frame_size: tuple[int, int]
    change_rois: tuple[tuple[int, int, int, int], ...]
    candidate_rois: tuple[tuple[int, int, int, int], ...]
    executed_rois: tuple[tuple[int, int, int, int], ...]
    fallback_full_frame: bool
    reason: str

    def __post_init__(self) -> None:
        if self.job_id < 1:
            raise ValueError("job_id 必须大于 0")
        if self.frame_size[0] < 1 or self.frame_size[1] < 1:
            raise ValueError("frame_size 必须为正数")


@dataclass(frozen=True, slots=True)
class _CachedBackground:
    source_bounds: tuple[int, int, int, int]
    track_last_seen: float
    pixmap: object


@dataclass(slots=True)
class _ResizeEvidence:
    bounds: Bounds
    last_counted: tuple[float, ...]
    first_seen: float
    observations: int = 1


@dataclass(slots=True)
class _DrawnTrackGeometry:
    chosen: Bounds
    last_observed: tuple[float, ...] | None
    drawn: Bounds | None = None
    resize: _ResizeEvidence | None = None

    def choose(self, observed: Bounds, observed_at: tuple[float, ...] | None) -> Bounds:
        if observed_at is None:
            self.resize = None
            return self.chosen
        # Republishing a layout can reuse all the same atomic OCR observations.
        if self.last_observed is not None and not any(
            current > previous for current, previous in zip(observed_at, self.last_observed)
        ):
            return self.chosen
        self.last_observed = observed_at
        anchor = self.drawn
        if anchor is None or self._should_follow_immediately(anchor, observed):
            self.chosen = observed
            self.resize = None
        elif self._near(anchor, observed):
            self.chosen = anchor
            self.resize = None
        else:
            self.chosen = anchor
            if self.resize is None or not self._near(self.resize.bounds, observed):
                self.resize = _ResizeEvidence(observed, observed_at, max(observed_at))
            elif all(
                current > previous
                for current, previous in zip(observed_at, self.resize.last_counted)
            ):
                # A partial scan of one member cannot reconfirm a whole group.
                self.resize.last_counted = observed_at
                self.resize.observations += 1
                if (
                    self.resize.observations >= _RESIZE_MIN_OBSERVATIONS
                    and min(observed_at) - self.resize.first_seen >= _RESIZE_MIN_SECONDS
                ):
                    self.chosen = observed
        return self.chosen

    def mark_drawn(self, bounds: Bounds) -> None:
        if self.drawn != bounds:
            self.drawn = bounds
            self.resize = None

    @staticmethod
    def _near(first: Bounds, second: Bounds) -> bool:
        return all(abs(a - b) <= _TRACK_PADDING for a, b in zip(first, second))

    @staticmethod
    def _should_follow_immediately(anchor: Bounds, observed: Bounds) -> bool:
        for start, end in ((0, 2), (1, 3)):
            leading = observed[start] - anchor[start]
            trailing = observed[end] - anchor[end]
            # Movement or expansion beyond the existing mask risks uncovering text.
            if leading < -_TRACK_PADDING or trailing > _TRACK_PADDING:
                return True
            extent_loss = leading - trailing
            if (
                extent_loss > 2 * _TRACK_PADDING
                and 4 * extent_loss >= anchor[end] - anchor[start]
            ):
                return True
        return False


def _load_qt():
    try:
        from PySide6.QtCore import QPoint, QRect, QTimer, Qt
        from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap
        from PySide6.QtWidgets import QApplication, QLabel, QWidget
    except ImportError as exc:
        raise RuntimeError("尚未安装 GUI 依赖。请运行：.\\bootstrap.ps1 -WithGui") from exc
    return {
        "QPoint": QPoint,
        "QRect": QRect,
        "QTimer": QTimer,
        "Qt": Qt,
        "QColor": QColor,
        "QCursor": QCursor,
        "QLabel": QLabel,
        "QFont": QFont,
        "QFontMetrics": QFontMetrics,
        "QImage": QImage,
        "QPainter": QPainter,
        "QPen": QPen,
        "QPixmap": QPixmap,
        "QApplication": QApplication,
        "QWidget": QWidget,
    }


QT = _load_qt()
Qt = QT["Qt"]
QWidget = QT["QWidget"]


def exclude_window_from_capture(hwnd: int, *, click_through: bool = False) -> bool:
    if os.name != "nt":
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    get_window_long = user32.GetWindowLongPtrW
    get_window_long.argtypes = (wintypes.HWND, ctypes.c_int)
    get_window_long.restype = ctypes.c_ssize_t
    set_window_long = user32.SetWindowLongPtrW
    set_window_long.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
    set_window_long.restype = ctypes.c_ssize_t
    if click_through:
        style = get_window_long(hwnd, GWL_EXSTYLE)
        set_window_long(
            hwnd,
            GWL_EXSTYLE,
            style | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        )
    set_affinity = user32.SetWindowDisplayAffinity
    set_affinity.argtypes = (wintypes.HWND, wintypes.DWORD)
    set_affinity.restype = wintypes.BOOL
    return bool(set_affinity(wintypes.HWND(hwnd), WDA_EXCLUDEFROMCAPTURE))


class TranslationOverlay(QWidget):
    def __init__(
        self,
        *,
        geometry: tuple[int, int, int, int],
        style: OverlayStyle,
        debug_border: bool = False,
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
        self.setWindowTitle(f"{PRODUCT_NAME} Overlay")
        self.setGeometry(*geometry)
        self._style = style
        self._debug_border = debug_border
        self._scene_tracks: tuple[TrackedText, ...] = ()
        self._tracks: tuple[TrackedText, ...] = ()
        self._drawn_geometry: dict[tuple[str, int, tuple[str, ...]], _DrawnTrackGeometry] = {}
        self._scene_coordinate_space = None
        self._overflow_hits: list[tuple[TrackedText, QRect]] = []
        self._overflow_tip: QLabel | None = None
        self._overflow_tip_source: tuple[TrackedText, QRect] | None = None
        self._overflow_tip_layout = None
        self._overflow_tip_capture_safe = True
        self._overflow_timer = QT["QTimer"](self)
        self._overflow_timer.setInterval(100)
        self._overflow_timer.timeout.connect(self._refresh_overflow_tip)
        self._frame: np.ndarray | None = None
        self._background_pixmaps: dict[tuple[str, int], _CachedBackground] = {}
        self._legacy_font_family = legacy_overlay_font_family(style.font_path)
        self._inline_font_family = self._legacy_font_family
        self._inline_font_face = None
        if style.inline_font_path is not None:
            face = overlay_font_file_face(style.inline_font_path)
            self._inline_font_family = face.family if face else default_overlay_font_family()
            self._inline_font_face = face
        self._text_color = QT["QColor"](style.text_color)
        self._outline_color = QT["QColor"](style.outline_color) if style.outline_enabled else None
        self._roi_debug_snapshot: RoiDebugSnapshot | None = None
        self._roi_debug_timer = QT["QTimer"](self)
        self._roi_debug_timer.setSingleShot(True)
        self._roi_debug_timer.timeout.connect(self._clear_roi_debug_snapshot)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt callback name
        super().showEvent(event)
        if os.name == "nt":
            self._apply_windows_capture_exclusion()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt callback name
        self._overflow_timer.stop()
        self._hide_overflow_tip()
        super().hideEvent(event)

    def set_scene(
        self,
        frame: np.ndarray | None,
        tracks: Sequence[TrackedText],
        *,
        ocr_observed_at: Mapping[str, float] | None = None,
    ) -> None:
        # DXcam already returns an owned copy. Keep a reference instead of
        # copying a full 4K frame on every overlay refresh.
        self._frame = None if frame is None else np.asarray(frame)
        widget_geometry = self.geometry().getRect()
        frame_size = None if self._frame is None else self._frame.shape[:2]
        coordinate_space = (frame_size, widget_geometry)
        if self._scene_coordinate_space != coordinate_space:
            self._drawn_geometry.clear()
            self._overflow_hits.clear()
            self._hide_overflow_tip()
            if (
                self._scene_coordinate_space is None
                or self._scene_coordinate_space[0] != frame_size
                or self._scene_coordinate_space[1][:2] != widget_geometry[:2]
            ):
                self._tracks = ()
                self._background_pixmaps.clear()
            self._scene_coordinate_space = coordinate_space

        previous_tracks = self._tracks
        previous_backgrounds = self._background_pixmaps
        visible_tracks = self._stabilize_drawn_tracks(tracks, ocr_observed_at)
        self._scene_tracks = visible_tracks
        self._tracks = tuple(
            track for track in visible_tracks if track.display_translation
        )
        if self._overflow_tip_source is not None:
            track, _ = self._overflow_tip_source
            if not self._is_current_overflow_track(track):
                self._hide_overflow_tip()
        active_backgrounds = {
            self._background_key(track) for track in visible_tracks
        }
        self._background_pixmaps = {
            key: pixmap
            for key, pixmap in previous_backgrounds.items()
            if key in active_backgrounds
        }
        # Untranslated tracks continuously collect a clean background. Once a
        # translation is visible, freeze its last clean crop: capture APIs can
        # return the excluded overlay as pure black, dimmed pixels, or an empty
        # surface, none of which can be distinguished safely by color alone.
        for track in visible_tracks:
            key = self._background_key(track)
            source_bounds = self._source_bounds(track.bounds)
            cached = self._background_pixmaps.get(key)
            cached_bounds_reusable = (
                cached is not None
                and self._background_bounds_reusable(
                    cached.source_bounds,
                    source_bounds,
                )
            )
            if (
                cached_bounds_reusable
                and (
                    track.display_translation
                    or cached.track_last_seen == track.last_seen
                )
            ):
                continue
            if cached is not None and not cached_bounds_reusable:
                self._background_pixmaps.pop(key, None)

            overlapping_previous = tuple(
                previous
                for previous in previous_tracks
                if self._bounds_overlap(
                    source_bounds,
                    self._source_bounds(previous.bounds),
                )
            )
            if overlapping_previous:
                prior = next(
                    (
                        background
                        for (track_id, _), background in previous_backgrounds.items()
                        if track_id == track.track_id
                        and self._background_bounds_reusable(
                            background.source_bounds,
                            source_bounds,
                        )
                    ),
                    None,
                )
                if prior is not None:
                    self._background_pixmaps[key] = prior
                    continue
                # A genuinely moved track must not stretch its old color patch
                # over the new coordinates. Prefer a fresh aligned sample even
                # though capture exclusion can make that sample imperfect.
                if not any(
                    previous.track_id == track.track_id
                    for previous in overlapping_previous
                ):
                    continue

            patch = self._background_patch(source_bounds)
            if patch is None:
                continue
            self._background_pixmaps[key] = _CachedBackground(
                source_bounds,
                track.last_seen,
                self._pixmap_from_patch(patch),
            )
        self.update()

    def _stabilize_drawn_tracks(
        self, tracks: Sequence[TrackedText], ocr_observed_at: Mapping[str, float] | None,
    ) -> tuple[TrackedText, ...]:
        states = {}
        render_tracks = []
        for track in tracks:
            if track.display_translation:
                key = self._drawn_geometry_key(track)
                state = self._drawn_geometry.get(key)
                observed_at = self._geometry_observations(track, ocr_observed_at)
                if state is None:
                    state = _DrawnTrackGeometry(track.bounds, observed_at)
                bounds = state.choose(track.bounds, observed_at)
                states[key] = state
                if bounds != track.bounds:
                    track = replace(track, bounds=bounds)
            render_tracks.append(track)
        self._drawn_geometry = states
        return tuple(render_tracks)

    @staticmethod
    def _geometry_observations(
        track: TrackedText, ocr_observed_at: Mapping[str, float] | None,
    ) -> tuple[float, ...] | None:
        if ocr_observed_at is None or not track.source_track_ids:
            return (track.last_seen,)
        if any(member not in ocr_observed_at for member in track.source_track_ids):
            return None
        return tuple(ocr_observed_at[member] for member in track.source_track_ids)

    def set_roi_debug_snapshot(
        self,
        snapshot: RoiDebugSnapshot,
        *,
        duration_ms: int = 800,
    ) -> None:
        """Display one ROI decision briefly without feeding it back to capture."""
        if not self._debug_border:
            return
        if duration_ms < 1:
            raise ValueError("duration_ms 必须大于 0")
        self._roi_debug_snapshot = snapshot
        self._roi_debug_timer.start(duration_ms)
        self.update()

    def _clear_roi_debug_snapshot(self) -> None:
        self._roi_debug_snapshot = None
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt callback name
        debug_snapshot = self._roi_debug_snapshot
        self._overflow_hits.clear()
        if not self._tracks and debug_snapshot is None:
            self._sync_overflow_timer()
            return
        painter = QT["QPainter"](self)
        painter.setRenderHint(QT["QPainter"].RenderHint.Antialiasing, True)
        painter.setRenderHint(QT["QPainter"].RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QT["QPainter"].RenderHint.SmoothPixmapTransform, True)
        layouts = []
        for track in self._tracks:
            rect = self._track_layout(track)
            if rect is not None:
                layouts.append((track, rect))
        # Paint every source-text blur before drawing any translation. Otherwise
        # a later line's padded blur can erase glyphs already drawn for a nearby
        # line.
        for track, rect in layouts:
            self._paint_track_background(painter, track, rect)
        if self._debug_border:
            for _, rect in layouts:
                self._paint_track_border(painter, rect)
        for track, rect in layouts:
            self._paint_track_text(painter, track, rect)
            self._drawn_geometry[self._drawn_geometry_key(track)].mark_drawn(track.bounds)
        if debug_snapshot is not None:
            self._paint_roi_debug_snapshot(painter, debug_snapshot)
        painter.end()
        self._sync_overflow_timer()

    def _track_layout(self, track: TrackedText):
        frame_height, frame_width = (
            self._frame.shape[:2] if self._frame is not None else (self.height(), self.width())
        )
        scale_x = self.width() / max(1, frame_width)
        scale_y = self.height() / max(1, frame_height)
        source_left, source_top, source_right, source_bottom = track.bounds
        padding = _TRACK_PADDING
        rect = QT["QRect"](
            max(0, round((source_left - padding) * scale_x)),
            max(0, round((source_top - padding) * scale_y)),
            max(1, round((source_right - source_left + padding * 2) * scale_x)),
            max(1, round((source_bottom - source_top + padding * 2) * scale_y)),
        ).intersected(self.rect())
        if rect.isEmpty():
            return None
        return rect

    def _paint_track_background(self, painter, track, rect) -> None:
        key = self._background_key(track)
        background = self._background_pixmaps.get(key)
        if background is not None:
            painter.save()
            painter.setClipRect(rect)
            painter.drawPixmap(rect, background.pixmap)
            painter.restore()

    @staticmethod
    def _background_key(track: TrackedText) -> tuple[str, int]:
        return track.track_id, track.revision

    @staticmethod
    def _drawn_geometry_key(track: TrackedText) -> tuple[str, int, tuple[str, ...]]:
        return track.track_id, track.revision, track.source_track_ids

    @staticmethod
    def _source_bounds(bounds):
        left, top, right, bottom = bounds
        padding = _TRACK_PADDING
        return (
            left - padding,
            top - padding,
            right + padding,
            bottom + padding,
        )

    @staticmethod
    def _bounds_overlap(first, second) -> bool:
        return not (
            first[2] <= second[0]
            or second[2] <= first[0]
            or first[3] <= second[1]
            or second[3] <= first[1]
        )

    @staticmethod
    def _background_bounds_reusable(first, second) -> bool:
        first_width = max(1, first[2] - first[0])
        first_height = max(1, first[3] - first[1])
        second_width = max(1, second[2] - second[0])
        second_height = max(1, second[3] - second[1])
        short_side = min(
            first_width,
            first_height,
            second_width,
            second_height,
        )
        tolerance = max(2, min(6, round(short_side * 0.1)))
        return all(
            abs(first_edge - second_edge) <= tolerance
            for first_edge, second_edge in zip(first, second, strict=True)
        )

    @staticmethod
    def _paint_track_border(painter, rect) -> None:
        painter.setPen(QT["QPen"](QT["QColor"](255, 70, 220, 225), 1))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))

    def _paint_roi_debug_snapshot(
        self,
        painter,
        snapshot: RoiDebugSnapshot,
    ) -> None:
        self._paint_roi_debug_regions(
            painter,
            snapshot.change_rois,
            snapshot.frame_size,
            color=QT["QColor"](70, 255, 90, 235),
            width=2,
            pen_style=Qt.PenStyle.DotLine,
        )
        self._paint_roi_debug_regions(
            painter,
            snapshot.candidate_rois,
            snapshot.frame_size,
            color=QT["QColor"](255, 220, 20, 240),
            width=3,
            pen_style=Qt.PenStyle.DashLine,
        )
        execution_color = (
            QT["QColor"](255, 65, 65, 245)
            if snapshot.fallback_full_frame
            else QT["QColor"](0, 220, 255, 240)
        )
        legend = (
            f"#{snapshot.job_id} 红=整帧 OCR {snapshot.reason} | "
            f"绿=变化 x{len(snapshot.change_rois)} "
            f"黄=候选 x{len(snapshot.candidate_rois)} 紫=译文"
            if snapshot.fallback_full_frame
            else f"#{snapshot.job_id} 绿=变化 x{len(snapshot.change_rois)} "
            f"黄=候选 x{len(snapshot.candidate_rois)} "
            f"青=局部 OCR x{len(snapshot.executed_rois)} 紫=译文"
        )
        self._paint_roi_debug_regions(
            painter,
            snapshot.executed_rois,
            snapshot.frame_size,
            color=execution_color,
            width=3 if snapshot.fallback_full_frame else 2,
            pen_style=Qt.PenStyle.SolidLine,
        )
        self._paint_roi_debug_label(
            painter,
            legend,
            execution_color,
            6,
            6,
        )

    def _paint_roi_debug_regions(
        self,
        painter,
        rois: Sequence[tuple[int, int, int, int]],
        frame_size: tuple[int, int],
        *,
        color,
        width: int,
        pen_style,
    ) -> None:
        rects = tuple(
            rect
            for roi in rois
            if (rect := self._roi_debug_rect(roi, frame_size)) is not None
        )
        if not rects:
            return
        pen = QT["QPen"](color, width)
        pen.setStyle(pen_style)
        painter.setPen(pen)
        for rect in rects:
            painter.drawRect(rect.adjusted(0, 0, -1, -1))

    def _roi_debug_rect(
        self,
        roi: tuple[int, int, int, int],
        frame_size: tuple[int, int],
    ):
        left, top, width, height = roi
        if width <= 0 or height <= 0:
            return None
        frame_width, frame_height = frame_size
        scale_x = self.width() / frame_width
        scale_y = self.height() / frame_height
        scaled_left = round(left * scale_x)
        scaled_top = round(top * scale_y)
        scaled_right = round((left + width) * scale_x)
        scaled_bottom = round((top + height) * scale_y)
        rect = QT["QRect"](
            scaled_left,
            scaled_top,
            max(1, scaled_right - scaled_left),
            max(1, scaled_bottom - scaled_top),
        ).intersected(self.rect())
        return None if rect.isEmpty() else rect

    def _paint_roi_debug_label(
        self,
        painter,
        text: str,
        color,
        left: int,
        top: int,
    ) -> None:
        font = self._make_font(self._legacy_font_family, 12)
        painter.setFont(font)
        metrics = QT["QFontMetrics"](font)
        width = metrics.horizontalAdvance(text) + 8
        height = metrics.height() + 4
        left = max(0, min(left, self.width() - width))
        top = max(0, min(top, self.height() - height))
        background = QT["QRect"](left, top, width, height)
        painter.fillRect(background, QT["QColor"](0, 0, 0, 190))
        painter.setPen(color)
        painter.drawText(
            QT["QPoint"](left + 4, top + 2 + metrics.ascent()),
            text,
        )

    def _paint_track_text(self, painter, track: TrackedText, rect) -> None:
        # Keep glyphs inside the original OCR bounds. The surrounding four
        # pixels belong to the blur only; letting text use them makes adjacent
        # subtitle lines paint over one another.
        text_rect = rect.adjusted(4, 4, -4, -4)
        if text_rect.isEmpty():
            self._overflow_hits.append((track, rect))
            return
        translation = track.display_translation or ""
        font = self._fit_font(
            translation,
            text_rect,
            source_text=track.text,
        )
        painter.setFont(font)
        metrics = QT["QFontMetrics"](font)
        lines = self._wrap(translation, metrics, text_rect.width())
        line_height = metrics.lineSpacing()
        max_lines = text_rect.height() // line_height
        too_wide = any(
            metrics.horizontalAdvance(line) > text_rect.width() for line in lines
        )
        if too_wide or len(lines) > max_lines:
            self._overflow_hits.append((track, text_rect))
            if too_wide or not max_lines:
                self._paint_overflow_marker(painter, text_rect, metrics)
                return
            lines = lines[:max_lines]
            lines[-1] = metrics.elidedText(
                lines[-1] + "…",
                Qt.TextElideMode.ElideRight,
                text_rect.width(),
            )
        y = text_rect.top() + max(0, (text_rect.height() - line_height * len(lines)) // 2)
        painter.save()
        painter.setClipRect(text_rect)
        for line in lines:
            line_width = metrics.horizontalAdvance(line)
            x = text_rect.left() + max(0, (text_rect.width() - line_width) // 2)
            baseline = y + metrics.ascent()
            self._draw_text_line(painter, x, baseline, line)
            y += line_height
        painter.restore()

    def _paint_overflow_marker(self, painter, rect, metrics) -> None:
        marker = metrics.tightBoundingRect("…")
        if marker.width() > rect.width() or marker.height() > rect.height():
            return
        painter.save()
        painter.setClipRect(rect)
        self._draw_text_line(
            painter,
            rect.center().x() - marker.center().x(),
            rect.center().y() - marker.center().y(),
            "…",
        )
        painter.restore()

    def _sync_overflow_timer(self) -> None:
        if self._overflow_hits and self._overflow_tip_capture_safe and self.isVisible():
            if not self._overflow_timer.isActive():
                self._overflow_timer.start()
        else:
            self._overflow_timer.stop()
            self._hide_overflow_tip()

    def _is_current_overflow_track(self, track: TrackedText) -> bool:
        return any(
            self._drawn_geometry_key(candidate) == self._drawn_geometry_key(track)
            and candidate.bounds == track.bounds
            and candidate.display_translation == track.display_translation
            for candidate in self._tracks
        )

    def _refresh_overflow_tip(self) -> None:
        if not self._overflow_tip_capture_safe:
            return
        # The native overlay stays click-through, so it cannot receive hover events.
        position = self.mapFromGlobal(QT["QCursor"].pos())
        hit = min(
            (
                (track, rect)
                for track, rect in self._overflow_hits
                if rect.contains(position) and self._is_current_overflow_track(track)
            ),
            key=lambda item: item[1].width() * item[1].height(),
            default=None,
        )
        if hit is None:
            self._hide_overflow_tip()
            return
        track, rect = hit
        anchor = QT["QRect"](self.mapToGlobal(rect.topLeft()), rect.size())
        # OCR can discover more text while the pointer and its target stay put.
        layout = (
            self.size(),
            None if self._frame is None else self._frame.shape[:2],
            tuple(candidate.bounds for candidate in self._scene_tracks),
        )
        if self._overflow_tip_source is not None:
            displayed, displayed_anchor = self._overflow_tip_source
            if (
                self._drawn_geometry_key(displayed) == self._drawn_geometry_key(track)
                and displayed.display_translation == track.display_translation
                and displayed_anchor == anchor
                and self._overflow_tip_layout == layout
            ):
                return
        self._show_overflow_tip(track, anchor, layout)

    def _hide_overflow_tip(self) -> None:
        self._overflow_tip_source = None
        self._overflow_tip_layout = None
        if self._overflow_tip is not None:
            self._overflow_tip.hide()

    def _show_overflow_tip(self, track: TrackedText, anchor, layout) -> None:
        screen = self.screen()
        if screen is None:
            return
        available = screen.availableGeometry()
        padding = 10
        max_width = min(480, available.width() - 2 * padding)
        font = self._make_font(self._legacy_font_family, 16)
        metrics = QT["QFontMetrics"](font)
        max_lines = (available.height() - 2 * padding) // metrics.lineSpacing()
        if max_width <= 0 or max_lines < 2:
            return
        translation = track.display_translation or ""
        lines = self._wrap(translation, metrics, max_width)
        if len(lines) > max_lines and max_width < available.width() - 2 * padding:
            lines = self._wrap(translation, metrics, available.width() - 2 * padding)
        if len(lines) > max_lines:
            lines = lines[: max_lines - 1] + ["…"]
        if self._overflow_tip is None:
            tip = self._overflow_tip = QT["QLabel"](self, self.windowFlags())
            tip.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            tip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            tip.setTextFormat(Qt.TextFormat.PlainText)
            tip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tip.setMargin(padding)
            tip.setStyleSheet("background-color: #18222e; color: white;")
            if (
                os.name == "nt"
                and QT["QApplication"].platformName() == "windows"
                and not exclude_window_from_capture(int(tip.winId()), click_through=True)
            ):
                # A captured tip can itself become an OCR target.
                self._overflow_tip_capture_safe = False
                self._overflow_timer.stop()
                return
        tip = self._overflow_tip
        tip.setFont(font)
        tip.setText("\n".join(lines))
        tip.resize(tip.sizeHint().boundedTo(available.size()))
        tip.move(self._overflow_tip_geometry(anchor, available, tip.size()).topLeft())
        tip.show()
        self._overflow_tip_source = (track, anchor)
        self._overflow_tip_layout = layout

    def _overflow_tip_geometry(self, anchor, available, size):
        width, height = size.width(), size.height()
        gap = 8
        right = available.right() - width + 1
        bottom = available.bottom() - height + 1
        candidates = (
            (anchor.left(), anchor.bottom() + 1 + gap),
            (anchor.left(), anchor.top() - height - gap),
            (anchor.right() + 1 + gap, anchor.top()),
            (anchor.left() - width - gap, anchor.top()),
        )
        nearby = tuple(
            QT["QRect"](self.mapToGlobal(rect.topLeft()), rect.size())
            for track in self._scene_tracks
            if (rect := self._track_layout(track)) is not None
        )

        def overlap(first, second):
            intersection = first.intersected(second)
            return max(0, intersection.width()) * max(0, intersection.height())

        rectangles = (
            QT["QRect"](
                max(available.left(), min(x, right)),
                max(available.top(), min(y, bottom)),
                width,
                height,
            )
            for x, y in candidates
        )
        return min(
            rectangles,
            key=lambda rect: (
                overlap(rect, anchor),
                sum(overlap(rect, neighbor) for neighbor in nearby),
            ),
        )

    def _draw_text_line(self, painter, x: int, baseline: int, text: str) -> None:
        # Native text drawing keeps Windows font hinting. A one-pixel outline
        # remains legible on light and dark frames without closing small glyphs.
        if self._outline_color is not None:
            painter.setPen(self._outline_color)
            for dx, dy in (
                (-1, -1), (0, -1), (1, -1), (-1, 0),
                (1, 0), (-1, 1), (0, 1), (1, 1),
            ):
                painter.drawText(QT["QPoint"](x + dx, baseline + dy), text)
        painter.setPen(self._text_color)
        painter.drawText(QT["QPoint"](x, baseline), text)

    def _background_patch(self, source_bounds):
        frame = self._frame
        if frame is None:
            return None
        rendered = render_background_patch(
            frame,
            source_bounds,
            blur_radius=self._style.blur_radius,
            overlay_opacity=self._style.overlay_opacity,
            sample_step=(
                _LIVE_BLUR_SAMPLE_STEP if self._style.blur_radius > 0 else 1
            ),
        )
        return None if rendered is None else rendered[1]

    @staticmethod
    def _pixmap_from_patch(patch: np.ndarray):
        height, width, channels = patch.shape
        image = QT["QImage"](
            patch.data,
            width,
            height,
            channels * width,
            QT["QImage"].Format.Format_RGB888,
        ).copy()
        return QT["QPixmap"].fromImage(image)

    def _fit_font(self, text: str, rect, *, source_text: str = ""):
        upper = max(12, min(48, int(rect.height() * 0.64)))
        source_lines = tuple(line for line in source_text.splitlines() if line.strip())
        if len(source_lines) > 1 and rect.width() >= rect.height():
            source_line_upper = int(rect.height() / len(source_lines) * 0.64)
            upper = max(12, min(upper, source_line_upper))
        for size in range(upper, 7, -1):
            font = self._make_font(self._inline_font_family, size, self._inline_font_face)
            metrics = QT["QFontMetrics"](font)
            lines = self._wrap(text, metrics, rect.width())
            if metrics.lineSpacing() * len(lines) <= rect.height() and all(
                metrics.horizontalAdvance(line) <= rect.width() for line in lines
            ):
                return font
        # Keep truncated text readable when shrinking cannot fit the whole translation.
        return self._make_font(self._inline_font_family, 10, self._inline_font_face)

    @staticmethod
    def _make_font(family: str, pixel_size: int, face: OverlayFontFace | None = None):
        font = make_overlay_font(family, face)
        font.setPixelSize(pixel_size)
        font.setHintingPreference(QT["QFont"].HintingPreference.PreferFullHinting)
        return font

    @staticmethod
    def _wrap(text: str, metrics, width: int) -> list[str]:
        lines: list[str] = []
        current = ""
        for character in text:
            if character == "\n":
                lines.append(current or " ")
                current = ""
                continue
            candidate = current + character
            if current and metrics.horizontalAdvance(candidate) > width:
                lines.append(current)
                current = character
            else:
                current = candidate
        if current:
            lines.append(current)
        return lines or [" "]

    def _apply_windows_capture_exclusion(self) -> None:
        if not exclude_window_from_capture(int(self.winId()), click_through=True):
            print("警告：Windows 未能将翻译覆盖层排除出屏幕采集。")
