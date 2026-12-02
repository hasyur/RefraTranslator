from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    Q_ARG,
    QCoreApplication,
    QEvent,
    QMetaObject,
    QObject,
    QPointF,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QImage
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QSystemTrayIcon

from game_screen_translator.branding import PRODUCT_NAME
from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui import runtime as runtime_module
from game_screen_translator.gui import workbench_controller as controller_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import (
    HOTKEY_BEHAVIOR_TOGGLE,
    HOTKEY_BEHAVIOR_TOGGLE_SHOW,
    SKIN_DOHNA,
    SKIN_PRISM,
    load_gui_preferences,
)
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.profiles import (
    create_game_profile,
    load_game_profile,
)


from ._support import (
    _SelectorStub,
    _application,
    _find_quick_item,
    _key_clicks,
    _quick_popup,
    _real_home_hotkey_host,
    _scroll_control_into_view,
    _wait_for_page_layout,
    _write_config,
)


class _SignalRecorder:
    def __init__(self) -> None:
        self.callbacks = []

    def connect(self, callback) -> None:
        self.callbacks.append(callback)

    def emit(self, *args) -> None:
        for callback in tuple(self.callbacks):
            callback(*args)


class _TrayRecorder:
    def __init__(self) -> None:
        self.activated = _SignalRecorder()
        self.visible = False
        self.icon = None
        self.tooltip = ""

    def setIcon(self, icon) -> None:  # noqa: N802
        self.icon = icon

    def setToolTip(self, tooltip: str) -> None:  # noqa: N802
        self.tooltip = tooltip

    def show(self) -> None:
        self.visible = True

    def hide(self) -> None:
        self.visible = False


class _ContextRecorder:
    def __init__(self) -> None:
        self.properties: list[tuple[str, QObject]] = []

    def setContextProperty(self, name: str, value: QObject) -> None:  # noqa: N802
        self.properties.append((name, value))


class _RecordingWindow(QQuickWindow):
    def __init__(self) -> None:
        super().__init__()
        self.release_count = 0

    def releaseResources(self) -> None:  # noqa: N802
        self.release_count += 1
        super().releaseResources()


class _EngineRecorder:
    def __init__(self, _parent: QObject) -> None:
        self.context = _ContextRecorder()
        self.quit = _SignalRecorder()
        self.loaded_urls = []
        self.root = _RecordingWindow()
        self.delete_count = 0

    def rootContext(self):  # noqa: N802
        return self.context

    def load(self, url) -> None:
        self.loaded_urls.append(url)

    def rootObjects(self):  # noqa: N802
        return [self.root]

    def deleteLater(self) -> None:  # noqa: N802
        self.delete_count += 1


class _ControllerStub(QObject):
    stateChanged = Signal()
    regionSelectionRequested = Signal(int)
    liveReady = Signal()
    liveFinished = Signal()
    liveFailed = Signal()
    workbenchHideRequested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.accepted_regions: list[tuple[int, int, int, int]] = []
        self.cancel_count = 0
        self.shutdown_count = 0
        self.stop_count = 0
        self.host_errors: list[tuple[str, str]] = []
        self.themePreference = "dark"
        self.effectiveTheme = "dark"
        self.skinPreference = SKIN_PRISM

    def acceptRegionSelection(self, *region: int) -> None:  # noqa: N802
        self.accepted_regions.append(region)

    def cancelRegionSelection(self) -> None:  # noqa: N802
        self.cancel_count += 1

    def stopLive(self) -> None:  # noqa: N802
        self.stop_count += 1

    def hideWorkbench(self) -> None:  # noqa: N802
        self.workbenchHideRequested.emit()

    def shutdown(self) -> None:
        self.shutdown_count += 1

    def reportHostError(self, title: str, message: str) -> None:  # noqa: N802
        self.host_errors.append((title, message))


class _ActivationController(_ControllerStub):
    def __init__(self, *, stop_result: bool = True, phase: str = "running") -> None:
        super().__init__()
        self.running = True
        self.runPhase = phase
        self.stop_result = stop_result

    def stopLive(self) -> bool:  # noqa: N802
        self.stop_count += 1
        if self.stop_result:
            self.runPhase = "stopping"
        return self.stop_result


class _ApplicationRecorder:
    def __init__(self) -> None:
        self.aboutToQuit = _SignalRecorder()
        self.quit_count = 0

    def quit(self) -> None:
        self.quit_count += 1

    def screens(self):
        return _application().screens()


def test_workbench_uses_curve_glyphs_as_the_global_text_default() -> None:
    original = QQuickWindow.textRenderType()
    try:
        QQuickWindow.setTextRenderType(
            QQuickWindow.TextRenderType.QtTextRendering,
        )
        host_module._use_smooth_quick_rendering()
        assert (
            QQuickWindow.textRenderType()
            == QQuickWindow.TextRenderType.CurveTextRendering
        )
    finally:
        QQuickWindow.setTextRenderType(original)


def _host(
    controller: _ControllerStub,
    *,
    application=None,
    selector_factory=None,
    theme_applier=None,
    tray_factory=None,
) -> tuple[QmlWorkbenchHost, _EngineRecorder]:
    engine = None

    def create_engine(parent: QObject) -> _EngineRecorder:
        nonlocal engine
        engine = _EngineRecorder(parent)
        return engine

    kwargs = {}
    if selector_factory is not None:
        kwargs["selector_factory"] = selector_factory
    if theme_applier is not None:
        kwargs["theme_applier"] = theme_applier
    if tray_factory is not None:
        kwargs["tray_factory"] = tray_factory
    host = QmlWorkbenchHost(
        controller,
        application=application or _application(),
        qml_path=Path(__file__),
        engine_factory=create_engine,
        **kwargs,
    )
    assert engine is not None
    return host, engine


def test_host_exposes_only_workbench_and_rebuilds_engine_around_live() -> None:
    controller = _ControllerStub()
    host, engine = _host(controller)

    assert engine.context.properties == [("workbench", controller)]
    assert len(engine.loaded_urls) == 1
    host.show()
    first_window = host.window
    assert first_window is not None
    assert first_window.isVisible()

    controller.liveReady.emit()
    assert host.window is None
    assert host.engine is None
    assert engine.root.release_count == 1
    assert engine.delete_count == 1

    controller.liveFinished.emit()
    second_window = host.window
    assert second_window is not None
    assert second_window is not first_window
    assert second_window.isVisible()
    controller.liveReady.emit()
    assert host.window is None
    controller.liveFailed.emit()
    restored_window = host.window
    assert restored_window is not None
    assert restored_window.isVisible()

    restored_window.close()


def test_host_configures_smooth_rendering_before_loading_qml(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        host_module,
        "_use_smooth_quick_rendering",
        lambda: calls.append("smooth"),
    )

    host, _ = _host(_ControllerStub())

    assert calls == ["smooth"]
    host.shutdown()


def test_host_hotkey_starts_once_and_ignores_an_already_running_live_process() -> None:
    class HotkeyController(_ControllerStub):
        def __init__(self) -> None:
            super().__init__()
            self.running = False
            self.start_count = 0
            self.hotkeyPreference = "Ctrl+Alt+T"

        def startLive(self) -> None:  # noqa: N802
            self.start_count += 1

    controller = HotkeyController()
    host, _engine = _host(controller)

    host._start_live_from_hotkey()
    assert controller.start_count == 1
    controller.running = True
    host._start_live_from_hotkey()
    assert controller.start_count == 1
    host.shutdown()


@pytest.mark.parametrize(
    ("behavior", "expect_restore"),
    ((HOTKEY_BEHAVIOR_TOGGLE, False), (HOTKEY_BEHAVIOR_TOGGLE_SHOW, True)),
)
def test_host_hotkey_toggle_stops_live_and_applies_window_behavior(
    behavior: str,
    expect_restore: bool,
) -> None:
    class ToggleController(_ControllerStub):
        def __init__(self) -> None:
            super().__init__()
            self.runPhase = "stopped"
            self.hotkeyBehaviorPreference = behavior

        def stopLive(self) -> None:  # noqa: N802
            self.stop_count += 1
            self.runPhase = "stopping"

    controller = ToggleController()
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)

    controller.liveReady.emit()
    assert host.window is None
    assert tray.visible is True
    controller.runPhase = "running"
    host._start_live_from_hotkey()
    assert controller.stop_count == 1
    assert host._pending_hotkey_stop_behavior == behavior

    controller.runPhase = "stopped"
    controller.liveFinished.emit()
    assert (host.window is not None) is expect_restore
    assert tray.visible is not expect_restore
    if expect_restore:
        assert host.window is not None
        assert host.window.isVisible()
    host.shutdown()


def test_host_hotkey_toggle_keeps_visible_workbench_visible_after_stop() -> None:
    class ToggleController(_ControllerStub):
        def __init__(self) -> None:
            super().__init__()
            self.runPhase = "stopped"
            self.hotkeyBehaviorPreference = HOTKEY_BEHAVIOR_TOGGLE
            self.running = True

        def stopLive(self) -> None:  # noqa: N802
            self.stop_count += 1
            self.runPhase = "stopping"

    controller = ToggleController()
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)
    host.show()
    assert host.window is not None
    controller.liveReady.emit()
    tray.activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)
    assert host.window is not None
    assert host.window.isVisible()
    assert tray.visible is False

    controller.runPhase = "running"
    host._start_live_from_hotkey()
    assert controller.stop_count == 1
    controller.runPhase = "stopped"
    controller.liveFinished.emit()
    assert host.window is not None
    assert host.window.isVisible()
    assert tray.visible is False
    host.shutdown()


def test_host_hotkey_stop_failure_clears_pending_action_for_retry() -> None:
    class FailingStopController(_ControllerStub):
        def __init__(self) -> None:
            super().__init__()
            self.runPhase = "running"
            self.hotkeyBehaviorPreference = HOTKEY_BEHAVIOR_TOGGLE

    controller = FailingStopController()
    host, _engine = _host(controller)

    host._start_live_from_hotkey()
    host._start_live_from_hotkey()

    assert controller.stop_count == 2
    assert host._pending_hotkey_stop_behavior is None
    host.shutdown()


def test_host_hotkey_stop_failure_signal_restores_workbench_and_tray() -> None:
    class FailingProcessController(_ControllerStub):
        def __init__(self) -> None:
            super().__init__()
            self.runPhase = "stopped"
            self.hotkeyBehaviorPreference = HOTKEY_BEHAVIOR_TOGGLE

        def stopLive(self) -> None:  # noqa: N802
            self.stop_count += 1
            self.runPhase = "stopping"

    controller = FailingProcessController()
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)
    controller.liveReady.emit()
    controller.runPhase = "running"
    host._start_live_from_hotkey()
    assert host._pending_hotkey_stop_behavior == HOTKEY_BEHAVIOR_TOGGLE

    controller.runPhase = "failed"
    controller.liveFailed.emit()
    assert host._pending_hotkey_stop_behavior is None
    assert host.window is not None
    assert host.window.isVisible()
    assert tray.visible is False
    host.shutdown()


def test_host_hotkey_dispatch_guard_covers_synchronous_start_event_pump() -> None:
    class ReentrantController(_ControllerStub):
        def __init__(self) -> None:
            super().__init__()
            self.runPhase = "stopped"
            self.hotkeyBehaviorPreference = HOTKEY_BEHAVIOR_TOGGLE
            self.start_count = 0

        def startLive(self) -> None:  # noqa: N802
            self.start_count += 1
            host._start_live_from_hotkey()
            self.runPhase = "starting"

    controller = ReentrantController()
    host, _engine = _host(controller)

    host._start_live_from_hotkey()

    assert controller.start_count == 1
    assert host._hotkey_dispatch_in_progress is False
    host._start_live_from_hotkey()
    assert controller.start_count == 1
    host.shutdown()


def test_trigger_selector_has_three_modes_and_only_mouse_shows_wait_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        host_module.WindowsGlobalHotkey,
        "register",
        lambda *_args: None,
    )
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    try:
        controller.setPage("OCR")
        controller._set_ocr_device_choices(
            (("gpu:1", "GPU 1 · NVIDIA RTX 4090"),),
            None,
        )
        app.processEvents()
        device_selector = next(
            item
            for item in window.findChildren(QObject)
            if item.property("accessibleName") == "OCR 计算设备"
            and item.isVisible()
        )
        device_scroll = _find_quick_item(window, "ocrSettingsScroll")
        assert device_scroll is not None
        _scroll_control_into_view(window, device_scroll, device_selector, app)
        device_center = device_selector.mapToScene(
            QPointF(device_selector.width() / 2, device_selector.height() / 2)
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=device_center)
        app.processEvents()
        device_popup = _quick_popup(device_selector)
        assert device_popup.property("visible") is True
        popup_list = device_popup.property("contentItem")
        popup_contents = popup_list.property("contentItem")
        unavailable_delegate = next(
            item
            for item in popup_contents.childItems()
            if item.property("modelData") == "gpu:0（当前不可用）"
        )
        assert unavailable_delegate.isVisible() is True
        assert unavailable_delegate.isEnabled() is False
        QTest.keyClick(window, Qt.Key.Key_Escape)
        app.processEvents()
        assert device_popup.property("visible") is False

        selector = window.findChild(QObject, "triggerMethodSelector")
        description = window.findChild(QObject, "triggerMethodDescription")
        mouse_settings = window.findChild(QObject, "mouseDwellSettings")
        stepper = window.findChild(QObject, "mouseDwellMsStepper")
        assert selector is not None and mouse_settings is not None and stepper is not None
        assert selector.property("count") == 3
        assert selector.property("currentIndex") == 1
        assert description is not None and description.property("visible") is False
        assert mouse_settings.property("visible") is False
        assert QMetaObject.invokeMethod(selector, "activated", Q_ARG(int, 2))
        app.processEvents()
        assert controller.triggerMethodIndex == 2
        assert selector.property("currentIndex") == 2
        assert description.property("visible") is True
        assert mouse_settings.property("visible") is True
        assert stepper.property("value") == 300
        window.resize(980, 700)
        QTest.qWait(20)
        scroll = window.findChild(QObject, "ocrSettingsScroll")
        assert scroll is not None
        scroll.setProperty("contentY", max(0, scroll.property("contentHeight") - scroll.height()))
        app.processEvents()
        position = stepper.mapToItem(scroll, QPointF(0, 0))
        assert position.y() >= 0
        assert position.y() + stepper.height() <= scroll.height() + 1
        assert QMetaObject.invokeMethod(stepper, "edited", Q_ARG(int, 750))
        app.processEvents()
        assert controller.mouseDwellMs == 750
        assert controller.saveRuntimeSettings() is True
        machine = load_config(controller._config_path)
        profile = load_game_profile(controller._config_path, machine, "game")
        assert profile.runtime_settings.live.mouse_dwell_ms == 750
        assert profile.runtime_settings.live.trigger_mode == "mouse_dwell"
        assert QMetaObject.invokeMethod(selector, "activated", Q_ARG(int, 0))
        app.processEvents()
        assert controller.triggerMethodIndex == 0
        assert controller.dynamicRoiEnabled is False
        assert mouse_settings.property("visible") is False
        controller._live_process = SimpleNamespace(poll=lambda: None)
        controller._set_run_state("正在翻译", "success", True)
        app.processEvents()
        assert selector.property("enabled") is False
        assert stepper.property("enabled") is False
        controller._live_process = None
        controller._set_run_state("已停止", "neutral", False)
    finally:
        controller._live_process = None
        host.shutdown()


def _open_home_preferences(window: QQuickWindow, skin: str) -> QObject:
    button_name = (
        "dohnaHomeMenuButton_preferences"
        if skin == SKIN_DOHNA
        else "refraDarkPreferencesButton"
    )
    preferences_button = _find_quick_item(window, button_name)
    assert preferences_button is not None and preferences_button.isVisible()
    assert QMetaObject.invokeMethod(preferences_button, "click") is True
    QCoreApplication.processEvents()
    dialog = window.findChild(QObject, "refraPreferencesDialog")
    assert dialog is not None and dialog.property("visible") is True
    return dialog


def _begin_home_hotkey_recording(
    window: QQuickWindow,
    skin: str = SKIN_PRISM,
) -> tuple[QObject, QObject]:
    dialog = window.findChild(QObject, "refraPreferencesDialog")
    if dialog is None or not dialog.property("visible"):
        dialog = _open_home_preferences(window, skin)
    assert dialog.property("visible") is True

    record_button = _find_quick_item(window, "refraHotkeyRecordButton")
    recording_hint = window.findChild(QObject, "refraHotkeyRecordingHint")
    assert record_button is not None
    assert recording_hint is not None
    _wait_for_page_layout(window, record_button, _application())
    center = record_button.mapToScene(record_button.boundingRect().center()).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
    QCoreApplication.processEvents()
    assert recording_hint.property("visible") is True
    assert recording_hint.property("text") == "按下组合键 · Esc 取消"
    assert record_button.property("text") == "录制快捷键"
    return record_button, recording_hint


@pytest.mark.parametrize("skin", (SKIN_PRISM, SKIN_DOHNA))
def test_home_hotkey_recording_normalizes_and_escape_cancels(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app, controller, host, window = _real_home_hotkey_host(tmp_path, skin=skin)
    field = window.findChild(QObject, "refraHotkeyField")
    display = window.findChild(QObject, "refraHotkeyDisplay")
    assert field is not None
    assert display is not None
    try:
        hint = window.findChild(QObject, "settingHint-home-hotkey-control")
        assert hint is not None
        assert hint.property("description") == (
            "按住 Ctrl、Alt、Shift 或 Win 中的至少一个，再按另一个键，例如 Ctrl+Alt+T。"
        )

        def assert_visible_keycaps(keys: tuple[str, ...]) -> None:
            for index, key in enumerate(keys):
                cap = _find_quick_item(window, f"refraHotkeyKeycap{index}")
                assert cap is not None and cap.isVisible()
                assert cap.property("text") == key

        record_button, recording_hint = _begin_home_hotkey_recording(window, skin)
        assert field.property("activeFocus") is True
        first_cap = _find_quick_item(window, "refraHotkeyKeycap0")
        assert first_cap is None or not first_cap.isVisible()
        QTest.keyClick(
            window,
            Qt.Key.Key_T,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
        app.processEvents()

        assert controller.hotkeyPreference == "Ctrl+Shift+T"
        assert display.property("text") == "Ctrl+Shift+T"
        assert_visible_keycaps(("Ctrl", "Shift", "T"))
        assert load_gui_preferences(
            controller._config_path,
        ).hotkey == "Ctrl+Shift+T"
        recording_hint = window.findChild(QObject, "refraHotkeyRecordingHint")
        assert recording_hint is not None
        assert recording_hint.property("visible") is False
        assert record_button.property("text") == "录制快捷键"

        old_value = controller.hotkeyPreference
        record_button, recording_hint = _begin_home_hotkey_recording(window, skin)
        QTest.keyClick(window, Qt.Key.Key_Escape)
        app.processEvents()
        assert controller.hotkeyPreference == old_value
        assert display.property("text") == old_value
        assert_visible_keycaps(("Ctrl", "Shift", "T"))
        assert load_gui_preferences(controller._config_path).hotkey == old_value
        assert recording_hint.property("visible") is False
        assert record_button.property("text") == "录制快捷键"
        assert record_button.property("activeFocus") is True
        dialog = window.findChild(QObject, "refraPreferencesDialog")
        assert dialog is not None and dialog.property("visible") is True
    finally:
        host.shutdown()


def test_home_hotkey_recording_accepts_ctrl_backspace_and_exits(
    tmp_path: Path,
) -> None:
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    display = window.findChild(QObject, "refraHotkeyDisplay")
    assert display is not None
    try:
        record_button, recording_hint = _begin_home_hotkey_recording(window)
        QTest.keyClick(window, Qt.Key.Key_Backspace, Qt.KeyboardModifier.ControlModifier)
        app.processEvents()

        assert controller.hotkeyPreference == "Ctrl+Backspace"
        assert display.property("text") == "Ctrl+Backspace"
        assert load_gui_preferences(controller._config_path).hotkey == "Ctrl+Backspace"
        assert recording_hint.property("visible") is False
        assert record_button.property("text") == "录制快捷键"
    finally:
        host.shutdown()


def test_home_hotkey_recording_maps_all_runtime_special_keys(
    tmp_path: Path,
) -> None:
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    display = window.findChild(QObject, "refraHotkeyDisplay")
    assert display is not None
    special_keys = (
        (Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier, "space"),
        (
            Qt.Key.Key_Tab,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            "tab",
        ),
        (
            Qt.Key.Key_Backtab,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            "tab",
        ),
        (Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier, "enter"),
        (Qt.Key.Key_Enter, Qt.KeyboardModifier.ControlModifier, "return"),
        (Qt.Key.Key_Backspace, Qt.KeyboardModifier.ControlModifier, "backspace"),
        (Qt.Key.Key_Insert, Qt.KeyboardModifier.ControlModifier, "insert"),
        (Qt.Key.Key_Delete, Qt.KeyboardModifier.ControlModifier, "delete"),
        (Qt.Key.Key_Home, Qt.KeyboardModifier.ControlModifier, "home"),
        (Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier, "end"),
        (Qt.Key.Key_PageUp, Qt.KeyboardModifier.ControlModifier, "pageup"),
        (Qt.Key.Key_PageDown, Qt.KeyboardModifier.ControlModifier, "pagedown"),
        (Qt.Key.Key_Left, Qt.KeyboardModifier.ControlModifier, "left"),
        (Qt.Key.Key_Right, Qt.KeyboardModifier.ControlModifier, "right"),
        (Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier, "up"),
        (Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier, "down"),
    )
    assert {parser_key for _qt_key, _modifiers, parser_key in special_keys} == (
        set(runtime_module._SPECIAL_KEYS) - {"esc", "escape"}
    )
    try:
        for qt_key, modifiers, parser_key in special_keys:
            record_button, recording_hint = _begin_home_hotkey_recording(window)
            modifier_names = []
            if modifiers & Qt.KeyboardModifier.ControlModifier:
                modifier_names.append("Ctrl")
            if modifiers & Qt.KeyboardModifier.AltModifier:
                modifier_names.append("Alt")
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                modifier_names.append("Shift")
            if modifiers & Qt.KeyboardModifier.MetaModifier:
                modifier_names.append("Win")
            expected = runtime_module.parse_hotkey(
                "+".join((*modifier_names, parser_key)),
            ).display

            QTest.keyClick(window, qt_key, modifiers)
            app.processEvents()

            assert controller.hotkeyPreference == expected
            assert display.property("text") == expected
            assert recording_hint.property("visible") is False
            assert record_button.property("text") == "录制快捷键"
    finally:
        host.shutdown()


def test_home_hotkey_recording_conflict_keeps_old_value_and_reports_error(
    tmp_path: Path,
) -> None:
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    display = window.findChild(QObject, "refraHotkeyDisplay")
    assert display is not None
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(
        lambda title, message: errors.append((title, message)),
    )

    def reject_hotkey(_value: str) -> None:
        raise runtime_module.GuiRuntimeError("快捷键已被其他程序占用")

    controller.set_hotkey_registrar(reject_hotkey)
    try:
        _begin_home_hotkey_recording(window)
        QTest.keyClick(
            window,
            Qt.Key.Key_G,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
        )
        app.processEvents()

        assert controller.hotkeyPreference == "Ctrl+Alt+T"
        assert display.property("text") == "Ctrl+Alt+T"
        assert errors == [("保存全局快捷键失败", "快捷键已被其他程序占用")]
        error_dialog = window.findChild(QObject, "errorDialog")
        assert error_dialog is not None
        assert error_dialog.property("errorMessage") == "快捷键已被其他程序占用"
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin", (SKIN_PRISM, SKIN_DOHNA))
def test_home_hotkey_default_button_restores_default_and_updates_display(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app, controller, host, window = _real_home_hotkey_host(tmp_path, skin=skin)
    controller.setHotkey("Ctrl+Shift+T")
    try:
        dialog = _open_home_preferences(window, skin)
        display = window.findChild(QObject, "refraHotkeyDisplay")
        default_button = _find_quick_item(window, "refraHotkeyDefaultButton")
        assert display is not None
        assert default_button is not None and default_button.isVisible()
        assert display.property("text") == "Ctrl+Shift+T"
        _wait_for_page_layout(window, default_button, app)
        center = default_button.mapToScene(default_button.boundingRect().center()).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
        app.processEvents()
        assert dialog.property("visible") is True
        assert controller.hotkeyPreference == "Ctrl+Alt+T"
        assert display.property("text") == "Ctrl+Alt+T"
        assert load_gui_preferences(controller._config_path).hotkey == "Ctrl+Alt+T"
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin", (SKIN_PRISM, SKIN_DOHNA))
def test_home_hotkey_behavior_selector_persists_and_survives_live_recreate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app, controller, host, window = _real_home_hotkey_host(tmp_path, skin=skin)
    try:
        _open_home_preferences(window, skin)
        selector = _find_quick_item(window, "refraHotkeyBehaviorSelector")
        assert selector is not None
        _wait_for_page_layout(window, selector, app)
        assert selector.property("currentText") == "仅启动"
        assert selector.property("visible") is True
        center = selector.mapToScene(
            QPointF(selector.width() / 2, selector.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
        app.processEvents()
        QTest.keyClick(window, Qt.Key.Key_Down)
        QTest.keyClick(window, Qt.Key.Key_Down)
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()

        assert controller.hotkeyBehaviorPreference == HOTKEY_BEHAVIOR_TOGGLE_SHOW
        assert selector.property("currentText") == "启动 / 停止并打开 GUI"
        assert (
            load_gui_preferences(controller._config_path).hotkey_behavior
            == HOTKEY_BEHAVIOR_TOGGLE_SHOW
        )

        controller.liveReady.emit()
        app.processEvents()
        assert host.window is None
        controller.liveFinished.emit()
        app.processEvents()
        recreated = host.window
        assert recreated is not None
        recreated_selector = recreated.findChild(QObject, "refraHotkeyBehaviorSelector")
        assert recreated_selector is not None
        assert recreated_selector.property("currentIndex") == 2
        assert recreated_selector.property("currentText") == "启动 / 停止并打开 GUI"
    finally:
        host.shutdown()


def test_real_controller_hotkey_toggle_normal_finish_stays_in_tray(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )

    class ProcessStub:
        pid = 4321

        def __init__(self) -> None:
            self.return_code: int | None = None

        def poll(self) -> int | None:
            return self.return_code

        def terminate(self) -> None:
            self.return_code = 1

    process = ProcessStub()
    popen_calls: list[object] = []
    monkeypatch.setattr(
        controller_module,
        "_validate_ocr_device_isolated",
        lambda _device: "gpu:0 · hotkey toggle test",
    )
    monkeypatch.setattr(
        controller_module.subprocess,
        "Popen",
        lambda *_args, **_kwargs: popen_calls.append(process) or process,
    )
    monkeypatch.setattr(
        controller_module,
        "_request_live_graceful_shutdown",
        lambda current: current is process,
    )

    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setHotkeyBehavior(HOTKEY_BEHAVIOR_TOGGLE)
    tray = _TrayRecorder()
    host = QmlWorkbenchHost(
        controller,
        application=app,
        tray_factory=lambda _app: tray,
    )
    try:
        controller.startLive()
        app.processEvents()
        assert controller.runPhase == "running"
        assert host.window is None
        assert tray.visible is True

        host._start_live_from_hotkey()
        assert controller.runPhase == "stopping"
        process.return_code = 0
        controller._check_live_process()
        app.processEvents()

        assert controller.runPhase == "stopped"
        assert host.window is None
        assert tray.visible is True
        assert app.quitOnLastWindowClosed() is False

        process.return_code = None
        host._start_live_from_hotkey()
        app.processEvents()
        assert len(popen_calls) == 2
        assert controller.runPhase == "running"
        assert host.window is None
        assert tray.visible is True
        assert app.quitOnLastWindowClosed() is False
    finally:
        host.shutdown()


def test_host_tray_recalls_workbench_and_running_close_returns_to_tray() -> None:
    controller = _ControllerStub()
    tray = _TrayRecorder()
    app = _application()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)

    assert tray.icon is not None
    assert tray.icon.cacheKey() == app.windowIcon().cacheKey()
    assert host.window is not None
    assert host.window.icon().cacheKey() == app.windowIcon().cacheKey()
    assert app.quitOnLastWindowClosed() is True
    host.show()
    controller.liveReady.emit()
    assert host.window is None
    assert tray.visible is True
    assert app.quitOnLastWindowClosed() is False

    tray.activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)
    recalled_window = host.window
    assert recalled_window is not None
    assert recalled_window.isVisible()

    controller.workbenchHideRequested.emit()
    assert host.window is None
    assert tray.visible is True

    controller.liveFinished.emit()
    restored_window = host.window
    assert restored_window is not None
    assert restored_window.isVisible()
    assert tray.visible is False
    assert app.quitOnLastWindowClosed() is True
    host.shutdown()


def test_application_brand_icon_loads_all_native_sizes() -> None:
    _application()
    icon = host_module._build_refra_icon()

    assert isinstance(icon, QIcon)
    assert not icon.isNull()
    assert {(size.width(), size.height()) for size in icon.availableSizes()} == {
        (16, 16),
        (20, 20),
        (24, 24),
        (32, 32),
        (48, 48),
        (64, 64),
        (128, 128),
        (256, 256),
    }

    from PIL import Image, ImageChops

    assets = Path(host_module.__file__).with_name("assets")
    with Image.open(assets / "refra-prism.ico") as runtime_icon:
        with Image.open(assets / "refra-translator.ico") as executable_icon:
            for size in (16, 32, 48, 256):
                actual = icon.pixmap(size, size).toImage().convertToFormat(
                    QImage.Format.Format_RGBA8888,
                )
                actual_image = Image.frombytes(
                    "RGBA",
                    (actual.width(), actual.height()),
                    bytes(actual.bits()),
                )
                expected_runtime = runtime_icon.ico.getimage((size, size)).convert("RGBA")
                expected_executable = executable_icon.ico.getimage((size, size)).convert("RGBA")

                for background in ((24, 29, 38, 255), (245, 247, 250, 255)):
                    runtime_diff = ImageChops.difference(
                        Image.alpha_composite(
                            Image.new("RGBA", actual_image.size, background),
                            actual_image,
                        ).convert("RGB"),
                        Image.alpha_composite(
                            Image.new("RGBA", expected_runtime.size, background),
                            expected_runtime,
                        ).convert("RGB"),
                    )
                    exe_diff = ImageChops.difference(
                        Image.alpha_composite(
                            Image.new("RGBA", actual_image.size, background),
                            actual_image,
                        ).convert("RGB"),
                        Image.alpha_composite(
                            Image.new("RGBA", expected_executable.size, background),
                            expected_executable,
                        ).convert("RGB"),
                    )
                    assert max(channel[1] for channel in runtime_diff.getextrema()) <= 1
                    assert max(channel[1] for channel in exe_diff.getextrema()) > 16

    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        image = icon.pixmap(size, size).toImage()
        assert not image.isNull()
        corners = (
            (0, 0),
            (size - 1, 0),
            (0, size - 1),
            (size - 1, size - 1),
        )
        assert max(image.pixelColor(x, y).alpha() for x, y in corners) <= 16
        assert max(
            image.pixelColor(x, y).alpha()
            for x in range(size)
            for y in range(size)
        ) == 255


def test_login_tray_start_keeps_native_target_for_second_instance_activation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _ControllerStub()
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)

    host.hide_to_tray()
    assert host.window is None
    assert tray.visible is True
    activation_window = host._activation_window
    assert activation_window is not None
    target_hwnd = int(activation_window.winId())

    class NativeFunction:
        def __init__(self, callback):
            self._callback = callback
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self._callback(*args)

    class Message(ctypes.Structure):
        _fields_ = (
            ("hwnd", ctypes.c_void_p),
            ("message", ctypes.c_uint32),
            ("wParam", ctypes.c_size_t),
            ("lParam", ctypes.c_ssize_t),
            ("time", ctypes.c_uint32),
            ("pt_x", ctypes.c_long),
            ("pt_y", ctypes.c_long),
        )

    posted: list[tuple[int, int]] = []

    class User32:
        def __init__(self) -> None:
            self.FindWindowW = NativeFunction(self._find_window)  # noqa: N802
            self.PostMessageW = NativeFunction(self._post_message)  # noqa: N802
            self.ShowWindow = NativeFunction(lambda *_args: True)  # noqa: N802
            self.SetForegroundWindow = NativeFunction(  # noqa: N802
                lambda *_args: True,
            )

        def _find_window(self, _class_name, title):
            if title == runtime_module.ACTIVATION_WINDOW_TITLE:
                return target_hwnd
            return 0

        def _post_message(self, hwnd, message, _wparam, _lparam):
            posted.append((hwnd, message))
            native_message = Message(hwnd, message, 0, 0, 0, 0, 0)
            assert activation_window.nativeEvent(
                b"windows_generic_MSG",
                ctypes.addressof(native_message),
            ) == (True, 0)
            return True

    monkeypatch.setattr(runtime_module.sys, "platform", "win32")
    user32 = User32()
    monkeypatch.setattr(runtime_module.ctypes, "windll", SimpleNamespace(user32=user32))

    assert runtime_module.activate_existing_window()
    assert posted == [(target_hwnd, runtime_module.ACTIVATION_MESSAGE)]
    assert host.window is not None
    assert host.window.isVisible()
    assert tray.visible is False
    host.shutdown()


def test_second_instance_target_wins_when_main_window_is_also_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _ActivationController()
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)
    controller.liveReady.emit()
    activation_window = host._activation_window
    assert activation_window is not None
    target_hwnd = int(activation_window.winId())
    main_hwnd = target_hwnd + 1

    class NativeFunction:
        def __init__(self, callback):
            self._callback = callback
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self._callback(*args)

    class Message(ctypes.Structure):
        _fields_ = (
            ("hwnd", ctypes.c_void_p),
            ("message", ctypes.c_uint32),
            ("wParam", ctypes.c_size_t),
            ("lParam", ctypes.c_ssize_t),
            ("time", ctypes.c_uint32),
            ("pt_x", ctypes.c_long),
            ("pt_y", ctypes.c_long),
        )

    class User32:
        def __init__(self) -> None:
            self.find_titles: list[str] = []
            self.posted: list[tuple[int, int]] = []
            self.fronted: list[int] = []
            self.FindWindowW = NativeFunction(self._find_window)  # noqa: N802
            self.PostMessageW = NativeFunction(self._post_message)  # noqa: N802
            self.ShowWindow = NativeFunction(self._show_window)  # noqa: N802
            self.SetForegroundWindow = NativeFunction(  # noqa: N802
                self._set_foreground,
            )

        def _find_window(self, _class_name, title):
            self.find_titles.append(title)
            return {
                runtime_module.GUI_WINDOW_TITLE: main_hwnd,
                runtime_module.ACTIVATION_WINDOW_TITLE: target_hwnd,
            }.get(title, 0)

        def _post_message(self, hwnd, message, _wparam, _lparam):
            self.posted.append((hwnd, message))
            native_message = Message(hwnd, message, 0, 0, 0, 0, 0)
            assert activation_window.nativeEvent(
                b"windows_generic_MSG",
                ctypes.addressof(native_message),
            ) == (True, 0)
            return True

        def _show_window(self, hwnd, _command):
            self.fronted.append(hwnd)
            return True

        def _set_foreground(self, hwnd):
            self.fronted.append(hwnd)
            return True

    user32 = User32()
    monkeypatch.setattr(runtime_module.sys, "platform", "win32")
    monkeypatch.setattr(
        runtime_module.ctypes,
        "windll",
        SimpleNamespace(user32=user32),
    )
    try:
        assert runtime_module.activate_existing_window(timeout_seconds=0)
        assert user32.find_titles == [runtime_module.ACTIVATION_WINDOW_TITLE]
        assert user32.posted == [(target_hwnd, runtime_module.ACTIVATION_MESSAGE)]
        assert user32.fronted == []
        assert controller.stop_count == 1
        assert controller.runPhase == "stopping"
        assert host.window is None
    finally:
        host.shutdown()


def test_tray_double_click_restores_running_workbench_without_stopping() -> None:
    controller = _ActivationController()
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)
    try:
        controller.liveReady.emit()
        assert host.window is None

        host._on_tray_activated(QSystemTrayIcon.ActivationReason.DoubleClick)

        assert controller.stop_count == 0
        assert controller.runPhase == "running"
        assert host.window is not None
        assert host.window.isVisible()
        assert tray.visible is False
    finally:
        host.shutdown()


def test_second_instance_open_wins_over_pending_hotkey_toggle_hide() -> None:
    controller = _ActivationController()
    controller.hotkeyBehaviorPreference = HOTKEY_BEHAVIOR_TOGGLE
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)
    try:
        controller.liveReady.emit()
        controller.runPhase = "running"
        host._start_live_from_hotkey()
        assert controller.stop_count == 1
        assert host._pending_hotkey_stop_behavior == HOTKEY_BEHAVIOR_TOGGLE

        host._activate_from_second_instance()
        assert host._activation_restore_pending is True
        assert controller.stop_count == 1

        controller.running = False
        controller.runPhase = "stopped"
        controller.liveFinished.emit()
        assert host.window is not None
        assert host.window.isVisible()
        assert tray.visible is False
        assert host._activation_restore_pending is False
    finally:
        host.shutdown()


@pytest.mark.parametrize("terminal_signal", ("liveFinished", "liveFailed"))
def test_second_instance_waits_for_live_terminal_signal_and_stops_once(
    terminal_signal: str,
) -> None:
    controller = _ActivationController()
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)
    try:
        controller.liveReady.emit()
        assert host.window is None
        assert tray.visible is True

        host._activate_from_second_instance()
        host._activate_from_second_instance()
        assert controller.stop_count == 1
        assert host.window is None
        assert tray.visible is True

        controller.running = False
        getattr(controller, terminal_signal).emit()
        assert host.window is not None
        assert host.window.isVisible()
        assert tray.visible is False
    finally:
        host.shutdown()


def test_second_instance_stop_failure_restores_window_and_reports_error() -> None:
    controller = _ActivationController(stop_result=False)
    tray = _TrayRecorder()
    host, _engine = _host(controller, tray_factory=lambda _app: tray)
    try:
        controller.liveReady.emit()
        assert host.window is None

        host._activate_from_second_instance()

        assert controller.stop_count == 1
        assert controller.running is True
        assert host.window is not None
        assert host.window.isVisible()
        assert tray.visible is False
        assert host._application.quitOnLastWindowClosed() is False
        assert controller.host_errors == [
            (
                "停止实时翻译失败",
                "无法请求实时翻译正常关闭；实时翻译仍在运行，已恢复主窗口。",
            )
        ]
    finally:
        host.shutdown()


def _recall_native_workbench_from_second_launcher(
    initial_state: str,
    tmp_path: Path,
) -> None:
    """Exercise native Qt in a child, without changing the test application's state."""

    app = _application()
    assert app.platformName().lower() == "windows"
    app.setApplicationName(PRODUCT_NAME)
    app.setApplicationDisplayName(PRODUCT_NAME)
    target_title = f"{runtime_module.ACTIVATION_WINDOW_TITLE} test {os.getpid()} {initial_state}"
    mutex_name = f"Local\\{PRODUCT_NAME}.GUI.test.{os.getpid()}.{initial_state}"
    runtime_module.ACTIVATION_WINDOW_TITLE = target_title
    host_module.ACTIVATION_WINDOW_TITLE = target_title
    guard = runtime_module.SingleInstanceGuard(mutex_name)
    controller = _ActivationController() if initial_state == "running" else _ControllerStub()
    tray = _TrayRecorder()
    host = None
    process = None

    def wait_for_launcher_exit(timeout_seconds: float) -> bool:
        assert process is not None
        deadline = time.monotonic() + timeout_seconds
        while process.poll() is None and time.monotonic() < deadline:
            app.processEvents()
            QTest.qWait(1)
        return process.poll() is not None

    try:
        assert guard.acquire()
        host, _engine = _host(controller, tray_factory=lambda _app: tray)
        host.show()
        if initial_state == "running":
            controller.liveReady.emit()
        elif initial_state == "tray":
            host.hide_to_tray()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        child_script = """
import sys
from game_screen_translator import gui_entry
from game_screen_translator.gui import runtime
runtime.ACTIVATION_WINDOW_TITLE = sys.argv[1]
gui_entry.SingleInstanceGuard = lambda: runtime.SingleInstanceGuard(sys.argv[2])
gui_entry._show_failure = lambda message: print(message, flush=True)
def unexpected_worker(*args, **kwargs):
    raise AssertionError("second launcher must not start another worker")
gui_entry._run_owned = unexpected_worker
raise SystemExit(gui_entry.run())
"""
        process = subprocess.Popen(
            [sys.executable, "-s", "-X", "utf8", "-c", child_script, target_title, mutex_name],
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        # Python/Qt startup is outside the production activation lookup's
        # budget. Keep delivering native activation events until child exit.
        assert wait_for_launcher_exit(15.0), (
            f"Second launcher did not exit within 15 seconds: "
            f"initial_state={initial_state}, pid={process.pid}"
        )
        output, _ = process.communicate(timeout=1.0)
        assert process.returncode == 0, output
        app.processEvents()
        if initial_state == "running":
            assert controller.stop_count == 1
            assert controller.runPhase == "stopping"
            assert host.window is None
            controller.running = False
            controller.runPhase = "stopped"
            controller.liveFinished.emit()
        else:
            assert controller.stop_count == 0
        assert host.window is not None
        assert host.window.isVisible()
        assert tray.visible is False
    finally:
        try:
            if process is not None and process.poll() is None:
                process.terminate()
                if not wait_for_launcher_exit(2.0):
                    process.kill()
                    assert wait_for_launcher_exit(2.0), (
                        f"Second launcher did not exit after kill: "
                        f"initial_state={initial_state}, pid={process.pid}"
                    )
        finally:
            if host is not None:
                host.shutdown()
            guard.release()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()



@pytest.mark.skipif(os.name != "nt", reason="requires native Windows Qt windows")
@pytest.mark.parametrize("initial_state", ("visible", "tray", "running"))
def test_second_launcher_recalls_native_workbench_with_application_display_name(
    initial_state: str,
    tmp_path: Path,
) -> None:
    environment = os.environ.copy()
    environment.update(
        QT_QPA_PLATFORM="windows",
        QT_PLUGIN_PATH="",
        QT_QPA_PLATFORM_PLUGIN_PATH="",
        QT_QUICK_BACKEND="software",
    )
    child_script = """
import runpy
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).resolve().parents[1]))
tests = runpy.run_module("test_qml_workbench.test_lifecycle_hotkeys")
tests["_recall_native_workbench_from_second_launcher"](sys.argv[2], Path(sys.argv[3]))
"""
    result = subprocess.run(
        [sys.executable, "-s", "-X", "utf8", "-c", child_script,
         str(Path(__file__).resolve()), initial_state, str(tmp_path)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=40.0,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(
    os.name != "nt",
    reason="requires the native Windows Qt message dispatcher",
)
def test_activation_message_is_dispatched_once_by_real_windows_qt() -> None:
    app = _application()
    if app.platformName().lower() != "windows":
        pytest.skip("requires the native Windows Qt message dispatcher")
    callbacks: list[bool] = []
    activation_window = host_module._ActivationWindow(
        lambda: callbacks.append(True),
    )
    try:
        app.processEvents()
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        post_message = user32.PostMessageW
        post_message.argtypes = (
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_void_p,
        )
        post_message.restype = ctypes.c_bool
        assert post_message(
            ctypes.c_void_p(int(activation_window.winId())),
            runtime_module.ACTIVATION_MESSAGE,
            0,
            0,
        )
        deadline = time.monotonic() + 2.0
        while not callbacks and time.monotonic() < deadline:
            app.processEvents()
        app.processEvents()
        assert callbacks == [True]
    finally:
        activation_window.close()
        activation_window.deleteLater()
        app.processEvents()


@pytest.mark.skipif(
    os.name != "nt",
    reason="requires the native Windows Qt message dispatcher",
)
def test_hotkey_message_is_dispatched_once_by_real_windows_qt() -> None:
    app = _application()
    if app.platformName().lower() != "windows":
        pytest.skip("requires the native Windows Qt message dispatcher")
    callbacks: list[bool] = []
    hotkey = runtime_module.WindowsGlobalHotkey(
        app,
        lambda: callbacks.append(True),
        lambda _message: None,
    )
    hotkey._registered = True
    app.installNativeEventFilter(hotkey)
    hotkey._native_filter_installed = True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_thread_id = kernel32.GetCurrentThreadId
        get_thread_id.argtypes = ()
        get_thread_id.restype = ctypes.c_uint32
        post_thread_message = ctypes.WinDLL(
            "user32",
            use_last_error=True,
        ).PostThreadMessageW
        post_thread_message.argtypes = (
            ctypes.c_uint32,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_void_p,
        )
        post_thread_message.restype = ctypes.c_bool
        assert post_thread_message(
            get_thread_id(),
            runtime_module._WM_HOTKEY,
            hotkey._hotkey_id,
            0,
        )
        deadline = time.monotonic() + 2.0
        while not callbacks and time.monotonic() < deadline:
            app.processEvents()
        app.processEvents()
        assert callbacks == [True]
    finally:
        hotkey._registered = False
        hotkey.unregister()


def test_real_workbench_close_while_running_hides_to_tray(tmp_path: Path) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller._live_process = SimpleNamespace(poll=lambda: None)
    tray = _TrayRecorder()
    host = QmlWorkbenchHost(
        controller,
        application=app,
        tray_factory=lambda _app: tray,
    )
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    assert window.isVisible()

    window.close()
    app.processEvents()

    assert host.window is None
    assert controller.running is True
    assert tray.visible is True
    host.shutdown()


def test_real_workbench_close_while_stopped_keeps_normal_exit_path(
    tmp_path: Path,
) -> None:
    app = _application()
    app.setQuitOnLastWindowClosed(False)
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    tray = _TrayRecorder()
    host = QmlWorkbenchHost(
        controller,
        application=app,
        tray_factory=lambda _app: tray,
    )
    assert app.quitOnLastWindowClosed() is True
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    assert window.isVisible()
    assert controller.running is False

    window.close()
    app.processEvents()

    # The QML onClosing handler accepts a non-running close, so Qt hides the
    # real window and follows its normal last-window quit path.  No tray
    # fallback or host disposal is involved in this branch.
    assert window.isVisible() is False
    assert host.window is window
    assert tray.visible is False
    host.shutdown()


def test_host_applies_theme_once_per_change_and_again_for_rebuilt_window() -> None:
    controller = _ControllerStub()
    applications_and_windows: list[tuple[object, QQuickWindow, str, str]] = []

    def apply_theme(application, window, preference, effective_theme) -> None:
        applications_and_windows.append(
            (application, window, preference, effective_theme)
        )

    host, first_engine = _host(controller, theme_applier=apply_theme)

    assert applications_and_windows == [
        (_application(), first_engine.root, "dark", "dark")
    ]
    host.show()
    QCoreApplication.processEvents()
    assert applications_and_windows[-1] == (
        _application(),
        first_engine.root,
        "dark",
        "dark",
    )
    assert len(applications_and_windows) == 2
    controller.stateChanged.emit()
    assert len(applications_and_windows) == 2

    controller.themePreference = "light"
    controller.effectiveTheme = "light"
    controller.stateChanged.emit()
    assert applications_and_windows[-1][1:] == (
        first_engine.root,
        "light",
        "light",
    )
    controller.stateChanged.emit()
    assert len(applications_and_windows) == 3

    controller.liveReady.emit()
    controller.liveFinished.emit()
    QCoreApplication.processEvents()
    rebuilt_window = host.window
    assert rebuilt_window is not None
    assert rebuilt_window is not first_engine.root
    assert applications_and_windows[-1][1:] == (
        rebuilt_window,
        "light",
        "light",
    )
    # The rebuilt window is themed once on creation and once after Qt shows it.
    assert len(applications_and_windows) == 5

    controller.themePreference = "system"
    controller.effectiveTheme = "dark"
    controller.stateChanged.emit()
    assert applications_and_windows[-1][1:] == (
        rebuilt_window,
        "system",
        "dark",
    )
    assert len(applications_and_windows) == 6
    controller.effectiveTheme = "light"
    controller.stateChanged.emit()
    assert applications_and_windows[-1][1:] == (
        rebuilt_window,
        "system",
        "light",
    )
    assert len(applications_and_windows) == 7
    host.shutdown()


def test_window_theme_helper_sets_qt_scheme_and_optional_windows_dwm() -> None:
    class StyleHintsRecorder:
        def __init__(self) -> None:
            self.schemes: list[Qt.ColorScheme] = []

        def setColorScheme(self, scheme: Qt.ColorScheme) -> None:  # noqa: N802
            self.schemes.append(scheme)

    class ApplicationRecorder:
        def __init__(self) -> None:
            self.hints = StyleHintsRecorder()

        def styleHints(self):  # noqa: N802
            return self.hints

    class WindowRecorder:
        def winId(self) -> int:  # noqa: N802
            return 731

    application = ApplicationRecorder()
    window = WindowRecorder()
    dwm_calls: list[tuple[int, bool]] = []

    host_module._apply_workbench_window_theme(
        application,
        window,
        "dark",
        "dark",
        platform_name="win32",
        dwm_setter=lambda window_id, dark: dwm_calls.append((window_id, dark)),
    )
    host_module._apply_workbench_window_theme(
        application,
        window,
        "light",
        "light",
        platform_name="win32",
        dwm_setter=lambda window_id, dark: dwm_calls.append((window_id, dark)),
    )
    host_module._apply_workbench_window_theme(
        application,
        window,
        "system",
        "dark",
        platform_name="win32",
        dwm_setter=lambda window_id, dark: dwm_calls.append((window_id, dark)),
    )
    host_module._apply_workbench_window_theme(
        application,
        window,
        "dark",
        "dark",
        platform_name="linux",
        dwm_setter=lambda window_id, dark: dwm_calls.append((window_id, dark)),
    )

    assert application.hints.schemes == [
        Qt.ColorScheme.Dark,
        Qt.ColorScheme.Light,
        Qt.ColorScheme.Unknown,
        Qt.ColorScheme.Dark,
    ]
    assert dwm_calls == [(731, True), (731, False), (731, True)]


def test_native_titlebar_colors_follow_prism_and_dohna_qml_themes(tmp_path: Path) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("dark")
    calls: list[tuple[int, str]] = []

    def apply_theme(application, window, preference, effective_theme) -> None:
        host_module._apply_workbench_window_theme(
            application,
            window,
            preference,
            effective_theme,
            platform_name="win32",
            dwm_setter=lambda _window_id, _dark: None,
            dwm_color_setter=lambda _window_id, attribute, color: calls.append(
                (attribute, color.name())
            ),
        )

    host = QmlWorkbenchHost(controller, application=app, theme_applier=apply_theme)
    try:
        window = host.window
        assert window is not None
        assert calls[-2:] == [(35, "#05183f"), (36, "#f1f7ff")]

        controller.setTheme("light")
        assert calls[-2:] == [(35, "#ffffff"), (36, "#101a32")]

        controller.setSkin(SKIN_DOHNA)
        assert calls[-2:] == [(35, "#f7f3e8"), (36, "#17151e")]

        controller.setSkin(SKIN_PRISM)
        assert calls[-2:] == [(35, "#ffffff"), (36, "#101a32")]
    finally:
        host.shutdown()


def test_windows_dwm_adapter_uses_documented_attribute_and_bool_size(
    monkeypatch,
) -> None:
    calls: list[tuple[object, int, object, int]] = []

    class SetterRecorder:
        argtypes = None
        restype = None

        def __call__(self, *args) -> int:
            calls.append(args)
            return 0

    setter = SetterRecorder()
    fake_windll = type(
        "WindllRecorder",
        (),
        {"dwmapi": type("DwmApiRecorder", (), {"DwmSetWindowAttribute": setter})()},
    )()
    monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)

    host_module._set_windows_immersive_dark_mode(731, True)

    assert len(calls) == 1
    hwnd, attribute, value_pointer, value_size = calls[0]
    assert hwnd.value == 731
    assert attribute == 20
    assert ctypes.cast(value_pointer, ctypes.POINTER(ctypes.c_int)).contents.value == 1
    assert value_size == ctypes.sizeof(ctypes.c_int)


def test_windows_caption_color_adapter_passes_dwm_colorref(monkeypatch) -> None:
    calls: list[tuple[object, int, object, int]] = []

    class SetterRecorder:
        argtypes = None
        restype = None

        def __call__(self, *args) -> int:
            calls.append(args)
            return 0

    setter = SetterRecorder()
    fake_windll = type(
        "WindllRecorder",
        (),
        {"dwmapi": type("DwmApiRecorder", (), {"DwmSetWindowAttribute": setter})()},
    )()
    monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)

    host_module._set_windows_caption_color(731, 35, QColor("#05183f"))

    assert len(calls) == 1
    hwnd, attribute, value_pointer, value_size = calls[0]
    assert hwnd.value == 731
    assert attribute == 35
    assert ctypes.cast(value_pointer, ctypes.POINTER(ctypes.c_uint)).contents.value == 0x3F1805
    assert value_size == ctypes.sizeof(ctypes.c_uint)


def test_window_theme_helper_safely_ignores_platform_failures() -> None:
    class FailingStyleHints:
        def setColorScheme(self, _scheme) -> None:  # noqa: N802
            raise RuntimeError("unsupported color scheme")

    class ApplicationRecorder:
        def styleHints(self):  # noqa: N802
            return FailingStyleHints()

    class WindowRecorder:
        def winId(self) -> int:  # noqa: N802
            return 731

    def fail_dwm(_window_id: int, _dark: bool) -> None:
        raise OSError("DWM unavailable")

    host_module._apply_workbench_window_theme(
        ApplicationRecorder(),
        WindowRecorder(),
        "dark",
        "dark",
        platform_name="win32",
        dwm_setter=fail_dwm,
    )


def test_host_loads_a_real_quick_window(tmp_path: Path) -> None:
    qml_path = tmp_path / "Main.qml"
    qml_path.write_text(
        "import QtQuick\nWindow { visible: false; width: 320; height: 200 }\n",
        encoding="utf-8",
    )
    controller = _ControllerStub()
    host = QmlWorkbenchHost(
        controller,
        application=_application(),
        qml_path=qml_path,
    )

    assert isinstance(host.window, QQuickWindow)
    assert host.engine is not None
    assert host.engine.rootContext().contextProperty("workbench") is controller
    host.window.close()


def test_real_workbench_loads_exactly_seven_pages_without_qml_warnings(
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    qml_warnings: list[str] = []

    def create_engine(parent: QObject) -> QQmlApplicationEngine:
        engine = QQmlApplicationEngine(parent)
        engine.warnings.connect(
            lambda errors: qml_warnings.extend(error.toString() for error in errors)
        )
        return engine

    host = QmlWorkbenchHost(
        controller,
        application=app,
        engine_factory=create_engine,
    )
    page_names = (
        "homePage",
        "capturePage",
        "ocrPage",
        "translationPage",
        "overlayPage",
        "cachePage",
        "settingsPage",
    )

    window = host.window
    initial_engine = host.engine
    assert window is not None
    assert initial_engine is not None
    engine_destroyed: list[bool] = []
    initial_engine.destroyed.connect(lambda: engine_destroyed.append(True))
    assert window.objectName() == "prismWorkbenchWindow"
    assert window.minimumWidth() == 980
    assert window.minimumHeight() == 700
    assert window.property("animationsRunning") is False
    assert (
        QQuickWindow.textRenderType()
        == QQuickWindow.TextRenderType.CurveTextRendering
    )
    assert all(window.findChild(QObject, name) is not None for name in page_names)

    page_stack = window.findChild(QObject, "pageStack")
    assert page_stack is not None
    for index, page in enumerate(
        ("HOME", "CAPTURE", "OCR", "TRANSLATION", "OVERLAY", "CACHE", "SETTINGS")
    ):
        controller.setPage(page)
        app.processEvents()
        assert page_stack.property("currentIndex") == index

    external_settings = window.findChild(QObject, "externalSettings")
    builtin_settings = window.findChild(QObject, "builtinSettings")
    dynamic_schedule = window.findChild(QObject, "dynamicRoiSchedule")
    full_frame_schedule = window.findChild(QObject, "fullFrameSchedule")
    merge_toggle = window.findChild(QObject, "textMergeToggle")
    prompt_editor = window.findChild(QObject, "profilePromptEditor")
    assert all(
        item is not None
        for item in (
            external_settings,
            builtin_settings,
            dynamic_schedule,
            full_frame_schedule,
            merge_toggle,
            prompt_editor,
        )
    )
    controller.setPage("TRANSLATION")
    app.processEvents()
    assert external_settings.property("visible") is True
    assert builtin_settings.property("visible") is False
    controller.setBackend("builtin")
    app.processEvents()
    assert external_settings.property("visible") is False
    assert builtin_settings.property("visible") is True
    controller.setPage("SETTINGS")
    controller.setDynamicRoiEnabled(True)
    app.processEvents()
    assert dynamic_schedule.property("visible") is True
    assert full_frame_schedule.property("visible") is False
    controller.setDynamicRoiEnabled(False)
    app.processEvents()
    assert dynamic_schedule.property("visible") is False
    assert full_frame_schedule.property("visible") is True
    controller.setPage("OCR")
    controller.setDetectionQualityIndex(0)
    app.processEvents()
    assert merge_toggle.property("enabled") is False
    controller.setPage("TRANSLATION")
    app.processEvents()
    assert prompt_editor.property("enabled") is True

    host.show()
    app.processEvents()
    assert window.property("animationsRunning") is True
    controller.setReducedMotion(True)
    app.processEvents()
    assert window.property("animationsRunning") is False
    controller.liveReady.emit()
    app.processEvents()
    assert host.window is None
    assert host.engine is None
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert engine_destroyed == [True]
    controller.liveFinished.emit()
    app.processEvents()
    rebuilt_window = host.window
    assert rebuilt_window is not None
    assert rebuilt_window is not window
    rebuilt_stack = rebuilt_window.findChild(QObject, "pageStack")
    assert rebuilt_stack is not None
    assert rebuilt_stack.property("currentIndex") == 3
    assert qml_warnings == []
    host.shutdown()


def test_host_uses_light_native_hint_for_dohna_without_changing_saved_theme() -> None:
    controller = _ControllerStub()
    applications_and_windows: list[tuple[object, QQuickWindow, str, str]] = []

    def apply_theme(application, window, preference, effective_theme) -> None:
        applications_and_windows.append(
            (application, window, preference, effective_theme)
        )

    host, _engine = _host(controller, theme_applier=apply_theme)
    controller.skinPreference = SKIN_DOHNA
    controller.themePreference = "dark"
    controller.effectiveTheme = "light"
    controller.stateChanged.emit()
    assert applications_and_windows[-1][2:] == ("light", "light")
    assert controller.themePreference == "dark"

    controller.skinPreference = SKIN_PRISM
    controller.stateChanged.emit()
    assert applications_and_windows[-1][2:] == ("dark", "light")
    host.shutdown()


def test_workbench_registers_impact_from_windows_font_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    font = tmp_path / "Fonts" / "impact.ttf"
    font.parent.mkdir()
    font.touch()
    monkeypatch.setenv("WINDIR", str(tmp_path))
    monkeypatch.setattr(host_module, "_SYSTEM_DISPLAY_FONTS_CHECKED", False)
    monkeypatch.setattr(host_module, "_REGISTERED_DISPLAY_FONT_IDS", [])
    registered: list[Path] = []

    def add_font(path: str) -> int:
        registered.append(Path(path))
        return 19

    monkeypatch.setattr(host_module.QFontDatabase, "addApplicationFont", add_font)
    with monkeypatch.context() as platform_override:
        platform_override.setattr(host_module.sys, "platform", "win32")
        host_module._register_optional_system_display_fonts()
    assert registered == [font]
    assert host_module._REGISTERED_DISPLAY_FONT_IDS == [19]


@pytest.mark.parametrize("font_state", ["missing", "registration-fails"])
def test_workbench_starts_when_optional_system_display_font_is_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    font_state: str,
) -> None:
    app = _application()
    font_directory = tmp_path / "Fonts"
    font_directory.mkdir()
    monkeypatch.setenv("WINDIR", str(tmp_path))
    monkeypatch.setattr(host_module, "_SYSTEM_DISPLAY_FONTS_CHECKED", False)
    monkeypatch.setattr(host_module, "_REGISTERED_DISPLAY_FONT_IDS", [])

    if font_state == "registration-fails":
        for filename in (
            "ARIALN.TTF",
            "ARIALNB.TTF",
            "ARIALNI.TTF",
            "ARIALNBI.TTF",
            "ARIBLK.TTF",
            "impact.ttf",
        ):
            (font_directory / filename).touch()

        def fail_registration(_path: str) -> int:
            raise RuntimeError("font unavailable")

        monkeypatch.setattr(
            host_module.QFontDatabase,
            "addApplicationFont",
            fail_registration,
        )

    with monkeypatch.context() as platform_override:
        platform_override.setattr(host_module.sys, "platform", "win32")
        host_module._register_optional_system_display_fonts()
    assert host_module._SYSTEM_DISPLAY_FONTS_CHECKED is True
    assert host_module._REGISTERED_DISPLAY_FONT_IDS == []

    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "font-fallback",
        display_name="字体回退启动测试",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setTheme("dark")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        app.processEvents()
        assert host.window is not None
        dark_home = _find_quick_item(host.window, "refraDarkHome")
        assert dark_home is not None and dark_home.isVisible()
    finally:
        host.shutdown()


def test_region_selector_recovers_from_invalid_monitor_and_live_start() -> None:
    controller = _ControllerStub()
    selectors: list[_SelectorStub] = []

    def make_selector(_screen) -> _SelectorStub:
        selector = _SelectorStub()
        selectors.append(selector)
        return selector

    host, engine = _host(controller, selector_factory=make_selector)
    host.show()
    first_window = host.window
    assert first_window is not None
    assert first_window.isPersistentGraphics() is False
    assert first_window.isPersistentSceneGraph() is False

    controller.regionSelectionRequested.emit(len(_application().screens()) + 1)
    assert controller.cancel_count == 1
    assert first_window.isVisible()
    assert first_window.isPersistentGraphics() is False
    assert first_window.isPersistentSceneGraph() is False

    controller.regionSelectionRequested.emit(0)
    assert not first_window.isVisible()
    assert first_window.isPersistentGraphics() is True
    assert first_window.isPersistentSceneGraph() is True
    assert selectors[-1].opened is True
    controller.liveReady.emit()
    assert first_window.isPersistentGraphics() is False
    assert first_window.isPersistentSceneGraph() is False
    selectors[-1].finished.emit(int(QDialog.DialogCode.Rejected))
    assert controller.cancel_count == 2
    assert host.window is None
    assert engine.root.release_count == 1
    controller.liveFailed.emit()
    restored_window = host.window
    assert restored_window is not None
    assert restored_window.isVisible()

    restored_window.close()


def test_region_selector_construction_failure_is_reported_without_escaping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    controller = _ControllerStub()

    def fail_selector(_screen):
        raise RuntimeError("selector unavailable")

    host, _engine = _host(controller, selector_factory=fail_selector)
    host.show()

    controller.regionSelectionRequested.emit(0)

    window = host.window
    assert window is not None
    assert window.isVisible() is True
    assert window.isPersistentGraphics() is False
    assert window.isPersistentSceneGraph() is False
    assert controller.cancel_count == 1
    assert controller.host_errors == [
        ("无法打开区域选择器", "selector unavailable")
    ]
    host.shutdown()


def test_about_to_quit_uses_shutdown_without_stopping_live() -> None:
    controller = _ControllerStub()
    application = _ApplicationRecorder()
    host, _engine = _host(controller, application=application)

    application.aboutToQuit.emit()
    host.shutdown()

    assert controller.shutdown_count == 1
    assert controller.stop_count == 0
    assert host.window is None


def test_real_host_and_controller_rebuild_workbench_after_live_exit(
    monkeypatch,
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )

    class ProcessStub:
        pid = 4321

        def __init__(self) -> None:
            self.return_code: int | None = None
            self.poll_count = 0

        def poll(self) -> int | None:
            self.poll_count += 1
            return self.return_code

        def terminate(self) -> None:
            self.return_code = 0

    process = ProcessStub()
    monkeypatch.setattr(
        controller_module,
        "_validate_ocr_device_isolated",
        lambda _device: "gpu:0 · integration test",
    )
    monkeypatch.setattr(
        controller_module.subprocess,
        "Popen",
        lambda *_args, **_kwargs: process,
    )

    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    host = QmlWorkbenchHost(controller, application=app)
    controller.setPage("TRANSLATION")
    host.show()
    first_window = host.window
    assert first_window is not None

    translation_page = first_window.findChild(QObject, "translationPage")
    glossary_editor = first_window.findChild(QObject, "glossaryEditor")
    assert translation_page is not None
    assert glossary_editor is not None
    first_window.setProperty("translationSideMode", "glossary")
    app.processEvents()
    add_row_button = glossary_editor.findChild(QObject, "addPairRowButton")
    assert add_row_button is not None
    click_position = add_row_button.mapToScene(
        QPointF(
            add_row_button.property("width") / 2,
            add_row_button.property("height") / 2,
        )
    ).toPoint()
    QTest.mouseClick(
        first_window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        click_position,
    )
    app.processEvents()
    assert glossary_editor.property("entryCount") == 1
    assert glossary_editor.property("dirty") is True
    assert controller.glossaryEntries == [{"source": "", "target": ""}]
    assert controller.glossaryDirty is True
    first_window.update()
    QTest.qWait(20)
    app.processEvents()
    source_field = _find_quick_item(first_window, "pairSourceField-0")
    target_field = _find_quick_item(first_window, "pairTargetField-0")
    assert source_field is not None
    assert target_field is not None
    source_field.forceActiveFocus()
    _key_clicks(first_window, "unsaved source")
    target_field.forceActiveFocus()
    _key_clicks(first_window, "unsaved target")
    app.processEvents()
    assert controller.glossaryEntries == [
        {"source": "unsaved source", "target": "unsaved target"}
    ]
    controller.setPage("OCR")

    controller.startLive()
    app.processEvents()

    assert controller.runPhase == "running"
    assert controller._live_monitor.isActive() is True
    assert host.window is None
    assert host.engine is None
    polls_while_hidden = process.poll_count
    controller._check_live_process()
    assert process.poll_count > polls_while_hidden
    assert controller._live_monitor.isActive() is True

    process.return_code = 0
    controller._check_live_process()
    app.processEvents()

    restored_window = host.window
    assert restored_window is not None
    assert restored_window is not first_window
    assert restored_window.isVisible() is True
    restored_stack = restored_window.findChild(QObject, "pageStack")
    assert restored_stack is not None
    assert restored_stack.property("currentIndex") == 2
    restored_editor = restored_window.findChild(QObject, "glossaryEditor")
    assert restored_editor is not None
    assert restored_editor.property("entryCount") == 1
    assert restored_editor.property("dirty") is True
    restored_source = _find_quick_item(restored_window, "pairSourceField-0")
    restored_target = _find_quick_item(restored_window, "pairTargetField-0")
    assert restored_source is not None
    assert restored_target is not None
    assert restored_source.property("text") == "unsaved source"
    assert restored_target.property("text") == "unsaved target"
    assert controller.glossaryDirty is True
    assert controller._live_monitor.isActive() is False
    assert controller.runPhase == "stopped"

    process.return_code = None
    controller.startLive()
    app.processEvents()
    assert host.window is None
    process.return_code = 7
    controller._check_live_process()
    app.processEvents()

    failed_window = host.window
    assert failed_window is not None
    error_dialog = failed_window.findChild(QObject, "errorDialog")
    assert error_dialog is not None
    assert error_dialog.property("visible") is True
    assert controller.runPhase == "failed"
    failed_editor = failed_window.findChild(QObject, "glossaryEditor")
    assert failed_editor is not None
    assert failed_editor.property("entryCount") == 1
    assert failed_editor.property("dirty") is True
    host.shutdown()


def test_run_keeps_config_duration_and_probe_compatibility(
    monkeypatch,
    tmp_path: Path,
) -> None:
    calls = {}

    class ApplicationStub:
        @staticmethod
        def instance():
            return None

        def __init__(self, arguments) -> None:
            calls["arguments"] = arguments

        def setApplicationName(self, value: str) -> None:  # noqa: N802
            calls["application_name"] = value

        def setApplicationDisplayName(self, value: str) -> None:  # noqa: N802
            calls["display_name"] = value

        def platformName(self) -> str:  # noqa: N802
            return "test"

        def primaryScreen(self):  # noqa: N802
            return None

        def quit(self) -> None:
            calls["quit"] = True

        def exec(self) -> int:
            return 17

    class ControllerStub:
        def __init__(self, config_path: Path, *, probe_ocr_devices: bool) -> None:
            calls["controller"] = (config_path, probe_ocr_devices)

        def shutdown(self) -> None:
            calls["controller_shutdown"] = calls.get("controller_shutdown", 0) + 1

    class HostStub:
        def __init__(self, controller, *, application, dohna_home) -> None:
            assert dohna_home == "normal"
            calls["host"] = (controller, application)
            self.window = object()

        def show(self) -> None:
            calls["shown"] = True

        def shutdown(self) -> None:
            calls["host_shutdown"] = True

    class TimerStub:
        @staticmethod
        def singleShot(milliseconds: int, callback) -> None:  # noqa: N802
            calls.setdefault("timers", []).append((milliseconds, callback))

    monkeypatch.setattr(host_module, "QApplication", ApplicationStub)
    monkeypatch.setattr(host_module, "WorkbenchController", ControllerStub)
    monkeypatch.setattr(host_module, "QmlWorkbenchHost", HostStub)
    monkeypatch.setattr(host_module, "QTimer", TimerStub)

    config_path = tmp_path / "config.toml"
    assert host_module.run(
        config_path,
        duration_seconds=0.25,
        probe_ocr_devices=False,
    ) == 17

    assert calls["controller"] == (config_path, False)
    assert [milliseconds for milliseconds, _callback in calls["timers"]] == [0, 250]
    assert calls["shown"] is True
    assert calls["host_shutdown"] is True
