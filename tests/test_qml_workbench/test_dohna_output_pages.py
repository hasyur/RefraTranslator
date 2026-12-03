from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QMetaObject, QObject, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QSignalSpy, QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import SKIN_DOHNA
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.snapshot import SnapshotCaptureGeometry, SnapshotEntry, new_snapshot, save_snapshot
from game_screen_translator.profiles import (
    apply_profile_runtime_settings,
    create_game_profile,
    load_game_profile,
    save_profile_runtime_settings,
)

from ._support import (
    _application,
    _find_quick_item,
    _find_quick_items,
    _key_clicks,
    _slider_scene_point,
    _visible_text_items,
    _wait_for_page_layout,
    _workbench_save_button_name,
    _write_config,
)


@pytest.fixture(autouse=True)
def isolate_desktop_hotkey(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)


def _item(root: QQuickWindow | QQuickItem, name: str) -> QQuickItem:
    target = _find_quick_item(root, name)
    assert target is not None, name
    return target


def _mouse_click(window: QQuickWindow, item: QQuickItem) -> None:
    assert item.isVisible() and item.isEnabled()
    center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    assert 0 <= center.x() < window.width() and 0 <= center.y() < window.height()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
    _application().processEvents()


def _pixel_at(window: QQuickWindow, image: QImage, point: QPointF) -> QColor:
    scale = image.width() / window.width()
    return image.pixelColor(round(point.x() * scale), round(point.y() * scale))


def _assert_history_subtitles_in_place(canvas: QQuickItem) -> dict[str, QQuickItem]:
    frames = _find_quick_items(canvas, "overlayLastRunEntry")
    labels = _find_quick_items(canvas, "overlayHistorySubtitle")
    by_text = {label.property("text"): label for label in labels}
    assert frames and len(frames) == len(labels) == len(by_text)
    for frame in frames:
        assert frame.isVisible()
        label = by_text[frame.property("modelData")["text"]]
        assert label.isVisible()
        frame_rect = frame.mapRectToItem(canvas, frame.boundingRect())
        assert canvas.boundingRect().contains(frame_rect)
        label_rect = QRectF(0, 0, label.width(), label.height())
        assert frame_rect.contains(label.mapRectToItem(canvas, label_rect))
    assert not _find_quick_items(canvas, "overlayHistoryLeader")
    assert not _find_quick_items(canvas, "overlayHistoryLabelMask")
    return by_text


def _host_for_page(config_path: Path, page: str) -> tuple[WorkbenchController, QmlWorkbenchHost]:
    app = _application()
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_DOHNA)
    controller.setReducedMotion(True)
    controller.setPage(page)
    host = QmlWorkbenchHost(controller, application=app)
    assert host.window is not None
    host.window.resize(980, 700)
    host.show()
    return controller, host


@pytest.mark.parametrize("display_size", [(1920, 1080), (1080, 1920)])
def test_dohna_overlay_sample_controls_and_history_empty_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, display_size: tuple[int, int],
) -> None:
    monkeypatch.setattr(WorkbenchController, "_selected_display_size", lambda _controller: display_size)
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "dohna-overlay")
    controller, host = _host_for_page(config_path, "OVERLAY")

    def saved_preview():
        config = load_config(config_path)
        loaded = load_game_profile(config_path, config, profile.profile_id)
        return apply_profile_runtime_settings(config, loaded).preview

    try:
        window = host.window
        assert window is not None
        app = _application()
        slider = _item(window, "overlayProjectionAction")
        sample = _item(window, "overlaySampleSubtitle")
        mask = _item(window, "overlaySampleMask")
        history = _item(window, "overlayPreviewSource")
        _wait_for_page_layout(window, sample, app)
        assert history.isVisible() and "尚无上次覆盖结果" in history.property("text")
        assert f"所选屏幕 {display_size[0]} × {display_size[1]}" in history.property("text")
        canvas = _item(window, "overlayCanvas")
        assert canvas.width() / canvas.height() == pytest.approx(display_size[0] / display_size[1])
        assert _find_quick_item(window, "overlayLastRunTab") is None
        assert _find_quick_item(window, "overlayLastRunEntry") is None
        assert _find_quick_item(window, "overlayHistoryGroupNumber") is None

        lens = _item(window, "overlayPreviewLens")
        QTest.mouseMove(window, QPoint(2, 2))
        app.processEvents()
        assert not lens.isVisible()
        QTest.mouseMove(window, canvas.mapToScene(canvas.boundingRect().center()).toPoint())
        app.processEvents()
        assert lens.isVisible()
        assert lens.property("sourceRect").contains(lens.property("samplePoint"))

        saved_opacity = saved_preview().overlay_opacity
        position = _slider_scene_point(slider, 0.79)
        QTest.mouseMove(window, position)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
        app.processEvents()
        assert not lens.isVisible()
        assert controller.overlayOpacity == pytest.approx(0.79, abs=0.01)
        assert mask.property("maskOpacity") == controller.overlayOpacity
        assert _item(window, "overlayOpacityValue").property("text") == "79%"

        fill, outline = QColor("#d986ff"), QColor("#ff5733")
        for dialog_name, color in (
            ("overlayTextColorDialog", fill),
            ("overlayOutlineColorDialog", outline),
        ):
            dialog = window.findChild(QObject, dialog_name)
            assert dialog is not None
            # Feed the native picker result without blocking the offscreen workbench.
            assert dialog.setProperty("selectedColor", color)
            assert QMetaObject.invokeMethod(dialog, "accepted")
            app.processEvents()
        assert sample.property("color") == fill
        assert sample.property("styleColor") == outline
        assert _item(window, "overlayPickTextColor").property("swatch") == fill
        assert _item(window, "overlayPickOutlineColor").property("swatch") == outline

        outline_toggle = _item(window, "overlayOutlineToggle")
        existing_outline = controller.overlayOutlineEnabled
        _mouse_click(window, outline_toggle)
        assert controller.overlayOutlineEnabled is not existing_outline
        assert outline_toggle.property("checked") == controller.overlayOutlineEnabled

        assert window.findChild(QObject, "overlayFontDialog") is not None
        assert sample.isVisible() and mask.property("maskOpacity") == controller.overlayOpacity

        assert saved_preview().overlay_opacity == saved_opacity
        assert controller.settingsDirty
        _mouse_click(window, _item(window, _workbench_save_button_name(window)))
        assert saved_preview().overlay_opacity == controller.overlayOpacity
        assert not controller.settingsDirty
    finally:
        host.shutdown()


@pytest.mark.parametrize("history", [False, True], ids=["sample", "history"])
def test_dohna_overlay_opacity_previews_during_drag_without_repeated_workbench_updates(
    tmp_path: Path, history: bool,
) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "opacity-drag")
    if history:
        screen = (1000, 600)
        entries = (
            SnapshotEntry("first", 0, "原文一", "译文一", 0.9, (150, 100, 400, 200)),
            SnapshotEntry("second", 1, "原文二", "译文二", 0.9, (500, 350, 850, 450)),
        )
        save_snapshot(
            profile.directory,
            new_snapshot(
                entries, (), ocr_peak_seconds=None, llm_peak_seconds=None, canvas_size=screen,
                capture_geometry=SnapshotCaptureGeometry(screen_size=screen, region=(0, 0, *screen)),
            ),
        )

    def saved_opacity() -> float:
        config = load_config(config_path)
        loaded = load_game_profile(config_path, config, profile.profile_id)
        return apply_profile_runtime_settings(config, loaded).preview.overlay_opacity

    controller, host = _host_for_page(config_path, "OVERLAY")
    try:
        window = host.window
        assert window is not None
        app = _application()
        slider = _item(window, "overlayProjectionAction")
        _wait_for_page_layout(window, slider, app)
        masks = (_find_quick_items(window, "overlayLastRunEntry") if history
                 else [_item(window, "overlaySampleMask")])
        assert len(masks) == (2 if history else 1)
        assert all(mask.isVisible() for mask in masks)
        label = _item(window, "overlayOpacityValue")

        def assert_preview(opacity: float) -> None:
            assert label.property("text") == f"{opacity:.0%}"
            assert all(mask.property("maskOpacity") == pytest.approx(opacity) for mask in masks)

        initial = saved_opacity()
        assert controller.overlayOpacity == initial and not controller.settingsDirty
        assert_preview(initial)
        changes = QSignalSpy(controller.stateChanged)
        meta = controller.metaObject()
        notifications = {
            name: QSignalSpy(controller, meta.property(meta.indexOfProperty(name)).notifySignal())
            for name in ("overlayOpacity", "blurMode", "overlayStatus", "settingsDirty")
        }
        start = _slider_scene_point(slider, initial)
        QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=start)
        app.processEvents()
        assert slider.property("pressed")
        mode = "OBS 译文源：" + ("开启" if controller.browserOverlayEnabled else "关闭")
        for opacity in (0.18, 0.82, 0.0, 0.71):
            before = {name: spy.count() for name, spy in notifications.items()}
            was_blur_only = controller.blurMode == "blur_only"
            position = _slider_scene_point(slider, opacity)
            QTest.mouseMove(window, position)
            app.processEvents()
            assert slider.property("pressed")
            assert_preview(opacity)
            assert controller.overlayOpacity == opacity
            assert controller.blurMode == ("dark_blur" if opacity else "blur_only")
            expected_background = f"模糊 + {opacity:.0%} 黑色遮罩" if opacity else "仅模糊"
            assert controller.overlayStatus == f"背景：{expected_background} · {mode}"
            assert _visible_text_items(window, "仅模糊 · " + mode if opacity == 0 else mode)
            assert notifications["overlayOpacity"].count() > before["overlayOpacity"]
            assert notifications["overlayStatus"].count() > before["overlayStatus"]
            if was_blur_only != (opacity == 0):
                assert notifications["blurMode"].count() > before["blurMode"]

        assert changes.count() == 0
        assert notifications["settingsDirty"].count() == 1
        assert _visible_text_items(window, "● 未应用")
        assert saved_opacity() == initial
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=position)
        app.processEvents()
        assert not slider.property("pressed")
        assert changes.count() == 0
        assert notifications["settingsDirty"].count() == 1
        assert controller.overlayOpacity == 0.71 and controller.settingsDirty
        assert_preview(0.71)
        assert saved_opacity() == initial

        _mouse_click(window, _item(window, _workbench_save_button_name(window)))
        assert saved_opacity() == 0.71 and not controller.settingsDirty
        assert not _visible_text_items(window, "● 未应用")

        slider.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyClick(window, Qt.Key.Key_Right)
        app.processEvents()
        assert controller.overlayOpacity == 0.72
        assert_preview(0.72)
        controller.setOverlayOpacity(0.33)
        app.processEvents()
        assert slider.property("value") == pytest.approx(0.33)
        assert_preview(0.33)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 0.47))
        app.processEvents()
        assert controller.overlayOpacity == 0.47
        assert_preview(0.47)
        assert saved_opacity() == 0.71 and controller.settingsDirty
    finally:
        host.shutdown()


def test_dohna_overlay_opacity_dependencies_stay_current_after_apply_and_profile_switch(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    config = load_config(config_path)
    profile = create_game_profile(config_path, config, "opacity-original")
    blur_only = create_game_profile(config_path, config, "opacity-blur-only")
    save_profile_runtime_settings(blur_only, replace(config, preview=replace(config.preview, overlay_opacity=0.0)))
    controller, host = _host_for_page(config_path, "OVERLAY")
    try:
        window = host.window
        assert window is not None
        app = _application()
        controller.selectProfile(controller.profileIds.index(profile.profile_id))
        controller.setOverlayOpacity(0.42)
        controller.setPage("HOME")
        app.processEvents()
        dirty_status = _item(window, "dohnaHomeDirtyStatus")
        _wait_for_page_layout(window, dirty_status, app)
        assert dirty_status.isVisible()
        _mouse_click(window, _item(window, _workbench_save_button_name(window)))
        assert not dirty_status.isVisible() and not controller.settingsDirty

        controller.setPage("OVERLAY")
        app.processEvents()
        opacity_label = _item(window, "overlayOpacityValue")
        _wait_for_page_layout(window, opacity_label, app)
        assert opacity_label.property("text") == "42%"
        for selected, opacity, blur_mode, status in (
            (blur_only, 0.0, "blur_only", "仅模糊"),
            (profile, 0.42, "dark_blur", "模糊 + 42% 黑色遮罩"),
        ):
            controller.selectProfile(controller.profileIds.index(selected.profile_id))
            app.processEvents()
            assert controller.currentProfileId == selected.profile_id
            assert not controller.settingsDirty
            assert controller.overlayOpacity == opacity
            assert controller.blurMode == blur_mode
            assert status in controller.overlayStatus
            assert opacity_label.property("text") == f"{opacity:.0%}"
            assert _item(window, "overlaySampleMask").property("maskOpacity") == opacity
    finally:
        host.shutdown()


@pytest.mark.parametrize("tiny_only", [False, True], ids=["readable-overlap", "adjacent-small-boxes"])
@pytest.mark.parametrize("reverse_records", [False, True], ids=["original-order", "reverse-order"])
def test_dohna_overlay_keeps_all_subtitles_in_place_on_fitted_screen(
    tmp_path: Path, tiny_only: bool, reverse_records: bool,
) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "history")
    bounds = [(500, 880, 501, 881), (508, 884, 511, 887), (1500, 460, 1550, 530)]
    if not tiny_only:
        bounds += [(100, 320, 720, 500), (120, 340, 420, 440)]
    entries = tuple(SnapshotEntry(f"line-{index}", index, f"原文 {index}", f"译文 {index}", 0.9, box)
                    for index, box in enumerate(bounds))
    save_snapshot(
        profile.directory,
        new_snapshot(
            entries[::-1] if reverse_records else entries,
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
            canvas_size=(1000, 1000),
            capture_geometry=SnapshotCaptureGeometry(screen_size=(1000, 1000), region=(0, 0, 1000, 1000)),
        ),
    )
    controller, host = _host_for_page(config_path, "OVERLAY")
    try:
        window = host.window
        assert window is not None
        app = _application()
        page = _item(window, "overlayPage")
        canvas = _item(page, "overlayCanvas")
        example = _item(page, "overlaySampleMask")
        viewport = _item(page, "overlayLastRunCanvas")
        controls = (
            "overlayProjectionAction", "overlaySelectFont", "overlayPickTextColor",
            "overlayPickOutlineColor", "overlayOutlineToggle",
        )
        for window_size in ((980, 700), (1131, 700), (1360, 840), (980, 1000), None):
            if window_size is None:
                window.showMaximized()
            else:
                window.resize(*window_size)
            _wait_for_page_layout(window, canvas, app)
            assert canvas.width() == pytest.approx(canvas.height())
            assert canvas.width() == pytest.approx(min(viewport.width(), viewport.height()))
            assert _find_quick_item(page, "overlayPageScroll") is None
            assert _find_quick_item(page, "prismScrollBar") is None
            for name in controls:
                control = _item(page, name)
                assert control.isVisible() and control.isEnabled()
                geometry = control.mapRectToItem(page, control.boundingRect())
                assert page.boundingRect().contains(geometry)
                assert control.mapToItem(viewport, QPointF()).y() >= viewport.height()
            frames = _find_quick_items(canvas, "overlayLastRunEntry")
            assert len(frames) == (2 if tiny_only else 4)
            assert "历史屏幕 1000 × 1000" in _item(page, "overlayPreviewSource").property("text")
            assert all(canvas.boundingRect().contains(frame.mapRectToItem(canvas, frame.boundingRect()))
                       for frame in frames)
            tiny = next(frame for frame in frames
                        if frame.property("modelData")["text"] == "译文 0")
            assert tiny.width() == pytest.approx(1)
            assert tiny.height() == pytest.approx(1)
            assert tiny.x() + 0.5 == pytest.approx(canvas.width() * 0.5005)
            assert tiny.y() + 0.5 == pytest.approx(canvas.height() * 0.8805)

            texts = _assert_history_subtitles_in_place(canvas)
            assert set(texts) == (
                {"译文 0", "译文 1"} if tiny_only else {"译文 0", "译文 1", "译文 3", "译文 4"}
            )
            assert not example.isVisible()
            assert _find_quick_item(page, "overlayHistoryGroupNumber") is None
            if not tiny_only:
                assert all(texts[f"译文 {index}"].property("font").pixelSize() >= 14
                           and not texts[f"译文 {index}"].property("truncated") for index in (3, 4))

        slider = _item(page, "overlayProjectionAction")
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 0.7))
        app.processEvents()
        assert controller.overlayOpacity == pytest.approx(0.7, abs=0.01)
        assert all(frame.property("maskOpacity") == controller.overlayOpacity for frame in frames)
        controller.setOverlayTextColor(QColor("#f4cc33"))
        controller.setOverlayOutlineColor(QColor("#15d3ae"))
        assert all(label.property("color") == QColor("#f4cc33") for label in texts.values())
        assert all(label.property("styleColor") == QColor("#15d3ae") for label in texts.values())
    finally:
        host.shutdown()


def test_dohna_overlay_lens_tracks_center_and_edges_and_renders_preview_content(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "preview-lens")
    screen = (1000, 1000)
    save_snapshot(
        profile.directory,
        new_snapshot(
            (SnapshotEntry("line", 0, "原文", "Readable translation", 0.9, (480, 160, 820, 440)),),
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
            canvas_size=screen,
            capture_geometry=SnapshotCaptureGeometry(screen_size=screen, region=(0, 0, *screen)),
        ),
    )
    controller, host = _host_for_page(config_path, "OVERLAY")
    try:
        window = host.window
        assert window is not None
        app = _application()
        canvas = _item(window, "overlayCanvas")
        _wait_for_page_layout(window, canvas, app)
        frame = _item(canvas, "overlayLastRunEntry")
        lens = _item(window, "overlayPreviewLens")
        hover = window.findChild(QObject, "overlayPreviewHover")
        assert hover is not None
        outside = QPoint(2, 2)
        QTest.mouseMove(window, outside)
        controller.setOverlayOpacity(1.0)
        QTest.qWait(85)
        assert not lens.isVisible()
        assert hover.property("cursorShape") == Qt.CursorShape.ArrowCursor
        normal_image = window.grabWindow()
        assert not normal_image.isNull()

        center = canvas.boundingRect().center()
        sampling_point = QPointF(frame.x() - 12, frame.y() + 12)
        crop_points = (
            center,
            QPointF(4, 4),
            QPointF(canvas.width() - 4, 4),
            QPointF(4, canvas.height() - 4),
            QPointF(canvas.width() - 4, canvas.height() - 4),
            sampling_point,
        )
        for point in crop_points:
            scene_point = canvas.mapToScene(point).toPoint()
            QTest.mouseMove(window, scene_point)
            app.processEvents()
            assert lens.isVisible()
            assert hover.property("cursorShape") == Qt.CursorShape.BlankCursor
            assert lens.property("magnification") == pytest.approx(3)
            sample = lens.property("samplePoint")
            assert sample == canvas.mapFromScene(QPointF(scene_point))
            source = lens.property("sourceRect")
            destination = lens.mapRectToItem(canvas, lens.boundingRect())
            canvas_rect = canvas.boundingRect().adjusted(-0.01, -0.01, 0.01, 0.01)
            assert canvas_rect.contains(source) and canvas_rect.contains(destination)
            assert destination.contains(sample) and source.contains(sample)
            assert destination.width() == pytest.approx(source.width() * 3)
            assert destination.height() == pytest.approx(source.height() * 3)
            assert destination.left() + (sample.x() - source.left()) * 3 == pytest.approx(sample.x())
            assert destination.top() + (sample.y() - source.top()) * 3 == pytest.approx(sample.y())

        # Use the strip above the text so glyph antialiasing cannot affect the probes.
        source_probe = QPointF(frame.x() - 3, sample.y() - 2)
        destination_probe = destination.topLeft() + (source_probe - source.topLeft()) * 3
        assert source.contains(source_probe) and destination.contains(destination_probe)
        original_color = _pixel_at(window, normal_image, canvas.mapToScene(source_probe))
        assert original_color != QColor("#000000")
        assert _pixel_at(window, normal_image, canvas.mapToScene(destination_probe)) == QColor("#000000")
        QTest.qWait(85)
        lens_image = window.grabWindow()
        assert not lens_image.isNull()
        assert _pixel_at(window, lens_image, canvas.mapToScene(destination_probe)) == original_color

        source_mask = QPointF(frame.x() + 4, source_probe.y())
        destination_mask = destination.topLeft() + (source_mask - source.topLeft()) * 3
        assert source.contains(source_mask) and destination.contains(destination_mask)
        mask_sample = canvas.mapToScene(destination_mask)
        assert _pixel_at(window, lens_image, mask_sample) == QColor("#000000")
        controller.setOverlayOpacity(0.0)
        QTest.qWait(85)
        assert lens.isVisible()
        assert _pixel_at(window, window.grabWindow(), mask_sample) != QColor("#000000")

        QTest.mouseMove(window, outside)
        app.processEvents()
        assert not lens.isVisible()
        assert hover.property("cursorShape") == Qt.CursorShape.ArrowCursor
    finally:
        host.shutdown()


@pytest.mark.parametrize("small_first", [True, False], ids=["small-first", "large-first"])
def test_dohna_overlay_draws_enclosed_small_subtitle_over_full_mask_regardless_of_order(
    tmp_path: Path, small_first: bool,
) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "layering")
    screen = (2560, 1440)
    small = SnapshotEntry("small", 0, "small", "small", 0.9, (850, 900, 853, 903))
    large = SnapshotEntry("normal", 1, "normal", "normal", 0.9, (400, 780, 1620, 1100))
    save_snapshot(
        profile.directory,
        new_snapshot(
            (small, large) if small_first else (large, small),
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
            canvas_size=screen,
            capture_geometry=SnapshotCaptureGeometry(screen_size=screen, region=(0, 0, *screen)),
        ),
    )
    controller, host = _host_for_page(config_path, "OVERLAY")
    try:
        window = host.window
        assert window is not None
        app = _application()
        canvas = _item(window, "overlayCanvas")
        _wait_for_page_layout(window, canvas, app)
        controller.setOverlayTextColor(QColor("#ffffff"))
        frames = _find_quick_items(canvas, "overlayLastRunEntry")
        assert len(frames) == 2
        tiny, readable = sorted(frames, key=lambda frame: frame.width() * frame.height())
        tiny_rect = tiny.mapRectToScene(tiny.boundingRect())
        assert tiny_rect.width() == pytest.approx(1) and tiny_rect.height() == pytest.approx(1)
        readable_rect = readable.mapRectToScene(readable.boundingRect())
        assert readable_rect.contains(tiny_rect)
        assert not _item(window, "overlaySampleSubtitle").isVisible()
        labels = _assert_history_subtitles_in_place(canvas)
        assert set(labels) == {"normal", "small"}

        probes = [QPointF(readable_rect.left() + 3, readable_rect.bottom() - 3),
                  QPointF(readable_rect.right() - 3, readable_rect.bottom() - 3)]
        landscape_point = canvas.mapToScene(QPointF(8, 8))
        unmasked = []
        landscape_color = QColor()
        for opacity in (0.0, 0.55, 1.0):
            controller.setOverlayOpacity(opacity)
            window.update()
            QTest.qWait(85)
            assert all(frame.property("maskOpacity") == opacity for frame in frames)
            image = window.grabWindow()
            assert not image.isNull()
            assert image.save(str(tmp_path / f"overlapping-{round(opacity * 100)}-percent-mask.png"))
            scale = image.width() / window.width()
            pixels = [_pixel_at(window, image, point) for point in probes]
            untouched = _pixel_at(window, image, landscape_point)
            if opacity == 0:
                unmasked = pixels
                landscape_color = untouched
                assert all(pixel != QColor("#000000") for pixel in unmasked)
            else:
                assert untouched == landscape_color
                for before, after in zip(unmasked, pixels):
                    assert (after.red(), after.green(), after.blue()) == pytest.approx(
                        tuple(channel * (1 - opacity)
                              for channel in (before.red(), before.green(), before.blue())), abs=3,
                    )

            if opacity == 1:
                # A one-pixel box may show a border or glyph ink after rasterization.
                # Keep the overlapping mask fixed and compare the same patch without the delegate.
                tiny.setVisible(False)
                window.update()
                QTest.qWait(85)
                without_tiny = window.grabWindow()
                tiny.setVisible(True)
                assert not without_tiny.isNull()
                center = tiny_rect.center()
                px, py = round(center.x() * scale), round(center.y() * scale)
                patch = [(x, y) for x in range(px - 2, px + 3) for y in range(py - 2, py + 3)]
                assert all(without_tiny.pixelColor(x, y) == QColor("#000000") for x, y in patch)
                assert any(image.pixelColor(x, y) != without_tiny.pixelColor(x, y) for x, y in patch)

            label = labels["normal"]
            label_rect = label.mapRectToScene(label.boundingRect())
            label_pixels = (
                image.pixelColor(x, y)
                for x in range(round(label_rect.left() * scale), round(label_rect.right() * scale))
                for y in range(round(label_rect.top() * scale), round(label_rect.bottom() * scale))
            )
            assert any(pixel == QColor("#ffffff") for pixel in label_pixels)
    finally:
        host.shutdown()


def test_dohna_overlay_elided_translation_opens_complete_text(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "long-translation")
    screen = (1080, 1920)
    full_translation = "很长的历史译文需要展开才能完整阅读。\n" * 32
    save_snapshot(
        profile.directory,
        new_snapshot(
            (SnapshotEntry("long", 0, "历史原文", full_translation, 0.9, (40, 40, 290, 120)),),
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
            canvas_size=screen,
            capture_geometry=SnapshotCaptureGeometry(screen_size=screen, region=(0, 0, *screen)),
        ),
    )
    _, host = _host_for_page(config_path, "OVERLAY")
    try:
        window = host.window
        assert window is not None
        app = _application()
        _wait_for_page_layout(window, _item(window, "overlayCanvas"), app)
        label = _item(window, "overlayHistorySubtitle")
        _wait_for_page_layout(window, label, app)
        assert label.property("truncated")
        _mouse_click(window, label)
        full_text = _item(window, "overlayHistoryFullTranslation")
        assert full_text.isVisible() and full_text.property("text") == full_translation
        assert full_text.property("readOnly")
        _mouse_click(window, _item(window, "overlayHistoryTranslationDialogAcceptButton"))
        assert not full_text.isVisible()
    finally:
        host.shutdown()


@pytest.mark.parametrize("small_first", [True, False], ids=["small-first", "large-first"])
def test_dohna_overlay_clicking_overlapping_subtitles_opens_the_smaller_translation_once(
    tmp_path: Path, small_first: bool,
) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "overlapping-translations")
    screen = (1000, 1000)
    small = SnapshotEntry("small", 0, "短框原文", "小框完整译文\n第二行", 0.9, (450, 440, 550, 500))
    large = SnapshotEntry("large", 1, "长框原文", "大框完整译文", 0.9, (270, 320, 720, 620))
    save_snapshot(
        profile.directory,
        new_snapshot(
            (small, large) if small_first else (large, small),
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
            canvas_size=screen,
            capture_geometry=SnapshotCaptureGeometry(screen_size=screen, region=(0, 0, *screen)),
        ),
    )
    _, host = _host_for_page(config_path, "OVERLAY")
    try:
        window = host.window
        assert window is not None
        app = _application()
        canvas = _item(window, "overlayCanvas")
        _wait_for_page_layout(window, canvas, app)
        frames = {frame.property("modelData")["fullText"]: frame
                  for frame in _find_quick_items(canvas, "overlayLastRunEntry")}
        target = frames[small.translated_text]
        container = frames[large.translated_text]
        center = target.mapToScene(target.boundingRect().center()).toPoint()
        assert container.mapRectToScene(container.boundingRect()).contains(QPointF(center))

        dialog = window.findChild(QObject, "overlayHistoryTranslationDialog")
        assert dialog is not None
        translations = QSignalSpy(dialog.translationChanged)
        openings = QSignalSpy(dialog.opened)
        QTest.mouseMove(window, QPoint(2, 2))
        QTest.mouseMove(window, center)
        app.processEvents()
        lens = _item(window, "overlayPreviewLens")
        assert lens.isVisible()
        _mouse_click(window, target)
        assert openings.count() == 1 or openings.wait(300)
        assert openings.count() == translations.count() == 1
        assert not lens.isVisible()
        full_text = _item(window, "overlayHistoryFullTranslation")
        assert full_text.isVisible() and full_text.property("text") == small.translated_text
    finally:
        host.shutdown()


def test_dohna_overlay_displays_dense_portrait_history_together_after_resize(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "dense-portrait")
    screen = (1080, 1920)
    entries = []
    for index in range(16):
        left, top = 480 + index % 3 * 6, 1100 + index // 3 * 6
        entries.append(SnapshotEntry(
            f"line-{index}", index, "历史原文",
            f"逐条历史回放第{index + 1}条字幕需要显示完整内容", 0.9,
            (left, top, left + 3, top + 3),
        ))
    save_snapshot(
        profile.directory,
        new_snapshot(
            tuple(entries), (), ocr_peak_seconds=None, llm_peak_seconds=None,
            canvas_size=screen,
            capture_geometry=SnapshotCaptureGeometry(screen_size=screen, region=(0, 0, *screen)),
        ),
    )
    _, host = _host_for_page(config_path, "OVERLAY")
    try:
        window = host.window
        assert window is not None
        app = _application()
        page = _item(window, "overlayPage")
        canvas = _item(page, "overlayCanvas")
        _wait_for_page_layout(window, canvas, app)

        labels = _assert_history_subtitles_in_place(canvas)
        translations = {entry.translated_text for entry in entries}
        assert set(labels) == translations
        assert not _item(page, "overlaySampleSubtitle").isVisible()
        assert _find_quick_item(page, "overlayPageScroll") is None
        for name in ("overlayHistoryPreviousGroup", "overlayHistoryNextGroup", "overlayHistoryGroupNumber"):
            assert _find_quick_item(page, name) is None

        for text, label in labels.items():
            assert label.property("activeFocusOnTab")
            label.forceActiveFocus(Qt.FocusReason.TabFocusReason)
            QTest.keyClick(window, Qt.Key.Key_Return)
            app.processEvents()
            full_text = _item(window, "overlayHistoryFullTranslation")
            assert full_text.isVisible() and full_text.property("text") == text
            _mouse_click(window, _item(window, "overlayHistoryTranslationDialogAcceptButton"))

        for height in (700, 1100, 700):
            window.resize(980, height)
            _wait_for_page_layout(window, canvas, app)
            assert canvas.width() / canvas.height() == pytest.approx(screen[0] / screen[1])
            assert set(_assert_history_subtitles_in_place(canvas)) == translations
            frames = {frame.property("modelData")["fullText"]: frame
                      for frame in _find_quick_items(canvas, "overlayLastRunEntry")}
            for index, entry in enumerate(entries):
                frame = frames[entry.translated_text]
                center = frame.mapRectToItem(canvas, frame.boundingRect()).center()
                assert center.x() == pytest.approx(canvas.width() * (481.5 + index % 3 * 6) / screen[0])
                assert center.y() == pytest.approx(canvas.height() * (1101.5 + index // 3 * 6) / screen[1])
    finally:
        host.shutdown()


def test_dohna_corrections_table_edits_validates_and_persists_real_rows(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "dohna-cache")
    controller, host = _host_for_page(config_path, "CACHE")

    try:
        window = host.window
        assert window is not None
        app = _application()
        editor = _item(window, "correctionsEditor")
        _wait_for_page_layout(window, editor, app)
        add = _item(editor, "addPairRowButton")
        delete = _item(editor, "deleteCorrectionRow")
        save = _item(editor, "saveCorrectionsAction")
        assert editor.property("entryCount") == 0

        def enter(name: str, value: str) -> None:
            field = _item(editor, name)
            _wait_for_page_layout(window, field, app)
            _mouse_click(window, field)
            QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            _key_clicks(window, value)
            app.processEvents()
            assert field.property("text") == value

        _mouse_click(window, add)
        enter("pairSourceField-0", "KEEP")
        _mouse_click(window, save)
        assert controller.correctionsDirty
        assert editor.property("errorText") == "原文和译文必须同时填写。"
        enter("pairTargetField-0", "kept translation")

        _mouse_click(window, add)
        enter("pairSourceField-1", "DELETE")
        enter("pairTargetField-1", "deleted translation")
        assert editor.property("entryCount") == 2
        _mouse_click(window, delete)
        assert editor.property("entryCount") == 1
        assert controller.correctionEntries == [{"source": "KEEP", "target": "kept translation"}]
        _mouse_click(window, save)
        assert not controller.correctionsDirty
        assert controller.manualCorrections == 1
        with sqlite3.connect(profile.database_path) as connection:
            saved = connection.execute(
                "SELECT source_text, translated_text FROM manual_corrections",
            ).fetchall()
        assert saved == [("KEEP", "kept translation")]
    finally:
        host.shutdown()


def test_dohna_schedule_uses_current_trigger_and_commits_typed_value(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "dohna-schedule")
    controller, host = _host_for_page(config_path, "SETTINGS")

    try:
        window = host.window
        assert window is not None
        app = _application()
        poll = _item(window, "settingsCalibrationStepper")
        _wait_for_page_layout(window, poll, app)

        editor = _item(poll, "numberStepperEditor")
        _mouse_click(window, editor)
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        _key_clicks(window, "120")
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()
        assert controller.changePollFps == 120
        assert not _item(poll, "numberStepperIncrease").isEnabled()
        assert controller.settingsDirty
        _mouse_click(window, _item(window, _workbench_save_button_name(window)))
        config = load_config(config_path)
        saved = load_game_profile(config_path, config, profile.profile_id)
        assert apply_profile_runtime_settings(config, saved).live.change_poll_fps == 120

        controller.setTriggerMethodIndex(2)
        app.processEvents()
        assert not poll.isVisible()
        assert not _item(window, "settingsClearAfterStepper").isVisible()
        controller.setTriggerMethodIndex(0)
        app.processEvents()
        assert poll.isVisible()
        assert _item(window, "settingsClearAfterStepper").isVisible()
        controller.setDynamicRoiEnabled(False)
        controller.setSettleRescanMs(60000)
        app.processEvents()
        rescan = _item(window, "settingsStableRescanStepper")
        assert rescan.isVisible()
        rescan_editor = _item(rescan, "numberStepperEditor")
        assert rescan_editor.property("text") == "60000"
        assert rescan_editor.property("contentWidth") <= rescan_editor.width()
    finally:
        host.shutdown()
