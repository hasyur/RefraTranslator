from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import SKIN_DOHNA
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.profiles import apply_profile_runtime_settings, create_game_profile, load_game_profile

from ._support import (
    _application,
    _find_quick_item,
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


def test_dohna_overlay_sample_controls_and_history_empty_state(tmp_path: Path) -> None:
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
        history = _item(window, "overlayLastRunUnavailable")
        _wait_for_page_layout(window, sample, app)
        assert not history.isVisible()

        saved_opacity = saved_preview().overlay_opacity
        position = _slider_scene_point(slider, 0.79)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
        app.processEvents()
        assert controller.overlayOpacity == pytest.approx(0.79, abs=0.01)
        assert mask.property("maskOpacity") == controller.overlayOpacity
        assert _item(window, "overlayOpacityValue").property("text") == "79%"

        fill, outline = QColor("#d986ff"), QColor("#ff5733")
        controller.setOverlayTextColor(fill)
        controller.setOverlayOutlineColor(outline)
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

        _mouse_click(window, _item(window, "overlayLastRunTab"))
        assert history.isVisible()
        assert "尚无" in history.property("text")
        assert not sample.isVisible()
        _mouse_click(window, _item(window, "overlayStylePreviewTab"))
        assert sample.isVisible() and mask.property("maskOpacity") == controller.overlayOpacity

        assert saved_preview().overlay_opacity == saved_opacity
        assert controller.settingsDirty
        _mouse_click(window, _item(window, _workbench_save_button_name(window)))
        assert saved_preview().overlay_opacity == controller.overlayOpacity
        assert not controller.settingsDirty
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
