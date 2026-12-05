import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFont, QFontInfo, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import QApplication

from game_screen_translator.branding import PRODUCT_NAME
from game_screen_translator.live.tracker import TrackedText
from game_screen_translator.overlay.window import (
    QT,
    OverlayStyle,
    RoiDebugSnapshot,
    TranslationOverlay,
)


def _is_nearly_white(image: QImage, x: int, y: int) -> bool:
    color = image.pixelColor(x, y)
    return min(color.red(), color.green(), color.blue()) >= 245


def _render_overlay(overlay: TranslationOverlay) -> QImage:
    target = QImage(overlay.width(), overlay.height(), QImage.Format.Format_ARGB32)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    overlay.render(painter, QPoint())
    painter.end()
    return target


def _has_debug_color(
    image: QImage,
    points,
    *,
    color_name: str,
) -> bool:
    for x, y in points:
        color = image.pixelColor(x, y)
        red, green, blue, alpha = color.getRgb()
        matches = {
            "green": green >= 180 and green > red and green > blue,
            "yellow": red >= 180 and green >= 160 and blue < 120,
            "cyan": green >= 160 and blue >= 180 and red < 120,
            "red": red >= 180 and red > green and red > blue,
        }
        if alpha > 0 and matches[color_name]:
            return True
    return False


def test_debug_overlay_renders_scaled_roi_regions_without_translation_tracks() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(),
        debug_border=True,
    )
    snapshot = RoiDebugSnapshot(
        7,
        (640, 240),
        ((20, 40, 80, 40),),
        ((120, 80, 80, 40),),
        ((280, 120, 80, 40),),
        False,
        "contextual-local-change",
    )

    overlay.set_roi_debug_snapshot(snapshot)
    target = _render_overlay(overlay)

    assert overlay._roi_debug_timer.isActive()
    assert _has_debug_color(
        target,
        ((10, y) for y in range(20, 40)),
        color_name="green",
    )
    assert _has_debug_color(
        target,
        ((60, y) for y in range(40, 60)),
        color_name="yellow",
    )
    assert _has_debug_color(
        target,
        ((140, y) for y in range(60, 80)),
        color_name="cyan",
    )

    overlay._clear_roi_debug_snapshot()
    assert overlay._roi_debug_snapshot is None
    overlay.close()
    app.processEvents()


def test_debug_overlay_uses_red_for_full_frame_fallback() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(),
        debug_border=True,
    )
    overlay.set_roi_debug_snapshot(
        RoiDebugSnapshot(
            8,
            (640, 240),
            (),
            (),
            ((0, 0, 640, 240),),
            True,
            "roi-coverage-too-large",
        )
    )

    target = _render_overlay(overlay)

    perimeter = (
        *((x, 0) for x in range(320)),
        *((x, 119) for x in range(320)),
        *((0, y) for y in range(120)),
        *((319, y) for y in range(120)),
    )
    assert _has_debug_color(target, perimeter, color_name="red")
    overlay.close()
    app.processEvents()


def test_overlay_renders_only_translated_track_region() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=4),
    )
    assert overlay.windowTitle() == f"{PRODUCT_NAME} Overlay"
    frame = np.full((120, 320, 3), (30, 40, 50), dtype=np.uint8)
    track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        1,
        2,
        True,
        "覆盖译文",
    )
    overlay.set_scene(frame, (track,))
    target = QImage(320, 120, QImage.Format.Format_ARGB32)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    overlay.render(painter, QPoint())
    painter.end()

    assert target.pixelColor(5, 5).alpha() == 0
    assert target.pixelColor(50, 40).alpha() > 0
    assert target.pixelColor(50, 40).getRgb() == (30, 40, 50, 255)
    assert any(
        target.pixelColor(x, y).red() >= 245
        and target.pixelColor(x, y).green() >= 245
        and target.pixelColor(x, y).blue() >= 245
        for y in range(30, 90)
        for x in range(40, 280)
    )
    app.processEvents()


def test_overlay_renders_retained_translation_while_replacement_is_pending() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=0),
    )
    frame = np.full((120, 320, 3), (30, 40, 50), dtype=np.uint8)
    track = TrackedText(
        track_id="track",
        revision=2,
        text="新原文",
        confidence=0.99,
        bounds=(40, 30, 280, 90),
        first_seen=0,
        last_seen=1,
        observations=2,
        stable_emitted=True,
        translated_text=None,
        retained_translation="旧译文",
    )

    overlay.set_scene(frame, (track,))
    target = QImage(320, 120, QImage.Format.Format_ARGB32)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    overlay.render(painter, QPoint())
    painter.end()

    assert overlay._tracks == (track,)
    assert any(
        target.pixelColor(x, y).red() >= 245
        and target.pixelColor(x, y).green() >= 245
        and target.pixelColor(x, y).blue() >= 245
        for y in range(30, 90)
        for x in range(40, 280)
    )
    overlay.close()
    app.processEvents()


def test_live_overlay_caches_sampled_blur_pixmap() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=8),
    )
    frame = np.full((120, 320, 3), (30, 40, 50), dtype=np.uint8)
    track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        1,
        2,
        True,
        "覆盖译文",
    )

    overlay.set_scene(frame, (track,))

    cached = overlay._background_pixmaps[("track", 1)]
    assert cached.source_bounds == (36, 26, 284, 94)
    assert cached.pixmap.width() == 42
    assert cached.pixmap.height() == 12
    overlay.close()
    app.processEvents()


def test_overlay_can_darken_the_blurred_game_frame() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=0, overlay_opacity=0.55),
    )
    frame = np.full((120, 320, 3), (100, 120, 140), dtype=np.uint8)
    track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        1,
        2,
        True,
        "覆盖译文",
    )
    overlay.set_scene(frame, (track,))
    target = QImage(320, 120, QImage.Format.Format_ARGB32)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    overlay.render(painter, QPoint())
    painter.end()

    color = target.pixelColor(38, 28)
    assert color.alpha() == 255
    assert color.red() < 100
    assert color.green() < 120
    assert color.blue() < 140
    app.processEvents()


def test_overlay_keeps_clean_background_when_capture_returns_dimmed() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=8, overlay_opacity=0.0),
    )
    track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        1,
        2,
        True,
        "覆盖译文",
    )
    clean_frame = np.full((120, 320, 3), (100, 120, 140), dtype=np.uint8)
    overlay.set_scene(clean_frame, (track,))

    # Model the next Desktop Duplication frame after Windows has excluded the
    # overlay window from capture: the painted area can be dimmed without being
    # pure black, so a black-pixel threshold is insufficient.
    excluded_frame = np.full_like(clean_frame, (45, 54, 63))
    jittered_track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (42, 31, 282, 91),
        0,
        2,
        3,
        True,
        "覆盖译文",
    )
    overlay.set_scene(excluded_frame, (jittered_track,))
    target = QImage(320, 120, QImage.Format.Format_ARGB32)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    overlay.render(painter, QPoint())
    painter.end()

    color = target.pixelColor(38, 28)
    assert color.getRgb() == (100, 120, 140, 255)
    overlay.close()
    app.processEvents()


def test_overlay_caches_latest_background_before_translation_appears() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=0, overlay_opacity=0.0),
    )
    untranslated_track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        1,
        2,
        True,
        None,
    )
    overlay.set_scene(
        np.full((120, 320, 3), (100, 120, 140), dtype=np.uint8),
        (untranslated_track,),
    )
    refreshed_untranslated_track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        2,
        3,
        True,
        None,
    )
    overlay.set_scene(
        np.full((120, 320, 3), (180, 160, 140), dtype=np.uint8),
        (refreshed_untranslated_track,),
    )
    translated_track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        2,
        3,
        True,
        "覆盖译文",
    )
    overlay.set_scene(
        np.full((120, 320, 3), (45, 54, 63), dtype=np.uint8),
        (translated_track,),
    )
    target = QImage(320, 120, QImage.Format.Format_ARGB32)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    overlay.render(painter, QPoint())
    painter.end()

    assert target.pixelColor(38, 28).getRgb() == (180, 160, 140, 255)
    overlay.close()
    app.processEvents()


def test_untranslated_background_refreshes_only_after_a_new_ocr_observation(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=8, overlay_opacity=0.0),
    )
    calls: list[tuple[int, int, int, int]] = []
    original = overlay._background_patch

    def record_background_patch(bounds):
        calls.append(bounds)
        return original(bounds)

    monkeypatch.setattr(overlay, "_background_patch", record_background_patch)
    track = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        1,
        2,
        True,
        None,
    )
    first_frame = np.full((120, 320, 3), (100, 120, 140), dtype=np.uint8)
    overlay.set_scene(first_frame, (track,))
    overlay.set_scene(np.full_like(first_frame, 180), (track,))
    assert len(calls) == 1

    observed_again = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (40, 30, 280, 90),
        0,
        2,
        3,
        True,
        None,
    )
    overlay.set_scene(np.full_like(first_frame, 180), (observed_again,))
    assert len(calls) == 2
    overlay.close()
    app.processEvents()


def test_overlay_refreshes_background_when_a_track_moves_to_new_coordinates() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=0, overlay_opacity=0.0),
    )
    untranslated = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (30, 30, 170, 90),
        0,
        1,
        2,
        True,
        None,
    )
    red_frame = np.full((120, 320, 3), (200, 40, 30), dtype=np.uint8)
    overlay.set_scene(red_frame, (untranslated,))
    translated = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (30, 30, 170, 90),
        0,
        1,
        2,
        True,
        "旧位置译文",
    )
    overlay.set_scene(red_frame, (translated,))

    moved = TrackedText(
        "track",
        1,
        "原文",
        0.99,
        (140, 30, 280, 90),
        0,
        2,
        3,
        True,
        "新位置译文",
    )
    blue_frame = np.full((120, 320, 3), (30, 50, 210), dtype=np.uint8)
    overlay.set_scene(blue_frame, (moved,))

    cached = overlay._background_pixmaps[("track", 1)]
    assert cached.source_bounds == (136, 26, 284, 94)
    target = QImage(320, 120, QImage.Format.Format_ARGB32)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    overlay.render(painter, QPoint())
    painter.end()
    assert target.pixelColor(138, 28).getRgb() == (30, 50, 210, 255)
    overlay.close()
    app.processEvents()


@pytest.mark.parametrize(
    ("first", "cropped"),
    [
        ((564, 1291, 1994, 1389), (564, 1291, 1954, 1389)),
        ((880, 1213, 1670, 1260), (916, 1213, 1670, 1260)),
    ],
)
def test_overlay_keeps_a_drawn_subtitle_frame_through_ocr_edge_dropout(
    monkeypatch, first, cropped
) -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(geometry=(0, 0, 2048, 1152), style=OverlayStyle())
    frame = np.full((1440, 2560, 3), (138, 84, 65), dtype=np.uint8)
    track = TrackedText(
        "subtitle", 1, "Source subtitle.", 0.99, first, 0, 1, 2, True, "译文",
        source_track_ids=("line",),
    )
    text_rects = []
    mask_rects = []
    paint_text = overlay._paint_track_text
    paint_mask = overlay._paint_track_background

    def observe_text(painter, current, rect):
        text_rects.append(QRect(rect))
        paint_text(painter, current, rect)

    def observe_mask(painter, current, rect):
        mask_rects.append(QRect(rect))
        paint_mask(painter, current, rect)

    monkeypatch.setattr(overlay, "_paint_track_text", observe_text)
    monkeypatch.setattr(overlay, "_paint_track_background", observe_mask)
    overlay.set_scene(frame, (track,))
    before = _render_overlay(overlay)
    before_background = overlay._background_pixmaps[("subtitle", 1)]

    dropped_edge = replace(track, bounds=cropped, last_seen=1.4)
    for _ in range(4):
        overlay.set_scene(frame, (dropped_edge,))
        after = _render_overlay(overlay)

    assert dropped_edge.bounds == cropped
    assert text_rects == mask_rects == [text_rects[0]] * 5
    assert before == after
    assert overlay._background_pixmaps[("subtitle", 1)] is before_background
    overlay.close()
    app.processEvents()


def test_overlay_follows_coherent_subtitle_movement_and_fresh_track_geometry() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(geometry=(0, 0, 320, 200), style=OverlayStyle())
    track = TrackedText(
        "subtitle", 1, "Source subtitle.", 0.99, (30, 30, 170, 70),
        0, 1, 2, True, "译文", source_track_ids=("first", "second"),
    )
    overlay.set_scene(None, (track,))
    _render_overlay(overlay)

    for bounds in [
        (38, 30, 178, 70),
        (38, 38, 178, 78),
        (78, 78, 218, 118),
        (100, 78, 185, 118),  # substantial resize without translation
        (200, 40, 310, 70),
    ]:
        track = replace(track, bounds=bounds, last_seen=track.last_seen + 1)
        overlay.set_scene(None, (track,))
        _render_overlay(overlay)
        assert overlay._tracks[0].bounds == bounds

    for update in [
        {"source_track_ids": ("second", "first"), "bounds": (207, 40, 310, 70)},
        {"revision": 2, "bounds": (215, 40, 310, 70)},
    ]:
        track = replace(track, last_seen=track.last_seen + 1, **update)
        overlay.set_scene(None, (track,))
        _render_overlay(overlay)
        assert overlay._tracks[0].bounds == track.bounds

    overlay.set_scene(None, ())
    track = replace(track, bounds=(223, 40, 310, 70))
    overlay.set_scene(None, (track,))
    _render_overlay(overlay)
    assert overlay._tracks[0].bounds == track.bounds
    overlay.close()
    app.processEvents()


def test_overlay_adopts_persistent_resize_only_on_fresh_ocr_evidence() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(geometry=(0, 0, 320, 150), style=OverlayStyle())
    first = (30, 30, 230, 70)
    track = TrackedText("subtitle", 1, "Source subtitle.", 0.99, first, 0, 1, 2, True, "译文")
    overlay.set_scene(None, (track,), ocr_observed_at={})
    _render_overlay(overlay)

    shrunk = replace(track, bounds=(48, 30, 230, 70), last_seen=1.1)
    overlay.set_scene(None, (shrunk,), ocr_observed_at={})
    _render_overlay(overlay)
    assert overlay._tracks[0].bounds == first

    second = replace(shrunk, bounds=(49, 29, 230, 69), last_seen=1.4)
    overlay.set_scene(None, (second,), ocr_observed_at={})
    _render_overlay(overlay)
    assert overlay._tracks[0].bounds == first

    third = replace(shrunk, last_seen=2.0)
    overlay.set_scene(None, (third,), ocr_observed_at={})
    _render_overlay(overlay)
    assert overlay._tracks[0].bounds == third.bounds
    overlay.close()
    app.processEvents()


def test_overlay_does_not_use_group_time_when_an_ocr_member_is_missing() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(geometry=(0, 0, 320, 150), style=OverlayStyle())
    track = TrackedText(
        "subtitle", 1, "Source subtitle.", 0.99, (30, 30, 230, 70), 0, 1, 2, True, "译文",
        source_track_ids=("left", "right"),
    )
    overlay.set_scene(None, (track,), ocr_observed_at={"left": 1.0, "right": 1.0})
    _render_overlay(overlay)

    crop = (48, 30, 230, 70)
    for now in (1.2, 2.0, 3.0):
        current = replace(track, bounds=crop, last_seen=now)
        overlay.set_scene(None, (current,), ocr_observed_at={"left": now})
        _render_overlay(overlay)
        assert overlay._tracks[0].bounds == track.bounds

    for now in (3.2, 3.55, 3.9):
        current = replace(track, bounds=crop, last_seen=now)
        overlay.set_scene(None, (current,), ocr_observed_at={"left": now, "right": now})
        _render_overlay(overlay)
        assert overlay._tracks[0].bounds == (crop if now == 3.9 else track.bounds)
    overlay.close()
    app.processEvents()


def test_overlay_anchors_only_after_paint_and_resets_for_new_capture_space() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 150), style=OverlayStyle(blur_radius=0),
    )
    track = TrackedText(
        "subtitle", 1, "Source subtitle.", 0.99, (30, 30, 230, 70), 0, 1, 2, True, "译文",
    )
    frame = np.full((150, 320, 3), (215, 40, 20), dtype=np.uint8)
    overlay.set_scene(frame, (track,))
    before_paint = replace(track, bounds=(48, 30, 230, 70), last_seen=1.4)
    overlay.set_scene(frame, (before_paint,))
    _render_overlay(overlay)
    assert overlay._tracks[0].bounds == before_paint.bounds

    shifted = replace(track, bounds=(52, 33, 234, 73), last_seen=1.8)
    overlay.set_scene(frame, (shifted,))
    _render_overlay(overlay)
    assert overlay._tracks[0].bounds == before_paint.bounds

    resized_frame = np.full((160, 320, 3), (23, 42, 210), dtype=np.uint8)
    overlay.set_scene(resized_frame, (shifted,))
    rendered = _render_overlay(overlay)
    assert overlay._tracks[0].bounds == shifted.bounds
    assert rendered.pixelColor(52, 30).getRgb() == (23, 42, 210, 255)
    overlay.close()
    app.processEvents()


def test_overlay_uses_restored_translation_font_scale() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(),
    )

    font = overlay._fit_font("短译文", QRect(0, 0, 240, 60))

    assert 32 <= font.pixelSize() <= 38
    app.processEvents()


def test_multiline_source_uses_source_line_height_as_font_cap() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 900, 300),
        style=OverlayStyle(),
    )

    font = overlay._fit_font(
        "这是前两句的短译文。",
        QRect(0, 0, 800, 150),
        source_text="一行目の文章\n二行目の文章\n三行目の文章",
    )

    assert 26 <= font.pixelSize() <= 34
    app.processEvents()


def test_overlay_renders_custom_text_and_outline_colors_without_changing_bounds() -> None:
    app = QApplication.instance() or QApplication([])
    track = TrackedText("styled-track", 1, "原文", 0.99, (20, 15, 215, 70), 0, 1, 1, True, "Preview")
    style = OverlayStyle(blur_radius=0, text_color="#ff254f", outline_color="#d920ff70")

    def render(current_style: OverlayStyle) -> QImage:
        overlay = TranslationOverlay(geometry=(0, 0, 240, 100), style=current_style)
        overlay.set_scene(None, (track,))
        frame = _render_overlay(overlay)
        overlay.close()
        return frame

    outlined = render(style)
    plain = render(replace(style, outline_enabled=False))
    for frame in (outlined, plain):
        painted = [
            (x, y, frame.pixelColor(x, y))
            for y in range(frame.height())
            for x in range(frame.width())
            if frame.pixelColor(x, y).alpha() != 0
        ]
        assert painted and all(20 <= x < 215 and 15 <= y < 70 for x, y, _ in painted)
        assert any(pixel.red() > 230 and pixel.green() < 65 for _, _, pixel in painted)
        assert any(pixel.green() > 200 and pixel.red() < 65 for _, _, pixel in painted) == (
            frame is outlined
        )
    app.processEvents()


def test_inline_font_uses_local_file_without_changing_hover_or_debug_font(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    arial = fonts / "ariali.ttf"
    consolas = fonts / "consola.ttf"
    if not arial.is_file() or not consolas.is_file():
        pytest.skip("requires the Windows Arial Italic and Consolas TrueType fonts")
    custom_font = tmp_path / "测试字体.ttf"
    custom_font.write_bytes(arial.read_bytes())
    style = OverlayStyle(font_path=str(consolas), inline_font_path=str(custom_font))
    bounds = QRect(20, 15, 195, 55)

    overlay = TranslationOverlay(geometry=(0, 0, 240, 100), style=style)
    chosen = QFontInfo(overlay._fit_font("Preview", bounds))
    assert chosen.family() == "Arial"
    assert chosen.italic() and chosen.styleName() == "Italic"
    assert chosen.weight() == QFont.Weight.Normal
    image = QImage(240, 100, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    overlay._paint_roi_debug_label(painter, "ROI", QT["QColor"]("white"), 0, 0)
    debug_font = painter.font()
    painter.end()
    assert debug_font.family() == "Consolas"
    assert debug_font.weight() == QFont.Weight.DemiBold and not debug_font.italic()
    track = TrackedText("hover", 1, "原文", 0.99, (20, 15, 215, 70), 0, 1, 1, True, "Full translation")
    overlay._show_overflow_tip(track, bounds, ())
    assert overlay._overflow_tip is not None
    hover_font = overlay._overflow_tip.font()
    assert hover_font.family() == "Consolas"
    assert hover_font.weight() == QFont.Weight.DemiBold and not hover_font.italic()
    overlay.close()

    def inline_family(current_style: OverlayStyle) -> str:
        instance = TranslationOverlay(geometry=(0, 0, 240, 100), style=current_style)
        result = instance._fit_font("Preview", bounds).family()
        instance.close()
        return result

    assert inline_family(replace(style, inline_font_path=None)) == "Consolas"
    custom_font.unlink()
    assert inline_family(style) == inline_family(replace(style, inline_font_path=""))
    assert inline_family(style) == inline_family(OverlayStyle())
    custom_font.write_bytes(b"invalid TrueType data")
    assert inline_family(OverlayStyle(font_path=str(custom_font))) == "Microsoft YaHei UI"
    assert inline_family(style) == inline_family(OverlayStyle())
    app.processEvents()


def test_overlay_draws_full_translation_below_ten_pixels(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(geometry=(0, 0, 160, 100), style=OverlayStyle())
    translation = "提高装备附加属性"
    font = overlay._make_font(overlay._inline_font_family, 8)
    metrics = QFontMetrics(font)
    track = TrackedText(
        "small-track",
        1,
        "装備",
        0.99,
        (20, 20, 28 + metrics.horizontalAdvance(translation), 28 + metrics.lineSpacing()),
        0,
        1,
        1,
        True,
        translation,
    )
    drawn_lines = []
    draw_text = overlay._draw_text_line

    def observe_line(painter, x, baseline, text):
        drawn_lines.append((painter.font().pixelSize(), text))
        draw_text(painter, x, baseline, text)

    monkeypatch.setattr(overlay, "_draw_text_line", observe_line)
    overlay.set_scene(None, (track,))
    _render_overlay(overlay)

    [(pixel_size, text)] = drawn_lines
    assert text == translation
    assert 8 <= pixel_size < 10
    assert not overlay._overflow_hits
    app.processEvents()


def test_long_translation_uses_ellipsis_inside_its_own_text_region(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 160, 100),
        style=OverlayStyle(blur_radius=0, text_color="#ffaa22", outline_enabled=False),
    )
    track = TrackedText(
        "tiny-track",
        1,
        "原文",
        0.99,
        (50, 40, 70, 52),
        0,
        1,
        1,
        True,
        "这是一段远远放不进原文字框的译文",
    )
    drawn_lines = []
    draw_text = overlay._draw_text_line

    def observe_line(painter, x, baseline, text):
        drawn_lines.append(text)
        draw_text(painter, x, baseline, text)

    monkeypatch.setattr(overlay, "_draw_text_line", observe_line)
    overlay.set_scene(None, (track,))
    target = _render_overlay(overlay)

    assert drawn_lines == ["…"]
    assert any(
        target.pixelColor(x, y).alpha() > 0
        for y in range(40, 52)
        for x in range(50, 70)
    )
    assert all(
        target.pixelColor(x, y).alpha() == 0
        for y in range(100)
        for x in range(160)
        if not (50 <= x < 70 and 40 <= y < 52)
    )
    app.processEvents()


def test_hover_tip_repositions_when_an_adjacent_source_appears(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(125, 75, 160, 130),
        style=OverlayStyle(blur_radius=0),
    )
    translation = "这里是超出原来的文字框但应该在悬浮提示中完整显示的译文" * 2
    track = TrackedText(
        "tiny", 1, "原文", 0.99, (40, 30, 60, 42), 0, 1, 1, True, translation,
    )
    neighbor = replace(
        track, track_id="adjacent", bounds=(35, 49, 145, 72), translated_text=None,
    )
    pointer = overlay.mapToGlobal(QPoint(50, 35))
    monkeypatch.setitem(QT, "QCursor", SimpleNamespace(pos=lambda: pointer))
    overlay.show()
    overlay.set_scene(None, (track,))
    _render_overlay(overlay)

    assert overlay._overflow_timer.isActive()
    overlay._refresh_overflow_tip()
    tip = overlay._overflow_tip
    assert tip is not None
    assert tip.isVisible()
    assert tip.text().replace("\n", "") == translation
    assert tip.textFormat() == Qt.TextFormat.PlainText
    assert tip.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert tip.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    neighbor_rect = overlay._track_layout(neighbor)
    neighbor_area = QRect(overlay.mapToGlobal(neighbor_rect.topLeft()), neighbor_rect.size())
    assert tip.geometry().intersects(neighbor_area)

    overlay.set_scene(None, (track, neighbor))
    overlay._refresh_overflow_tip()
    assert tip.isVisible()
    assert not tip.geometry().intersects(neighbor_area)
    assert overlay.screen().availableGeometry().contains(tip.geometry())

    pointer = overlay.mapToGlobal(QPoint(100, 100))
    overlay._refresh_overflow_tip()
    assert not tip.isVisible()

    pointer = overlay.mapToGlobal(QPoint(50, 35))
    overlay._refresh_overflow_tip()
    assert tip.isVisible()
    overlay.set_scene(None, (replace(track, revision=2, translated_text=None), neighbor))
    assert not tip.isVisible()
    overlay._refresh_overflow_tip()
    assert not tip.isVisible()
    _render_overlay(overlay)
    assert not overlay._overflow_timer.isActive()

    overlay.close()
    app.processEvents()


def test_later_blur_region_does_not_cover_earlier_translation() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = TranslationOverlay(
        geometry=(0, 0, 320, 120),
        style=OverlayStyle(blur_radius=0),
    )
    frame = np.full((120, 320, 3), (30, 40, 50), dtype=np.uint8)
    first = TrackedText(
        "first-line",
        1,
        "first",
        0.99,
        (40, 20, 280, 60),
        0,
        1,
        1,
        True,
        "第一行译文",
    )

    overlay.set_scene(frame, (first,))
    first_only = QImage(320, 120, QImage.Format.Format_ARGB32)
    first_only.fill(Qt.GlobalColor.transparent)
    painter = QPainter(first_only)
    overlay.render(painter, QPoint())
    painter.end()

    white_pixels = [
        (x, y)
        for y in range(first.bounds[1], first.bounds[3])
        for x in range(first.bounds[0], first.bounds[2])
        if _is_nearly_white(first_only, x, y)
    ]
    assert white_pixels
    overlap_y = max(y for _, y in white_pixels)
    protected_pixels = [(x, y) for x, y in white_pixels if y == overlap_y]
    second = TrackedText(
        "second-line",
        1,
        "second",
        0.99,
        (40, overlap_y + 1, 280, min(110, overlap_y + 31)),
        0,
        1,
        1,
        True,
        "第二行译文",
    )

    overlay.set_scene(frame, (first, second))
    together = QImage(320, 120, QImage.Format.Format_ARGB32)
    together.fill(Qt.GlobalColor.transparent)
    painter = QPainter(together)
    overlay.render(painter, QPoint())
    painter.end()

    assert all(_is_nearly_white(together, x, y) for x, y in protected_pixels)
    app.processEvents()
