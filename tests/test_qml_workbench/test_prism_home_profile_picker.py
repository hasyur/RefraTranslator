from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from PySide6.QtCore import QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QSignalSpy, QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.profiles import create_game_profile

from ._support import _application, _find_quick_item, _write_config


@pytest.fixture
def picker_window(tmp_path: Path):
    app = _application()
    QQuickStyle.setStyle("Basic")
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    config = load_config(config_path)
    prism_dir = (
        Path(__file__).resolve().parents[2]
        / "src/game_screen_translator/gui/qml/skins/prism"
    )
    engine = QQmlApplicationEngine()
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    engine.rootContext().setContextProperty("testWorkbench", controller)

    def add(profile_id: str, name: str) -> None:
        create_game_profile(config_path, config, profile_id, display_name=name)

    def show(*, dark: bool = True, narrow: bool = False):
        controller.refreshProfiles()
        engine.loadData(
            b"""
            import QtQuick
            import QtQuick.Controls
            import "." as Prism
            import "./components" as Components

            ApplicationWindow {
                id: window
                property bool darkTheme: true
                property int outsideClicks: 0
                width: 560
                height: 420
                color: darkTheme ? "#07132e" : "#f7f9fc"
                visible: true
                Button {
                    width: 70
                    height: 32
                    x: 6
                    y: 6
                    text: "Outside"
                    onClicked: window.outsideClicks += 1
                }
                Components.PrismHomeProfilePicker {
                    controller: testWorkbench
                    theme: Prism.PrismTheme { dark: darkTheme }
                    anchors.right: parent.right
                    anchors.rightMargin: 14
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 20
                    width: Math.min(implicitWidth, parent.width - 30)
                    scaleFactor: parent.width > 300 ? 1 : 0.66
                }
            }
            """,
            QUrl.fromLocalFile(str(prism_dir / "PickerHarness.qml")),
        )
        assert engine.rootObjects(), "Could not load the Prism profile picker"
        window = engine.rootObjects()[0]
        window.setProperty("darkTheme", dark)
        if narrow:
            window.resize(248, 228)
        window.requestActivate()
        app.processEvents()
        return window

    yield controller, show, add

    for window in engine.rootObjects():
        window.close()


def _item(window: QQuickWindow, name: str) -> QQuickItem:
    item = _find_quick_item(window, name)
    assert item is not None, name
    return item


def _click(window: QQuickWindow, item: QQuickItem) -> None:
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point)
    _application().processEvents()


def _popup(trigger: QQuickItem) -> QObject:
    popup = trigger.findChild(QObject, "prismHomeProfilePopup")
    assert popup is not None
    return popup


def test_profile_picker_refreshes_selects_and_requests_exact_deletion(picker_window) -> None:
    controller, show, add = picker_window
    add("a", "Alpha")
    add("c", "Charlie")
    window = show()
    trigger = _item(window, "prismHomeProfileButton")
    popup = _popup(trigger)
    deleted = QSignalSpy(trigger.deleteRequested)
    add("b", "Bravo")
    assert controller.profileNames == ["Alpha", "Charlie"]

    _click(window, trigger)
    assert popup.property("opened")
    assert controller.profileNames == ["Alpha", "Bravo", "Charlie"]
    alpha = _item(window, "prismHomeChooseProfile_0")
    assert alpha.property("selected") is True
    changes = QSignalSpy(controller.profilesChanged)
    _click(window, alpha)
    assert not popup.property("opened")
    assert changes.count() == 0
    assert trigger.hasActiveFocus()

    add("d", "Delta")
    _click(window, trigger)
    assert controller.profileNames == ["Alpha", "Bravo", "Charlie", "Delta"]
    _click(window, _item(window, "prismHomeChooseProfile_1"))
    assert controller.currentProfileId == "b"
    assert not popup.property("opened")

    _click(window, trigger)
    controller._live_process = SimpleNamespace(poll=lambda: None)
    controller.stateChanged.emit()
    assert not _item(window, "prismHomeDeleteProfile_0").isEnabled()
    controller._live_process = SimpleNamespace(poll=lambda: 0)
    controller._live_stop_requested = True
    controller.stateChanged.emit()
    assert not _item(window, "prismHomeDeleteProfile_0").isEnabled()
    controller._live_process = None
    controller._live_stop_requested = False
    controller.stateChanged.emit()

    _click(window, _item(window, "prismHomeDeleteProfile_0"))
    assert not popup.property("opened")
    assert deleted.count() == 1
    assert deleted.at(0) == ["a", "Alpha"]
    assert controller.currentProfileId == "b"
    assert controller.profileIds == ["a", "b", "c", "d"]


def test_empty_profile_picker_keyboard_and_outside_dismissal(picker_window) -> None:
    _, show, _ = picker_window
    window = show()
    trigger = _item(window, "prismHomeProfileButton")
    popup = _popup(trigger)
    created = QSignalSpy(trigger.createRequested)

    trigger.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert popup.property("opened")
    assert _item(window, "prismHomeAddProfileButton").hasActiveFocus()
    assert _item(window, "prismHomeProfileList").property("count") == 0
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert created.count() == 1
    assert not popup.property("opened")
    assert trigger.hasActiveFocus()

    QTest.keyClick(window, Qt.Key.Key_Down)
    assert popup.property("opened")
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert not popup.property("opened")
    assert trigger.hasActiveFocus()

    _click(window, trigger)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=QPoint(40, 22))
    assert not popup.property("opened")
    assert window.property("outsideClicks") == 0


@pytest.mark.parametrize("dark", [True, False])
def test_narrow_profile_picker_bounds_long_names_and_scrolls_on_keys(
    picker_window, dark: bool,
) -> None:
    controller, show, add = picker_window
    for index in range(7):
        add(f"profile-{index}", f"{index} " + ("非常长的配置\n" * 12 if index == 0 else "游戏"))
    window = show(dark=dark, narrow=True)
    trigger = _item(window, "prismHomeProfileButton")
    name = _item(window, "prismHomeProfileName")
    assert "\n" not in name.property("text")
    assert name.height() <= trigger.height()
    assert name.property("clip") is True
    assert name.property("color") == QColor("#ffffff" if dark else "#101a32")

    trigger.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Return)
    profile_list = _item(window, "prismHomeProfileList")
    footer = _item(window, "prismHomeAddProfileButton")
    assert profile_list.height() < 7 * 42
    assert profile_list.mapToScene(QPointF(0, 0)).y() >= 0
    footer_rect = footer.mapRectToScene(footer.boundingRect())
    assert footer_rect.left() >= 0
    assert footer_rect.right() <= window.width()
    assert footer_rect.bottom() <= window.height()
    assert _item(window, "prismHomeChooseProfile_0").hasActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Tab)
    assert _item(window, "prismHomeDeleteProfile_0").hasActiveFocus()
    for _ in range(6):
        QTest.keyClick(window, Qt.Key.Key_Down)
    assert _item(window, "prismHomeChooseProfile_6").hasActiveFocus()
    assert profile_list.property("contentY") > 0
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert controller.currentProfileId == "profile-6"
    assert trigger.hasActiveFocus()
