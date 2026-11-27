from __future__ import annotations

import os
import time
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QCoreApplication,
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
)
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from game_screen_translator.config import load_config
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import (
    SKIN_DOHNA,
    SKIN_PRISM,
)
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.profiles import (
    create_game_profile,
)


class _SelectorStub(QDialog):
    def __init__(self) -> None:
        super().__init__()
        self.selected_region: tuple[int, int, int, int] | None = None
        self.opened = False

    def open(self) -> None:
        self.opened = True


def _application() -> QApplication:
    return QApplication.instance() or QApplication([])


def _find_quick_item(
    root: QQuickWindow | QQuickItem,
    object_name: str,
) -> QQuickItem | None:
    pending = [root.contentItem() if isinstance(root, QQuickWindow) else root]
    while pending:
        item = pending.pop()
        if item.objectName() == object_name:
            return item
        pending.extend(item.childItems())
    return None


def _find_quick_items(
    root: QQuickWindow | QQuickItem,
    object_name: str,
) -> list[QQuickItem]:
    pending = [root.contentItem() if isinstance(root, QQuickWindow) else root]
    matches: list[QQuickItem] = []
    while pending:
        item = pending.pop()
        if item.objectName() == object_name:
            matches.append(item)
        pending.extend(item.childItems())
    return matches


def _theme_for_skin(window: QQuickWindow, skin: str) -> QObject | None:
    theme_name = "dohnaTheme" if skin == SKIN_DOHNA else "prismTheme"
    return window.findChild(QObject, theme_name)


def _active_theme(window: QQuickWindow) -> QObject | None:
    return (
        window.findChild(QObject, "prismTheme")
        or window.findChild(QObject, "dohnaTheme")
    )


def _visible_text_items(root: QObject, text: str) -> list[QQuickItem]:
    return [
        item
        for item in root.findChildren(QQuickItem)
        if item.isVisible()
        and item.inherits("QQuickText")
        and item.property("text") == text
    ]


def _setting_hint_for_target(window: QQuickWindow, target: QQuickItem) -> QObject:
    matches = [
        item
        for item in window.findChildren(QObject)
        if item.objectName().startswith("settingHint-")
        and item.property("target") is target
    ]
    assert len(matches) == 1, (target.objectName(), [item.objectName() for item in matches])
    return matches[0]


def _wait_for_page_layout(
    window: QQuickWindow,
    item: QQuickItem,
    app: QApplication,
    *,
    timeout_ms: int = 2500,
) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    previous_geometry: tuple[float, float] | None = None
    stable_frames = 0
    while time.monotonic() < deadline:
        app.processEvents()
        settled = (
            not window.property("pageTransitioning")
            and window.property("pageContentReady")
            and item.isVisible()
        )
        geometry = (
            float(item.property("width")),
            float(item.property("height")),
        )
        if settled and min(geometry) > 0:
            if geometry == previous_geometry:
                stable_frames += 1
                if stable_frames >= 2:
                    return
            else:
                stable_frames = 0
        else:
            stable_frames = 0
        previous_geometry = geometry
        # Allow a frame between samples so a queued layout polish can run.
        QTest.qWait(20)

    raise AssertionError(
        "QML page/layout did not settle within "
        f"{timeout_ms} ms: transitioning={window.property('pageTransitioning')}, "
        f"content_ready={window.property('pageContentReady')}, "
        f"visible={item.isVisible()}, geometry={geometry}"
    )


def _scroll_control_into_view(
    window: QQuickWindow,
    scroll: QQuickItem,
    target: QQuickItem,
    app: QApplication,
) -> None:
    _wait_for_page_layout(window, scroll, app)
    target_origin = target.mapToItem(scroll, QPointF(0, 0)).y()
    target_height = float(target.property("height"))
    viewport_height = float(scroll.property("height"))
    max_scroll = max(
        0.0,
        float(scroll.property("contentHeight")) - viewport_height,
    )
    desired_scroll = max(
        0.0,
        min(
            max_scroll,
            target_origin - max(0.0, (viewport_height - target_height) / 2),
        ),
    )
    scroll.setProperty("contentY", desired_scroll)
    app.processEvents()
    _wait_for_page_layout(window, target, app)
    visible_origin = target.mapToItem(scroll, QPointF(0, 0)).y()
    assert visible_origin >= -0.5
    assert visible_origin + target_height <= viewport_height + 0.5
    center = target.mapToScene(
        QPointF(target.width() / 2, target.height() / 2),
    )
    assert 0 <= center.x() <= window.width()
    assert 0 <= center.y() <= window.height()


def _key_clicks(window: QQuickWindow, text: str) -> None:
    for character in text:
        QTest.keyClick(window, ord(character))


def _click_quick_item(window: QQuickWindow, object_name: str) -> QQuickItem:
    item = _find_quick_item(window, object_name)
    assert item is not None, object_name
    assert item.property("visible") is True, object_name
    assert QMetaObject.invokeMethod(item, "click") is True, object_name
    QCoreApplication.processEvents()
    return item


def _workbench_save_button_name(window: QQuickWindow) -> str:
    theme = _active_theme(window)
    assert theme is not None
    if theme.property("refraStyle"):
        return (
            "refraDarkApplyButton"
            if window.property("fullCanvasHome")
            else "darkSaveAllButton"
        )
    return "saveAllButton"


def _workbench_start_button_name(window: QQuickWindow) -> str:
    theme = _active_theme(window)
    assert theme is not None
    if theme.property("refraStyle"):
        return (
            "refraDarkStartButton"
            if window.property("fullCanvasHome")
            else "darkStartLiveButton"
        )
    return "startLiveButton"


def _slider_scene_point(slider: QQuickItem, visual_position: float) -> QPoint:
    handle = slider.property("handle")
    assert isinstance(handle, QQuickItem)
    handle_width = float(handle.property("width"))
    effective_track_width = float(slider.property("availableWidth")) - handle_width
    local_x = (
        float(slider.property("leftPadding"))
        + handle_width / 2
        + visual_position * effective_track_width
    )
    local_y = (
        float(slider.property("topPadding"))
        + float(slider.property("availableHeight")) / 2
    )
    return slider.mapToScene(QPointF(local_x, local_y)).toPoint()


def _open_dialog(dialog: QObject) -> None:
    assert QMetaObject.invokeMethod(dialog, "open") is True
    QCoreApplication.processEvents()
    assert dialog.property("visible") is True


def _quick_popup(owner: QObject) -> QObject:
    popups = [child for child in owner.children() if child.inherits("QQuickPopup")]
    assert len(popups) == 1
    return popups[0]


def _assert_prism_dialog_palette(
    window: QQuickWindow,
    theme: QObject,
    surface_name: str,
    *,
    dark: bool,
) -> None:
    expected_tokens = {
        "Background": "inkRaised",
        "Header": "glassRaised",
        "Content": "inkRaised",
        "Actions": "panel",
    }
    for suffix, token in expected_tokens.items():
        surface = window.findChild(QObject, surface_name + suffix)
        assert surface is not None, surface_name + suffix
        actual = QColor(surface.property("color"))
        expected = QColor(theme.property(token))
        assert actual == expected
        assert actual.lightness() < 128 if dark else actual.lightness() >= 128

    assert window.findChild(QObject, surface_name + "AcceptButton") is not None
    assert window.findChild(QObject, surface_name + "RejectButton") is not None


def _write_config(path: Path) -> None:
    path.write_text(
        """
[translation]
provider = "openai_compatible"
base_url = "http://127.0.0.1:1234/v1"
model = "hy-mt1.5-7b"
""",
        encoding="utf-8",
    )


def _real_home_hotkey_host(
    tmp_path: Path,
    *,
    display_name: str = "测试游戏",
) -> tuple[QApplication, WorkbenchController, QmlWorkbenchHost, QQuickWindow]:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name=display_name,
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    # These legacy Home checks exercise the original preferences tree. Keep
    # their theme and skin explicit so an elevated Windows account's system
    # color scheme cannot silently route them through the new dark Home. Tests
    # for the replacement dark preferences enter dark mode explicitly below.
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    return app, controller, host, window
