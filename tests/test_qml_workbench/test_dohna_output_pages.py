from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from PySide6.QtCore import QMetaObject, QObject, QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import SKIN_DOHNA
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.snapshot import SnapshotCaptureGeometry, SnapshotEntry, new_snapshot, save_snapshot
from game_screen_translator.profiles import apply_profile_runtime_settings, create_game_profile, load_game_profile

from ._support import (
    _application,
    _find_quick_item,
    _find_quick_items,
    _key_clicks,
    _slider_scene_point,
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
        assert not _item(window, "overlayHistoryGroupNumber").isVisible()

        saved_opacity = saved_preview().overlay_opacity
        position = _slider_scene_point(slider, 0.79)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
        app.processEvents()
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


@pytest.mark.parametrize("tiny_only", [False, True], ids=["readable-overlap", "adjacent-small-boxes"])
@pytest.mark.parametrize("reverse_records", [False, True], ids=["original-order", "reverse-order"])
def test_dohna_overlay_keeps_real_boxes_and_readable_labels_on_fitted_screen(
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

            texts = [label for label in _find_quick_items(canvas, "overlayHistorySubtitle")
                     if label.isVisible()]
            assert {label.property("text") for label in texts} == (
                {"译文 0", "译文 1"} if tiny_only else {"译文 0", "译文 1", "译文 3", "译文 4"}
            )
            assert not example.isVisible()
            assert not _item(page, "overlayHistoryGroupNumber").isVisible()
            assert all(label.property("subtitlePixelSize") >= 14 and not label.property("truncated")
                       for label in texts)
            label_rects = [label.mapRectToItem(canvas, label.boundingRect()) for label in texts]
            assert all(canvas.boundingRect().contains(rect) for rect in label_rects)
            assert all(not rect.intersects(other) for i, rect in enumerate(label_rects)
                       for other in label_rects[i + 1:])
            leaders = _find_quick_items(canvas, "overlayHistoryLeader")
            assert sum(leader.isVisible() for leader in leaders) >= 2

        slider = _item(page, "overlayProjectionAction")
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 0.7))
        app.processEvents()
        assert controller.overlayOpacity == pytest.approx(0.7, abs=0.01)
        assert all(frame.property("maskOpacity") == controller.overlayOpacity for frame in frames)
        controller.setOverlayTextColor(QColor("#f4cc33"))
        controller.setOverlayOutlineColor(QColor("#15d3ae"))
        assert all(label.property("color") == QColor("#f4cc33") for label in texts)
        assert all(label.property("styleColor") == QColor("#15d3ae") for label in texts)
    finally:
        host.shutdown()


@pytest.mark.parametrize("small_first", [True, False], ids=["small-first", "large-first"])
def test_dohna_overlay_draws_enclosed_small_outline_over_full_mask_regardless_of_order(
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
        visible_labels = [label for label in _find_quick_items(canvas, "overlayHistorySubtitle")
                          if label.isVisible()]
        assert {label.property("text") for label in visible_labels} == {"normal", "small"}
        callout_masks = [mask for mask in _find_quick_items(canvas, "overlayHistoryLabelMask")
                         if mask.isVisible()]
        assert len(callout_masks) == 1
        callout_rect = callout_masks[0].mapRectToScene(callout_masks[0].boundingRect())
        assert not callout_rect.intersects(readable_rect)

        probes = [QPointF(rect.right() - 3, rect.bottom() - 3)
                  for rect in (readable_rect, callout_rect)]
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
            pixels = [image.pixelColor(round(point.x() * scale), round(point.y() * scale))
                      for point in probes]
            untouched = image.pixelColor(round(landscape_point.x() * scale),
                                         round(landscape_point.y() * scale))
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

            center = tiny_rect.center()
            px, py = round(center.x() * scale), round(center.y() * scale)
            nearby = [image.pixelColor(x, y)
                      for x in range(px - 2, px + 3) for y in range(py - 2, py + 3)]
            if opacity == 1:
                assert any(pixel == QColor("#000000") for pixel in nearby)
            assert any(pixel.red() > 160 and pixel.red() - pixel.green() > 65 for pixel in nearby)

            for label in visible_labels:
                label_rect = label.mapRectToScene(label.boundingRect())
                label_pixels = (
                    image.pixelColor(x, y)
                    for x in range(round(label_rect.left() * scale), round(label_rect.right() * scale))
                    for y in range(round(label_rect.top() * scale), round(label_rect.bottom() * scale))
                )
                assert any(pixel == QColor("#ffffff") for pixel in label_pixels), label.property("text")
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
            (SnapshotEntry("long", 0, "历史原文", full_translation, 0.9, (40, 40, 43, 43)),),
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
        assert label.property("truncated") and label.property("subtitlePixelSize") >= 14
        _mouse_click(window, label)
        full_text = _item(window, "overlayHistoryFullTranslation")
        assert full_text.isVisible() and full_text.property("text") == full_translation
        assert full_text.property("readOnly")
        _mouse_click(window, _item(window, "overlayHistoryTranslationDialogAcceptButton"))
        assert not full_text.isVisible()
    finally:
        host.shutdown()


def test_dohna_overlay_pages_dense_portrait_history_without_losing_records(tmp_path: Path) -> None:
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

        def visible_labels() -> list[QQuickItem]:
            labels = [label for label in _find_quick_items(canvas, "overlayHistorySubtitle")
                      if label.isVisible()]
            assert labels
            rects = [label.mapRectToItem(canvas, label.boundingRect()) for label in labels]
            assert all(canvas.boundingRect().contains(rect) for rect in rects)
            overlaps = [(i, j) for i, rect in enumerate(rects)
                        for j in range(i + 1, len(rects)) if rect.intersects(rects[j])]
            assert not overlaps, overlaps
            assert all(label.property("subtitlePixelSize") >= 14 for label in labels)
            return labels

        assert window.grabWindow().save(str(tmp_path / "portrait-first.png"))
        labels = visible_labels()
        first = {label.property("text") for label in labels}
        assert 0 < len(first) < len(entries)
        assert not _item(page, "overlaySampleSubtitle").isVisible()
        assert _find_quick_item(page, "overlayPageScroll") is None
        previous = _item(page, "overlayHistoryPreviousGroup")
        following = _item(page, "overlayHistoryNextGroup")
        indicator = _item(page, "overlayHistoryGroupNumber")
        assert previous.isVisible() and not previous.isEnabled()
        assert following.isVisible() and following.isEnabled()
        group_count = int(indicator.property("text").split("/")[-1])

        def positions() -> dict[str, object]:
            return {frame.property("modelData")["fullText"]: frame.mapRectToItem(canvas, frame.boundingRect())
                    for frame in _find_quick_items(canvas, "overlayLastRunEntry") if frame.isVisible()}

        initial_positions = positions()
        assert len(initial_positions) == len(entries)
        seen = set()
        for group in range(1, group_count + 1):
            assert indicator.property("text") == f"{group} / {group_count}"
            assert positions() == initial_positions
            for label in visible_labels():
                text = label.property("text")
                assert text not in seen
                seen.add(text)
                _mouse_click(window, label)
                assert _item(window, "overlayHistoryFullTranslation").property("text") == text
                _mouse_click(window, _item(window, "overlayHistoryTranslationDialogAcceptButton"))
            if following.isEnabled():
                _mouse_click(window, following)
        assert seen == {entry.translated_text for entry in entries}
        assert not following.isEnabled() and previous.isEnabled()
        assert window.grabWindow().save(str(tmp_path / "portrait-final.png"))

        while previous.isEnabled():
            _mouse_click(window, previous)
        assert {label.property("text") for label in visible_labels()} == first

        while following.isEnabled():
            _mouse_click(window, following)
        window.resize(980, 1100)
        _wait_for_page_layout(window, canvas, app)
        assert not indicator.isVisible()
        assert len(visible_labels()) == len(entries)
        assert len(positions()) == len(entries)

        window.resize(980, 700)
        _wait_for_page_layout(window, canvas, app)
        assert indicator.isVisible() and not previous.isEnabled()
        assert {label.property("text") for label in visible_labels()} == first
        assert positions() == initial_positions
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
