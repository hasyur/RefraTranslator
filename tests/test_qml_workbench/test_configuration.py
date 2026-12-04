from __future__ import annotations

import math
import os
import tomllib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    Qt,
)
from PySide6.QtGui import QColor, QImage
from PySide6.QtQml import QQmlProperty
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QDialog

from game_screen_translator.capture_region import pixels_to_region_ratio
from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui import runtime as runtime_module
from game_screen_translator.gui import workbench_controller as controller_module
from game_screen_translator.gui.region_selector import RegionSelector
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import (
    SKIN_DOHNA,
    SKIN_PRISM,
    load_gui_preferences,
)
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.snapshot import SnapshotEntry, new_snapshot, save_snapshot
from game_screen_translator.profiles import (
    ProfileCaptureSettings,
    apply_profile_runtime_settings,
    create_game_profile,
    load_game_profile,
    save_profile_capture_settings,
    save_profile_runtime_settings,
)


from ._support import (
    _SelectorStub,
    _active_theme,
    _application,
    _assert_prism_dialog_palette,
    _click_quick_item,
    _find_quick_item,
    _find_quick_items,
    _key_clicks,
    _open_dialog,
    _real_home_hotkey_host,
    _scroll_control_into_view,
    _setting_hint_for_target,
    _slider_scene_point,
    _theme_for_skin,
    _visible_text_items,
    _wait_for_page_layout,
    _workbench_save_button_name,
    _workbench_start_button_name,
    _write_config,
)


def _region_ratio(region):
    return pixels_to_region_ratio(region, (1920, 1080))


def test_real_profile_dropdown_switches_and_restores_runtime_state(
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    machine_config = load_config(config_path)
    profile_a = create_game_profile(
        config_path,
        machine_config,
        "galgame-a",
        display_name="Galgame A",
    )
    profile_b = create_game_profile(
        config_path,
        machine_config,
        "galgame-b",
        display_name="Galgame B",
    )
    save_profile_capture_settings(
        profile_a,
        ProfileCaptureSettings(monitor_index=0, region_ratio=_region_ratio((10, 20, 320, 140))),
    )
    save_profile_runtime_settings(
        profile_a,
        replace(
            machine_config,
            translation=replace(machine_config.translation, model="profile-a-model"),
            ocr=replace(
                machine_config.ocr,
                device="gpu:1",
                text_filter_enabled=False,
                detection_max_side=640,
            ),
            preview=replace(machine_config.preview, overlay_opacity=0.1),
            live=replace(
                machine_config.live,
                dynamic_roi_enabled=True,
                change_poll_fps=9,
                debug_border=True,
            ),
        ),
    )
    save_profile_capture_settings(
        profile_b,
        ProfileCaptureSettings(monitor_index=0, region_ratio=_region_ratio((40, 50, 520, 220))),
    )
    save_profile_runtime_settings(
        profile_b,
        replace(
            machine_config,
            translation=replace(machine_config.translation, model="profile-b-model"),
            ocr=replace(
                machine_config.ocr,
                device="gpu:0",
                text_filter_enabled=True,
                detection_max_side=2048,
            ),
            preview=replace(machine_config.preview, overlay_opacity=0.8),
            live=replace(
                machine_config.live,
                dynamic_roi_enabled=False,
                change_poll_fps=13,
                debug_border=False,
            ),
        ),
    )

    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    selector = _find_quick_item(window, "prismHomeProfileButton")
    assert selector is not None and selector.isVisible()
    assert controller.profileNames == ["Galgame A", "Galgame B"]
    assert controller.currentProfileIndex == 0

    def assert_active_profile(name: str) -> None:
        assert selector.isVisible()
        assert selector.property("text") == name
        assert controller.currentProfileName == name

    def assert_profile_a() -> None:
        assert_active_profile("Galgame A")
        assert controller.currentProfileId == "galgame-a"
        assert controller.captureLeft == 10
        assert controller.captureTop == 20
        assert controller.captureWidth == 320
        assert controller.captureHeight == 140
        assert controller.ocrDevice == "gpu:1"
        assert controller.ocrFilterEnabled is False
        assert controller.model == "profile-a-model"
        assert controller.overlayOpacity == 0.1
        assert controller.dynamicRoiEnabled is True
        assert controller.changePollFps == 9
        assert controller.debugEnabled is True
        assert controller.currentProfileIndex == 0

    def assert_profile_b() -> None:
        assert_active_profile("Galgame B")
        assert controller.currentProfileId == "galgame-b"
        assert controller.captureLeft == 40
        assert controller.captureTop == 50
        assert controller.captureWidth == 520
        assert controller.captureHeight == 220
        assert controller.ocrDevice == "gpu:0"
        assert controller.ocrFilterEnabled is True
        assert controller.model == "profile-b-model"
        assert controller.overlayOpacity == 0.8
        assert controller.dynamicRoiEnabled is False
        assert controller.changePollFps == 13
        assert controller.debugEnabled is False
        assert controller.currentProfileIndex == 1

    def choose_with_dropdown(index: int, key: Qt.Key) -> None:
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
        QTest.keyClick(window, key)
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()
        assert controller.currentProfileIndex == index
        assert selector.property("text") == controller.currentProfileName

    assert_profile_a()
    choose_with_dropdown(1, Qt.Key.Key_Down)
    assert_profile_b()
    choose_with_dropdown(0, Qt.Key.Key_Up)
    assert_profile_a()
    host.shutdown()


@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
def test_profile_delete_dialog_cancel_confirm_and_empty_state(tmp_path: Path, skin: str) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(config_path, load_config(config_path), "game", display_name="测试游戏")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(skin)
    controller.setTheme("light")
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        app.processEvents()
        window = host.window
        assert window is not None
        dialog = window.findChild(QObject, "deleteProfileDialog")
        assert dialog is not None

        profile_button_name, delete_prefix, add_button_name = (
            ("prismHomeProfileButton", "prismHomeDeleteProfile_", "prismHomeAddProfileButton")
            if skin == SKIN_PRISM
            else ("dohnaHomeProfileButton", "dohnaHomeDeleteProfile_", "dohnaHomeAddProfileButton")
        )

        def open_delete_dialog() -> None:
            _click_quick_item(window, profile_button_name)
            _click_quick_item(window, f"{delete_prefix}{controller.currentProfileIndex}")

        open_delete_dialog()
        assert dialog.property("visible") is True
        assert dialog.property("profileId") == "game"
        assert dialog.property("profileName") == "测试游戏"
        _click_quick_item(window, "deleteProfileDialogRejectButton")
        assert profile.settings_path.is_file()
        assert controller.hasProfile is True
        assert dialog.property("visible") is False

        open_delete_dialog()
        controller._live_process = SimpleNamespace(poll=lambda: None)
        controller.stateChanged.emit()
        app.processEvents()
        assert dialog.property("acceptEnabled") is False
        controller._live_process = None
        controller.stateChanged.emit()
        app.processEvents()
        _click_quick_item(window, "deleteProfileDialogAcceptButton")
        assert dialog.property("visible") is False
        assert not profile.directory.exists()
        assert controller.hasProfile is False
        _click_quick_item(window, profile_button_name)
        assert _find_quick_item(window, add_button_name).isVisible()
        assert controller.profileNames == []
        assert load_gui_preferences(config_path).last_profile_id == ""
    finally:
        controller._live_process = None
        host.shutdown()


def test_dohna_profile_list_refresh_and_noncurrent_delete_preserve_current_drafts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    machine_config = load_config(config_path)
    current = create_game_profile(
        config_path, machine_config, "current", display_name="当前配置"
    )
    other = create_game_profile(
        config_path, machine_config, "other", display_name="其他配置"
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_DOHNA)
    controller.setReducedMotion(True)
    controller.selectProfile(controller.profileIds.index(current.profile_id))
    controller.setModel("未保存的模型草稿")
    controller.setGlossaryDraft([{"source": "term", "target": "译词"}])
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        app.processEvents()
        window = host.window
        assert window is not None

        _click_quick_item(window, "dohnaHomeProfileButton")
        assert _find_quick_item(window, "dohnaHomeProfileOverlay").isVisible()
        assert controller.currentProfileId == current.profile_id
        assert controller.model == "未保存的模型草稿"
        assert controller.settingsDirty and controller.glossaryDirty

        current_index = controller.profileIds.index(current.profile_id)
        _click_quick_item(window, f"dohnaHomeChooseProfile_{current_index}")
        assert not _find_quick_item(window, "dohnaHomeProfileOverlay").isVisible()
        assert controller.currentProfileId == current.profile_id
        assert controller.currentProfileIndex == current_index
        assert controller.model == "未保存的模型草稿"
        assert controller.settingsDirty and controller.glossaryDirty

        _click_quick_item(window, "dohnaHomeProfileButton")
        assert _find_quick_item(window, "dohnaHomeProfileOverlay").isVisible()
        other_index = controller.profileIds.index(other.profile_id)
        delete_name = f"dohnaHomeDeleteProfile_{other_index}"
        delete_button = _find_quick_item(window, delete_name)
        assert delete_button is not None and delete_button.isEnabled()
        _click_quick_item(window, delete_name)
        dialog = window.findChild(QObject, "deleteProfileDialog")
        assert dialog is not None and dialog.property("visible") is True
        assert dialog.property("profileId") == other.profile_id
        assert controller.currentProfileId == current.profile_id

        _click_quick_item(window, "deleteProfileDialogAcceptButton")

        assert not other.directory.exists()
        assert controller.profileIds == [current.profile_id]
        assert controller.currentProfileId == current.profile_id
        assert controller.currentProfileIndex == 0
        assert controller.model == "未保存的模型草稿"
        assert controller.settingsDirty and controller.glossaryDirty
        assert current.directory.is_dir()
    finally:
        host.shutdown()


def test_profile_and_external_model_names_use_one_control(tmp_path: Path) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(config_path, load_config(config_path), "game", display_name="测试游戏")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        app.processEvents()
        window = host.window
        assert window is not None
        window.resize(1280, 1000)
        controller.setSkin(SKIN_PRISM)
        controller.setTheme("light")
        profile_selector = _find_quick_item(window, "prismHomeProfileButton")
        assert profile_selector is not None and profile_selector.isVisible()
        assert profile_selector.property("text") == "测试游戏"
        legacy_profile_selector = _find_quick_item(window, "homeProfileSelector")
        assert legacy_profile_selector is None
        assert controller.maxConcurrency == 4
        assert controller.builtinParallel == 4
        assert controller.dynamicRoiEnabled is True
        assert controller.clearAfterMs == 150
        assert controller.roiResponseTargetMs == 350

        controller.setPage("TRANSLATION")
        page = window.findChild(QObject, "translationPage")
        assert isinstance(page, QQuickItem)
        _wait_for_page_layout(window, page, app)
        model_hints = window.findChildren(QObject, "settingHint-translation-external-model-control")
        assert len(model_hints) == 1
        selector = window.findChild(QObject, "externalModelSelector")
        editor = _find_quick_item(window, "externalModelEditor")
        assert isinstance(selector, QQuickItem)
        assert isinstance(editor, QQuickItem)
        assert selector.property("editable") is True
        assert editor.property("text") == controller.model

        editor.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        _key_clicks(window, "custom-model")
        app.processEvents()
        assert controller.model == "custom-model"
        assert editor.property("text") == "custom-model"

        reply = SimpleNamespace(
            error=lambda: controller_module.QNetworkReply.NetworkError.NoError,
            readAll=lambda: b'{"data":[{"id":"server-a"},{"id":"server-b"}]}',
            deleteLater=lambda: None,
        )
        controller._model_reply = reply
        controller._models_loaded(reply, "http://127.0.0.1:1234/v1/models")
        app.processEvents()
        assert editor.property("text") == "custom-model"
        assert selector.property("count") == 3

        selector.forceActiveFocus()
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            selector.mapToScene(QPointF(selector.width() - 10, selector.height() / 2)).toPoint(),
        )
        app.processEvents()
        QTest.keyClick(window, Qt.Key.Key_Down)
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()
        assert controller.model == "server-a"
        assert editor.property("text") == "server-a"
        editor.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(window, Qt.Key.Key_Backspace)
        app.processEvents()
        assert controller.model == ""
        assert editor.property("text") == ""
        _key_clicks(window, "custom-after-fetch")
        app.processEvents()
        assert controller.model == "custom-after-fetch"
        controller.setModel("server-a")
        app.processEvents()
        assert editor.property("text") == "server-a"
        assert controller.saveRuntimeSettings() is True
        restored = apply_profile_runtime_settings(
            load_config(config_path),
            load_game_profile(config_path, load_config(config_path), "game"),
        )
        assert restored.translation.model == "server-a"
    finally:
        host.shutdown()


def test_pair_editor_existing_rows_show_one_adjacent_hint_and_remain_editable(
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
    controller.saveGlossary([{"source": "仕事", "target": "委托"}])
    controller.saveCorrections([{"source": "待て。", "target": "等等。"}])
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    window.resize(980, 700)

    def visible_hints() -> list[QObject]:
        pending = [window.contentItem()]
        result: list[QObject] = []
        while pending:
            item = pending.pop()
            result.extend(
                child
                for child in item.children()
                if child.metaObject().indexOfProperty("hintVisible") >= 0
                and child.property("hintVisible") is True
            )
            pending.extend(item.childItems())
        return result

    def scene_rect(item: QQuickItem) -> tuple[float, float, float, float]:
        origin = item.mapToScene(QPointF(0, 0))
        opposite = item.mapToScene(QPointF(item.width(), item.height()))
        return (
            min(origin.x(), opposite.x()),
            min(origin.y(), opposite.y()),
            abs(opposite.x() - origin.x()),
            abs(opposite.y() - origin.y()),
        )

    cases = (
        (
            "TRANSLATION",
            "translationPage",
            "sideMode",
            "glossary",
            "glossaryEditor",
            "translation-glossary",
        ),
        (
            "CACHE",
            "cachePage",
            None,
            None,
            "correctionsEditor",
            "cache-corrections",
        ),
    )
    for page_name, page_object, mode_property, mode, editor_name, setting_key in cases:
        controller.setPage(page_name)
        page = window.findChild(QObject, page_object)
        assert page is not None
        if mode_property == "sideMode":
            window.setProperty("translationSideMode", mode)
        app.processEvents()
        window.update()
        QTest.qWait(20)
        app.processEvents()

        editor = window.findChild(QObject, editor_name)
        assert isinstance(editor, QQuickItem)
        assert editor.property("entryCount") == 1
        if page_name == "CACHE":
            # Prism keeps cache corrections collapsed until the user opens
            # the editor. Exercise the supported edit path before checking
            # field hints and hit targets.
            assert editor.isVisible() is False
            expand_button = _find_quick_item(window, "cacheCorrectionsExpandButton")
            assert expand_button is not None and expand_button.isVisible()
            _click_quick_item(window, "cacheCorrectionsExpandButton")
            QTest.qWait(40)
            app.processEvents()
            assert editor.isVisible() is True
            scroll = _find_quick_item(window, "cachePageScroll")
            assert scroll is not None
        assert editor.findChild(
            QObject,
            "settingHint-" + setting_key + "-editor",
        ) is None

        for part, field_name in (
            ("source", "pairSourceField-0"),
            ("target", "pairTargetField-0"),
        ):
            field = _find_quick_item(editor, field_name)
            assert isinstance(field, QQuickItem)
            if page_name == "CACHE":
                origin = field.mapToItem(scroll, QPointF(0, 0))
                top = float(origin.y())
                bottom = top + float(field.height())
                if top < 0:
                    delta = top
                elif bottom > float(scroll.height()):
                    delta = bottom - float(scroll.height())
                else:
                    delta = 0
                if delta:
                    maximum = max(
                        0.0,
                        float(scroll.property("contentHeight")) - float(scroll.height()),
                    )
                    scroll.setProperty(
                        "contentY",
                        min(maximum, max(0.0, float(scroll.property("contentY")) + delta)),
                    )
                    QTest.qWait(30)
                    app.processEvents()
                    field = _find_quick_item(editor, field_name)
                    assert isinstance(field, QQuickItem)
            hint = field.findChild(
                QObject,
                "settingHint-" + setting_key + "-" + part + "-0-control",
            )
            assert hint is not None
            assert hint.property("target") == field
            assert hint.property("enabled") is True
            assert hint.property("description")
            assert field.property("visible") is True
            assert field.width() > 0
            assert field.height() > 0
            ancestor = field
            while ancestor is not None:
                assert ancestor.property("visible") is True, (
                    page_name,
                    ancestor.objectName(),
                )
                assert float(ancestor.property("opacity")) > 0, (
                    page_name,
                    ancestor.objectName(),
                )
                ancestor = ancestor.parentItem()

            field_center = field.mapToScene(
                QPointF(field.width() / 2, field.height() / 2)
            ).toPoint()
            assert 0 <= field_center.x() < window.width(), (
                page_name,
                field_center,
            )
            assert 0 <= field_center.y() < window.height(), (
                page_name,
                field_center,
            )
            QTest.mouseMove(window, field_center)
            app.processEvents()
            assert hint.property("hovered") is True
            QTest.qWait(300)
            assert visible_hints() == []
            QTest.qWait(150)
            actual_hints = visible_hints()
            assert actual_hints == [hint], (
                hint.property("hintVisible"),
                hint.property("hovered"),
                hint.property("hintX"),
                hint.property("hintY"),
                hint.property("hintWidth"),
                hint.property("hintHeight"),
            )

            target_x, target_y, target_width, target_height = scene_rect(field)
            popup_x = float(hint.property("hintX"))
            popup_y = float(hint.property("hintY"))
            popup_width = float(hint.property("hintWidth"))
            popup_height = float(hint.property("hintHeight"))
            vertical_gap = min(
                abs(popup_y - (target_y + target_height)),
                abs(target_y - (popup_y + popup_height)),
            )
            assert 7.0 <= vertical_gap <= 9.0
            assert popup_x <= target_x + target_width
            assert popup_x + popup_width >= target_x

            before_text = str(field.property("text"))
            QTest.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                field_center,
            )
            app.processEvents()
            assert field.property("activeFocus") is True
            assert visible_hints() == [hint]
            QTest.keyClick(window, Qt.Key.Key_End)
            _key_clicks(window, "x")
            app.processEvents()
            assert field.property("text") == before_text + "x"

            QTest.mouseMove(window, QPoint(2, 2))
            app.processEvents()
            assert hint.property("hintVisible") is False
            assert visible_hints() == []

    host.shutdown()


def test_real_dohna_skin_switches_from_home_and_keeps_prism_theme_preference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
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
    controller.setTheme("dark")
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        app.processEvents()
        window = host.window
        assert window is not None
        window.resize(980, 700)
        app.processEvents()

        alternate_skin = window.findChild(QObject, "refraPreferencesAlternateSkin")
        dark_theme_button = window.findChild(QObject, "refraPreferencesThemeDark")
        theme = window.findChild(QObject, "prismTheme")
        motion_feedback = window.findChild(QObject, "prismMotionFeedback")
        assert theme is not None and motion_feedback is not None
        assert alternate_skin is not None and dark_theme_button is not None
        assert alternate_skin.property("visible") is False
        assert dark_theme_button.property("visible") is False
        assert theme.property("dohna") is False
        assert motion_feedback.property("visible") is False

        def click(name: str) -> None:
            button = _find_quick_item(window, name)
            assert button is not None and button.isVisible() and button.isEnabled(), name
            center = button.mapToScene(button.boundingRect().center()).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
            app.processEvents()

        click("refraDarkPreferencesButton")
        preferences = window.findChild(QObject, "refraPreferencesDialog")
        assert preferences is not None and preferences.property("visible") is True
        assert dark_theme_button.isVisible() and dark_theme_button.isEnabled()
        assert dark_theme_button.property("checked") is True
        theme_segments = {
            "system": "refraPreferencesThemeSystem",
            "dark": "refraPreferencesThemeDark",
            "light": "refraPreferencesThemeLight",
        }
        for saved_theme in ("system", "light", "dark"):
            click(theme_segments[saved_theme])
            assert preferences.property("visible") is True
            assert controller.themePreference == saved_theme
            assert load_gui_preferences(config_path).theme == saved_theme
            for value, name in theme_segments.items():
                button = _find_quick_item(window, name)
                assert button is not None
                assert button.property("checked") is (value == saved_theme)

        click("refraPreferencesAlternateSkin")
        QTest.qWait(40)
        app.processEvents()

        assert controller.skinPreference == SKIN_DOHNA
        assert controller.themePreference == "dark"
        assert controller.effectiveTheme == "light"
        assert load_gui_preferences(config_path).skin == SKIN_DOHNA
        dohna_theme = window.findChild(QObject, "dohnaTheme")
        home_stage = _find_quick_item(window, "dohnaHomeStage")
        artwork = _find_quick_item(window, "dohnaHomeArtwork")
        assert dohna_theme is not None and dohna_theme.property("dohna") is True
        assert dohna_theme.property("dark") is False
        assert home_stage is not None and home_stage.isVisible()
        assert artwork is not None and artwork.isVisible()
        assert window.findChild(QObject, "dohnaBackdrop").property("visible") is False
        assert window.findChild(QObject, "pageDisplayTitleLight").property("visible") is False
        assert motion_feedback.property("visible") is False

        click("dohnaHomeMenuButton_preferences")
        dohna_preferences = window.findChild(QObject, "refraPreferencesDialog")
        assert dohna_preferences is not None and dohna_preferences.property("visible") is True
        fixed_theme = _find_quick_item(window, "refraPreferencesFixedTheme")
        assert fixed_theme is not None and fixed_theme.isVisible()
        assert _visible_text_items(window, "固定浅色")
        assert all(_find_quick_item(window, name) is None for name in theme_segments.values())
        assert motion_feedback.property("visible") is False
        click("refraPreferencesDialogAcceptButton")

        page_titles = {
            "CAPTURE": "画面捕获",
            "OCR": "文字识别",
            "TRANSLATION": "译文设置",
            "OVERLAY": "字幕叠加",
            "CACHE": "翻译缓存",
            "SETTINGS": "高级设置",
        }
        for page, title in page_titles.items():
            controller.setPage(page)
            app.processEvents()
            assert window.findChild(QObject, "pageDisplayTitleLight").property("text") == title

        controller.setPage("HOME")
        app.processEvents()
        _click_quick_item(window, "dohnaHomeProfileButton")
        _click_quick_item(window, "dohnaHomeAddProfileButton")
        create_dialog = window.findChild(QObject, "createProfileDialog")
        assert create_dialog is not None and create_dialog.property("visible") is True
        _assert_prism_dialog_palette(window, dohna_theme, "createProfileDialog", dark=False)
        _click_quick_item(window, "createProfileDialogRejectButton")

        controller.setPage("CAPTURE")
        app.processEvents()
        assert window.findChild(QObject, "pageDisplayTitleLight").property("text") == "画面捕获"
        controller.setPage("HOME")
        app.processEvents()
        click("dohnaHomeMenuButton_preferences")
        click("refraPreferencesAlternateSkin")
        QTest.qWait(40)
        app.processEvents()
        assert controller.themePreference == "dark"
        assert load_gui_preferences(config_path).skin == SKIN_PRISM
        assert theme.property("dohna") is False
        assert theme.property("dark") is True
        assert motion_feedback.property("visible") is False
        assert motion_feedback.property("motionEnabled") is False

        for saved_theme in ("system", "light"):
            controller.setTheme(saved_theme)
            controller.setSkin(SKIN_DOHNA)
            QTest.qWait(40)
            app.processEvents()
            assert controller.themePreference == saved_theme
            click("dohnaHomeMenuButton_preferences")
            assert _visible_text_items(window, "固定浅色")
            assert controller.effectiveTheme == "light"
            click("refraPreferencesDialogAcceptButton")
            controller.setSkin(SKIN_PRISM)
            QTest.qWait(40)
            app.processEvents()
            assert theme.property("refraStyle") is True
            click("refraDarkPreferencesButton")
            selected = _find_quick_item(window, theme_segments[saved_theme])
            assert selected is not None and selected.isVisible() and selected.isEnabled()
            assert selected.property("checked") is True
            click("refraPreferencesDialogAcceptButton")
    finally:
        host.shutdown()


@pytest.mark.parametrize("display_size", [(1920, 1080), (1080, 1920), (5120, 1440)])
def test_capture_geometry_projects_bottom_right_region_against_full_display(
    tmp_path: Path,
    _capture_device_size: pytest.MonkeyPatch,
    display_size: tuple[int, int],
) -> None:
    app = _application()
    _capture_device_size.setattr(WorkbenchController, "_selected_display_size", lambda self: display_size)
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
    display_width = controller.captureDisplayWidth
    display_height = controller.captureDisplayHeight
    assert display_width > 0
    assert display_height > 0
    region_width = max(1, display_width // 5)
    region_height = max(1, display_height // 5)
    controller.setCaptureRegion(
        display_width - region_width,
        display_height - region_height,
        region_width,
        region_height,
    )
    controller.setPage("CAPTURE")

    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    window = host.window
    assert window is not None
    window.update()
    QTest.qWait(20)
    app.processEvents()

    stage = _find_quick_item(window, "captureGeometryStage")
    preview = _find_quick_item(window, "captureRegionPreview")
    assert stage is not None
    assert preview is not None
    assert preview.property("visible") is True
    stage_width = float(stage.property("width"))
    stage_height = float(stage.property("height"))
    preview_x = float(preview.property("x"))
    preview_y = float(preview.property("y"))
    preview_width = float(preview.property("width"))
    preview_height = float(preview.property("height"))

    assert math.isclose(preview_width, stage_width / 5, abs_tol=0.5)
    assert math.isclose(preview_height, stage_height / 5, abs_tol=0.5)
    assert math.isclose(preview_x + preview_width, stage_width, abs_tol=0.5)
    assert math.isclose(preview_y + preview_height, stage_height, abs_tol=0.5)
    assert preview_x > stage_width * 0.75
    assert preview_y > stage_height * 0.75
    assert stage_width / stage_height == pytest.approx(display_width / display_height)

    window.resize(980, 700)
    _wait_for_page_layout(window, stage, app)
    assert stage.width() / stage.height() == pytest.approx(display_width / display_height)
    controller.setCaptureRegion(display_width - 1, display_height - 1, 1, 1)
    app.processEvents()
    readout = _find_quick_item(window, "captureSizeReadout")
    assert readout is not None and readout.isVisible()
    assert readout.property("text") == "1 × 1"
    assert preview.width() > 0 and preview.height() > 0
    assert preview.x() + preview.width() == pytest.approx(stage.width())
    assert preview.y() + preview.height() == pytest.approx(stage.height())
    host.shutdown()


def test_real_overlay_slider_updates_draft_and_profile_apply_persists_it(
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    config_path.write_text(
        config_path.read_text(encoding="utf-8")
        + "\n[preview]\noverlay_opacity = 0.375\n",
        encoding="utf-8",
    )
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    save_snapshot(
        profile.directory,
        new_snapshot(
            (
                SnapshotEntry(
                    "overlay-preview",
                    0,
                    "原文",
                    "示例译文",
                    0.9,
                    (100, 120, 500, 220),
                ),
            ),
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
            canvas_size=(800, 600),
        ),
    )
    configured = load_config(config_path).preview.overlay_opacity
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    controller.setPage("OVERLAY")
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    theme = _active_theme(window)
    assert theme is not None
    window.update()
    QTest.qWait(20)
    app.processEvents()
    slider = _find_quick_item(window, "overlayProjectionAction")
    percentage = window.findChild(QObject, "overlayOpacityValue")
    preview_entry = _find_quick_item(window, "overlayLastRunEntry")
    assert slider is not None
    assert percentage is not None
    assert preview_entry is not None
    assert _find_quick_item(window, "overlayCanvasMask") is None
    assert float(slider.property("from")) == 0.0
    assert float(slider.property("to")) == 1.0
    assert float(slider.property("stepSize")) == 0.01
    assert float(slider.property("value")) == configured
    assert percentage.property("text") == f"{round(configured * 100)}%"
    assert QColor(percentage.property("color")) == QColor(
        theme.property("accentText"),
    )
    assert QColor(theme.property("accentText")) != QColor(theme.property("accent"))
    assert float(preview_entry.property("maskOpacity")) == configured
    assert controller.settingsDirty is False

    motion_feedback = window.findChild(QObject, "prismMotionFeedback")
    feedback_layer = window.findChild(QObject, "prismFeedbackLayer")
    action_rule = window.findChild(QObject, "prismActionFeedbackRule")
    assert motion_feedback is not None
    assert feedback_layer is not None
    assert action_rule is not None
    action_sequence = int(motion_feedback.property("actionSequence"))
    start_ratio = float(slider.property("visualPosition"))
    start = _slider_scene_point(slider, start_ratio)
    end_ratio = 0.73
    end = _slider_scene_point(slider, end_ratio)
    QTest.mousePress(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        start,
    )
    assert int(motion_feedback.property("actionSequence")) == action_sequence

    draft_samples = []
    for progress in (0.25, 0.5, 0.75, 1.0):
        position = _slider_scene_point(
            slider,
            start_ratio + (end_ratio - start_ratio) * progress,
        )
        QTest.mouseMove(window, position, delay=10)
        app.processEvents()
        draft_samples.append(controller.overlayOpacity)
        assert float(preview_entry.property("maskOpacity")) == controller.overlayOpacity
        assert int(motion_feedback.property("actionSequence")) == action_sequence

    assert draft_samples == sorted(draft_samples)
    assert len(set(draft_samples)) == len(draft_samples)
    QTest.mouseRelease(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        end,
    )
    app.processEvents()
    assert int(motion_feedback.property("actionSequence")) == action_sequence + 1
    assert motion_feedback.property("actionKind") == "projection"
    assert motion_feedback.property("actionPulseRunning") is True
    assert feedback_layer.property("visible") is True
    QTest.qWait(160)
    app.processEvents()
    assert action_rule.property("visible") is True
    assert float(action_rule.property("width")) > 0

    draft = controller.overlayOpacity
    assert draft > configured
    assert float(slider.property("from")) <= draft <= float(slider.property("to"))
    assert float(slider.property("value")) == draft
    assert percentage.property("text") == f"{round(draft * 100)}%"
    assert QColor(percentage.property("color")) == QColor(
        theme.property("accentText"),
    )
    assert controller.settingsDirty is True
    assert load_config(config_path).preview.overlay_opacity == configured
    assert motion_feedback.property("actionKind") == "projection"

    controller.setOverlayOpacity(0.23)
    app.processEvents()
    draft = controller.overlayOpacity
    assert draft == 0.23
    assert float(slider.property("value")) == 0.23
    assert percentage.property("text") == "23%"
    assert float(preview_entry.property("maskOpacity")) == 0.23
    assert int(motion_feedback.property("actionSequence")) == action_sequence + 1

    _click_quick_item(window, _workbench_save_button_name(window))
    assert controller.settingsDirty is False
    machine = load_config(config_path)
    saved_profile = load_game_profile(config_path, machine, "game")
    assert machine.preview.overlay_opacity == configured
    assert apply_profile_runtime_settings(
        machine,
        saved_profile,
    ).preview.overlay_opacity == draft
    QTest.qWait(int(theme.property("actionMotion")) + 40)
    app.processEvents()
    assert motion_feedback.property("actionPulseRunning") is False
    assert action_rule.property("visible") is False
    assert feedback_layer.property("visible") is False
    host.shutdown()


@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
def test_han_only_ocr_toggle_keeps_the_main_filter_enabled(
    tmp_path: Path,
    skin: str,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(config_path, load_config(config_path), "game")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(skin)
    controller.setReducedMotion(True)
    controller.setPage("OCR")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        app.processEvents()
        window = host.window
        assert window is not None
        toggle = _find_quick_item(window, "translateHanOnlyToggle")
        scroll = _find_quick_item(window, "ocrSettingsScroll")
        assert toggle is not None and scroll is not None
        assert toggle.isVisible() and toggle.isEnabled()
        assert toggle.property("checked") is False
        assert "可能误翻画面上原有的中文" in toggle.property("settingDescription")
        _scroll_control_into_view(window, scroll, toggle, app)
        center = toggle.mapToScene(
            QPointF(toggle.width() / 2, toggle.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
        app.processEvents()

        assert toggle.property("checked") is True
        assert controller.ocrTranslateHanOnly is True
        assert controller.ocrFilterEnabled is True
        controller.setOcrFilterEnabled(False)
        assert toggle.isEnabled() is False
        assert toggle.property("checked") is True
        controller.setOcrFilterEnabled(True)
        assert toggle.isEnabled() is True
        assert toggle.property("checked") is True
    finally:
        host.shutdown()


def test_real_ocr_quality_slider_snaps_three_presets_and_keeps_merge_guard(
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
    controller.setDetectionQualityIndex(1)
    assert controller.saveRuntimeSettings() is True
    assert controller.settingsDirty is False
    controller.setPage("OCR")
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    slider = _find_quick_item(window, "ocrQualitySlider")
    assert slider is not None
    assert float(slider.property("from")) == 0.0
    assert float(slider.property("to")) == 2.0
    assert float(slider.property("stepSize")) == 1.0
    initial_index = controller.detectionQualityIndex
    assert initial_index in (0, 1, 2)

    start = _slider_scene_point(slider, initial_index / 2)
    quality_position = _slider_scene_point(slider, 0.76)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(window, quality_position, delay=10)
    app.processEvents()
    QTest.mouseRelease(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        quality_position,
    )
    app.processEvents()

    assert controller.detectionQualityIndex == 2
    assert float(slider.property("value")) == 2.0
    assert controller.detectionQualitySummary.startswith("质量 · ")
    assert controller.settingsDirty is True

    low_position = _slider_scene_point(slider, 0.1)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, quality_position)
    QTest.mouseMove(window, low_position, delay=10)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, low_position)
    app.processEvents()
    assert controller.detectionQualityIndex == 0
    assert controller.textMergeAllowed is False
    host.shutdown()


@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
def test_subtitle_tolerance_slider_edits_and_saves_continuous_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, skin: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    config = load_config(config_path)
    profile = create_game_profile(config_path, config, "game")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(skin)
    controller.setReducedMotion(True)
    controller.setPage("SETTINGS")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        window.resize(window.minimumWidth(), window.minimumHeight())
        host.show()
        app.processEvents()
        slider = _find_quick_item(window, "settingsSubtitleRecheckSlider")
        readout = _find_quick_item(window, "settingsSubtitleRecheckValue")
        form = _find_quick_item(window, "settingsFormScroll")
        assert slider is not None and readout is not None and form is not None
        assert slider.property("accessibleName") == "字幕差异容错阈值"
        description = slider.property("settingDescription")
        assert "保留译文并续期" in description
        assert "字幕消失判定" in description
        assert "新字幕可提前替换" in description
        assert "0% 只接受文字完全一致" in description
        assert "650" not in description
        assert (
            slider.property("from"), slider.property("to"), slider.property("stepSize")
        ) == (0, 50, 1)
        assert slider.property("value") == 12 and readout.property("text") == "12%"

        for trigger_index in (0, 2, 1):
            controller.setTriggerMethodIndex(trigger_index)
            app.processEvents()
            assert slider.isVisible() is (trigger_index != 2)
            assert readout.isVisible() is (trigger_index != 2)

        _scroll_control_into_view(window, form, slider, app)
        broad_changes = QSignalSpy(controller.stateChanged)
        preview_changes = QSignalSpy(controller.overlayPreviewChanged)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 1))
        assert controller.subtitleRecheckPercent == 50
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 0))
        assert controller.subtitleRecheckPercent == 0
        assert slider.hasActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Right)
        assert controller.subtitleRecheckPercent == 1 and readout.property("text") == "1%"
        QTest.keyClick(window, Qt.Key.Key_Left)
        assert controller.subtitleRecheckPercent == 0 and readout.property("text") == "0%"
        assert broad_changes.count() == preview_changes.count() == 0
        assert controller.settingsDirty
        saved = load_game_profile(config_path, config, profile.profile_id)
        assert saved.runtime_settings.live.subtitle_recheck_percent == 12

        _click_quick_item(window, _workbench_save_button_name(window))
        assert not controller.settingsDirty
        saved = load_game_profile(config_path, config, profile.profile_id)
        assert saved.runtime_settings.live.subtitle_recheck_percent == 0
    finally:
        host.shutdown()


def test_real_workbench_pages_and_themes_are_usable(tmp_path: Path) -> None:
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
    theme = _theme_for_skin(window, SKIN_PRISM)
    title_dark = _find_quick_item(window, "refraEnglishPageTitle")
    title_dark_chinese = _find_quick_item(window, "refraChinesePageTitle")
    motion_feedback = _find_quick_item(window, "prismMotionFeedback")
    feedback_layer = _find_quick_item(window, "prismFeedbackLayer")
    assert all(
        item is not None
        for item in (
            theme, title_dark, title_dark_chinese,
            motion_feedback, feedback_layer,
        )
    )
    assert window.findChild(QObject, "pageDisplayTitleLight") is None
    assert window.findChild(QObject, "opticalStage") is None
    assert window.findChild(QObject, "pageTransitionSweep") is None

    pages = (
        ("HOME", "总览", "OVERVIEW", "总览", "homeSecondaryPanel"),
        ("CAPTURE", "捕获", "CAPTURE", "捕获", "captureSecondaryPanel"),
        ("OCR", "文字识别", "OCR", "文字识别", "ocrSecondaryPanel"),
        ("TRANSLATION", "翻译", "TRANSLATION", "翻译", "translationSecondaryPanel"),
        ("OVERLAY", "覆盖层", "OVERLAY", "覆盖层", "overlayPrimaryPanel"),
        ("CACHE", "缓存", "CACHE", "缓存", "cachePageScroll"),
        ("SETTINGS", "设置", "SETTINGS", "设置", "settingsSecondaryPanel"),
    )
    assert feedback_layer.property("visible") is False

    def contrast_ratio(foreground: QColor, background: QColor) -> float:
        def luminance(color: QColor) -> float:
            channels = [color.redF(), color.greenF(), color.blueF()]
            linear = [
                channel / 12.92 if channel <= 0.04045
                else ((channel + 0.055) / 1.055) ** 2.4
                for channel in channels
            ]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        first = luminance(foreground)
        second = luminance(background)
        return (max(first, second) + 0.05) / (min(first, second) + 0.05)

    for theme_name, expected_paper, expected_panel in (
        ("dark", "#03143b", "#071a3c"),
        ("light", "#f7f9fc", "#ffffff"),
    ):
        controller.setTheme(theme_name)
        controller.setPage("HOME")
        app.processEvents()
        assert theme.property("dark") is (theme_name == "dark")
        prism_style = theme.property("refraStyle") is True
        assert prism_style
        paper = QColor(theme.property("paper"))
        panel = QColor(theme.property("panel"))
        text = QColor(theme.property("text"))
        text_soft = QColor(theme.property("textSoft"))
        assert paper.name() == expected_paper
        assert panel.name() == expected_panel
        assert paper.alpha() == panel.alpha() == 255
        assert contrast_ratio(text, paper) >= 7
        assert contrast_ratio(text_soft, paper) >= 4.5
        assert QColor(theme.property("inputSurface")).alpha() == 255
        if prism_style:
            preferences_button = _find_quick_item(window, "refraDarkPreferencesButton")
            assert preferences_button is not None and preferences_button.isVisible()
            point = preferences_button.mapToScene(
                QPointF(preferences_button.width() / 2, preferences_button.height() / 2),
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point)
            app.processEvents()
            selector = _find_quick_item(window, "refraHotkeyBehaviorSelector")
        else:
            selector = _find_quick_item(window, "homeSkinSelector")
        assert selector is not None and selector.isVisible()
        combo_surface = selector.property("background")
        chevron = selector.property("indicator")
        assert combo_surface is not None
        assert chevron is not None
        assert QColor(combo_surface.property("color")).alpha() == 255
        assert chevron.property("visible") is True
        if prism_style:
            accept_button = _find_quick_item(window, "refraPreferencesDialogAcceptButton")
            assert accept_button is not None and accept_button.isVisible()
            point = accept_button.mapToScene(
                QPointF(accept_button.width() / 2, accept_button.height() / 2),
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point)
            app.processEvents()
        else:
            save_button = _find_quick_item(window, _workbench_save_button_name(window))
            start_button = _find_quick_item(window, _workbench_start_button_name(window))
            assert save_button is not None and save_button.property("visible") is True
            assert start_button is not None and start_button.property("visible") is True

        for index, (page, page_title, code, nav_title, panel_name) in enumerate(pages):
            controller.setPage(page)
            app.processEvents()
            assert window.property("pageContentReady") is True
            assert window.property("pageTransitioning") is False
            assert not window.findChildren(QObject, "prismFoldRuleFacet")
            if prism_style and page == "HOME":
                dark_home = _find_quick_item(window, "refraDarkHome")
                backdrop = _find_quick_item(window, "prismHomeBackdrop")
                assert dark_home is not None and dark_home.isVisible()
                assert backdrop is not None and backdrop.isVisible()
                assert backdrop.isEnabled() is False
                assert backdrop.property("dark") is (theme_name == "dark")
                assert backdrop.width() == pytest.approx(dark_home.width())
                assert backdrop.height() == pytest.approx(dark_home.height())
                nav_button = _find_quick_item(window, f"refraDarkNavigationButton{index}")
                assert nav_button is not None and nav_button.isVisible()
                for action_name in ("refraDarkApplyButton", "refraDarkStartButton"):
                    home_action = _find_quick_item(window, action_name)
                    assert home_action is not None and home_action.isVisible()
            else:
                if prism_style:
                    assert title_dark.property("text") == ("TRANSLATE" if page == "TRANSLATION" else page)
                    assert title_dark.property("visible") is True
                    assert title_dark_chinese.property("text") == page_title
                    assert title_dark_chinese.property("visible") is True
                visible_dividers = [
                    line for line in window.findChildren(QObject, "prismDividerLine")
                    if line.property("visible")
                ]
                workspace_headers = {
                    "CAPTURE": ("RANGE", "REGION"),
                    "OCR": ("RESULTS", "SCAN"),
                    "TRANSLATION": ("TEXT", "翻译设置", "术语表"),
                    "OVERLAY": ("PREVIEW", "字幕预览", "STYLE", "字幕样式"),
                    "CACHE": ("TOTAL", "TOP 5"),
                    "SETTINGS": ("RUN", "LOG"),
                }
                if prism_style and page in workspace_headers:
                    assert visible_dividers
                    for heading in workspace_headers[page]:
                        assert len(_visible_text_items(window, heading)) == 1
                else:
                    assert len(visible_dividers) >= 3
                for line in visible_dividers:
                    assert line.property("height") == 1
                    assert line.property("width") == line.parentItem().width()
                    assert line.property("color") == theme.property("line")
                    assert len(line.parentItem().childItems()) == 1
                nav_button = _find_quick_item(window, f"navigationButton{index}")
                assert nav_button is not None and nav_button.property("visible") is True
                if prism_style:
                    save_button = _find_quick_item(window, _workbench_save_button_name(window))
                    start_button = _find_quick_item(window, _workbench_start_button_name(window))
                    assert save_button is not None and save_button.property("visible") is True
                    assert start_button is not None and start_button.property("visible") is True
                else:
                    save_button = _find_quick_item(window, _workbench_save_button_name(window))
                    start_button = _find_quick_item(window, _workbench_start_button_name(window))
                    assert save_button is not None
                    assert start_button is not None
                    assert save_button.property("visible") is True
                    assert start_button.property("visible") is True
            nav_title_label = nav_button.findChild(QObject, "navigationTitleLabel")
            nav_code_label = nav_button.findChild(QObject, "navigationCodeLabel")
            nav_subtitle_label = nav_button.findChild(QObject, "navigationSubtitleLabel")
            assert nav_title_label is not None
            if prism_style:
                assert nav_subtitle_label is not None
                assert nav_title_label.property("text") == ("TRANSLATE" if page == "TRANSLATION" else page)
                assert nav_subtitle_label.property("text") == nav_title
            else:
                assert nav_code_label is not None
                assert nav_title_label.property("text") == nav_title
                assert nav_code_label.property("text") == code
                assert nav_code_label.property("font").pixelSize() >= 12

            if prism_style and page == "CACHE":
                primary_panel = _find_quick_item(window, panel_name)
                assert primary_panel is not None and primary_panel.isVisible()
                assert primary_panel.property("clip") is True
            elif not (prism_style and page == "HOME"):
                primary_panel = _find_quick_item(window, panel_name)
                assert primary_panel is not None
                if page == "CACHE":
                    assert primary_panel.isVisible()
                    assert primary_panel.property("clip") is True
                else:
                    panel_surface = primary_panel.findChild(QObject, "prismPanelSurface")
                    grid_rule = primary_panel.findChild(QObject, "prismPanelGridRule")
                    assert panel_surface is not None
                    assert grid_rule is not None
                    if prism_style and primary_panel.property("raised"):
                        assert panel_surface.property("color") == theme.property("workspaceRaised")
                    else:
                        assert panel_surface.property("color").alpha() == 0
                    assert QQmlProperty(panel_surface, "border.width").read() == 0
                    assert grid_rule.property("visible") is (not prism_style or primary_panel.property("raised"))

    assert motion_feedback.property("visible") is False
    assert feedback_layer.property("visible") is False
    host.shutdown()


def test_capture_custom_action_preserves_cancel_and_applies_boundary_edits(
    tmp_path: Path,
    _capture_device_size: pytest.MonkeyPatch,
) -> None:
    app = _application()
    _capture_device_size.undo()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    screen = app.screens()[0]
    screen_geometry = screen.geometry()
    display_scale = float(screen.devicePixelRatio())
    display_size = (
        round(screen_geometry.width() * display_scale),
        round(screen_geometry.height() * display_scale),
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        app.processEvents()
        window = host.window
        assert window is not None
        window.resize(980, 700)
        app.processEvents()

        def click_item(object_name: str) -> QQuickItem:
            item = _find_quick_item(window, object_name)
            assert item is not None and item.isVisible() and item.isEnabled()
            center = item.mapToScene(
                QPointF(item.width() / 2, item.height() / 2)
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center)
            app.processEvents()
            return item

        def open_region_selector() -> RegionSelector:
            click_item("captureCustomAction")
            QTest.qWait(20)
            selectors = [
                widget
                for widget in app.topLevelWidgets()
                if isinstance(widget, RegionSelector) and widget.isVisible()
            ]
            assert len(selectors) == 1
            assert window.isVisible() is False
            return selectors[0]

        def saved_settings() -> bytes:
            return profile.settings_path.read_bytes()

        def saved_region() -> list[float]:
            return tomllib.loads(saved_settings().decode("utf-8"))["capture"][
                "region_ratio"
            ]

        click_item("refraDarkNavigationButton1")
        initial_region = [0.0, 0.0, 1.0, 1.0]
        assert saved_region() == initial_region

        selector = open_region_selector()
        logical_width = selector.width()
        logical_height = selector.height()
        origin = QPoint(round(logical_width * 0.1), round(logical_height * 0.2))
        selected_width = round(logical_width * 0.3)
        selected_height = round(logical_height * 0.25)
        end = QPoint(
            origin.x() + selected_width - 1,
            origin.y() + selected_height - 1,
        )
        QTest.mousePress(selector, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mouseMove(selector, end)
        QTest.mouseRelease(selector, Qt.MouseButton.LeftButton, pos=end)
        QTest.qWait(20)
        saved_profile = saved_settings()
        saved = tomllib.loads(saved_profile.decode("utf-8"))["capture"][
            "region_ratio"
        ]
        ratio_tolerance = 2 / min(display_size)
        assert saved == pytest.approx(
            [0.1, 0.2, 0.3, 0.25], abs=ratio_tolerance
        )
        assert window.isVisible() is True
        header = _find_quick_item(window, "captureRegionHeader")
        assert header is not None and header.property("meta") == "• 已保存"
        assert controller.captureDirty is False
        controller.setOcrFilterEnabled(not controller.ocrFilterEnabled)
        assert controller.settingsDirty is True
        assert header.property("meta") == "• 已保存"

        selector = open_region_selector()
        QTest.keyClick(selector, Qt.Key.Key_Escape)
        QTest.qWait(20)
        assert window.isVisible() is True
        assert saved_settings() == saved_profile

        saved_pixel_values = {
            "捕获区域左边界": round(saved[0] * display_size[0]),
            "捕获区域上边界": round(saved[1] * display_size[1]),
            "捕获区域宽度": round(saved[2] * display_size[0]),
            "捕获区域高度": round(saved[3] * display_size[1]),
        }
        edited_values = {
            "捕获区域左边界": round(display_size[0] * 0.15),
            "捕获区域上边界": round(display_size[1] * 0.18),
            "捕获区域宽度": round(display_size[0] * 0.35),
            "捕获区域高度": round(display_size[1] * 0.3),
        }
        scroll = _find_quick_item(window, "captureSettingsScroll")
        assert scroll is not None
        for accessible_name, value in edited_values.items():
            stepper = next(
                item
                for item in window.findChildren(QObject)
                if item.property("accessibleName") == accessible_name
                and item.isVisible()
            )
            editor = stepper.findChild(QObject, "numberStepperEditor")
            assert editor is not None
            assert stepper.property("value") == saved_pixel_values[accessible_name]
            _scroll_control_into_view(window, scroll, editor, app)
            editor_center = editor.mapToScene(
                QPointF(editor.width() / 2, editor.height() / 2)
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=editor_center)
            QTest.keyClick(
                window,
                Qt.Key.Key_A,
                Qt.KeyboardModifier.ControlModifier,
            )
            _key_clicks(window, str(value))
            QTest.keyClick(window, Qt.Key.Key_Return)
            app.processEvents()
        assert saved_settings() == saved_profile
        assert controller.captureDirty is True
        assert header.property("meta") == "• 未保存"

        click_item(_workbench_save_button_name(window))
        applied_region = saved_region()
        assert controller.captureDirty is False
        assert header.property("meta") == "• 已保存"
        assert applied_region == pytest.approx(
            [
                edited_values["捕获区域左边界"] / display_size[0],
                edited_values["捕获区域上边界"] / display_size[1],
                edited_values["捕获区域宽度"] / display_size[0],
                edited_values["捕获区域高度"] / display_size[1],
            ],
            abs=ratio_tolerance,
        )
    finally:
        for widget in app.topLevelWidgets():
            if isinstance(widget, RegionSelector) and widget.isVisible():
                widget.close()
        host.shutdown()


@pytest.mark.parametrize(
    ("skin", "theme_preference", "targets"),
    [
        (
            SKIN_PRISM,
            "dark",
            (
                ("navigationButton1", "prismNavigationActivePlate", "accent"),
                ("darkSaveAllButton", "prismP3ActionWedge", "electric"),
                ("darkStartLiveButton", "prismP3ActionWedge", "buttonPrimary"),
            ),
        ),
        (
            SKIN_DOHNA,
            "light",
            (
                ("navigationButton1", "dohnaShellButtonFace", "innerInk"),
                ("saveAllButton", "dohnaShellButtonFace", "innerInk"),
                ("startLiveButton", "dohnaShellButtonFace", "innerPink"),
            ),
        ),
    ],
)
def test_region_selector_restores_native_shape_artwork(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skin: str,
    theme_preference: str,
    targets: tuple[tuple[str, str, str], ...],
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    if app.platformName() != "windows":
        pytest.skip("requires native Windows rendering for Shape pixel coverage")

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
    controller.setTheme(theme_preference)
    controller.setReducedMotion(True)
    controller.setPage("CAPTURE")
    selectors: list[_SelectorStub] = []

    def make_selector(_screen) -> _SelectorStub:
        selector = _SelectorStub()
        selectors.append(selector)
        return selector

    host = QmlWorkbenchHost(
        controller,
        application=app,
        selector_factory=make_selector,
    )
    try:
        host.show()
        QTest.qWait(120)
        app.processEvents()
        window = host.window
        assert window is not None
        theme = _theme_for_skin(window, skin)
        assert theme is not None

        def capture() -> QImage:
            QTest.mouseMove(window, QPoint(4, 4))
            window.update()
            QTest.qWait(80)
            app.processEvents()
            frame = window.grabWindow()
            assert not frame.isNull()
            return frame

        def count_color(frame: QImage, item: QQuickItem, color: QColor) -> int:
            dpr = window.devicePixelRatio()
            corners = [
                item.mapToScene(QPointF(0, 0)),
                item.mapToScene(QPointF(item.width(), 0)),
                item.mapToScene(QPointF(0, item.height())),
                item.mapToScene(QPointF(item.width(), item.height())),
            ]
            left = max(0, math.floor(min(point.x() for point in corners) * dpr))
            top = max(0, math.floor(min(point.y() for point in corners) * dpr))
            right = min(frame.width(), math.ceil(max(point.x() for point in corners) * dpr))
            bottom = min(frame.height(), math.ceil(max(point.y() for point in corners) * dpr))
            expected = color.rgb()
            return sum(
                frame.pixelColor(x, y).rgb() == expected
                for y in range(top, bottom)
                for x in range(left, right)
            )

        def assert_artwork_present(frame: QImage, phase: str) -> None:
            for button_name, shape_name, color_name in targets:
                button = _find_quick_item(window, button_name)
                assert button is not None and button.isVisible(), button_name
                shape = next(
                    (
                        child
                        for child in button.findChildren(QQuickItem)
                        if child.objectName() == shape_name and child.isVisible()
                    ),
                    None,
                )
                assert shape is not None, (phase, button_name, shape_name)
                color = QColor(theme.property(color_name))
                pixels = count_color(frame, shape, color)
                assert pixels > 0, (
                    phase,
                    skin,
                    button_name,
                    shape_name,
                    color_name,
                    color.name(),
                )

        assert_artwork_present(capture(), "before region selection")
        for index, result in enumerate(
            (
                int(QDialog.DialogCode.Accepted),
                int(QDialog.DialogCode.Rejected),
                int(QDialog.DialogCode.Accepted),
            )
        ):
            _click_quick_item(window, "captureCustomAction")
            assert window.isVisible() is False
            assert selectors[-1].opened is True
            if result == int(QDialog.DialogCode.Accepted):
                selectors[-1].selected_region = (20 + index, 30, 640, 360)
            selectors[-1].finished.emit(result)
            QTest.qWait(120)
            app.processEvents()
            assert window.isVisible() is True
            assert_artwork_present(capture(), f"after region selection {index + 1}")
        assert controller.customRegion is True
    finally:
        host.shutdown()


@pytest.mark.parametrize("theme_name", ("dark", "light"))
def test_refra_dark_home_surfaces_save_state_and_preferences_hotkey_feedback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme_name: str,
) -> None:
    # Keep this real QML interaction isolated from the user's global shortcut.
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    controller.setPage("HOME")
    app.processEvents()

    try:
        def item(name: str) -> QQuickItem:
            result = _find_quick_item(window, name)
            assert result is not None, name
            return result

        def click(target: QQuickItem) -> None:
            assert target.isVisible() and target.isEnabled(), target.objectName()
            position = target.mapToScene(
                QPointF(target.width() / 2, target.height() / 2),
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
            app.processEvents()

        # The compact operation strip remains in the approved home composition
        # at both supported sizes, and follows controller status rather than
        # displaying preview-only copy.
        for width, height in ((980, 700), (1280, 820)):
            window.resize(width, height)
            app.processEvents()
            home = item("refraDarkHome")
            summary = item("refraDarkHomeSummary")
            status = item("refraDarkHomeStatusText")
            assert status.isVisible()
            assert status.property("text") == controller.statusText
            origin = status.mapToItem(home, QPointF(0, 0))
            assert origin.y() > summary.y() + summary.height()
            assert origin.x() + status.width() <= home.width() + 0.5
            assert origin.y() + status.height() <= home.height() + 0.5

        # Change a real Settings control, return through the shared visible
        # navigation, and apply from the dark home action.
        controller.setPage("SETTINGS")
        app.processEvents()
        form = item("settingsFormScroll")
        debug_toggle = item("settingsDebugToggle")
        indicator = debug_toggle.property("indicator")
        assert isinstance(indicator, QQuickItem)
        toggle_origin = debug_toggle.mapToItem(form, QPointF(0, 0))
        max_scroll = max(0.0, float(form.property("contentHeight")) - form.height())
        form.setProperty(
            "contentY",
            max(
                0.0,
                min(
                    max_scroll,
                    float(form.property("contentY"))
                    + toggle_origin.y()
                    - max(0.0, (form.height() - debug_toggle.height()) / 2),
                ),
            ),
        )
        app.processEvents()
        before_debug = controller.debugEnabled
        click(indicator)
        assert controller.debugEnabled is not before_debug
        assert controller.settingsDirty is True

        home_navigation = item("navigationButton0")
        click(home_navigation)
        assert controller.currentPage == "HOME"
        unsaved = item("refraDarkHomeUnsavedStatus")
        status = item("refraDarkHomeStatusText")
        assert unsaved.isVisible()
        assert unsaved.property("text") == "有未应用更改"
        assert unsaved.property("color") == window.findChild(QObject, "prismTheme").property("amber")
        assert status.isVisible()
        assert status.property("text") == controller.statusText

        click(item("refraDarkApplyButton"))
        assert controller.settingsDirty is False
        status = item("refraDarkHomeStatusText")
        assert status.isVisible()
        assert status.property("text") == controller.statusText
        assert "已应用" in controller.statusText
        theme = window.findChild(QObject, "prismTheme")
        expected_status_accent = (
            theme.property("electric")
            if theme.property("refraLight")
            else theme.property("accent")
        )
        assert status.property("color") == expected_status_accent
        saved_profile = load_game_profile(
            controller._config_path,
            load_config(controller._config_path),
            "game",
        )
        assert saved_profile.runtime_settings.live.debug_border is controller.debugEnabled

        # Exercise the replacement preferences entry by physical clicks. A
        # special key is accepted, Esc cancels, and a registrar conflict keeps
        # the current value while opening the existing error dialog.
        click(item("refraDarkPreferencesButton"))
        dialog = window.findChild(QObject, "refraPreferencesDialog")
        field = item("refraHotkeyField")
        display = item("refraHotkeyDisplay")
        record = item("refraHotkeyRecordButton")
        recording_hint = item("refraHotkeyRecordingHint")
        preferences_body = item("refraPreferencesBody")
        assert dialog is not None and dialog.property("visible") is True
        assert field.isVisible() and display.isVisible() and record.isVisible()

        def start_recording() -> None:
            # Hiding the recording hint queues a layout pass that moves the button.
            _wait_for_page_layout(window, record, app)
            center = record.mapToItem(preferences_body, record.boundingRect().center())
            assert preferences_body.contains(center), center
            click(record)
            assert recording_hint.isVisible()
            assert field.hasActiveFocus()

        start_recording()
        QTest.keyClick(window, Qt.Key.Key_Backspace, Qt.KeyboardModifier.ControlModifier)
        app.processEvents()
        assert controller.hotkeyPreference == "Ctrl+Backspace"
        assert display.property("text") == controller.hotkeyPreference
        assert recording_hint.isVisible() is False

        old_hotkey = controller.hotkeyPreference
        start_recording()
        QTest.keyClick(window, Qt.Key.Key_Escape)
        app.processEvents()
        assert controller.hotkeyPreference == old_hotkey
        assert display.property("text") == old_hotkey
        assert recording_hint.isVisible() is False

        def reject_hotkey(_value: str) -> None:
            raise runtime_module.GuiRuntimeError("快捷键已被其他程序占用")

        controller.set_hotkey_registrar(reject_hotkey)
        start_recording()
        QTest.keyClick(
            window,
            Qt.Key.Key_K,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
        )
        app.processEvents()
        error_dialog = window.findChild(QObject, "errorDialog")
        assert controller.hotkeyPreference == old_hotkey
        assert error_dialog is not None and error_dialog.property("visible") is True
        assert error_dialog.property("errorMessage") == "快捷键已被其他程序占用"
    finally:
        host.shutdown()


def test_skin_switch_transfers_shared_ui_session_and_scroll_state(
    tmp_path: Path,
) -> None:
    app, controller, host, window = _real_home_hotkey_host(
        tmp_path,
        display_name="高级设置滚动继承验证 " + "长名称用于验证诊断换行。" * 80,
    )
    window.setWidth(980)
    window.setHeight(700)
    app.processEvents()
    original_window = window
    try:
        assert window.property("boundWorkbench") == controller

        controller.setPage("TRANSLATION")
        app.processEvents()
        prism_panel = _find_quick_item(window, "translationPrimaryPanel")
        assert prism_panel is not None
        assert prism_panel.findChild(QObject, "prismPanelGridRule") is not None
        assert prism_panel.findChild(QObject, "prismPanelDohnaBody") is None
        glossary_button = next(
            item
            for item in window.findChildren(QQuickItem)
            if item.isVisible() and item.property("text") == "术语表"
        )
        assert QMetaObject.invokeMethod(glossary_button, "click") is True
        app.processEvents()
        assert window.property("translationSideMode") == "glossary"

        controller.setPage("HOME")
        controller.setSkin(SKIN_DOHNA)
        QTest.qWait(30)
        app.processEvents()
        controller.setPage("TRANSLATION")
        QTest.qWait(30)
        app.processEvents()
        dohna_translation = window.findChild(QObject, "translationPage")
        assert dohna_translation is not None
        assert dohna_translation.property("sideMode") == "glossary"
        assert window.findChildren(QObject, "translationPage") == [dohna_translation]
        dohna_glossary = _find_quick_item(dohna_translation, "glossaryEditor")
        assert dohna_glossary is not None and dohna_glossary.isVisible()
        assert not _find_quick_item(dohna_translation, "translationSettingsScroll").isVisible()
        _click_quick_item(window, "translationTab-settings")
        assert window.property("translationSideMode") == "settings"

        def find_flickable(scroll_name: str) -> QObject:
            scroll_view = window.findChild(QObject, scroll_name)
            if scroll_view is None and scroll_name == "translationSettingsScroll":
                page = window.findChild(QObject, "translationPage")
                assert page is not None
                sync = next(
                    child for child in page.findChildren(QQuickItem)
                    if child.property("pageKey") == "TRANSLATION"
                    and child.property("scrollKey") == "settingsForm"
                )
                flickable = sync.property("flickable")
                assert flickable is not None
                return flickable
            assert scroll_view is not None
            if scroll_name == "settingsProfileScroll":
                flickable = scroll_view.property("contentItem")
                assert flickable is not None
                return flickable
            return scroll_view

        def wait_for_restored_scroll(
            flickable: QObject,
            position: float,
            scroll_name: str,
        ) -> None:
            import time

            sync = next(
                child
                for child in window.findChildren(QQuickItem)
                if child.property("flickable") == flickable
                or (
                    scroll_name == "translationSettingsScroll"
                    and child.property("pageKey") == "TRANSLATION"
                    and child.property("scrollKey") == "settingsForm"
                    and child.property("active") is True
                )
            )
            # Layout can restart the 32 ms restore timer after its geometry
            # settles. Wait for the actual restore before checking or editing.
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                app.processEvents()
                maximum = max(
                    0.0,
                    float(flickable.property("contentHeight"))
                    - float(flickable.property("height")),
                )
                expected = min(position, maximum)
                actual = float(flickable.property("contentY"))
                if (
                    sync.property("active") is True
                    and sync.property("restoring") is False
                    and actual == pytest.approx(expected, abs=1.5)
                ):
                    return
                QTest.qWait(10)
            raise AssertionError(
                f"Scroll restore timed out: page={page}, scroll={scroll_name}, "
                f"actual={actual}, expected={expected}, maximum={maximum}, "
                f"active={sync.property('active')}, "
                f"restoring={sync.property('restoring')}, "
                f"session={window.property('scrollPositions').toVariant()}"
            )

        for page, scroll_name in (
            ("OCR", "ocrSettingsScroll"),
            ("TRANSLATION", "translationSettingsScroll"),
            ("SETTINGS", "settingsFormScroll"),
            ("SETTINGS", "settingsProfileScroll"),
        ):
            controller.setPage("HOME")
            controller.setSkin(SKIN_PRISM)
            QTest.qWait(20)
            app.processEvents()
            if scroll_name == "settingsFormScroll":
                controller.setTriggerMethodIndex(0)
            controller.setPage(page)
            QTest.qWait(20)
            app.processEvents()
            if scroll_name == "settingsProfileScroll":
                _click_quick_item(window, "prismSettingsProfileTab")
                details = _find_quick_item(window, "prismSettingsDiagnosticDetails")
                assert details is not None
                if details.property("text") == "查看完整配置详情":
                    _click_quick_item(window, "prismSettingsDiagnosticDetails")
            prism_scroll = find_flickable(scroll_name)
            _wait_for_page_layout(window, prism_scroll, app)
            source_maximum = max(
                0.0,
                float(prism_scroll.property("contentHeight"))
                - float(prism_scroll.property("height")),
            )
            assert source_maximum > 20, (page, scroll_name, source_maximum)
            source_sync = next(
                child
                for child in window.findChildren(QQuickItem)
                if child.property("pageKey") == page
                and child.property("scrollKey") == {
                    "captureSettingsScroll": "captureSettings",
                    "ocrSettingsScroll": "ocrSettings",
                    "translationSettingsScroll": "settingsForm",
                    "settingsFormScroll": "scheduleForm",
                    "settingsProfileScroll": "profileDiagnostics",
                }[scroll_name]
                and child.property("active") is True
            )
            assert source_sync.property("active") is True, (
                page,
                window.property("activeSkin"),
            )
            for _ in range(8):
                if not source_sync.property("restoring"):
                    break
                QTest.qWait(10)
                app.processEvents()
            assert source_sync.property("restoring") is False, (page, scroll_name)
            source_position = min(96.0, source_maximum)
            prism_scroll.setProperty("contentY", source_position)
            QTest.qWait(10)
            app.processEvents()
            source_position = float(prism_scroll.property("contentY"))
            source_session = window.property("scrollPositions").toVariant()
            assert source_session[page][source_sync.property("scrollKey")] == pytest.approx(
                source_position, abs=1.5
            ), (scroll_name, source_position, source_session)

            controller.setPage("HOME")
            controller.setSkin(SKIN_DOHNA)
            QTest.qWait(20)
            app.processEvents()
            controller.setPage(page)
            QTest.qWait(30)
            app.processEvents()
            if scroll_name == "settingsProfileScroll":
                _click_quick_item(window, "settingsDiagnosticsTab")
            elif scroll_name == "settingsFormScroll":
                _click_quick_item(window, "settingsScheduleTab")
            dohna_scroll = find_flickable(scroll_name)
            _wait_for_page_layout(window, dohna_scroll, app)
            wait_for_restored_scroll(dohna_scroll, source_position, scroll_name)
            assert len(window.findChildren(QObject, scroll_name)) == 1
            dohna_maximum = max(
                0.0,
                float(dohna_scroll.property("contentHeight"))
                - float(dohna_scroll.property("height")),
            )
            expected_dohna_position = min(source_position, dohna_maximum)
            assert float(dohna_scroll.property("contentY")) == pytest.approx(
                expected_dohna_position, abs=1.5
            ), (
                window.property("scrollPositions").toVariant(),
                source_sync.property("active"),
                source_sync.property("restoring"),
            )

            # A compact form that fits restores to zero without replacing the
            # saved offset of the skin whose form still needs to scroll.
            latest_position = source_position
            if dohna_maximum > 0:
                dohna_scroll.setProperty("contentY", min(42.0, dohna_maximum / 2))
                QTest.qWait(10)
                app.processEvents()
                latest_position = float(dohna_scroll.property("contentY"))
            dohna_session = window.property("scrollPositions").toVariant()
            assert dohna_session[page][source_sync.property("scrollKey")] == pytest.approx(
                latest_position, abs=1.5
            ), (scroll_name, latest_position, dohna_session)
            controller.setPage("HOME")
            controller.setSkin(SKIN_PRISM)
            QTest.qWait(20)
            app.processEvents()
            switched_session = window.property("scrollPositions").toVariant()
            assert switched_session[page][source_sync.property("scrollKey")] == pytest.approx(
                latest_position, abs=1.5
            ), (scroll_name, latest_position, switched_session)
            returned_scroll = find_flickable(scroll_name)
            controller.setPage(page)
            QTest.qWait(30)
            app.processEvents()
            _wait_for_page_layout(window, returned_scroll, app)
            wait_for_restored_scroll(returned_scroll, latest_position, scroll_name)
            returned_maximum = max(
                0.0,
                float(returned_scroll.property("contentHeight"))
                - float(returned_scroll.property("height")),
            )
            assert returned_maximum > 20, (page, scroll_name, returned_maximum)
            assert float(returned_scroll.property("contentY")) == pytest.approx(
                min(latest_position, returned_maximum), abs=1.5
            ), (
                scroll_name,
                latest_position,
                returned_maximum,
                window.property("scrollPositions").toVariant(),
            )

        controller.setPage("HOME")
        controller.setSkin(SKIN_DOHNA)
        QTest.qWait(30)
        app.processEvents()
        preferences_menu = _find_quick_item(window, "dohnaHomeMenuButton_preferences")
        assert preferences_menu is not None
        assert QMetaObject.invokeMethod(preferences_menu, "click") is True
        app.processEvents()
        preferences = window.findChild(QObject, "refraPreferencesDialog")
        record_button = _find_quick_item(window, "refraHotkeyRecordButton")
        alternate_skin = _find_quick_item(window, "refraPreferencesAlternateSkin")
        assert preferences is not None and preferences.property("visible") is True
        assert record_button is not None and alternate_skin is not None
        assert QMetaObject.invokeMethod(record_button, "click") is True
        app.processEvents()
        assert window.property("hotkeyRecording") is True
        hotkey_field = window.findChild(QObject, "refraHotkeyField")
        assert hotkey_field is not None and hotkey_field.property("activeFocus") is True
        assert QMetaObject.invokeMethod(alternate_skin, "click") is True
        QTest.qWait(40)
        app.processEvents()
        assert controller.skinPreference == SKIN_PRISM
        assert window.property("hotkeyRecording") is True
        preferences = window.findChild(QObject, "refraPreferencesDialog")
        hotkey_field = window.findChild(QObject, "refraHotkeyField")
        assert preferences is not None and preferences.property("visible") is True
        assert hotkey_field is not None and hotkey_field.property("activeFocus") is True
        QTest.keyClick(window, Qt.Key.Key_Escape)
        app.processEvents()
        assert window.property("hotkeyRecording") is False

        assert host.window is original_window
        assert host._controller is controller
    finally:
        host.shutdown()


@pytest.mark.parametrize(
    "source_skin",
    (SKIN_PRISM, SKIN_DOHNA),
    ids=("prism-to-dohna", "dohna-to-prism"),
)
@pytest.mark.parametrize(
    "pair_kind",
    ("glossary", "corrections"),
    ids=("glossary", "corrections"),
)
def test_skin_activation_refreshes_latest_unsaved_pair_editor_draft(
    tmp_path: Path,
    source_skin: str,
    pair_kind: str,
) -> None:
    app, controller, host, window = _real_home_hotkey_host(tmp_path)
    other_skin = SKIN_DOHNA if source_skin == SKIN_PRISM else SKIN_PRISM
    page = "TRANSLATION" if pair_kind == "glossary" else "CACHE"
    editor_name = "glossaryEditor" if pair_kind == "glossary" else "correctionsEditor"
    save_text = "保存术语表" if pair_kind == "glossary" else "保存人工修订"
    initial_pair = {
        "source": f"previous {pair_kind} source",
        "target": f"previous {pair_kind} target",
    }
    edited_pair = {
        "source": f"latest {pair_kind} source",
        "target": f"latest {pair_kind} target",
    }

    def open_pair_editor() -> QObject:
        controller.setPage(page)
        app.processEvents()
        if pair_kind == "glossary":
            _click_quick_item(window, "translationTab-glossary")
        editor = window.findChild(QObject, editor_name)
        assert editor is not None
        if pair_kind == "corrections" and not editor.isVisible():
            expand_button = _find_quick_item(window, "cacheCorrectionsExpandButton")
            assert expand_button is not None and expand_button.isVisible()
            assert QMetaObject.invokeMethod(expand_button, "click") is True
            app.processEvents()
            assert editor.isVisible()
        return editor

    def field_text(field_name: str) -> str:
        field = _find_quick_item(window, field_name)
        assert field is not None
        return str(field.property("text"))

    def replace_field(field_name: str, value: str) -> None:
        field = _find_quick_item(window, field_name)
        assert field is not None
        field.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        _key_clicks(window, value)
        app.processEvents()

    try:
        if pair_kind == "glossary":
            controller.saveGlossary([initial_pair])
        else:
            controller.saveCorrections([initial_pair])
        app.processEvents()

        # Load both cached skin trees before editing so the return path uses
        # an already-existing PairEditor with an older ListModel.
        controller.setPage("HOME")
        controller.setSkin(other_skin)
        QTest.qWait(30)
        app.processEvents()
        controller.setSkin(source_skin)
        QTest.qWait(30)
        app.processEvents()

        source_editor = open_pair_editor()
        assert source_editor.property("entryCount") == 1
        assert field_text("pairSourceField-0") == initial_pair["source"]
        assert field_text("pairTargetField-0") == initial_pair["target"]

        controller.setPage("HOME")
        controller.setSkin(other_skin)
        QTest.qWait(30)
        app.processEvents()
        target_editor = open_pair_editor()
        assert target_editor.property("entryCount") == 1
        assert field_text("pairSourceField-0") == initial_pair["source"]

        revision_before_edit = controller.profileRevision
        replace_field("pairSourceField-0", edited_pair["source"])
        replace_field("pairTargetField-0", edited_pair["target"])
        entries_property = "glossaryEntries" if pair_kind == "glossary" else "correctionEntries"
        dirty_property = "glossaryDirty" if pair_kind == "glossary" else "correctionsDirty"
        assert getattr(controller, entries_property) == [edited_pair]
        assert getattr(controller, dirty_property) is True
        assert controller.profileRevision == revision_before_edit

        # Return to the original skin. Its rows must re-read the shared draft
        # once on activation, without changing profile revisions per keystroke.
        controller.setPage("HOME")
        controller.setSkin(source_skin)
        QTest.qWait(30)
        app.processEvents()
        restored_editor = open_pair_editor()
        assert restored_editor.property("entryCount") == 1
        assert field_text("pairSourceField-0") == edited_pair["source"]
        assert field_text("pairTargetField-0") == edited_pair["target"]
        assert getattr(controller, dirty_property) is True

        save_button = next(
            item
            for item in window.findChildren(QQuickItem)
            if item.isVisible() and item.property("text") == save_text
        )
        assert QMetaObject.invokeMethod(save_button, "click") is True
        app.processEvents()
        assert getattr(controller, dirty_property) is False

        profile = load_game_profile(
            controller._config_path,
            load_config(controller._config_path),
            "game",
        )
        if pair_kind == "glossary":
            saved_pairs = [
                {"source": entry.source, "target": entry.target}
                for entry in profile.glossary
            ]
        else:
            saved_pairs = [
                {"source": entry.source_text, "target": entry.translated_text}
                for entry in profile.cache.list_manual_corrections(
                    source_language=controller._config.ocr.language,
                    target_language=controller._config.translation.target_language,
                )
            ]
        assert saved_pairs == [edited_pair]
    finally:
        host.shutdown()
