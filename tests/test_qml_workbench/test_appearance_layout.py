from __future__ import annotations

import math
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QCoreApplication,
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QUrl,
)
from PySide6.QtGui import QColor, QFontInfo, QFontMetricsF, QImage, QWheelEvent, qGray
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression, QQmlProperty
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui import workbench_controller as controller_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import (
    GuiPreferences,
    HOTKEY_BEHAVIOR_TOGGLE,
    HOTKEY_BEHAVIOR_TOGGLE_SHOW,
    SKIN_DOHNA,
    SKIN_PRISM,
    load_gui_preferences,
    save_gui_preferences,
)
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.latency import LiveLatencyStats
from game_screen_translator.live.snapshot import CacheHit, SnapshotCaptureGeometry, SnapshotEntry, new_snapshot, save_snapshot
from game_screen_translator.profiles import (
    apply_profile_runtime_settings,
    create_game_profile,
    load_game_profile,
)


from ._support import (
    _active_theme,
    _application,
    _assert_prism_dialog_palette,
    _click_quick_item,
    _find_quick_item,
    _find_quick_items,
    _key_clicks,
    _open_dialog,
    _quick_popup,
    _real_home_hotkey_host,
    _scroll_control_into_view,
    _setting_hint_for_target,
    _slider_scene_point,
    _theme_for_skin,
    _visible_text_items,
    _wait_for_page_layout,
    _write_config,
)


def _assert_scroll_thumb_inside_track(bar: QQuickItem) -> None:
    track = _find_quick_item(bar, "prismScrollTrack")
    thumb = _find_quick_item(bar, "prismScrollThumb")
    assert track is not None and thumb is not None
    origin = thumb.mapToItem(track, QPointF(0, 0))
    assert origin.x() >= -0.5
    assert origin.y() >= -0.5
    assert origin.x() + thumb.width() <= track.width() + 0.5
    assert origin.y() + thumb.height() <= track.height() + 0.5
    assert math.isclose(origin.x() + thumb.width() / 2, track.width() / 2, abs_tol=0.1)


def _open_preferences_from_home(
    window: QQuickWindow,
    app: QCoreApplication,
    skin: str,
) -> QObject:
    button_name = (
        "dohnaHomeMenuButton_preferences"
        if skin == SKIN_DOHNA
        else "refraDarkPreferencesButton"
    )
    button = _find_quick_item(window, button_name)
    assert button is not None and button.isVisible() and button.isEnabled()
    center = button.mapToScene(
        QPointF(button.width() / 2, button.height() / 2),
    ).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
    app.processEvents()
    dialog = window.findChild(QObject, "refraPreferencesDialog")
    assert dialog is not None
    deadline = time.monotonic() + 1.0
    while not dialog.property("visible") and time.monotonic() < deadline:
        QTest.qWait(10)
    assert dialog.property("visible") is True
    return dialog


def _scene_image_region(frame: QImage, rect: QRectF) -> QImage:
    assert not frame.isNull()
    scale = frame.devicePixelRatio()
    pixels = QRectF(
        rect.x() * scale, rect.y() * scale,
        rect.width() * scale, rect.height() * scale,
    ).toAlignedRect()
    assert frame.rect().contains(pixels)
    return frame.copy(pixels)


@pytest.mark.parametrize("skin", (SKIN_PRISM, SKIN_DOHNA))
@pytest.mark.parametrize("window_size", ((980, 700), (1360, 840)), ids=("980x700", "1360x840"))
def test_preferences_show_both_columns_and_all_actions_without_scrolling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
    window_size: tuple[int, int],
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    monkeypatch.setattr(controller_module, "startup_entry", lambda: None)
    startup_calls: list[tuple[Path, bool]] = []
    monkeypatch.setattr(
        controller_module, "set_startup_enabled",
        lambda root, enabled: startup_calls.append((root, enabled)),
    )
    app, controller, host, window = _real_home_hotkey_host(tmp_path, skin=skin)
    try:
        hotkey_keys = ("Ctrl", "Alt", "Shift", "Win", "PageDown")
        controller.setHotkey("+".join(hotkey_keys))
        controller.setHotkeyBehavior(HOTKEY_BEHAVIOR_TOGGLE_SHOW)
        window.resize(*window_size)
        app.processEvents()
        assert (window.width(), window.height()) == window_size

        dialog = _open_preferences_from_home(window, app, skin)

        def visible_item(name: str) -> QQuickItem:
            item = _find_quick_item(window, name)
            assert item is not None and item.isVisible(), name
            return item

        def rectangle(item: QQuickItem) -> QRectF:
            rect = item.mapRectToScene(item.boundingRect())
            assert not rect.isEmpty(), item.objectName()
            return rect

        def press(item: QQuickItem) -> None:
            assert item.isEnabled()
            QTest.mouseClick(
                window, Qt.MouseButton.LeftButton, pos=rectangle(item).center().toPoint(),
            )
            app.processEvents()

        body = visible_item("refraPreferencesBody")
        _wait_for_page_layout(window, body, app)
        appearance = visible_item("refraPreferencesAppearance")
        settings = visible_item("refraPreferencesSettings")
        assert body.property("contentY") is None
        assert rectangle(appearance).right() <= rectangle(settings).left()
        assert rectangle(body).contains(rectangle(appearance))
        assert rectangle(body).contains(rectangle(settings))
        theme_controls = (
            ("refraPreferencesFixedTheme",)
            if skin == SKIN_DOHNA
            else ("refraPreferencesThemeSystem", "refraPreferencesThemeDark", "refraPreferencesThemeLight")
        )
        for names, section in (
            (
                ("refraPreferencesCurrentSkin", "refraPreferencesAlternateSkin", *theme_controls),
                appearance,
            ),
            (
                (
                    "refraHotkeyDisplay", "refraHotkeyRecordButton", "refraHotkeyDefaultButton",
                    "refraHotkeyBehaviorSelector", "refraHomeReducedMotionToggle",
                    "refraHomeStartupToggle",
                ),
                settings,
            ),
        ):
            for name in names:
                assert rectangle(section).contains(rectangle(visible_item(name))), name

        behavior = visible_item("refraHotkeyBehaviorSelector")
        caption = behavior.property("contentItem")
        assert isinstance(caption, QQuickItem) and caption.isVisible()
        assert caption.property("text") == "启动 / 停止并打开 GUI"
        assert caption.property("truncated") is False
        assert caption.width() >= caption.implicitWidth()

        behavior_label_hint = window.findChild(QObject, "settingHint-home-hotkey-behavior-label")
        assert behavior_label_hint is not None
        behavior_label = behavior_label_hint.property("target")
        assert isinstance(behavior_label, QQuickItem) and behavior_label.isVisible()
        behavior_top = min(rectangle(behavior).top(), rectangle(behavior_label).top())
        for index, key in enumerate(hotkey_keys):
            keycap = visible_item(f"refraHotkeyKeycap{index}")
            assert keycap.property("text") == key
            assert rectangle(keycap).bottom() <= behavior_top, key

        window_rect = QRectF(0, 0, window.width(), window.height())
        close = visible_item("refraPreferencesDialogCloseButton")
        accept = visible_item("refraPreferencesDialogAcceptButton")
        assert window_rect.contains(rectangle(body))
        assert window_rect.contains(rectangle(close))
        assert window_rect.contains(rectangle(accept))
        assert rectangle(accept).top() >= rectangle(body).bottom()
        entry_name = (
            "dohnaHomeMenuButton_preferences"
            if skin == SKIN_DOHNA
            else "refraDarkPreferencesButton"
        )

        def assert_entry_refocused() -> None:
            entry = visible_item(entry_name)
            deadline = time.monotonic() + 1.0
            while not entry.hasActiveFocus() and time.monotonic() < deadline:
                QTest.qWait(10)
            assert entry.hasActiveFocus()

        motion = visible_item("refraHomeReducedMotionToggle")
        startup = visible_item("refraHomeStartupToggle")
        assert motion.property("checked") is True
        assert startup.property("checked") is False
        for control in (motion, startup):
            indicator = control.property("indicator")
            assert isinstance(indicator, QQuickItem)
            press(indicator)
        assert motion.property("checked") is False
        assert controller.reducedMotion is False
        assert startup.property("checked") is True
        assert controller.startWithWindows is True
        assert startup_calls == [(tmp_path, True)]
        assert load_gui_preferences(tmp_path / "config.toml").start_with_windows is True

        press(accept)
        assert dialog.property("visible") is False
        assert_entry_refocused()
        _open_preferences_from_home(window, app, skin)
        assert visible_item("refraHomeReducedMotionToggle").property("checked") is False
        assert visible_item("refraHomeStartupToggle").property("checked") is True
        press(visible_item("refraPreferencesDialogCloseButton"))
        assert dialog.property("visible") is False
        assert_entry_refocused()
    finally:
        host.shutdown()


@pytest.mark.parametrize(("skin", "theme_name"), (
    (SKIN_PRISM, "dark"),
    (SKIN_PRISM, "light"),
    (SKIN_DOHNA, "light"),
))
def test_preferences_skin_card_artwork_is_rendered_in_native_window(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
    theme_name: str,
) -> None:
    if _application().platformName() != "windows":
        pytest.skip("requires native Windows rendering for skin card pixel checks")
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app, controller, host, window = _real_home_hotkey_host(tmp_path, skin=skin)
    try:
        controller.setTheme(theme_name)
        window.resize(980, 700)
        assert QTest.qWaitForWindowExposed(window)
        _open_preferences_from_home(window, app, skin)

        def capture_card(card: QQuickItem) -> QImage:
            window.update()
            QTest.qWait(30)
            return _scene_image_region(
                window.grabWindow(), card.mapRectToScene(card.boundingRect()),
            )

        for name in ("refraPreferencesCurrentSkin", "refraPreferencesAlternateSkin"):
            card = _find_quick_item(window, name)
            assert card is not None and card.isVisible(), name
            _wait_for_page_layout(window, card, app)
            images = [item for item in card.findChildren(QQuickItem) if item.inherits("QQuickImage")]
            assert len(images) == 1, name
            artwork = images[0]
            assert artwork.isVisible(), name
            with_artwork = capture_card(card)
            artwork.setVisible(False)
            without_artwork = capture_card(card)
            artwork.setVisible(True)

            rows = range(0, with_artwork.height(), 2)
            columns = range(0, with_artwork.width(), 2)
            different_pixels = sum(
                with_artwork.pixel(x, y) != without_artwork.pixel(x, y)
                for y in rows
                for x in columns
            )
            assert different_pixels >= len(rows) * len(columns) * 0.01, name
    finally:
        host.shutdown()


def test_prism_preferences_soften_only_the_workbench_and_refresh_its_backdrop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if _application().platformName() != "windows":
        pytest.skip("requires native Windows rendering for backdrop pixel checks")
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    try:
        controller.setTheme("dark")
        window.resize(1360, 840)
        assert QTest.qWaitForWindowExposed(window)
        dialog = _open_preferences_from_home(window, app, SKIN_PRISM)

        def wait_for_new_backdrop(previous: QUrl | None = None) -> QUrl:
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                backdrop = dialog.property("backdropImage")
                assert isinstance(backdrop, QUrl)
                if not backdrop.isEmpty() and backdrop != previous:
                    return backdrop
                QTest.qWait(20)
            pytest.fail("Prism did not capture the updated workbench backdrop")

        def capture() -> QImage:
            window.update()
            QTest.qWait(30)
            return window.grabWindow()

        def edge_strength(image: QImage) -> int:
            return sum(
                abs(
                    2 * qGray(image.pixel(x, y))
                    - qGray(image.pixel(x - 1, y))
                    - qGray(image.pixel(x + 1, y))
                )
                for y in range(1, image.height(), 3)
                for x in range(1, image.width() - 1, 3)
            )

        dark_backdrop = wait_for_new_backdrop()
        content = dialog.property("contentItem")
        assert isinstance(content, QQuickItem)
        _wait_for_page_layout(window, content, app)
        panel = content.mapRectToScene(content.boundingRect())
        assert panel.top() >= 24
        background = QRectF(0, 0, window.width(), panel.top() - 4)
        foreground = panel.adjusted(8, 8, -8, -8)
        softened = capture()

        # Clear the captured workbench layer while retaining the dimming and dialog.
        assert dialog.setProperty("backdropImage", QUrl())
        clear = capture()
        assert _scene_image_region(softened, foreground) == _scene_image_region(clear, foreground)
        assert edge_strength(_scene_image_region(softened, background)) < edge_strength(
            _scene_image_region(clear, background),
        )

        light = _find_quick_item(window, "refraPreferencesThemeLight")
        assert light is not None and light.isVisible()
        QTest.mouseClick(
            window, Qt.MouseButton.LeftButton, pos=light.mapToScene(
                light.boundingRect().center(),
            ).toPoint(),
        )
        light_backdrop = wait_for_new_backdrop(dark_backdrop)
        assert dialog.property("visible") is True
        assert controller.themePreference == "light"
        light_frame = capture()
        center_top = QRectF(window.width() / 2, 20, 1, 1)
        assert _scene_image_region(light_frame, center_top).pixelColor(0, 0).lightness() > (
            _scene_image_region(softened, center_top).pixelColor(0, 0).lightness()
        )

        window.resize(980, 700)
        narrow_backdrop = wait_for_new_backdrop(light_backdrop)
        resized = capture()
        assert resized.deviceIndependentSize().toSize().toTuple() == (980, 700)

        QTest.keyClick(window, Qt.Key.Key_Escape)
        app.processEvents()
        assert dialog.property("visible") is False
        assert dialog.property("backdropImage").isEmpty()
        window.resize(1360, 840)
        app.processEvents()
        QTest.qWait(50)
        assert dialog.property("backdropImage").isEmpty()

        _open_preferences_from_home(window, app, SKIN_PRISM)
        wait_for_new_backdrop(narrow_backdrop)
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin", (SKIN_PRISM, SKIN_DOHNA))
@pytest.mark.parametrize("hover_ms", (100, 450))
def test_combo_box_opening_cancels_pending_and_visible_setting_hints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
    hover_ms: int,
) -> None:
    # Do not let another app's global hotkey open a blocking startup dialog.
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    try:
        controller.setTheme("dark")
        controller.setSkin(skin)
        _open_preferences_from_home(window, app, skin)
        selector = _find_quick_item(window, "refraHotkeyBehaviorSelector")
        assert selector is not None and selector.isVisible()
        hint = _setting_hint_for_target(window, selector)
        _wait_for_page_layout(window, selector, app)
        center = selector.mapToScene(
            QPointF(selector.width() / 2, selector.height() / 2),
        ).toPoint()
        QTest.mouseMove(window, QPoint(2, 2))
        QTest.mouseMove(window, center)
        QTest.qWait(hover_ms)
        assert hint.property("hintVisible") is (hover_ms >= 400)

        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
        app.processEvents()
        popup = _quick_popup(selector)
        assert popup.property("visible") is True
        assert hint.property("hintVisible") is False
        QTest.qWait(450)
        assert popup.property("visible") is True
        assert hint.property("hintVisible") is False

        options = popup.property("contentItem")
        option_center = options.mapToScene(
            QPointF(options.width() / 2, options.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=option_center)
        app.processEvents()
        assert popup.property("visible") is False
        assert controller.hotkeyBehaviorPreference == HOTKEY_BEHAVIOR_TOGGLE

        QTest.mouseMove(window, QPoint(2, 2))
        QTest.mouseMove(window, center)
        QTest.qWait(450)
        assert hint.property("hintVisible") is True
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin", (SKIN_PRISM, SKIN_DOHNA))
def test_open_combo_box_stays_above_delayed_label_hint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    try:
        controller.setSkin(skin)
        controller.setTheme("light")
        _open_preferences_from_home(window, app, skin)
        selector = _find_quick_item(window, "refraHotkeyBehaviorSelector")
        assert selector is not None and selector.isVisible()
        hint = window.findChild(QObject, "settingHint-home-hotkey-behavior-label")
        assert hint is not None
        # A longer explanation wraps far enough to overlap the first menu option.
        hint.setProperty("description", str(hint.property("description")) * 3)
        _wait_for_page_layout(window, selector, app)
        label = hint.property("target")
        QTest.mouseMove(window, QPoint(2, 2))
        QTest.mouseMove(
            window,
            label.mapToScene(QPointF(label.width() / 2, label.height() / 2)).toPoint(),
        )
        QTest.qWait(450)
        assert hint.property("hintVisible") is True
        popup = _quick_popup(selector)
        assert QMetaObject.invokeMethod(popup, "open") is True
        QTest.qWait(450)
        assert popup.property("visible") is True

        hint_popup = _quick_popup(hint)
        assert float(popup.property("z")) > float(hint_popup.property("z"))

        controller.setHotkeyBehavior(HOTKEY_BEHAVIOR_TOGGLE_SHOW)
        options = popup.property("contentItem")
        option_center = options.mapToScene(
            QPointF(options.width() / 2, options.height() / 2),
        ).toPoint()
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            pos=option_center,
        )
        app.processEvents()
        assert popup.property("visible") is False
        assert selector.property("currentIndex") == 1
        assert controller.hotkeyBehaviorPreference == HOTKEY_BEHAVIOR_TOGGLE
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
def test_real_ocr_trigger_dropdown_highlight_uses_skin_specific_surface(
    tmp_path: Path,
    skin: str,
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
    controller.setSkin(skin)
    controller.setTheme("light")
    controller.setReducedMotion(True)
    controller.setTriggerMethodIndex(1 if skin == SKIN_DOHNA else 0)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    controller.setPage("OCR")
    app.processEvents()
    selector = _find_quick_item(window, "triggerMethodSelector")
    theme = _active_theme(window)
    assert isinstance(selector, QQuickItem)
    assert theme is not None
    _wait_for_page_layout(window, selector, app)
    center = selector.mapToScene(
        QPointF(selector.width() / 2, selector.height() / 2)
    ).toPoint()
    QTest.mouseClick(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        center,
    )
    app.processEvents()

    def wait_for_delegates(object_name: str, minimum: int = 1) -> list[QQuickItem]:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            app.processEvents()
            delegates = _find_quick_items(window, object_name)
            if len(delegates) >= minimum:
                return delegates
            QTest.qWait(10)
        return _find_quick_items(window, object_name)

    def assert_prism_highlight(delegates: list[QQuickItem]) -> None:
        assert delegates
        input_surface = QColor(theme.property("inputSurface"))
        accent = QColor(theme.property("accent"))
        colors = [QColor(delegate.property("color")) for delegate in delegates]
        highlighted = [color for color in colors if color != input_surface]
        assert highlighted
        for color in highlighted:
            assert (color.red(), color.green(), color.blue()) == (
                accent.red(),
                accent.green(),
                accent.blue(),
            )
            assert 0 < color.alpha() < 255
        if len(colors) >= 2:
            assert input_surface in colors
            assert len({color.name(QColor.HexArgb) for color in colors}) >= 2

    if skin == SKIN_PRISM:
        chevron = selector.findChild(QObject, "prismComboBoxChevron")
        assert chevron is not None and chevron.property("visible") is True
        popup_backgrounds = window.findChildren(
            QObject, "prismComboBoxPopupPrismBackground"
        )
        assert popup_backgrounds
        assert any(
            background.property("visible") is True
            and QColor(background.property("color")).alpha() == 255
            for background in popup_backgrounds
        )
        rows = wait_for_delegates(
            "prismComboBoxDelegatePrismBackground",
            minimum=2,
        )
        assert_prism_highlight(rows)

        assert selector.property("highlightedIndex") == 0
        QTest.keyClick(window, Qt.Key.Key_Down)
        rows = wait_for_delegates(
            "prismComboBoxDelegatePrismBackground",
            minimum=2,
        )
        assert selector.property("highlightedIndex") == 1
        assert_prism_highlight(rows)
    else:
        cuts = wait_for_delegates("prismComboBoxDohnaDelegateCut")
        assert cuts

        def assert_borderless_selection() -> None:
            for item in wait_for_delegates("prismComboBoxDohnaDelegateCut"):
                path = item.findChild(QObject, "prismComboBoxDohnaDelegatePath")
                assert path.property("strokeWidth") == 0
                assert QColor(path.property("strokeColor")).alpha() == 0
            for name in ("prismComboBoxDohnaBodyPath", "prismComboBoxDohnaPopupPath"):
                paths = window.findChildren(QObject, name)
                assert paths
                assert all(path.property("strokeWidth") == 0 for path in paths)
            assert selector.findChild(QObject, "prismComboBoxDohnaArrowFace") is None
            assert selector.findChild(QObject, "prismComboBoxDohnaShadow") is None
            assert selector.findChild(QObject, "prismComboBoxDohnaCorner") is None
            assert not window.findChildren(QObject, "prismComboBoxDohnaPopupShadow")

        assert_borderless_selection()
        assert any(
            item.property("visible") is True
            and item.property("x") >= 4
            and item.property("x") + item.property("width") <= selector.width() - 13
            and item.property("height") > 0
            for item in cuts
        )
        colors = [
            QColor(item.findChild(QObject, "prismComboBoxDohnaDelegatePath").property("fillColor"))
            for item in cuts
            if item.property("visible") is True
        ]
        assert QColor(theme.property("accent")) in colors
        QTest.keyClick(window, Qt.Key.Key_Up)
        cuts = wait_for_delegates("prismComboBoxDohnaDelegateCut")
        assert selector.property("highlightedIndex") == 0
        assert any(
            item.property("visible") is True
            and item.property("x") >= 4
            and item.property("x") + item.property("width") <= selector.width() - 13
            and item.property("height") > 0
            for item in cuts
        )
        colors = [
            QColor(item.findChild(QObject, "prismComboBoxDohnaDelegatePath").property("fillColor"))
            for item in cuts
            if item.property("visible") is True
        ]
        assert QColor(theme.property("violet")) in colors
        assert QColor(theme.property("accent")) in colors
        assert_borderless_selection()

        # Border removal must keep the real keyboard selection path working.
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()
        assert selector.property("currentIndex") == 0
        assert selector.property("currentText") == "原生"
        assert controller.triggerMethodIndex == 0

    QTest.keyClick(window, Qt.Key.Key_Escape)
    app.processEvents()
    host.shutdown()


def test_real_setting_hints_cover_editable_options_and_exclude_read_only_actions(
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
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("dark")
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    window.resize(980, 700)
    window.update()
    QTest.qWait(20)

    expected_parts = {
        "home-skin": {"control"},
        "home-theme": {"control"},
        "home-motion": {"control"},
        "home-startup": {"control"},
        "home-hotkey": {"control"},
        "home-hotkey-behavior": {"label", "control"},
        "capture-monitor": {"label", "control"},
        "capture-fullscreen": {"control"},
        "capture-custom": {"control"},
        "capture-select": {"control"},
        "capture-left": {"label", "control"},
        "capture-top": {"label", "control"},
        "capture-width": {"label", "control"},
        "capture-height": {"label", "control"},
        "ocr-device": {"label", "control"},
        "ocr-quality": {"label", "control"},
        "ocr-filter": {"control"},
        "ocr-han-only": {"control"},
        "ocr-merge": {"control"},
        "ocr-trigger-method": {"label", "control"},
        "ocr-mouse-dwell": {"label", "control"},
        "translation-backend": {"control"},
        "translation-builtin-model": {"label", "control"},
        "translation-builtin-device": {"label", "control"},
        "translation-builtin-parallel": {"label", "control"},
        "translation-builtin-cache": {"label", "control"},
        "translation-external-url": {"label", "control"},
        "translation-external-key": {"label", "control"},
        "translation-external-model": {"label", "control"},
        "translation-external-concurrency": {"label", "control"},
        "translation-prompt": {"label", "control"},
        "overlay-opacity": {"label", "control"},
        "settings-poll-fps": {"control"},
        "settings-clear-after": {"control"},
        "settings-subtitle-recheck": {"control"},
        "settings-roi-response": {"control"},
        "settings-stable-rescan": {"control"},
        "settings-idle-rescan": {"control"},
        "settings-ocr-cooldown": {"control"},
        "settings-browser-overlay": {"control"},
        "settings-debug-border": {"control"},
    }

    startup_toggle = window.findChild(QObject, "refraHomeStartupToggle")
    assert startup_toggle is not None
    assert startup_toggle.property("text") == "开机自启动"

    hint_items: dict[tuple[str, str], list[QObject]] = {}
    for item in window.findChildren(QObject):
        object_name = item.objectName()
        if object_name.startswith("settingHint-"):
            hint_name = object_name.removeprefix("settingHint-")
            part = next(
                part_name
                for part_name in ("label", "control", "editor")
                if hint_name.endswith("-" + part_name)
            )
            key = hint_name[: -(len(part) + 1)]
            hint_items.setdefault((key, part), []).append(item)

    actual_parts = {
        key: {part for (item_key, part) in hint_items if item_key == key}
        for key in expected_parts
    }
    assert actual_parts == expected_parts
    assert set(hint_items) == {
        (key, part) for key, parts in expected_parts.items() for part in parts
    }
    # The reading pages instantiate both skin-specific field labels. Only the
    # visible label of each setting may compete for a pointer or display a hint.
    for page in ("CAPTURE", "OCR", "TRANSLATION", "OVERLAY", "SETTINGS"):
        controller.setPage(page)
        app.processEvents()
        for key, items in hint_items.items():
            visible_count = sum(item.property("target").isVisible() for item in items)
            limit = 2 if key == ("translation-backend", "control") else 1
            assert visible_count <= limit, (page, key, visible_count)
    controller.setPage("HOME")
    app.processEvents()
    assert all(
        hint.property("description")
        and any(
            "\u4e00" <= character <= "\u9fff"
            for character in str(hint.property("description"))
        )
        for hints in hint_items.values()
        for hint in hints
    )

    named_hints = [hint for hints in hint_items.values() for hint in hints]
    hint_targets = [hint.property("target") for hint in named_hints]
    for item in window.findChildren(QObject):
        if (
            item.metaObject().indexOfProperty("readOnly") >= 0
            and item.property("readOnly") is True
        ):
            assert item not in hint_targets
    for object_name in (
        "prismHomeProfileButton",
        "createProfileNameField",
        "ocrProbeAction",
        "openDeleteModelDialogButton",
    ):
        excluded = window.findChild(QObject, object_name)
        assert excluded is not None
        assert excluded not in hint_targets

    for editor_name, setting_key in (
        ("glossaryEditor", "translation-glossary"),
        ("correctionsEditor", "cache-corrections"),
    ):
        editor = window.findChild(QObject, editor_name)
        assert editor is not None
        assert editor.property("entryCount") == 0
        assert not any(
            item.objectName().startswith("settingHint-" + setting_key)
            for item in editor.findChildren(QObject)
        )
        action_texts = {
            "添加一行",
            "删除选中行",
            str(editor.property("saveText")),
        }
        actions = [
            item
            for item in editor.findChildren(QObject)
            if item.metaObject().indexOfProperty("settingDescription") >= 0
            and str(item.property("text")).removeprefix("＋ ") in action_texts
        ]
        assert {str(action.property("text")).removeprefix("＋ ") for action in actions} == action_texts
        for action in actions:
            assert action.property("settingDescription") == ""
            assert action.property("settingKey") == ""
            action_hints = [
                item
                for item in action.findChildren(QObject)
                if item.metaObject().indexOfProperty("hintVisible") >= 0
            ]
            assert len(action_hints) == 1
            assert action_hints[0].property("description") == ""
            assert action_hints[0].property("enabled") is False

    def setting_hint(object_name: str) -> tuple[QObject, QQuickItem]:
        hint = window.findChild(QObject, object_name)
        assert hint is not None
        target = hint.property("target")
        assert isinstance(target, QQuickItem)
        return hint, target

    def wait_for_settings_scroll_restore() -> None:
        sync = next(
            item
            for item in window.findChildren(QQuickItem)
            if item.property("pageKey") == "SETTINGS"
            and item.property("scrollKey") == "scheduleForm"
            and item.property("active") is True
        )
        for _ in range(30):
            if not sync.property("restoring"):
                break
            QTest.qWait(10)
            app.processEvents()
        assert sync.property("restoring") is False

    def move_out(hint: QObject) -> None:
        QTest.mouseMove(window, QPoint(2, 2))
        app.processEvents()
        assert hint.property("hintVisible") is False

    def hover_target(
        hint: QObject,
        target: QQuickItem,
        local_point: QPointF | None = None,
    ) -> None:
        point_in_target = local_point or QPointF(
            target.width() / 2,
            target.height() / 2,
        )
        point = target.mapToScene(point_in_target).toPoint()
        QTest.mouseMove(window, point)
        QTest.qWait(300)
        assert hint.property("hintVisible") is False
        QTest.qWait(150)
        assert hint.property("hintVisible") is True

    preferences_button = _find_quick_item(window, "refraDarkPreferencesButton")
    assert preferences_button is not None and preferences_button.isVisible()
    preferences_point = preferences_button.mapToScene(
        QPointF(preferences_button.width() / 2, preferences_button.height() / 2),
    ).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=preferences_point)
    app.processEvents()
    assert startup_toggle.isVisible()
    control_hint = window.findChild(QObject, "settingHint-home-theme-control")
    assert control_hint is not None
    theme_segments = control_hint.property("target")
    assert isinstance(theme_segments, QQuickItem) and theme_segments.isVisible()
    hover_target(control_hint, theme_segments)
    move_out(control_hint)
    accept_button = _find_quick_item(window, "refraPreferencesDialogAcceptButton")
    assert accept_button is not None and accept_button.isVisible()
    accept_point = accept_button.mapToScene(
        QPointF(accept_button.width() / 2, accept_button.height() / 2),
    ).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=accept_point)
    app.processEvents()

    controller.setPage("SETTINGS")
    controller.setDynamicRoiEnabled(False)
    app.processEvents()
    window.update()
    QTest.qWait(20)
    wait_for_settings_scroll_restore()

    tolerance_hint, tolerance_slider = setting_hint("settingHint-settings-subtitle-recheck-control")
    assert tolerance_slider.objectName() == "settingsSubtitleRecheckSlider"
    assert "字幕消失判定" in tolerance_hint.property("description")
    hover_target(tolerance_hint, tolerance_slider)
    move_out(tolerance_hint)

    stepper_hint, stepper = setting_hint(
        "settingHint-settings-poll-fps-control"
    )
    assert stepper.objectName() == "settingsCalibrationStepper"
    assert stepper.width() == stepper.implicitWidth()
    direct_control_names = {
        "numberStepperDecrease",
        "numberStepperEditor",
        "numberStepperIncrease",
    }
    direct_controls = {
        name: _find_quick_item(stepper, name)
        for name in direct_control_names
    }
    assert all(control is not None for control in direct_controls.values())
    for child in direct_controls.values():
        assert child.isVisible()
        child_center = child.mapToItem(
            stepper,
            QPointF(child.width() / 2, child.height() / 2),
        )
        hover_target(stepper_hint, stepper, child_center)
        move_out(stepper_hint)

    increase = direct_controls["numberStepperIncrease"]
    before_click = controller.changePollFps
    increase_point = increase.mapToScene(
        QPointF(increase.width() / 2, increase.height() / 2)
    ).toPoint()
    hover_target(
        stepper_hint,
        stepper,
        increase.mapToItem(
            stepper,
            QPointF(increase.width() / 2, increase.height() / 2),
        ),
    )
    QTest.mouseClick(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        increase_point,
    )
    app.processEvents()
    assert controller.changePollFps == before_click + 1
    move_out(stepper_hint)

    controller.setPage("OCR")
    controller.setDetectionQualityIndex(0)
    app.processEvents()
    window.update()
    QTest.qWait(20)
    merge_toggle = window.findChild(QObject, "textMergeToggle")
    assert merge_toggle is not None
    assert merge_toggle.property("enabled") is False
    disabled_hint, disabled_target = setting_hint("settingHint-ocr-merge-control")
    hover_target(disabled_hint, disabled_target)
    move_out(disabled_hint)

    controller.setPage("SETTINGS")
    app.processEvents()
    window.update()
    QTest.qWait(20)
    wait_for_settings_scroll_restore()
    edge_hint, edge_target = setting_hint(
        "settingHint-settings-ocr-cooldown-control"
    )
    ancestor = edge_target.parentItem()
    flickable = None
    while ancestor is not None:
        if (
            ancestor.metaObject().indexOfProperty("contentY") >= 0
            and ancestor.metaObject().indexOfProperty("contentHeight") >= 0
        ):
            flickable = ancestor
            break
        ancestor = ancestor.parentItem()
    assert flickable is not None
    target_in_view = edge_target.mapToItem(flickable, QPointF(0, 0))
    desired_y = float(flickable.property("height")) - edge_target.height() - 12
    requested_content_y = (
        float(flickable.property("contentY")) + target_in_view.y() - desired_y
    )
    maximum_content_y = max(
        0.0,
        float(flickable.property("contentHeight"))
        - float(flickable.property("height")),
    )
    flickable.setProperty(
        "contentY",
        max(0.0, min(maximum_content_y, requested_content_y)),
    )
    window.update()
    QTest.qWait(20)
    app.processEvents()

    hover_target(edge_hint, edge_target)

    def scene_rect(item: QQuickItem) -> tuple[float, float, float, float]:
        origin = item.mapToScene(QPointF(0, 0))
        opposite = item.mapToScene(QPointF(item.width(), item.height()))
        return (
            min(origin.x(), opposite.x()),
            min(origin.y(), opposite.y()),
            abs(opposite.x() - origin.x()),
            abs(opposite.y() - origin.y()),
        )

    def assert_hint_geometry() -> tuple[float, float]:
        target_x, target_y, target_width, target_height = scene_rect(edge_target)
        view_x, view_y, view_width, view_height = scene_rect(flickable)
        popup_x = float(edge_hint.property("hintX"))
        popup_y = float(edge_hint.property("hintY"))
        popup_width = float(edge_hint.property("hintWidth"))
        popup_height = float(edge_hint.property("hintHeight"))
        visible_left = max(0.0, view_x) + 8
        visible_top = max(0.0, view_y) + 8
        visible_right = min(float(window.width()), view_x + view_width) - 8
        visible_bottom = min(float(window.height()), view_y + view_height) - 8

        assert popup_x >= visible_left - 0.5
        assert popup_y >= visible_top - 0.5
        assert popup_x + popup_width <= visible_right + 0.5
        assert popup_y + popup_height <= visible_bottom + 0.5
        below = popup_y >= target_y + target_height
        anchor_y = popup_y - target_height - 8 if below else popup_y + popup_height + 8
        vertical_gap = popup_y - target_y - target_height if below else target_y - popup_y - popup_height
        assert 7.0 <= vertical_gap <= 9.0
        assert popup_x <= target_x + target_width
        assert popup_x + popup_width >= target_x
        return target_y, anchor_y

    first_target_y, first_anchor_y = assert_hint_geometry()
    current_content_y = float(flickable.property("contentY"))
    moved_content_y = min(maximum_content_y, current_content_y + 16)
    if math.isclose(moved_content_y, current_content_y):
        moved_content_y = max(0.0, current_content_y - 16)
    assert not math.isclose(moved_content_y, current_content_y)
    flickable.setProperty("contentY", moved_content_y)
    window.update()
    QTest.qWait(20)
    QTest.mouseMove(
        window,
        edge_target.mapToScene(
            QPointF(edge_target.width() / 2, edge_target.height() / 2)
        ).toPoint(),
    )
    QTest.qWait(40)
    assert edge_hint.property("hintVisible") is True
    second_target_y, second_anchor_y = assert_hint_geometry()
    assert not math.isclose(first_target_y, second_target_y, abs_tol=1.0)
    assert math.isclose(
        second_anchor_y - first_anchor_y,
        second_target_y - first_target_y,
        abs_tol=1.0,
    )
    move_out(edge_hint)
    host.shutdown()


@pytest.mark.parametrize("checked", [False, True])
def test_native_dohna_toggle_smooths_edges_without_shrinking_or_clipping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    checked: bool,
) -> None:
    # This pixel-only test must not depend on whether another app owns the
    # user's system-wide default shortcut.
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    if app.platformName() != "windows":
        pytest.skip("requires native Windows rendering for pixel coverage checks")
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_DOHNA)
    controller.setReducedMotion(True)
    controller.setPage("SETTINGS")
    controller.setBrowserOverlayEnabled(checked)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        window.resize(980, 700)
        host.show()
        QTest.qWait(100)
        _click_quick_item(window, "settingsOutputTab")
        toggle = _find_quick_item(window, "settingsCalibrationAction")
        assert toggle is not None and toggle.isVisible()
        assert toggle.property("checked") is checked
        if checked:
            toggle.forceActiveFocus()
        surface = toggle.property("indicator")
        assert isinstance(surface, QQuickItem) and surface.isVisible()
        knob, = surface.childItems()
        _wait_for_page_layout(window, surface, app)
        theme = _theme_for_skin(window, SKIN_DOHNA)
        background = QColor(theme.property("innerPaper")).rgb()
        palette = {
            background,
            QColor(surface.property("color")).rgb(),
            QColor(knob.property("color")).rgb(),
            QColor(QQmlProperty(surface, "border.color").read()).rgb(),
        }

        def coverage() -> tuple[int, tuple[int, int, int, int]]:
            # Keep the pointer away from the control so the native hover
            # treatment cannot change its edge pixels between runs.
            QTest.mouseMove(window, QPoint(8, 8))
            QTest.qWait(100)
            app.processEvents()
            window.update()
            QTest.qWait(60)
            frame = window.grabWindow()
            assert not frame.isNull()
            origin = surface.mapToScene(QPointF(0, 0))
            dpr = window.devicePixelRatio()
            left = math.floor(origin.x() * dpr) - 2
            top = math.floor(origin.y() * dpr) - 2
            width = math.ceil((origin.x() + surface.width()) * dpr) - left + 2
            height = math.ceil((origin.y() + surface.height()) * dpr) - top + 2
            pixels = {(x, y): frame.pixel(left + x, top + y)
                      for y in range(height) for x in range(width)}
            # The antialiased outline remains fully inside its transparent
            # margin, including both the rightmost tip and the lower edge.
            edge_pixels = [
                (x, y, hex(color))
                for (x, y), color in pixels.items()
                if (x in (0, width - 1) or y in (0, height - 1))
                and color != background
            ]
            assert not edge_pixels, (
                edge_pixels[:20], background, origin, dpr, width, height,
                window.width(), window.height(), frame.width(), frame.height(),
            )
            foreground = [(x, y) for (x, y), color in pixels.items() if color != background]
            assert foreground
            bounds = (min(x for x, _ in foreground), min(y for _, y in foreground),
                      max(x for x, _ in foreground), max(y for _, y in foreground))
            return sum(color not in palette for color in pixels.values()), bounds

        smoothed_edges, smoothed_bounds = coverage()
        # Compare the same rendered control with antialiasing disabled.
        surface.setProperty("antialiasing", False)
        knob.setProperty("antialiasing", False)
        aliased_edges, aliased_bounds = coverage()
        assert smoothed_edges > aliased_edges
        assert all(abs(actual - original) <= 2
                   for actual, original in zip(smoothed_bounds, aliased_bounds))
    finally:
        host.shutdown()


def test_real_prism_dialogs_follow_dark_and_light_themes_and_keep_actions(
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setTheme("dark")
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    theme = window.findChild(QObject, "prismTheme")
    create_dialog = window.findChild(QObject, "createProfileDialog")
    delete_dialog = window.findChild(QObject, "deleteModelDialog")
    error_dialog = window.findChild(QObject, "errorDialog")
    profile_name = window.findChild(QObject, "createProfileNameField")
    assert theme is not None
    assert create_dialog is not None
    assert delete_dialog is not None
    assert error_dialog is not None
    assert profile_name is not None

    rejected_events: list[bool] = []
    create_dialog.rejected.connect(lambda: rejected_events.append(True))
    _open_dialog(create_dialog)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    app.processEvents()
    assert create_dialog.property("visible") is False
    assert rejected_events == [True]
    assert controller.hasProfile is False

    _open_dialog(create_dialog)
    _assert_prism_dialog_palette(
        window,
        theme,
        "createProfileDialog",
        dark=True,
    )
    _click_quick_item(window, "createProfileDialogRejectButton")
    assert create_dialog.property("visible") is False
    assert controller.hasProfile is False

    _open_dialog(create_dialog)
    profile_name.setProperty("text", "弹窗动作测试")
    app.processEvents()
    _click_quick_item(window, "createProfileDialogAcceptButton")
    assert create_dialog.property("visible") is False
    assert controller.hasProfile is True
    assert controller.currentProfileName == "弹窗动作测试"

    _open_dialog(delete_dialog)
    _assert_prism_dialog_palette(
        window,
        theme,
        "deleteModelDialog",
        dark=True,
    )
    _click_quick_item(window, "deleteModelDialogRejectButton")
    assert delete_dialog.property("visible") is False
    assert error_dialog.property("visible") is False

    _open_dialog(delete_dialog)
    _click_quick_item(window, "deleteModelDialogAcceptButton")
    assert delete_dialog.property("visible") is False
    assert error_dialog.property("visible") is True
    assert "当前模型没有可删除的本地文件" in error_dialog.property(
        "errorMessage"
    )
    _assert_prism_dialog_palette(
        window,
        theme,
        "errorDialog",
        dark=True,
    )
    _click_quick_item(window, "errorDialogAcceptButton")
    assert error_dialog.property("visible") is False

    controller.setTheme("light")
    app.processEvents()
    assert theme.property("dark") is False
    for dialog, surface_name, close_button in (
        (create_dialog, "createProfileDialog", "createProfileDialogRejectButton"),
        (delete_dialog, "deleteModelDialog", "deleteModelDialogRejectButton"),
    ):
        _open_dialog(dialog)
        _assert_prism_dialog_palette(
            window,
            theme,
            surface_name,
            dark=False,
        )
        _click_quick_item(window, close_button)

    controller.reportHostError("浅色错误", "浅色主题仍使用 Prism 弹窗")
    app.processEvents()
    assert error_dialog.property("visible") is True
    _assert_prism_dialog_palette(
        window,
        theme,
        "errorDialog",
        dark=False,
    )
    _click_quick_item(window, "errorDialogAcceptButton")
    host.shutdown()


def test_real_number_steppers_stay_compact_in_wide_panels(tmp_path: Path) -> None:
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
    controller.setTheme("light")
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    window = host.window
    assert window is not None
    window.resize(1600, 900)
    app.processEvents()
    settings_panel = _find_quick_item(window, "settingsPrimaryPanel")
    theme = window.findChild(QObject, "prismTheme")
    assert settings_panel is not None
    assert theme is not None and theme.property("refraStyle") is True
    assert window.width() == 1600

    for page in ("CAPTURE", "TRANSLATION", "SETTINGS"):
        controller.setPage(page)
        app.processEvents()
    _wait_for_page_layout(window, settings_panel, app)

    def is_stepper(item: QObject) -> bool:
        name = item.objectName()
        return (
            item.metaObject().indexOfProperty("compactWidth") >= 0
            or (name.startswith("settings") and name.endswith("Stepper"))
        )

    steppers = [item for item in window.findChildren(QQuickItem) if is_stepper(item)]
    assert len(steppers) == 13
    assert float(settings_panel.property("width")) > 600
    assert float(settings_panel.property("width")) > 3 * max(
        stepper.property("compactWidth") or stepper.implicitWidth() for stepper in steppers
    )
    for stepper in steppers:
        width = stepper.width()
        setting_key = str(stepper.property("settingKey"))
        if setting_key.startswith("settings-"):
            assert width == stepper.implicitWidth() < 210
        elif setting_key.startswith("capture-"):
            assert stepper.property("compact") is True
            assert stepper.property("compactWidth") == 144
            assert width >= 144
        else:
            compact_width = float(stepper.property("compactWidth"))
            assert stepper.property("compact") is False
            assert compact_width in {176.0, 200.0}
            if stepper.property("flat") is True:
                assert width >= compact_width
            else:
                assert width == compact_width
        if stepper.isEnabled():
            value = int(stepper.property("value"))
            assert int(stepper.property("minimum")) <= value <= int(stepper.property("maximum"))

    calibration_stepper = window.findChild(QObject, "settingsCalibrationStepper")
    assert calibration_stepper is not None and calibration_stepper.isVisible()
    calibration_title = calibration_stepper.parentItem().findChild(QObject, "prismSettingsScheduleLabel")
    assert calibration_title is not None and calibration_title.isVisible()
    assert calibration_title.property("text") == "画面变化轮询"
    increase = calibration_stepper.findChild(QObject, "numberStepperIncrease")
    assert increase is not None and increase.isVisible()
    before = controller.changePollFps
    increase_point = increase.mapToScene(
        QPointF(increase.width() / 2, increase.height() / 2),
    ).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=increase_point)
    app.processEvents()
    assert controller.changePollFps == before + 1

    window.resize(980, 700)
    controller.setReducedMotion(True)
    window.update()
    QTest.qWait(20)
    app.processEvents()
    page_expectations = (
        ("CAPTURE", "captureSecondaryPanel", 4),
        ("TRANSLATION", "translationSecondaryPanel", 2),
        ("SETTINGS", "settingsPrimaryPanel", 6),
    )

    def scroll_stepper_into_view(panel: QQuickItem, stepper: QQuickItem) -> None:
        ancestor = stepper.parentItem()
        flickable = None
        while ancestor is not None and ancestor is not panel:
            if (
                ancestor.metaObject().indexOfProperty("contentY") >= 0
                and ancestor.metaObject().indexOfProperty("contentHeight") >= 0
            ):
                flickable = ancestor
                break
            ancestor = ancestor.parentItem()
        if flickable is None:
            return
        scroll_syncs = [
            item
            for item in panel.findChildren(QObject)
            if item.metaObject().indexOfProperty("restoring") >= 0
            and item.metaObject().indexOfProperty("active") >= 0
            and item.property("flickable") == flickable
        ]
        deadline = time.monotonic() + 2.5
        previous_geometry: tuple[float, ...] | None = None
        stable_frames = 0
        while time.monotonic() < deadline:
            app.processEvents()
            panel_origin = panel.mapToScene(QPointF(0, 0))
            flickable_origin = flickable.mapToScene(QPointF(0, 0))
            stepper_origin = stepper.mapToScene(QPointF(0, 0))
            panel_bottom = panel_origin.y() + float(panel.property("height"))
            flickable_bottom = flickable_origin.y() + float(flickable.property("height"))
            stepper_bottom = stepper_origin.y() + float(stepper.property("height"))
            visible = (
                stepper_origin.y() >= panel_origin.y() - 0.5
                and stepper_bottom <= panel_bottom + 0.5
                and stepper_origin.y() >= flickable_origin.y() - 0.5
                and stepper_bottom <= flickable_bottom + 0.5
            )
            restoring = any(
                sync.property("active") is True
                and sync.property("restoring") is True
                for sync in scroll_syncs
            )
            geometry = (
                float(flickable.property("height")),
                float(flickable.property("contentHeight")),
                float(flickable.property("contentY")),
                float(flickable_origin.y()),
                float(flickable.property("height")),
                float(panel_origin.y()),
                float(panel.property("height")),
                float(stepper_origin.y()),
                float(stepper.property("height")),
            )
            if visible and not restoring and geometry == previous_geometry:
                stable_frames += 1
                if stable_frames >= 2:
                    return
            else:
                stable_frames = 0

            if not visible:
                stepper_in_view = stepper.mapToItem(flickable, QPointF(0, 0))
                target_content_y = float(flickable.property("contentY"))
                if stepper_in_view.y() < 0:
                    target_content_y += stepper_in_view.y()
                elif (
                    stepper_in_view.y() + float(stepper.property("height"))
                    > flickable.property("height")
                ):
                    target_content_y += (
                        stepper_in_view.y()
                        + float(stepper.property("height"))
                        - float(flickable.property("height"))
                    )
                maximum_content_y = max(
                    0.0,
                    float(flickable.property("contentHeight"))
                    - float(flickable.property("height")),
                )
                flickable.setProperty(
                    "contentY",
                    max(0.0, min(maximum_content_y, target_content_y)),
                )
            previous_geometry = geometry
            QTest.qWait(20)

        raise AssertionError(
            "number stepper did not settle inside its panel after scrolling: "
            f"panel={panel_origin.y():.1f}..{panel_bottom:.1f}, "
            f"stepper={stepper_origin.y():.1f}..{stepper_bottom:.1f}, "
            f"flickable_height={flickable.property('height')}, "
            f"content_height={flickable.property('contentHeight')}, "
            f"content_y={flickable.property('contentY')}"
        )

    def assert_stepper_geometry(panel: QQuickItem, stepper: QQuickItem) -> None:
        scroll_stepper_into_view(panel, stepper)
        panel_origin = panel.mapToScene(QPointF(0, 0))
        panel_right = panel_origin.x() + float(panel.property("width"))
        panel_bottom = panel_origin.y() + float(panel.property("height"))
        stepper_origin = stepper.mapToScene(QPointF(0, 0))
        stepper_right = stepper_origin.x() + float(stepper.property("width"))
        stepper_bottom = stepper_origin.y() + float(stepper.property("height"))
        assert stepper_origin.x() >= panel_origin.x() - 0.5
        assert stepper_origin.y() >= panel_origin.y() - 0.5
        assert stepper_right <= panel_right + 0.5
        assert stepper_bottom <= panel_bottom + 0.5

        decrease = stepper.findChild(QObject, "numberStepperDecrease")
        editor = stepper.findChild(QObject, "numberStepperEditor")
        suffix = stepper.findChild(QObject, "numberStepperSuffix")
        increase = stepper.findChild(QObject, "numberStepperIncrease")
        assert decrease is not None
        assert editor is not None
        assert suffix is not None
        assert increase is not None
        schedule = str(stepper.property("settingKey")).startswith("settings-")
        ordered_children = [editor, decrease, increase] if schedule else [decrease, editor, increase]
        child_rects = []
        for child in ordered_children:
            child_origin = child.mapToItem(stepper, QPointF(0, 0))
            child_rect = (
                child_origin.x(),
                child_origin.y(),
                float(child.property("width")),
                float(child.property("height")),
            )
            child_rects.append(child_rect)
            assert child_rect[0] >= -0.5
            assert child_rect[1] >= -0.5
            assert child_rect[0] + child_rect[2] <= stepper.property("width") + 0.5
            assert child_rect[1] + child_rect[3] <= stepper.property("height") + 0.5
        for left_rect, right_rect in zip(child_rects, child_rects[1:]):
            assert left_rect[0] + left_rect[2] <= right_rect[0] + 0.5

        if schedule:
            editor_rect, decrease_rect, increase_rect = child_rects
            separator = stepper.findChild(QQuickItem, "numberStepperSeparator")
            assert separator is not None
            assert decrease_rect[2:] == increase_rect[2:] == (35.0, 34.0)
            assert separator.width() == 1
            assert separator.mapToItem(stepper, QPointF()).x() == decrease_rect[0] + decrease.width()
            assert increase_rect[0] == decrease_rect[0] + decrease.width() + separator.width()
            assert decrease_rect[0] - editor_rect[0] - editor_rect[2] == 14
            assert editor.property("font").pixelSize() == 25
            alignment = QQmlExpression(
                QQmlEngine.contextForObject(editor), editor, "Number(horizontalAlignment)",
            )
            assert alignment.evaluate() == (int(Qt.AlignmentFlag.AlignRight), False)
            assert suffix.isVisible()
            assert suffix.parentItem() == editor
            assert suffix.x() + suffix.width() == editor.width()
            assert suffix.y() + suffix.property("baselineOffset") == pytest.approx(
                editor.property("baselineOffset"),
            )
            assert editor.width() - editor.property("rightPadding") >= editor.property("contentWidth")
            return

        decrease_rect, editor_rect, increase_rect = child_rects
        assert abs(decrease_rect[2] - increase_rect[2]) <= 0.5
        left_gap = editor_rect[0] - (decrease_rect[0] + decrease_rect[2])
        right_gap = increase_rect[0] - (editor_rect[0] + editor_rect[2])
        assert abs(left_gap - right_gap) <= 0.5
        assert abs(
            decrease_rect[0]
            - (stepper.property("width") - increase_rect[0] - increase_rect[2])
        ) <= 1.0

        if stepper.property("suffix") and (stepper.property("flat") or not stepper.property("compact")):
            assert suffix.property("visible") is True
            assert suffix.parentItem() == editor
            suffix_origin = suffix.mapToItem(editor, QPointF(0, 0))
            assert suffix_origin.x() >= -0.5
            assert suffix_origin.y() >= -0.5
            assert (
                suffix_origin.x() + float(suffix.property("width"))
                <= editor.property("width") + 0.5
            )
            assert (
                suffix_origin.y() + float(suffix.property("height"))
                <= editor.property("height") + 0.5
            )

    for page, panel_name, expected_count in page_expectations:
        controller.setPage(page)
        window.update()
        QTest.qWait(20)
        app.processEvents()
        panel = _find_quick_item(window, panel_name)
        assert panel is not None
        page_steppers = [
            item
            for item in panel.findChildren(QQuickItem)
            if is_stepper(item)
        ]
        assert len(page_steppers) == expected_count
        expected_names = {
            str(stepper.property("accessibleName")) for stepper in page_steppers
        }
        assert len(expected_names) == expected_count
        checked_names = set()
        visibility_states = (
            ("external", "builtin")
            if page == "TRANSLATION"
            else (True, False) if page == "SETTINGS" else (None,)
        )
        for state in visibility_states:
            if page == "TRANSLATION":
                controller.setBackend(state)
            elif page == "SETTINGS":
                controller.setDynamicRoiEnabled(state)
            window.update()
            QTest.qWait(20)
            app.processEvents()
            for stepper in page_steppers:
                if stepper.property("visible") is not True:
                    continue
                assert_stepper_geometry(panel, stepper)
                checked_names.add(str(stepper.property("accessibleName")))
        assert checked_names == expected_names
    host.shutdown()


@pytest.mark.parametrize("window_size", [(980, 700), (1280, 820)])
def test_real_dohna_home_and_inner_navigation_keep_separate_hit_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, window_size: tuple[int, int],
) -> None:
    if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        pytest.skip("Dohna menu geometry is verified with native Windows rendering")
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(config_path, load_config(config_path), "game", display_name="测试游戏")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_DOHNA)
    controller.setTheme("light")
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        window.resize(max(window_size[0], window.minimumWidth()), window_size[1])
        host.show()
        QTest.qWait(80)
        theme = window.findChild(QObject, "dohnaTheme")
        pages = ("HOME", "CAPTURE", "OCR", "TRANSLATION", "OVERLAY", "CACHE", "SETTINGS")

        # HOME now uses its own full-canvas slanted menu. Exercise all seven
        # real hit targets before checking the persistent inner-page navigation.
        home_stage = _find_quick_item(window, "dohnaHomeStage")
        left_menu = _find_quick_item(window, "dohnaHomeLeftMenuGroup")
        right_menu = _find_quick_item(window, "dohnaHomeRightMenuGroup")
        assert home_stage is not None and home_stage.isVisible()
        assert left_menu is not None and left_menu.isVisible()
        assert right_menu is not None and right_menu.isVisible()
        assert left_menu.property("rotation") == pytest.approx(14)
        assert right_menu.property("rotation") == pytest.approx(14)
        for key, page in (
            ("capture", "CAPTURE"),
            ("ocr", "OCR"),
            ("translation", "TRANSLATION"),
            ("overlay", "OVERLAY"),
            ("cache", "CACHE"),
            ("settings", "SETTINGS"),
            ("preferences", None),
        ):
            assert controller.currentPage == "HOME"
            home_button = _find_quick_item(window, f"dohnaHomeMenuButton_{key}")
            assert home_button is not None and home_button.isVisible() and home_button.isEnabled()
            hit_point = home_button.mapToScene(
                QPointF(home_button.width() / 2, home_button.height() / 2),
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=hit_point)
            app.processEvents()
            if page is None:
                preferences = window.findChild(QObject, "refraPreferencesDialog")
                assert preferences is not None and preferences.property("visible") is True
                accept = _find_quick_item(window, "refraPreferencesDialogAcceptButton")
                assert accept is not None and accept.isVisible()
                accept_point = accept.mapToScene(
                    QPointF(accept.width() / 2, accept.height() / 2),
                ).toPoint()
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=accept_point)
                app.processEvents()
                assert preferences.property("visible") is False
            else:
                assert controller.currentPage == page
                home_navigation_button = _find_quick_item(window, "navigationButton0")
                assert home_navigation_button is not None and home_navigation_button.isVisible()
                home_point = home_navigation_button.mapToScene(
                    QPointF(home_navigation_button.width() / 2, home_navigation_button.height() / 2),
                ).toPoint()
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=home_point)
                app.processEvents()
                assert controller.currentPage == "HOME"

        profile_button = _find_quick_item(window, "dohnaHomeProfileButton")
        bottom_bar = _find_quick_item(window, "dohnaHomeBottomBar")
        assert profile_button is not None and profile_button.isVisible()
        assert bottom_bar is not None and bottom_bar.isVisible()
        profile_origin = profile_button.mapToItem(home_stage, QPointF(0, 0))
        bottom_origin = bottom_bar.mapToItem(home_stage, QPointF(0, 0))
        assert profile_origin.y() + profile_button.height() <= bottom_origin.y()
        profile_point = profile_button.mapToScene(
            QPointF(profile_button.width() / 2, profile_button.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=profile_point)
        app.processEvents()
        profile_overlay = _find_quick_item(window, "dohnaHomeProfileOverlay")
        current_profile = _find_quick_item(window, "dohnaHomeChooseProfile_0")
        assert profile_overlay is not None and profile_overlay.isVisible()
        assert current_profile is not None and current_profile.isVisible()
        profile_choice_point = current_profile.mapToScene(
            QPointF(current_profile.width() / 2, current_profile.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=profile_choice_point)
        app.processEvents()
        assert controller.currentProfileName == "测试游戏"
        assert profile_overlay.isVisible() is False

        home_capture = _find_quick_item(window, "dohnaHomeMenuButton_capture")
        assert home_capture is not None and home_capture.isVisible()
        home_capture_point = home_capture.mapToScene(
            QPointF(home_capture.width() / 2, home_capture.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=home_capture_point)
        app.processEvents()
        assert controller.currentPage == "CAPTURE"

        header = _find_quick_item(window, "pageHeaderBar")
        footer = _find_quick_item(window, "dohnaInnerFooter")
        poster = _find_quick_item(window, "dohnaPagePoster")
        stack = _find_quick_item(window, "pageStack")
        assert all(item is not None and item.isVisible() for item in (header, footer, poster, stack))
        assert window.minimumWidth() == 980
        assert header.height() + footer.height() + poster.height() == window.height()
        expected_page_names = ("总览", "画面捕获", "文字识别", "译文设置", "字幕叠加", "翻译缓存", "高级设置")
        previous_edge = 0.0
        for index, (page, page_name) in enumerate(zip(pages, expected_page_names)):
            button = _find_quick_item(window, f"navigationButton{index}")
            assert button is not None and button.isVisible()
            rect = button.mapRectToItem(header, button.boundingRect())
            assert rect.left() >= previous_edge
            assert rect.top() >= 0 and rect.bottom() <= header.height()
            previous_edge = rect.right()
            label = button.findChild(QQuickItem, "dohnaShellButtonLabel")
            assert label.property("text") == page_name
            assert label.property("lineCount") == 1
            assert label.property("truncated") is False
            label_rect = label.mapRectToItem(button, label.boundingRect())
            assert button.boundingRect().contains(label_rect)
            if index == 0:
                continue
            _click_quick_item(window, f"navigationButton{index}")
            assert controller.currentPage == page
            assert stack.property("currentIndex") == index
            assert button.property("selected") is True
            path = button.findChild(QObject, "dohnaShellButtonPath")
            assert QColor(path.property("fillColor")) == QColor(theme.property("innerInk"))
            assert QColor(label.property("color")) == QColor(theme.property("innerPaper"))

        profile = _find_quick_item(window, "activeProfileName")
        assert profile.property("text") == controller.currentProfileName
        assert profile.mapToItem(header, QPointF()).x() >= previous_edge

        capture_button = _find_quick_item(window, "navigationButton1")
        capture_button.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        app.processEvents()
        assert controller.currentPage == "CAPTURE"

        for name in ("saveAllButton", "startLiveButton"):
            button = _find_quick_item(window, name)
            assert button is not None and button.isEnabled()
            assert button.property("rotation") == 0
            assert footer.boundingRect().contains(button.mapRectToItem(footer, button.boundingRect()))
            path = button.findChild(QObject, "dohnaShellButtonPath")
            assert path is not None
            top_left = (float(path.property("startX")), float(path.property("startY")))
            points = [
                (float(line.property("x")), float(line.property("y")))
                for line in path.children()
                if line.metaObject().className().startswith("QQuickPathLine")
            ]
            top_right, bottom_right, bottom_left, close = points
            assert close == pytest.approx(top_left)
            assert bottom_left[0] < top_left[0]
            assert bottom_right[0] - top_right[0] == pytest.approx(bottom_left[0] - top_left[0])
            assert bottom_right[1] - top_right[1] == pytest.approx(bottom_left[1] - top_left[1])

        controller.setSkin(SKIN_PRISM)
        app.processEvents()
        theme = _theme_for_skin(window, SKIN_PRISM)
        assert theme is not None and theme.property("refraStyle") is True
        p3_sidebar_buttons = [
            _find_quick_item(window, f"navigationButton{i}")
            for i in range(len(pages))
        ]
        assert all(button is not None and button.isVisible() for button in p3_sidebar_buttons)
        p3_rail = p3_sidebar_buttons[0].parentItem().parentItem().parentItem()
        assert p3_rail.property("clip") is False
        for index, button in enumerate(p3_sidebar_buttons):
            expected_tilt = -4.0 if index % 2 == 0 else -6.2
            assert button.property("rotation") == pytest.approx(expected_tilt)
            assert button.height() == 66

        sidebar_target = p3_sidebar_buttons[-1]
        sidebar_point = sidebar_target.mapToScene(
            QPointF(sidebar_target.width() / 2, sidebar_target.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=sidebar_point)
        app.processEvents()
        assert controller.currentPage == "SETTINGS"

        controller.setPage("HOME")
        app.processEvents()
        hero_menu = _find_quick_item(window, "refraDarkNavigationMenu")
        assert hero_menu is not None and hero_menu.isVisible()
        assert hero_menu.property("clip") is False
        for index, page in enumerate(pages):
            controller.setPage("HOME")
            app.processEvents()
            hero_button = _find_quick_item(window, f"refraDarkNavigationButton{index}")
            assert hero_button is not None and hero_button.isVisible()
            assert hero_button.property("rotation") == pytest.approx(-5)
            slot = _find_quick_item(window, f"refraDarkNavigationSlot{index}")
            assert slot is not None
            assert hero_button.height() == pytest.approx(slot.height())
            hero_center = hero_button.mapToScene(
                QPointF(hero_button.width() / 2, hero_button.height() / 2),
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=hero_center)
            app.processEvents()
            assert controller.currentPage == page
    finally:
        host.shutdown()


def test_real_dohna_coordinate_stepper_keeps_bounds_and_input(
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
    controller.setSkin(SKIN_DOHNA)
    controller.setReducedMotion(True)
    controller.setCaptureRegion(10, 20, 640, 180)
    controller.setPage("CAPTURE")
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    fields = _find_quick_item(window, "captureRegionFields")
    assert fields is not None
    _wait_for_page_layout(window, fields, app)
    stepper = next(
        item for item in fields.childItems() if item.property("settingKey") == "capture-left"
    )
    decrease = stepper.findChild(QObject, "numberStepperDecrease")
    increase = stepper.findChild(QObject, "numberStepperIncrease")
    editor = stepper.findChild(QObject, "numberStepperEditor")
    rule = _find_quick_item(stepper, "captureCoordinateLine")
    assert decrease is not None
    assert increase is not None
    assert editor is not None
    assert rule is not None and rule.isVisible()
    assert rule.width() == pytest.approx(stepper.width())
    editor.forceActiveFocus()
    app.processEvents()
    assert rule.property("focused") is True

    controller.setCaptureRegion(0, 20, 640, 180)
    app.processEvents()
    assert stepper.property("value") == 0
    assert decrease.property("enabled") is False
    assert rule.property("visible") is True

    editor.forceActiveFocus()
    maximum_left = controller.captureDisplayWidth - controller.captureWidth
    editor.setProperty("text", str(maximum_left))
    QTest.keyClick(window, Qt.Key.Key_Return)
    app.processEvents()
    assert controller.captureLeft == maximum_left
    assert stepper.property("value") == maximum_left
    assert increase.property("enabled") is False
    assert rule.property("visible") is True

    maximum_point = increase.mapToScene(
        QPointF(increase.width() / 2, increase.height() / 2)
    ).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=maximum_point)
    app.processEvents()
    assert controller.captureLeft == maximum_left

    controller.useFullScreen()
    app.processEvents()
    assert stepper.property("enabled") is False
    assert rule.property("visible") is True
    assert decrease.property("enabled") is False
    assert increase.property("enabled") is False
    host.shutdown()


@pytest.mark.parametrize("theme_name", ["dark", "light"])
@pytest.mark.parametrize("window_size", [(980, 700), (1280, 820), (1600, 900)])
def test_capture_fields_use_two_rows_and_keep_geometry_clear(
    tmp_path: Path,
    theme_name: str,
    window_size: tuple[int, int],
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
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    controller.setCaptureRegion(30, 40, 640, 180)
    controller.setPage("CAPTURE")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        window = host.window
        assert window is not None
        window.resize(*window_size)
        panel = _find_quick_item(window, "captureSecondaryPanel")
        assert panel is not None
        _wait_for_page_layout(window, panel, app)
        steppers = {
            str(item.property("settingKey")): item
            for item in panel.findChildren(QQuickItem)
            if item.metaObject().indexOfProperty("compactWidth") >= 0
        }
        assert set(steppers) == {
            "capture-left", "capture-top", "capture-width", "capture-height",
        }
        origins = {
            key: stepper.mapToScene(QPointF(0, 0))
            for key, stepper in steppers.items()
        }
        left = origins["capture-left"]
        top = origins["capture-top"]
        width = origins["capture-width"]
        height = origins["capture-height"]
        assert math.isclose(left.y(), top.y(), abs_tol=0.5)
        assert math.isclose(width.y(), height.y(), abs_tol=0.5)
        assert math.isclose(left.x(), width.x(), abs_tol=0.5)
        assert math.isclose(top.x(), height.x(), abs_tol=0.5)
        assert left.x() + steppers["capture-left"].width() < top.x()
        assert left.y() + steppers["capture-left"].height() < width.y()

        panel_origin = panel.mapToScene(QPointF(0, 0))
        scroll = _find_quick_item(panel, "captureSettingsScroll")
        assert scroll is not None
        select_action = _find_quick_item(scroll, "captureCustomAction")
        assert select_action is not None and select_action.isVisible() and select_action.isEnabled()
        assert select_action.property("text") == "重新框选区域"
        assert scroll.property("contentY") == 0
        for control in (*steppers.values(), select_action):
            viewport_origin = control.mapToItem(scroll, QPointF(0, 0))
            assert viewport_origin.y() >= 0
            assert viewport_origin.y() + control.height() <= scroll.height()
        bar = _find_quick_item(scroll, "prismScrollBar")
        assert bar is not None
        assert bar.isVisible() == (float(scroll.property("contentHeight")) > scroll.height())
        lane_left = bar.mapToScene(QPointF(0, 0)).x()
        content = scroll.property("contentItem")
        form = next(child for child in content.childItems() if child.width() > 30)
        for child in form.childItems():
            if child.isVisible():
                origin = child.mapToScene(QPointF(0, 0))
                assert origin.x() + child.width() <= lane_left - 7.5
        for key, stepper in steppers.items():
            origin = origins[key]
            assert stepper.width() >= 144
            assert stepper.width() == pytest.approx(steppers["capture-left"].width(), abs=1)
            assert origin.x() >= panel_origin.x()
            assert origin.y() >= panel_origin.y()
            assert origin.x() + stepper.width() <= panel_origin.x() + panel.width()
            assert origin.x() + stepper.width() <= lane_left - 7.5
            assert origin.y() + stepper.height() <= panel_origin.y() + panel.height()
            editor = stepper.findChild(QQuickItem, "numberStepperEditor")
            suffix = stepper.findChild(QQuickItem, "numberStepperSuffix")
            assert editor is not None
            assert suffix is not None
            editor.forceActiveFocus()
            editor.setProperty("text", "32768")
            app.processEvents()
            # Windows' offscreen backend can report synthetic glyph widths
            # when no system font resolves; keep geometry and input checks.
            if QFontInfo(editor.property("font")).pixelSize() >= 0:
                assert (
                    float(editor.property("contentWidth"))
                    + float(editor.property("leftPadding"))
                    + float(editor.property("rightPadding"))
                    <= editor.width()
                )
            assert suffix.property("visible") is False
            editor.setProperty("text", str(stepper.property("value")))

        # Click each narrow button and verify it still edits the correct field.
        controller.setCaptureRegion(30, 40, 640, 180)
        app.processEvents()
        for stepper in steppers.values():
            original = int(stepper.property("value"))
            for button_name, expected in (
                ("numberStepperIncrease", original + 10),
                ("numberStepperDecrease", original),
            ):
                button = stepper.findChild(QQuickItem, button_name)
                assert button is not None
                point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point.toPoint())
                app.processEvents()
                assert stepper.property("value") == expected

        theme = window.findChild(QObject, "prismTheme")
        surface = _find_quick_item(window, "captureGeometrySurface")
        outline = _find_quick_item(window, "captureDisplayOutline")
        dots = _find_quick_item(window, "captureDotGrid")
        preview = _find_quick_item(window, "captureRegionPreview")
        readout = _find_quick_item(window, "captureSizeReadout")
        assert all(item is not None for item in (theme, surface, outline, dots, preview, readout))
        assert outline.property("color") == theme.property("workspaceRaised")
        assert QQmlProperty(surface, "border.width").read() == 0
        assert QQmlProperty(outline, "border.width").read() == 0
        assert QQmlProperty(preview, "border.width").read() == 0
        assert dots.isVisible()
        assert readout.property("text") == "640 × 180"
        assert preview.property("visible") is True
        assert window.findChild(QObject, "opticalStage") is None

        controller.useFullScreen()
        app.processEvents()
        assert preview.property("visible") is False
        assert not readout.isVisible()
        assert all(stepper.property("enabled") is False for stepper in steppers.values())
        controller.setPage("HOME")
        app.processEvents()
        assert window.findChild(QObject, "opticalStage") is None
    finally:
        host.shutdown()


def test_real_prism_ocr_slider_press_feedback_uses_skin_accent(tmp_path: Path) -> None:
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
    controller.setPage("OCR")
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    slider = _find_quick_item(window, "ocrQualitySlider")
    theme = _theme_for_skin(window, SKIN_PRISM)
    assert isinstance(slider, QQuickItem)
    assert theme is not None
    painted_handle = _find_quick_item(slider, "prismSliderSlantedHandle")
    assert painted_handle is not None and painted_handle.isVisible()
    point = _slider_scene_point(slider, float(slider.property("visualPosition")))

    QTest.mouseMove(window, point)
    QTest.mousePress(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        point,
    )
    app.processEvents()
    assert slider.property("pressed") is True
    assert QColor(painted_handle.property("fill")) == QColor(theme.property("accent"))

    QTest.mouseRelease(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        point,
    )
    app.processEvents()
    assert slider.property("pressed") is False
    assert QColor(painted_handle.property("fill")) == QColor(theme.property("accentText"))
    host.shutdown()


def test_real_last_run_snapshot_renders_all_output_pages_in_minimum_window(
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    save_snapshot(
        profile.directory,
        new_snapshot(
            tuple(
                SnapshotEntry(
                    f"track-{index}",
                    index,
                    f"原文 {index}",
                    "这是一段较长的上次运行译文，用于验证页面不会因为长文本而溢出。" * 2,
                    0.8,
                    (20, index * 45, 420, index * 45 + 35),
                )
                for index in range(3)
            ),
            tuple(CacheHit(f"缓存原文 {index}", 5 - index) for index in range(5)),
            ocr_peak_seconds=0.4,
            llm_peak_seconds=2.5,
            canvas_size=(800, 600),
            capture_geometry=SnapshotCaptureGeometry(
                screen_size=(1600, 900), region=(200, 100, 1000, 700),
            ),
        ),
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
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
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    theme = window.findChild(QObject, "prismTheme")
    assert theme is not None
    accent_text = QColor(theme.property("accentText"))
    window.resize(980, 700)
    app.processEvents()
    assert window.width() >= 980
    assert window.height() >= 700

    home_summary = _find_quick_item(window, "refraDarkHomeSummary")
    home_metrics = _find_quick_item(window, "refraDarkLastRunMetrics")
    assert home_summary is not None and home_summary.isVisible()
    assert home_metrics is not None and home_metrics.isVisible()
    assert controller.lastRunAvailable is True
    assert home_metrics.property("text") == "上次运行 OCR 400 ms / LLM 2.50 s"
    controller._live_process = SimpleNamespace(poll=lambda: None)
    controller._set_run_state("正在翻译", "success", True)
    app.processEvents()
    run_state = _find_quick_item(window, "refraDarkRunState")
    assert run_state is not None and run_state.isVisible()
    assert run_state.property("text") == "正在翻译"
    assert QColor(run_state.property("color")) == accent_text
    controller._live_process = None
    controller._set_run_state("待启动", "neutral", False)
    app.processEvents()

    controller.setPage("OCR")
    app.processEvents()
    ocr_list = window.findChild(QObject, "ocrLastRunList")
    assert ocr_list is not None
    assert ocr_list.property("visible") is True
    ocr_status = _visible_text_items(
        ocr_list, f"{controller.lastRunStatus} · 3 条识别结果"
    )
    assert len(ocr_status) == 1
    assert QColor(ocr_status[0].property("color")) == QColor(theme.property("textSoft"))
    assert len(_visible_text_items(ocr_list, "置信度")) == 1
    controller.setPage("TRANSLATION")
    app.processEvents()
    translation_list = window.findChild(QObject, "translationLastRunList")
    assert translation_list is not None
    assert translation_list.property("visible") is True
    translation_status = _visible_text_items(
        translation_list,
        f"{controller.lastRunStatus} · 3 条译文",
    )
    assert len(translation_status) == 1
    assert QColor(translation_status[0].property("color")) == QColor(theme.property("textSoft"))
    primary = _find_quick_item(window, "translationPrimaryPanel")
    assert primary is not None
    connection_label = _visible_text_items(primary, "外部 API")
    assert len(connection_label) == 1
    assert QColor(connection_label[0].property("color")) == QColor(theme.property("text"))
    controller.setPage("OVERLAY")
    app.processEvents()
    controller.setOverlayOpacity(0.1)
    app.processEvents()
    canvas = window.findChild(QObject, "overlayLastRunCanvas")
    canvas_item = _find_quick_item(window, "overlayLastRunCanvas")
    drawn_canvas = _find_quick_item(window, "overlayCanvas")
    assert canvas is not None
    assert canvas_item is not None
    assert drawn_canvas is not None
    assert _find_quick_item(window, "overlayCanvasMask") is None
    _wait_for_page_layout(window, canvas_item, app)
    assert float(drawn_canvas.property("width")) <= float(canvas_item.property("width"))
    assert float(drawn_canvas.property("height")) <= float(canvas_item.property("height"))
    entries = _find_quick_items(window, "overlayLastRunEntry")
    assert len(entries) == 3
    canvas_width = float(drawn_canvas.property("width"))
    canvas_height = float(drawn_canvas.property("height"))
    for entry in entries:
        for name in ("x", "y", "width", "height"):
            value = float(entry.property(name))
            assert math.isfinite(value)
        assert float(entry.property("width")) > 0
        assert float(entry.property("height")) > 0
        assert 0 <= float(entry.property("x")) <= canvas_width
        assert 0 <= float(entry.property("y")) <= canvas_height
        assert float(entry.property("x")) + float(entry.property("width")) <= canvas_width + 1e-6
        assert float(entry.property("y")) + float(entry.property("height")) <= canvas_height + 1e-6
        assert math.isclose(
            float(entry.property("maskOpacity")),
            controller.overlayOpacity,
            abs_tol=1e-6,
        )
        background = entry.property("color")
        assert background.red() == 0
        assert background.green() == 0
        assert background.blue() == 0
        assert math.isclose(
            background.alphaF(),
            controller.overlayOpacity,
            abs_tol=1 / 255,
        )
        frame_color = QQmlProperty(entry, "border.color").read()
        assert 0 < frame_color.alphaF() <= 0.25
    controller.setOverlayOpacity(0.8)
    app.processEvents()
    assert all(
        math.isclose(
            float(entry.property("maskOpacity")),
            0.8,
            abs_tol=1e-6,
        )
        for entry in entries
    )
    assert qml_warnings == []
    controller.setPage("CACHE")
    app.processEvents()
    cache_hits = _find_quick_item(window, "cacheLastRunList")
    cache_summary = _find_quick_item(window, "cacheSummaryStrip")
    cache_scope = _find_quick_item(window, "cacheRunRankingLabel")
    cache_total = _find_quick_item(window, "cacheCumulativeLabel")
    assert cache_hits is not None
    assert cache_summary is not None
    assert cache_scope is not None and cache_scope.property("text") == "上次运行命中"
    assert cache_total is not None and cache_total.property("text") == "当前游戏累计"
    assert cache_hits.property("visible") is True
    _wait_for_page_layout(window, cache_hits, app)
    assert cache_summary.mapToItem(cache_hits, QPointF(0, 0)).y() < 0
    unavailable_titles = _find_quick_items(window, "unavailableStateTitle")
    assert not any(
        title.property("text") == "暂不支持浏览自动缓存明细"
        for title in unavailable_titles
    )
    corrections = _find_quick_item(window, "correctionsEditor")
    assert corrections is not None and corrections.isVisible() is False
    assert _find_quick_item(window, "cacheCorrectionsExpandButton") is not None

    window.resize(1280, 820)
    controller.setPage("HOME")
    app.processEvents()
    home = _find_quick_item(window, "refraDarkHome")
    assert home is not None and home.isVisible()

    controller.setReducedMotion(True)
    controller.setSkin(SKIN_DOHNA)
    window.resize(980, 700)
    app.processEvents()
    _click_quick_item(window, "dohnaHomeMenuButton_ocr")
    _click_quick_item(window, "dohnaOcrHistoryTab")
    dohna_ocr = _find_quick_item(window, "ocrLastRunList")
    assert dohna_ocr is not None and dohna_ocr.isVisible()
    assert _visible_text_items(dohna_ocr, f"{controller.lastRunStatus} · 3 条识别结果")

    _click_quick_item(window, "navigationButton3")
    _click_quick_item(window, "translationTab-glossary")
    dohna_translation = _find_quick_item(window, "translationLastRunList")
    assert dohna_translation is not None and dohna_translation.isVisible()
    assert _visible_text_items(dohna_translation, f"{controller.lastRunStatus} · 3 条译文")

    _click_quick_item(window, "navigationButton4")
    canvas = _find_quick_item(window, "overlayCanvas")
    assert canvas is not None
    _wait_for_page_layout(window, canvas, app)
    dohna_entries = _find_quick_items(window, "overlayLastRunEntry")
    assert len(dohna_entries) == 3
    assert all(entry.isVisible() and entry.width() > 0 and entry.height() > 0 for entry in dohna_entries)

    _click_quick_item(window, "navigationButton5")
    disclosure = _find_quick_item(window, "cacheToggleLastRun")
    cache_scroll = _find_quick_item(window, "cachePageScroll")
    assert disclosure is not None and cache_scroll is not None
    _scroll_control_into_view(window, cache_scroll, disclosure, app)
    _click_quick_item(window, "cacheToggleLastRun")
    dohna_hits = _find_quick_item(window, "cacheLastRunHits")
    assert dohna_hits is not None and dohna_hits.isVisible()
    hit_sources = _find_quick_items(dohna_hits, "cacheHitSource")
    assert any(item.isVisible() and item.property("text") == "缓存原文 0" for item in hit_sources)
    assert qml_warnings == []
    host.shutdown()


@pytest.mark.parametrize(
    ("theme_name", "width", "height"),
    [
        ("dark", 980, 700),
        ("light", 980, 700),
        ("dark", 1280, 820),
        ("light", 1280, 820),
    ],
)
def test_prism_home_summary_and_apply_share_a_baseline_with_long_model_names(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme_name: str,
    width: int,
    height: int,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="首页验收配置",
    )
    save_snapshot(
        profile.directory,
        new_snapshot(
            (
                SnapshotEntry(
                    "fixture-track",
                    1,
                    "fixture source",
                    "fixture translation",
                    0.98,
                    (0, 0, 100, 32),
                ),
            ),
            (),
            ocr_peak_seconds=2.23,
            llm_peak_seconds=45.67,
            canvas_size=(1280, 720),
        ),
    )
    save_gui_preferences(
        config_path,
        GuiPreferences(
            theme=theme_name,
            skin=SKIN_PRISM,
            hotkey="Shift+S",
            last_profile_id="game",
        ),
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setReducedMotion(True)
    controller.setBackend("builtin")
    controller.setBuiltinModel("Hy-MT2-1.8B-Q8_0.gguf")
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
    try:
        host.show()
        window = host.window
        assert window is not None
        window.resize(max(width, window.minimumWidth()), height)
        QTest.qWait(30)
        app.processEvents()

        model_name = _find_quick_item(window, "refraDarkModelName")
        summary = _find_quick_item(window, "refraDarkHomeSummary")
        ocr = _find_quick_item(window, "refraDarkOcrStatus")
        metrics = _find_quick_item(window, "refraDarkLastRunMetrics")
        apply = _find_quick_item(window, "prismHomeApplyLabel")
        assert all(item is not None and item.isVisible() for item in (summary, ocr, model_name, metrics, apply))
        assert ocr.property("text") == f"OCR {controller.ocrDevice} · {controller.detectionMaxSide} px"
        assert model_name.property("text") == "Hy-MT2-1.8B-Q8_0.gguf"
        assert not model_name.property("truncated")
        assert metrics.property("text") == "上次运行 OCR 2.23 s / LLM 45.67 s"
        assert not metrics.property("truncated")
        assert _find_quick_item(window, "refraDarkLastRunHotkey") is None

        labels = (ocr, model_name, metrics, apply)
        baselines = [
            label.mapToScene(QPointF(0, label.property("baselineOffset"))).y()
            for label in labels
        ]
        assert max(baselines) - min(baselines) <= 1
        assert len({label.property("font").pixelSize() for label in labels}) == 1
        assert all(label.property("lineCount") == 1 for label in labels)

        height_before = summary.height()
        long_model = "provider-region/Hy-MT2-1.8B-Q8_0.gguf/" * 12
        controller.setBackend("external")
        controller.setModel(long_model)
        app.processEvents()
        assert model_name.property("text") == long_model
        assert model_name.property("truncated")
        assert summary.height() == pytest.approx(height_before)
        assert not metrics.property("truncated")
        assert not qml_warnings
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin,theme_name", [
    (SKIN_PRISM, "dark"), (SKIN_PRISM, "light"),
])
def test_ocr_scrollbar_has_clear_lane_and_drags_content(
    tmp_path: Path, skin: str, theme_name: str,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(config_path, load_config(config_path), "scroll-test")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(skin)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    controller.setPage("OCR")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        window.resize(max(980, window.minimumWidth()), 700)
        host.show()
        panel = _find_quick_item(window, "ocrSecondaryPanel")
        scroll = _find_quick_item(window, "ocrSettingsScroll")
        assert panel is not None and scroll is not None
        _wait_for_page_layout(window, panel, app)
        bar = _find_quick_item(scroll, "prismScrollBar")
        assert bar is not None and bar.isVisible()
        assert scroll.property("contentHeight") > scroll.height()
        content = scroll.property("contentItem")
        form = next(child for child in content.childItems() if child.width() > 30)
        lane_left = bar.mapToItem(scroll, QPointF(0, 0)).x()
        assert form.width() <= lane_left - 8 + 0.5
        for child in form.childItems():
            if child.isVisible():
                origin = child.mapToItem(scroll, QPointF(0, 0))
                assert origin.x() + child.width() <= lane_left - 7.5
        thumb = _find_quick_item(bar, "prismScrollThumb")
        assert thumb is not None
        assert thumb.property("radius") == 0
        _assert_scroll_thumb_inside_track(bar)
        start = thumb.mapToScene(QPointF(thumb.width() / 2, thumb.height() / 2)).toPoint()
        QTest.mouseMove(window, start)
        QTest.qWait(30)
        assert bar.property("hovered")
        theme = bar.property("theme")
        assert thumb.property("color") == theme.property("accent")
        _assert_scroll_thumb_inside_track(bar)
        QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(window, start + QPoint(0, 45), delay=30)
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=start + QPoint(0, 45))
        app.processEvents()
        assert scroll.property("contentY") > 0
        assert bar.property("position") > 0
        _assert_scroll_thumb_inside_track(bar)
    finally:
        host.shutdown()


@pytest.mark.parametrize("theme_name", ("dark", "light"))
def test_nearly_fitting_pages_compact_spacing_before_requiring_scroll(
    tmp_path: Path,
    theme_name: str,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    save_snapshot(
        profile.directory,
        new_snapshot(
            (SnapshotEntry("track", 0, "原文", "译文", 0.9, (20, 40, 420, 75)),),
            (),
            ocr_peak_seconds=0.4,
            llm_peak_seconds=2.5,
        ),
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        window = host.window
        assert window is not None
        theme = window.findChild(QObject, "prismTheme")
        assert theme is not None
        if theme.property("refraStyle") is True:
            dark_home = _find_quick_item(window, "refraDarkHome")
            backdrop = _find_quick_item(window, "prismHomeBackdrop")
            summary = _find_quick_item(window, "refraDarkHomeSummary")
            picker = _find_quick_item(window, "prismHomeProfileButton")
            hero_image = _find_quick_item(window, "refraDarkHeroImage")
            assert all(item is not None for item in (dark_home, backdrop, summary, picker, hero_image))
            for size in ((980, 700), (1100, 760), (1280, 820)):
                window.resize(*size)
                _wait_for_page_layout(window, dark_home, app)
                assert dark_home.isEnabled()
                assert (backdrop.width(), backdrop.height()) == pytest.approx(size)
                for item in (summary, picker, hero_image):
                    assert item.isVisible() and item.height() > 0
                    origin = item.mapToItem(dark_home, QPointF(0, 0))
                    assert origin.x() >= -0.5 and origin.y() >= -0.5
                    assert origin.x() + item.width() <= dark_home.width() + 0.5
                    assert origin.y() + item.height() <= dark_home.height() + 0.5
                assert hero_image.property("source").toString().endswith("refra-hero-dark.png")
                hero_image_ready = QQmlExpression(
                    host._engine.rootContext(), hero_image, "Number(status) === 1"
                )
                ready = hero_image_ready.evaluate()
                assert not hero_image_ready.hasError()
                assert ready == (True, False)
                for name in [f"refraDarkNavigationButton{i}" for i in range(7)] + ["refraDarkPreferencesButton"]:
                    button = _find_quick_item(window, name)
                    assert button is not None and button.isVisible() and button.width() > 0
        else:
            home_panel = _find_quick_item(window, "homePrimaryPanel")
            home_scroll = _find_quick_item(window, "homePrimaryScroll")
            hero = _find_quick_item(window, "homeRunHero")
            footnote = _find_quick_item(window, "homeLastRunFootnote")
            assert all(item is not None for item in (home_panel, home_scroll, hero, footnote))
            for size in ((980, 700), (1100, 760), (1280, 820)):
                window.resize(*size)
                _wait_for_page_layout(window, home_panel, app)
                assert home_scroll.property("contentHeight") <= home_scroll.height()
                assert home_scroll.property("contentY") == 0
                footnote_origin = footnote.mapToItem(home_scroll, QPointF(0, 0))
                assert footnote_origin.y() + footnote.height() <= home_scroll.height()
                assert hero.property("font").pixelSize() >= 40
                for group_name in ("homeOcrSignalGroup", "homeTranslationSignalGroup"):
                    group = _find_quick_item(window, group_name)
                    assert group is not None
                    for text in group.findChildren(QQuickItem):
                        if text.metaObject().indexOfProperty("font") < 0 or not text.isVisible():
                            continue
                        origin = text.mapToItem(group, QPointF(0, 0))
                        assert origin.y() >= 0
                        assert origin.y() + text.height() <= group.height()

        controller.setPage("OCR")
        ocr_panel = _find_quick_item(window, "ocrSecondaryPanel")
        ocr_scroll = _find_quick_item(window, "ocrSettingsScroll")
        assert ocr_panel is not None
        assert ocr_scroll is not None
        _wait_for_page_layout(window, ocr_panel, app)
        assert ocr_scroll.property("contentHeight") <= ocr_scroll.height()
        assert ocr_scroll.property("contentY") == 0
        han_toggle = _find_quick_item(window, "translateHanOnlyToggle")
        assert han_toggle is not None and han_toggle.isVisible()
        han_top = han_toggle.mapToItem(ocr_scroll, QPointF(0, 0)).y()
        assert 0 <= han_top < han_top + han_toggle.height() <= ocr_scroll.height()
        for quality_index in range(len(controller.detectionQualityNames)):
            controller.setDetectionQualityIndex(quality_index)
            app.processEvents()
            assert ocr_scroll.property("contentHeight") <= ocr_scroll.height()
    finally:
        host.shutdown()


@pytest.mark.parametrize("theme_name", ("dark", "light"))
@pytest.mark.parametrize("initial_size", ((980, 700), (1280, 820)))
def test_prism_profile_picker_and_footer_stay_aligned_after_dohna_round_trip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme_name: str,
    initial_size: tuple[int, int],
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: True)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="换肤状态带验证",
    )
    save_snapshot(
        profile.directory,
        new_snapshot(
            (SnapshotEntry("track", 0, "source", "translation", 0.9, (20, 40, 120, 50)),),
            (),
            ocr_peak_seconds=2.23,
            llm_peak_seconds=45.67,
            canvas_size=(1280, 720),
        ),
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    controller.setBackend("builtin")
    controller.setBuiltinModel("Hy-MT2-1.8B-Q8_0.gguf")
    controller.setHotkey("Shift+S")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        window = host.window
        assert window is not None
        window.resize(*initial_size)
        QTest.qWait(50)
        app.processEvents()

        def assert_home_layout() -> None:
            home = _find_quick_item(window, "refraDarkHome")
            summary = _find_quick_item(window, "refraDarkHomeSummary")
            picker = _find_quick_item(window, "prismHomeProfileButton")
            start = _find_quick_item(window, "refraDarkStartButton")
            apply = _find_quick_item(window, "refraDarkApplyButton")
            assert all(item is not None and item.isVisible() for item in (home, summary, picker, start, apply))
            assert (home.width(), home.height()) == pytest.approx((window.width(), window.height()))
            picker_rect = picker.mapRectToScene(picker.boundingRect())
            summary_rect = summary.mapRectToScene(summary.boundingRect())
            assert picker_rect.bottom() < summary_rect.top()
            assert picker_rect.left() == pytest.approx(summary_rect.left())
            assert start.mapRectToScene(start.boundingRect()).bottom() < summary_rect.top()
            assert apply.mapRectToScene(apply.boundingRect()).left() > summary_rect.right()

        def choose_alternate_skin() -> None:
            button = _find_quick_item(window, "refraPreferencesAlternateSkin")
            assert button is not None and button.isVisible() and button.isEnabled()
            button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
            assert button.hasActiveFocus()
            QTest.keyClick(window, Qt.Key.Key_Space)
            QTest.qWait(50)
            app.processEvents()

        assert_home_layout()
        for cycle in range(2):
            preferences = _find_quick_item(window, "refraDarkPreferencesButton")
            assert preferences is not None and preferences.isVisible()
            pref_center = preferences.mapToScene(
                QPointF(preferences.width() / 2, preferences.height() / 2)
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=pref_center)
            app.processEvents()
            choose_alternate_skin()
            assert controller.skinPreference == SKIN_DOHNA
            assert window.width() >= window.minimumWidth()
            stage = _find_quick_item(window, "dohnaHomeStage")
            profile_button = _find_quick_item(window, "dohnaHomeProfileButton")
            bottom_bar = _find_quick_item(window, "dohnaHomeBottomBar")
            assert all(
                item is not None and item.isVisible()
                for item in (stage, profile_button, bottom_bar)
            )
            profile_origin = profile_button.mapToItem(stage, QPointF(0, 0))
            bar_origin = bottom_bar.mapToItem(stage, QPointF(0, 0))
            assert profile_origin.y() + profile_button.height() <= bar_origin.y()
            profile_center = profile_button.mapToScene(
                QPointF(profile_button.width() / 2, profile_button.height() / 2),
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=profile_center)
            app.processEvents()
            profile_overlay = _find_quick_item(window, "dohnaHomeProfileOverlay")
            current_profile = _find_quick_item(window, "dohnaHomeChooseProfile_0")
            assert profile_overlay is not None and profile_overlay.isVisible()
            assert current_profile is not None and current_profile.isVisible()
            assert current_profile.property("text") == "换肤状态带验证"
            current_profile_center = current_profile.mapToScene(
                QPointF(current_profile.width() / 2, current_profile.height() / 2),
            ).toPoint()
            QTest.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                pos=current_profile_center,
            )
            app.processEvents()
            assert controller.currentProfileName == "换肤状态带验证"
            assert profile_overlay.isVisible() is False

            _open_preferences_from_home(window, app, SKIN_DOHNA)
            choose_alternate_skin()
            assert controller.skinPreference == SKIN_PRISM
            QTest.qWait(80)
            app.processEvents()

            assert_home_layout()

            if cycle == 0:
                for width, height in ((980, 700), (1280, 820), (980, 700)):
                    window.resize(width, height)
                    _wait_for_page_layout(window, _find_quick_item(window, "refraDarkHome"), app)
                    assert_home_layout()

        model = _find_quick_item(window, "refraDarkModelName")
        metrics = _find_quick_item(window, "refraDarkLastRunMetrics")
        assert model is not None and model.property("text") == "Hy-MT2-1.8B-Q8_0.gguf"
        assert metrics is not None and metrics.property("text") == "上次运行 OCR 2.23 s / LLM 45.67 s"

        for name, dialog_name in (
            ("prismHomeAddProfileButton", "createProfileDialog"),
            ("prismHomeDeleteProfile_0", "deleteProfileDialog"),
        ):
            _click_quick_item(window, "prismHomeProfileButton")
            _click_quick_item(window, name)
            dialog = window.findChild(QObject, dialog_name)
            assert dialog is not None and dialog.property("visible") is True
            QTest.keyClick(window, Qt.Key.Key_Escape)
            app.processEvents()
            assert dialog.property("visible") is False
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
def test_real_overlay_snapshot_keeps_portrait_canvas_contain_fit(
    tmp_path: Path, skin: str,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    save_snapshot(
        profile.directory,
        new_snapshot(
            (SnapshotEntry("portrait", 0, "竖屏原文", "竖屏译文", 0.9, (20, 80, 260, 420)),),
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
            canvas_size=(600, 1200),
            capture_geometry=SnapshotCaptureGeometry(
                screen_size=(600, 1200), region=(0, 0, 600, 1200),
            ),
        ),
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(skin)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    controller.setPage("OVERLAY")
    app.processEvents()
    canvas_item = _find_quick_item(window, "overlayLastRunCanvas")
    drawn_canvas = _find_quick_item(window, "overlayCanvas")
    assert canvas_item is not None
    assert drawn_canvas is not None
    _wait_for_page_layout(window, canvas_item, app)
    assert float(drawn_canvas.property("width")) <= float(canvas_item.property("width"))
    assert float(drawn_canvas.property("height")) <= float(canvas_item.property("height"))
    assert float(drawn_canvas.property("height")) > float(drawn_canvas.property("width"))
    if skin == SKIN_DOHNA:
        assert drawn_canvas.width() / drawn_canvas.height() == pytest.approx(0.5)
        source = _find_quick_item(window, "overlayPreviewSource")
        assert source is not None and "历史屏幕 600 × 1200" in source.property("text")
    host.shutdown()


def test_page_subtitle_stays_clear_of_dividers_across_pages_themes_and_sizes(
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
    controller.setSkin(SKIN_PRISM)
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    header = _find_quick_item(window, "pageHeaderBar")
    rule = _find_quick_item(window, "prismPageHeaderRule")
    subtitle = _find_quick_item(window, "pageSubtitle")
    theme = _theme_for_skin(window, SKIN_PRISM)
    assert header is not None
    assert rule is not None
    assert subtitle is None
    assert theme is not None

    pages = ("HOME", "CAPTURE", "OCR", "TRANSLATION", "OVERLAY", "CACHE", "SETTINGS")
    for width, height in ((980, 700), (1280, 820), (1600, 900)):
        window.resize(width, height)
        app.processEvents()
        for theme_name in ("dark", "light"):
            controller.setTheme(theme_name)
            app.processEvents()
            inner_page_header = None
            for page in pages:
                controller.setPage(page)
                app.processEvents()
                if theme.property("refraStyle") is True and page == "HOME":
                    dark_home = _find_quick_item(window, "refraDarkHome")
                    assert dark_home is not None and dark_home.isVisible()
                    assert header.isVisible() is False
                    assert subtitle is None
                    continue

                _wait_for_page_layout(window, header, app)
                assert header.isVisible() is True
                assert rule.isVisible() is True
                rule_top = rule.mapToItem(header, QPointF(0, 0)).y()
                if theme.property("refraStyle") is True:
                    english = _find_quick_item(window, "refraEnglishPageTitle")
                    chinese = _find_quick_item(window, "refraChinesePageTitle")
                    assert english is not None and english.isVisible()
                    assert chinese is not None and chinese.isVisible()
                    dimensions = (header.height(), english.property("font").pixelSize())
                    if inner_page_header is None:
                        inner_page_header = dimensions
                    assert dimensions == inner_page_header, (page, width, height, theme_name)
                    assert subtitle is None
                    assert english.property("y") < rule_top
                    assert chinese.property("y") < rule_top
                    assert rule_top >= 0
                    assert rule_top + rule.height() <= float(header.property("height"))
                else:
                    assert subtitle is None

    host.shutdown()


@pytest.mark.parametrize(
    ("skin", "theme_name"),
    [(SKIN_PRISM, "dark"), (SKIN_PRISM, "light"), (SKIN_DOHNA, "light")],
)
def test_workbench_text_is_readable_and_controls_fit_across_pages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
    theme_name: str,
) -> None:
    # Layout checks must not show a hotkey conflict dialog over the page.
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path, load_config(config_path), "game", display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(skin)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        window = host.window
        assert window is not None
        prism_style = skin == SKIN_PRISM
        pages = (
            ("HOME", "refraDarkHome" if prism_style else "dohnaHomeStage"),
            ("CAPTURE", "captureSecondaryPanel"),
            ("OCR", "ocrSecondaryPanel"),
            ("TRANSLATION", "translationSecondaryPanel"),
            ("OVERLAY", "overlaySampleSubtitle" if prism_style else "overlaySecondaryPanel"),
            ("CACHE", "cachePageScroll" if prism_style else "cacheSecondaryPanel"),
            ("SETTINGS", "settingsPrimaryPanel"),
        )
        if not prism_style:
            # The six interior pages have their own controls and scroll areas.
            # The shell must reserve identical page geometry for all six.
            pages = (pages[0], *((page, page.lower() + "Page") for page, _ in pages[1:]))
        sizes = ((1280, 820), (980, 700), (1600, 900), (980, 700)) if prism_style else (
            (1360, 840), (1131, 700), (980, 700), (1360, 840),
        )
        for width, height in sizes:
            window.resize(max(width, window.minimumWidth()), height)
            for page, panel_name in pages:
                controller.setPage(page)
                panel = _find_quick_item(window, panel_name)
                assert panel is not None, panel_name
                _wait_for_page_layout(window, panel, app)
                page_item = _find_quick_item(window, page.lower() + "Page")
                assert page_item is not None, page
                if page == "OCR" and prism_style:
                    last_run_empty = _find_quick_item(
                        window,
                        "ocrLastRunUnavailable",
                    )
                    assert last_run_empty is not None and last_run_empty.isVisible()
                    assert _visible_text_items(
                        last_run_empty,
                        "尚无识别结果" if prism_style else "尚无上次运行结果",
                    )
                if page == "HOME" and prism_style:
                    assert panel.isEnabled()
                    backdrop = _find_quick_item(window, "prismHomeBackdrop")
                    assert backdrop is not None and backdrop.isVisible()
                    assert backdrop.isEnabled() is False
                    assert backdrop.width() == pytest.approx(panel.width())
                    assert backdrop.height() == pytest.approx(panel.height())
                    assert backdrop.property("dark") is (theme_name == "dark")
                    for layer_name in (
                        "prismHomeBlueField", "prismHomeEdgeGlow", "prismHomeBlueFacets",
                        "prismHomeLowerFacet", "prismHomeScatteredLight",
                    ):
                        layer = _find_quick_item(window, layer_name)
                        assert layer is not None and layer.isVisible(), layer_name
                        assert layer.width() == pytest.approx(panel.width()), layer_name
                        assert layer.height() == pytest.approx(panel.height()), layer_name
                    assert _find_quick_item(window, "prismHomeHalftoneDots").isVisible()

                    hero = _find_quick_item(window, "refraDarkHeroImage")
                    assert hero is not None and hero.isVisible()
                    painted_width = float(hero.property("paintedWidth"))
                    painted_height = float(hero.property("paintedHeight"))
                    assert painted_width / painted_height == pytest.approx(1846 / 852)
                    # The optical origin is inside the PNG prism around (978, 541).
                    expected_x = hero.x() + (hero.width() - painted_width) / 2 + painted_width * 0.53
                    expected_y = hero.y() + (hero.height() - painted_height) / 2 + painted_height * 0.635
                    scattered_light = _find_quick_item(window, "prismHomeScatteredLight")
                    assert scattered_light.property("rayOriginX") == pytest.approx(expected_x)
                    assert scattered_light.property("rayOriginY") == pytest.approx(expected_y)

                    summary = _find_quick_item(window, "refraDarkHomeSummary")
                    picker = _find_quick_item(window, "prismHomeProfileButton")
                    assert summary is not None and picker is not None
                    assert picker.mapRectToScene(picker.boundingRect()).bottom() < summary.y()
                    for old_name in ("refraDarkHomeStatusBand", "refraDarkHomeActionRule"):
                        assert _find_quick_item(window, old_name) is None
                    page_panels = []
                elif page == "HOME":
                    assert panel.isVisible()
                    assert panel.mapToItem(page_item, QPointF()) == QPointF()
                    assert panel.width() * panel.scale() == pytest.approx(page_item.width())
                    assert panel.height() * panel.scale() == pytest.approx(page_item.height())

                    artwork = _find_quick_item(window, "dohnaHomeArtwork")
                    assert artwork is not None and artwork.isVisible()
                    figure_names = (
                        "yukari", "marisa", "sakuya", "remilia",
                        "flandre", "cirno", "reimu",
                    )
                    for figure_name in figure_names:
                        figure = _find_quick_item(
                            window,
                            f"dohnaHomeFigure_{figure_name}",
                        )
                        assert figure is not None and figure.isVisible()
                        assert figure.width() > 0 and figure.height() > 0
                        portrait = figure.findChild(
                            QObject,
                            f"dohnaHomeFigure_{figure_name}Portrait",
                        )
                        silhouette = figure.findChild(
                            QObject,
                            f"dohnaHomeFigure_{figure_name}Silhouette",
                        )
                        assert portrait is not None and silhouette is not None
                        for image in (portrait, silhouette):
                            image_ready = QQmlExpression(
                                host._engine.rootContext(),
                                image,
                                "Number(status) === 1",
                            )
                            ready = image_ready.evaluate()
                            assert not image_ready.hasError()
                            assert ready == (True, False), image.objectName()

                    left_menu = _find_quick_item(window, "dohnaHomeLeftMenuGroup")
                    right_menu = _find_quick_item(window, "dohnaHomeRightMenuGroup")
                    assert left_menu is not None and left_menu.isVisible()
                    assert right_menu is not None and right_menu.isVisible()
                    assert left_menu.property("rotation") == pytest.approx(14)
                    assert right_menu.property("rotation") == pytest.approx(14)
                    menu_keys = (
                        "capture", "ocr", "translation", "overlay",
                        "cache", "settings", "preferences",
                    )
                    for key in menu_keys:
                        button = _find_quick_item(
                            window,
                            f"dohnaHomeMenuButton_{key}",
                        )
                        assert button is not None and button.isVisible() and button.isEnabled()
                        assert button.width() > 0 and button.height() > 0

                    profile_button = _find_quick_item(
                        window,
                        "dohnaHomeProfileButton",
                    )
                    bottom_bar = _find_quick_item(window, "dohnaHomeBottomBar")
                    assert profile_button is not None and profile_button.isVisible()
                    assert bottom_bar is not None and bottom_bar.isVisible()
                    profile_origin = profile_button.mapToItem(panel, QPointF(0, 0))
                    bottom_origin = bottom_bar.mapToItem(panel, QPointF(0, 0))
                    assert profile_origin.y() >= panel.height() * 0.8
                    assert profile_origin.y() + profile_button.height() <= bottom_origin.y()
                    profile_center = profile_button.mapToScene(
                        QPointF(
                            profile_button.width() / 2,
                            profile_button.height() / 2,
                        ),
                    ).toPoint()
                    QTest.mouseClick(
                        window,
                        Qt.MouseButton.LeftButton,
                        pos=profile_center,
                    )
                    app.processEvents()
                    profile_overlay = _find_quick_item(
                        window,
                        "dohnaHomeProfileOverlay",
                    )
                    profile_choice = _find_quick_item(
                        window,
                        "dohnaHomeChooseProfile_0",
                    )
                    assert profile_overlay is not None and profile_overlay.isVisible()
                    assert profile_choice is not None and profile_choice.isVisible()
                    choice_center = profile_choice.mapToScene(
                        QPointF(
                            profile_choice.width() / 2,
                            profile_choice.height() / 2,
                        ),
                    ).toPoint()
                    QTest.mouseClick(
                        window,
                        Qt.MouseButton.LeftButton,
                        pos=choice_center,
                    )
                    app.processEvents()
                    assert controller.currentProfileName == "测试游戏"
                    assert profile_overlay.isVisible() is False
                    page_panels = []
                elif not prism_style:
                    expected_width, expected_height = {
                        (1360, 840): (765, 619), (1131, 700): (740, 550), (980, 700): (695, 550),
                    }[width, height]
                    assert page_item.width() == pytest.approx(expected_width)
                    assert page_item.height() == pytest.approx(expected_height)
                    origin = page_item.mapToScene(QPointF())
                    assert 0 < origin.x() < width - expected_width
                    assert 0 < origin.y() < height - expected_height
                    page_panels = []
                else:
                    page_panels = [
                        _find_quick_item(window, page.lower() + role + "Panel")
                        for role in ("Primary", "Secondary")
                    ]
                if prism_style and page == "OVERLAY":
                    assert panel.isVisible()
                    assert panel.width() <= page_item.width()
                    page_panels = []
                if prism_style and page == "CACHE":
                    cache_scroll = _find_quick_item(window, "cachePageScroll")
                    assert cache_scroll is not None and cache_scroll.isVisible()
                    scroll_origin = cache_scroll.mapToItem(page_item, QPointF(0, 0))
                    assert scroll_origin.x() >= -0.5
                    assert scroll_origin.x() + cache_scroll.width() <= page_item.width() + 0.5
                    scroll_scene_origin = cache_scroll.mapToScene(QPointF(0, 0))
                    assert scroll_scene_origin.x() + cache_scroll.width() <= window.width() + 0.5
                    for text_item in window.findChildren(QQuickItem):
                        if not text_item.isVisible() or not text_item.inherits("QQuickText"):
                            continue
                        ancestor = text_item.parentItem()
                        while ancestor is not None and ancestor is not cache_scroll:
                            ancestor = ancestor.parentItem()
                        if ancestor is None:
                            continue
                        origin = text_item.mapToItem(cache_scroll, QPointF(0, 0))
                        if origin.y() + text_item.height() <= 0 or origin.y() >= cache_scroll.height():
                            continue
                        assert origin.x() >= -0.5, (
                            page, text_item.property("text"), origin.x(), text_item.width(),
                        )
                        assert origin.x() + text_item.width() <= cache_scroll.width() + 0.5, (
                            page, text_item.property("text"), origin.x(), text_item.width(),
                            cache_scroll.width(),
                        )
                    page_panels = []
                if page_panels:
                    for page_panel in page_panels:
                        assert page_panel is not None, page
                        origin = page_panel.mapToItem(page_item, QPointF(0, 0))
                        assert origin.x() >= -0.5, (page, page_panel.objectName())
                        assert origin.x() + page_panel.width() <= page_item.width() + 0.5, (
                            page, page_panel.objectName(), window.width(),
                            origin.x(), page_panel.width(), page_item.width(),
                        )
                        scene_origin = page_panel.mapToScene(QPointF(0, 0))
                        assert scene_origin.x() + page_panel.width() <= window.width() + 0.5
                    primary, secondary = page_panels
                    secondary_origin = secondary.mapToItem(page_item, QPointF(0, 0))
                    primary_right = primary.mapToItem(page_item, QPointF(primary.width(), 0))
                    panel_gap = 0 if prism_style and page in {"CAPTURE", "OCR", "TRANSLATION", "SETTINGS"} else 16
                    assert secondary_origin.x() - primary_right.x() >= panel_gap - 0.5, page

                pending = [window.contentItem()]
                checked = 0
                while pending:
                    item = pending.pop()
                    pending.extend(item.childItems())
                    if not item.isVisible() or not any(
                        item.inherits(kind)
                        for kind in ("QQuickText", "QQuickTextInput", "QQuickTextEdit")
                    ):
                        continue
                    text = str(item.property("text") or "")
                    if not text:
                        continue
                    font_size = item.property("font").pixelSize()
                    minimum_font_size = (
                        10
                        if item.objectName() in {"dohnaHomeModelStatus", "captureAxisTick", "dohnaCaptureAxisTick"}
                        else 10
                        if prism_style and (
                            item.objectName() in {"captureAxisTick", "cacheAxisTick"}
                            or text in {"GAME SCREEN TRANSLATOR", "FPS", "50—1000 MS", "100—5000 MS"}
                        )
                        else 11
                        if prism_style and (
                            page == "HOME"
                            or text == "当前配置"
                            or page == "CACHE" and (
                                text in {
                                    "LAST RUN CACHE · EMPTY",
                                    "LAST RUN CACHE · UNAVAILABLE",
                                }
                                or text.endswith(" 条已保存")
                            )
                        )
                        else 12
                    )
                    assert font_size >= minimum_font_size, (page, text, font_size)
                    if item.inherits("QQuickTextInput"):
                        if not item.property("readOnly"):
                            assert font_size >= 15, (page, text, font_size)
                        available_height = (
                            item.height()
                            - float(item.property("topPadding"))
                            - float(item.property("bottomPadding"))
                        )
                        assert item.property("contentHeight") <= available_height + 1
                    checked += 1
                assert checked > 10, page

                if skin == SKIN_PRISM and page == "TRANSLATION" and width == 980:
                    unavailable = _find_quick_item(
                        window,
                        "translationLastRunUnavailable",
                    )
                    assert unavailable is not None
                    assert unavailable.isVisible()
                    for text in ("尚无翻译结果", "运行并结束一次翻译后，可在这里查看原文和译文。"):
                        label, = _visible_text_items(unavailable, text)
                        origin = label.mapToItem(unavailable, QPointF(0, 0))
                        assert origin.y() >= 0
                        assert origin.y() + label.height() <= unavailable.height()
                        assert label.width() <= unavailable.width() + 0.5
                        assert float(label.property("paintedWidth")) <= label.width() + 0.5

            for name in (
                *(f"navigationButton{index}" for index in range(7)),
                *( ("darkSaveAllButton", "darkStartLiveButton") if prism_style else ("saveAllButton", "startLiveButton") ),
            ):
                button = _find_quick_item(window, name)
                assert button is not None, name
                label_name = "prismButtonLabel" if prism_style else "dohnaShellButtonLabel"
                label = button.findChild(QQuickItem, label_name)
                assert label is not None, name
                assert label.property("font").pixelSize() >= 13
                # Windows' offscreen plugin may have no resolved system fonts.
                # Check text fitting when Qt has real glyph metrics; the same
                # test also runs with the native Windows platform for validation.
                if QFontInfo(label.property("font")).pixelSize() >= 0:
                    assert label.property("truncated") is False, (
                        name, label.property("text"), label.width(),
                        label.property("implicitWidth"),
                    )
            if prism_style:
                start_button = _find_quick_item(window, "darkStartLiveButton")
                apply_button = _find_quick_item(window, "darkSaveAllButton")
                assert start_button is not None and apply_button is not None
                start_x = start_button.mapToItem(window.contentItem(), QPointF(0, 0)).x()
                apply_x = apply_button.mapToItem(window.contentItem(), QPointF(0, 0)).x()
                assert start_x < apply_x
                assert start_button.property("p3Action") is True
                assert apply_button.property("p3Action") is True
    finally:
        host.shutdown()


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("mode", [0, 1, 2], ids=["native", "dynamic_roi", "mouse"])
def test_prism_settings_stepper_applies_valid_values_at_minimum_window_size(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme: str,
    mode: int,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "game")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme)
    controller.setReducedMotion(True)
    controller.setTriggerMethodIndex(mode)
    assert controller.saveRuntimeSettings() is True
    controller.setPage("SETTINGS")
    host = QmlWorkbenchHost(controller, application=app)

    try:
        window = host.window
        assert window is not None
        window.resize(window.minimumWidth(), window.minimumHeight())
        host.show()

        def item(name: str, parent: QObject = window) -> QQuickItem:
            result = _find_quick_item(parent, name)
            assert result is not None, name
            return result

        def click(target: QQuickItem) -> None:
            position = target.mapToScene(QPointF(target.width() / 2, target.height() / 2))
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position.toPoint())
            app.processEvents()

        def replace_text(value: str) -> None:
            click(editor)
            assert editor.hasActiveFocus()
            QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClick(window, Qt.Key.Key_Backspace)
            _key_clicks(window, value)
            assert editor.property("text") == value

        page = item("settingsPage")
        form = item("settingsFormScroll")
        _wait_for_page_layout(window, form, app)
        assert page.property("scheduleMode") == ("原生", "动态 ROI", "鼠标触发")[mode]
        assert item("settingsCalibrationStepper").isVisible() is (mode != 2)
        assert item("settingsClearAfterStepper").isVisible() is (mode != 2)
        assert item("settingsRoiResponseStepper").isVisible() is (mode != 0)
        for name in ("StableRescan", "IdleRescan", "OcrCooldown"):
            assert item(f"settings{name}Stepper").isVisible() is (mode == 0)

        target = item("settingsStableRescanStepper" if mode == 0 else "settingsRoiResponseStepper")
        field = "settle_rescan_ms" if mode == 0 else "dynamic_roi_response_target_ms"
        editor = item("numberStepperEditor", target)
        decrease = item("numberStepperDecrease", target)
        increase = item("numberStepperIncrease", target)

        screenshot_dir = os.environ.get("REFRA_SETTINGS_SCREENSHOT_DIR")
        if screenshot_dir:
            destination = Path(screenshot_dir)
            destination.mkdir(parents=True, exist_ok=True)
            window.update()
            QTest.qWait(80)
            path = destination / f"prism-stepper-{theme}-{('native', 'roi', 'mouse')[mode]}.png"
            assert window.grabWindow().save(str(path))
            print(f"NATIVE QML SCREENSHOT: {path.resolve()}")

        _scroll_control_into_view(window, form, target, app)
        minimum = target.property("minimum")
        maximum = target.property("maximum")
        step_size = target.property("stepSize")
        initial = target.property("value")
        actions: list[str] = []
        page.visualAction.connect(actions.append)

        def assert_value(value: int) -> None:
            assert target.property("value") == value
            assert editor.property("text") == str(value)

        def saved_value() -> int:
            machine = load_config(config_path)
            profile_settings = load_game_profile(config_path, machine, profile.profile_id)
            return getattr(apply_profile_runtime_settings(machine, profile_settings).live, field)

        click(increase)
        assert_value(initial + step_size)
        click(decrease)
        assert_value(initial)
        assert actions == ["calibrate", "calibrate"]

        replace_text(str(maximum))
        assert target.property("value") == initial
        QTest.keyClick(window, Qt.Key.Key_Return)
        assert_value(maximum)
        assert not increase.isEnabled()
        assert editor.width() - editor.property("rightPadding") >= editor.property("contentWidth")
        click(increase)
        assert_value(maximum)
        assert len(actions) == 3

        replace_text("")
        QTest.keyClick(window, Qt.Key.Key_Tab)
        assert_value(maximum)
        assert len(actions) == 3
        if minimum > 0:
            replace_text("0")
            QTest.keyClick(window, Qt.Key.Key_Return)
            assert_value(maximum)
            assert len(actions) == 3

        replace_text(str(minimum))
        QTest.keyClick(window, Qt.Key.Key_Enter)
        assert_value(minimum)
        assert not decrease.isEnabled()
        click(decrease)
        assert_value(minimum)
        assert len(actions) == 4
        click(increase)
        assert_value(minimum + step_size)

        assert controller.settingsDirty is True
        assert saved_value() == initial
        final = minimum + 2 * step_size + 1
        replace_text(str(final))
        click(item("darkSaveAllButton"))
        assert_value(final)
        assert controller.settingsDirty is False
        assert saved_value() == final
        assert actions == ["calibrate"] * 6
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
@pytest.mark.parametrize("window_size", [(1280, 820), (980, 700)])
@pytest.mark.parametrize("dynamic_roi", [True, False], ids=["dynamic_roi", "full_frame"])
def test_settings_keeps_output_controls_usable_and_diagnostics_selectable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
    window_size: tuple[int, int],
    dynamic_roi: bool,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "settings-layout",
        display_name="高级设置布局验证 " + "长名称用于验证真实 Profile 诊断换行。" * 80,
    )
    log_path = tmp_path / "output" / "live.log"
    log_path.parent.mkdir()
    stats = LiveLatencyStats()
    for kind in ("roi", "full"):
        stats.record_ocr_pipeline(
            scan_kind=kind, scan_label="局部 ROI" if kind == "roi" else "整帧回退",
            change_activity_seconds=0.1, scheduling_seconds=0.05,
            preparation_seconds=0.01, worker_queue_seconds=0,
            ocr_seconds=0.2, collection_seconds=0.01, processing_seconds=0.02,
        )
    stats.record_translation(
        stability_seconds=0.1, queue_seconds=0.002,
        llm_seconds=1.2, total_seconds=1.8, batch_size=2,
    )
    log_text = (
        "诊断测试夹具：不代表真实翻译运行。\n实时统计：OCR 2 次\n"
        + "延迟统计：" + stats.render().replace("\n", "；") + "\n"
        + stats.render_ocr_summary() + "\n"
    )
    log_path.write_text(log_text, encoding="utf-8")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(skin)
    controller.setTheme("dark")
    controller.setReducedMotion(True)
    controller.setDynamicRoiEnabled(dynamic_roi)
    assert controller.saveRuntimeSettings() is True
    controller.setPage("SETTINGS")
    host = QmlWorkbenchHost(controller, application=app)

    try:
        window = host.window
        assert window is not None
        window.resize(max(window_size[0], window.minimumWidth()), window_size[1])
        host.show()
        primary = _find_quick_item(window, "settingsPrimaryPanel")
        secondary = _find_quick_item(window, "settingsSecondaryPanel")
        assert primary is not None and secondary is not None
        _wait_for_page_layout(window, primary, app)

        def item(name: str) -> QQuickItem:
            result = _find_quick_item(window, name)
            assert result is not None, name
            return result

        def click_tab(name: str) -> None:
            tab = item(name)
            position = tab.mapToScene(QPointF(tab.width() / 2, tab.height() / 2))
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position.toPoint())
            app.processEvents()

        form = item("settingsFormScroll")
        debug = item("settingsDebugToggle")
        browser = item("settingsCalibrationAction")
        url = item("settingsBrowserOverlayUrl")
        profile_scroll = item("settingsProfileScroll")
        diagnostic = item("settingsProfileDiagnostic")
        log_scroll = item("settingsLatencyScroll")
        ocr = item("settingsOcrLatency")
        translation = item("settingsTranslationLatency")
        summary = item("settingsLatencySummary")
        refresh = item("settingsRefreshDiagnostics")
        output_container = form if skin == SKIN_PRISM else item("settingsOutputGroup")

        def show_output() -> None:
            if skin == SKIN_DOHNA:
                click_tab("settingsOutputTab")
                _wait_for_page_layout(window, output_container, app)

        def show_diagnostics(tab: str) -> None:
            target_scroll = log_scroll if tab == "Latency" else profile_scroll
            if skin == SKIN_DOHNA:
                click_tab("settingsDiagnosticsTab")
                _wait_for_page_layout(window, target_scroll, app)
                return
            click_tab(f"prismSettings{tab}Tab")
            details = item("prismSettingsDiagnosticDetails")
            if not target_scroll.isVisible():
                position = details.mapToScene(QPointF(details.width() / 2, details.height() / 2))
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position.toPoint())
                app.processEvents()
            _wait_for_page_layout(window, target_scroll, app)

        def is_descendant(child: QQuickItem, ancestor: QQuickItem) -> bool:
            current = child.parentItem()
            while current is not None and current is not ancestor:
                current = current.parentItem()
            return current is ancestor

        for control in (debug, browser, url):
            assert is_descendant(control, output_container)
            assert not is_descendant(control, secondary)
        for control in (profile_scroll, log_scroll, refresh):
            assert is_descendant(control, secondary)
        assert debug.property("settingKey") == "settings-debug-border"
        assert browser.property("settingKey") == "settings-browser-overlay"
        assert url.property("text") == controller.browserOverlayUrl
        assert item("dynamicRoiSchedule").isVisible() is dynamic_roi
        assert item("fullFrameSchedule").isVisible() is not dynamic_roi
        active_rows = (
            ("settingsCalibrationStepper", "settingsClearAfterStepper", "settingsRoiResponseStepper")
            if dynamic_roi else
            ("settingsCalibrationStepper", "settingsClearAfterStepper", "settingsStableRescanStepper",
             "settingsIdleRescanStepper", "settingsOcrCooldownStepper")
        )
        assert all(item(name).isVisible() for name in active_rows)
        assert all(item(name).isEnabled() for name in active_rows)
        decrement_x: list[float] = []
        increment_right: list[float] = []
        for row_name in active_rows:
            row = item(row_name)
            decrement = _find_quick_item(row, "numberStepperDecrease")
            increment = _find_quick_item(row, "numberStepperIncrease")
            assert decrement is not None and increment is not None
            assert increment.isVisible() and increment.isEnabled()
            assert decrement.isVisible()
            decrement_x.append(decrement.mapToItem(form, QPointF(0, 0)).x())
            increment_right.append(
                increment.mapToItem(form, QPointF(increment.width(), 0)).x()
            )
        assert max(decrement_x) - min(decrement_x) <= 1
        assert max(increment_right) - min(increment_right) <= 1

        def assert_contained(child: QQuickItem, viewport: QQuickItem) -> None:
            point = child.mapToItem(viewport, QPointF(0, 0))
            assert point.x() >= -0.5
            assert point.y() >= -0.5
            assert point.x() + child.width() <= viewport.width() + 0.5
            assert point.y() + child.height() <= viewport.height() + 0.5

        if window_size == (980, 700):
            # Every visible scheduler stepper stays reachable at the
            # minimum window size; scroll the actual form so the plus target
            # is within its viewport before checking its real click behavior.
            for row_name in active_rows:
                row = item(row_name)
                button = _find_quick_item(row, "numberStepperIncrease")
                assert button is not None
                visible_top = row.mapToItem(form, QPointF(0, 0)).y()
                scroll_delta = max(
                    visible_top + row.height() - form.height() + 8,
                    min(0.0, visible_top - 8),
                )
                max_scroll = max(
                    0.0,
                    float(form.property("contentHeight")) - form.height(),
                )
                form.setProperty(
                    "contentY",
                    max(0.0, min(max_scroll, float(form.property("contentY")) + scroll_delta)),
                )
                app.processEvents()
                assert button.isVisible() and button.isEnabled()
                assert_contained(button, form)

            form.setProperty("contentY", 0)
            app.processEvents()
            first_row = item(active_rows[0])
            first_plus = _find_quick_item(first_row, "numberStepperIncrease")
            first_minus = _find_quick_item(first_row, "numberStepperDecrease")
            assert first_plus is not None and first_minus is not None
            original_value = int(first_row.property("value"))
            first_plus_point = first_plus.mapToScene(
                QPointF(first_plus.width() / 2, first_plus.height() / 2)
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=first_plus_point)
            app.processEvents()
            assert int(first_row.property("value")) > original_value
            first_minus_point = first_minus.mapToScene(
                QPointF(first_minus.width() / 2, first_minus.height() / 2)
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=first_minus_point)
            app.processEvents()
            assert int(first_row.property("value")) == original_value

        if skin == SKIN_PRISM and dynamic_roi and window_size == (1280, 820):
            assert float(form.property("contentY")) == 0
            assert_contained(debug, form)
        assert_contained(refresh, secondary)
        form_bar = _find_quick_item(form, "prismScrollBar")
        assert form_bar is not None
        if skin == SKIN_PRISM:
            bar_right = form_bar.mapToScene(QPointF(form_bar.width(), 0)).x()
            divider_left = secondary.mapToScene(QPointF(0, 0)).x()
            assert 8 <= divider_left - bar_right <= 16.5
        for tab, viewport, texts in (
            ("Profile", profile_scroll, (diagnostic,)),
            ("Latency", log_scroll, (ocr, translation, summary)),
        ):
            show_diagnostics(tab)
            assert_contained(viewport, secondary)
            bar = _find_quick_item(viewport, "prismScrollBar")
            assert bar is not None
            _assert_scroll_thumb_inside_track(bar)
            track = _find_quick_item(bar, "prismScrollTrack")
            origin = track.mapToItem(viewport, QPointF(0, 0))
            assert origin.y() >= 1
            assert origin.y() + track.height() <= viewport.height() - 1
            assert origin.x() + track.width() <= viewport.width() - 1
            lane_left = bar.mapToItem(viewport, QPointF(0, 0)).x()
            for text in texts:
                origin = text.mapToItem(viewport, QPointF(0, 0))
                assert origin.x() + text.width() <= lane_left - 7.5
        if window_size == (1280, 820):
            assert log_scroll.height() > 142  # The former log viewport height.
        else:
            assert log_scroll.height() >= 100
        assert log_scroll.mapToItem(secondary, QPointF(0, log_scroll.height())).y() < (
            refresh.mapToItem(secondary, QPointF(0, 0)).y()
        )

        # Optional native screenshots capture this real QML host and the
        # explicitly labelled diagnostic fixture, never a simulated live run.
        screenshot_dir = os.environ.get("REFRA_SETTINGS_SCREENSHOT_DIR")
        capture_name = (
            f"settings-{skin}-{window.width()}x{window.height()}-"
            f"{'dynamic' if dynamic_roi else 'full'}"
        )

        def capture(suffix: str) -> None:
            if not screenshot_dir:
                return
            destination = Path(screenshot_dir)
            destination.mkdir(parents=True, exist_ok=True)
            window.update()
            QTest.qWait(80)
            frame = window.grabWindow()
            assert not frame.isNull()
            target = destination / f"{capture_name}-{suffix}.png"
            assert frame.save(str(target))
            print(f"NATIVE QML SCREENSHOT: {target.resolve()}")

        capture("initial")

        def saved_config():
            machine = load_config(config_path)
            return apply_profile_runtime_settings(
                machine, load_game_profile(config_path, machine, profile.profile_id)
            )

        before = saved_config()
        actions: list[str] = []
        settings_page = item("settingsPage")
        settings_page.visualAction.connect(actions.append)
        show_output()
        for control, expected in (
            (debug, controller.debugEnabled),
            (browser, controller.browserOverlayEnabled),
        ):
            control.forceActiveFocus()
            app.processEvents()
            QTest.qWait(20)
            app.processEvents()
            assert_contained(control, output_container)
            # A stretched checkbox can have blank space outside its hit area.
            indicator = control.property("indicator")
            assert isinstance(indicator, QQuickItem)
            position = indicator.mapToScene(
                QPointF(indicator.width() / 2, indicator.height() / 2)
            )
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position.toPoint())
            app.processEvents()
            assert bool(control.property("checked")) is not expected
        assert actions == ["calibrate", "calibrate"]
        assert controller.settingsDirty is True
        assert controller.running is False
        unsaved = saved_config()
        assert unsaved.live.debug_border == before.live.debug_border
        assert unsaved.recording.browser_overlay_enabled == before.recording.browser_overlay_enabled
        assert controller.saveRuntimeSettings() is True
        saved = saved_config()
        assert saved.live.debug_border == controller.debugEnabled
        assert saved.recording.browser_overlay_enabled == controller.browserOverlayEnabled
        capture("output")

        for tab, text_area, expected in (
            ("Profile", diagnostic, controller.infoText),
            ("Latency", ocr, controller.latencyDiagnostics["ocr"]),
            ("Latency", translation, controller.latencyDiagnostics["translation"]),
            ("Latency", summary, controller.latencyDiagnostics["summary"]),
        ):
            show_diagnostics(tab)
            assert text_area.property("text") == expected
            assert text_area.property("readOnly") is True
            assert text_area.property("selectByMouse") is True
            assert QMetaObject.invokeMethod(text_area, "selectAll") is True
            assert text_area.property("selectedText") == expected
        assert "P50" not in ocr.property("text")
        assert "LLM 请求：1.20s" in translation.property("text")
        assert "P95" in summary.property("text")
        assert "所有 Profile 共用" in str(item("settingsPage").property("diagnostics"))

        # Profile diagnostics use the outer ScrollView. Latency blocks are
        # fixed-height selectable TextAreas in the current skin layout.
        show_diagnostics("Profile")
        for scroll in (profile_scroll,):
            QTest.qWait(100)
            app.processEvents()
            assert scroll.property("clip") is True
            flickable = scroll.property("contentItem")
            assert isinstance(flickable, QQuickItem)
            assert float(flickable.property("contentHeight")) > flickable.height()
            position = scroll.mapToScene(QPointF(scroll.width() / 2, scroll.height() / 2))
            QTest.mouseMove(window, position.toPoint())
            maximum = float(flickable.property("contentHeight")) - flickable.height()
            for _ in range(math.ceil(maximum / 16) + 10):
                wheel = QWheelEvent(
                    position,
                    QPointF(window.mapToGlobal(position.toPoint())),
                    QPoint(0, 0),
                    QPoint(0, -120),
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.NoScrollPhase,
                    False,
                )
                QCoreApplication.sendEvent(window, wheel)
                app.processEvents()
                QTest.qWait(10)
                if float(flickable.property("contentY")) >= maximum:
                    break
            QTest.qWait(450)  # Let the native Flickable finish its edge rebound.
            app.processEvents()
            maximum = float(flickable.property("contentHeight")) - flickable.height()
            assert math.isclose(float(flickable.property("contentY")), maximum, abs_tol=1), (
                scroll.objectName(), flickable.property("contentY"), maximum
            )

        # Scroll the schedule with native wheel events, then check the URL
        # remains reachable within its output section.
        if skin == SKIN_DOHNA:
            click_tab("settingsScheduleTab")
            _wait_for_page_layout(window, form, app)
        form_content = form
        form_maximum = max(
            0.0,
            float(form_content.property("contentHeight")) - form_content.height(),
        )
        if form_maximum > 0:
            position = form.mapToScene(QPointF(form.width() / 2, form.height() / 2))
            QTest.mouseMove(window, position.toPoint())
            for _ in range(math.ceil(form_maximum / 16) + 10):
                wheel = QWheelEvent(
                    position,
                    QPointF(window.mapToGlobal(position.toPoint())),
                    QPoint(0, 0),
                    QPoint(0, -120),
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.NoScrollPhase,
                    False,
                )
                QCoreApplication.sendEvent(window, wheel)
                app.processEvents()
                QTest.qWait(10)
                current = float(form_content.property("contentY"))
                form_maximum = max(
                    0.0,
                    float(form_content.property("contentHeight")) - form_content.height(),
                )
                if current >= form_maximum:
                    break
            QTest.qWait(450)
            app.processEvents()
            form_maximum = max(
                0.0,
                float(form_content.property("contentHeight")) - form_content.height(),
            )
            assert math.isclose(
                float(form_content.property("contentY")), form_maximum, abs_tol=1
            )
        show_output()
        assert_contained(url, output_container)
        assert url.property("text") == controller.browserOverlayUrl
        capture("diagnostic-end")

        show_diagnostics("Latency")
        log_path.write_text("[RefraTranslator Live] ready\n", encoding="utf-8")
        assert ocr.property("text") != controller.latencyDiagnostics["ocr"]
        position = refresh.mapToScene(QPointF(refresh.width() / 2, refresh.height() / 2))
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position.toPoint())
        app.processEvents()
        assert ocr.property("text") == controller.latencyDiagnostics["ocr"]
        assert translation.property("text") == controller.latencyDiagnostics["translation"]
        assert summary.property("text") == controller.latencyDiagnostics["summary"]
        assert "尚无" in item("settingsLatencyStatus").property("text")
        assert actions[-1] == "calibrate"
        assert_contained(refresh, secondary)
        capture("empty")
    finally:
        host.shutdown()
