import ctypes
import hashlib
import os
import queue
import sys
import threading
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QColor
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtWidgets import QApplication
from PySide6.QtWidgets import QWidget

from game_screen_translator.branding import (
    API_KEY_ENV,
    LEGACY_API_KEY_ENV,
    PRODUCT_NAME,
)
from game_screen_translator.capture_region import FULL_SCREEN_REGION, pixels_to_region_ratio
from game_screen_translator.config import load_config
from game_screen_translator.domain import GlossaryEntry
from game_screen_translator.gui import runtime
from game_screen_translator.gui import workbench_controller as controller_module
from game_screen_translator.gui.theme import (
    HOTKEY_BEHAVIOR_TOGGLE_SHOW,
    GuiPreferences,
    SKIN_DOHNA,
    SKIN_PRISM,
    THEME_DARK,
    THEME_LIGHT,
    gui_settings_path,
    load_gui_preferences,
    save_gui_preferences,
)
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.latency import LiveLatencyStats
from game_screen_translator.live.snapshot import (
    CacheHit,
    SnapshotCaptureGeometry,
    SnapshotEntry,
    new_snapshot,
    save_snapshot,
)
from game_screen_translator.live.runtime import LiveControlWindow
from game_screen_translator.profiles import (
    ProfileCaptureSettings,
    apply_profile_runtime_settings,
    create_game_profile,
    load_game_profile,
    save_profile_capture_settings,
    save_profile_custom_prompt,
    save_profile_glossary,
    save_profile_runtime_settings,
)
from game_screen_translator.translation import local_backend
from game_screen_translator.translation.local_backend import BuiltinModel, DownloadArtifact
from game_screen_translator.translation.cache import CacheEnvironment, TranslationCache



@pytest.fixture(autouse=True)
def _capture_device_size(monkeypatch, request):
    # Keep capture scenarios independent of Qt's 800x800 offscreen screen.
    if request.node.name == "test_controller_exposes_selected_display_size_in_capture_pixels":
        return
    monkeypatch.setattr(WorkbenchController, "_selected_display_size", lambda self: (1920, 1080))


def _region_ratio(region):
    return pixels_to_region_ratio(region, (1920, 1080))


def _write_config(path: Path) -> None:
    path.write_text(
        """
[translation]
provider = "openai_compatible"
base_url = "http://127.0.0.1:1234/v1"
model = "hy-mt1.5-7b"

[live]
region_ratio = [0.0005208333333333333, 0.001851851851851852, 0.0015625, 0.003703703703703704]
""",
        encoding="utf-8",
    )


def _controller_with_profile(tmp_path: Path) -> tuple[WorkbenchController, Path]:
    QApplication.instance() or QApplication([])
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    return WorkbenchController(config_path, probe_ocr_devices=False), config_path


def test_restart_restores_last_profile_and_its_settings_but_starts_on_home(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    second = create_game_profile(config_path, load_config(config_path), "second", display_name="ZZ last")
    save_profile_custom_prompt(second, "上次配置的提示词")
    save_profile_capture_settings(second, ProfileCaptureSettings(monitor_index=0, region_ratio=_region_ratio((30, 40, 900, 250))))
    controller.refreshProfiles()
    controller.selectProfile(controller.profileIds.index("second"))
    controller.setPage("OCR")
    controller.setTheme("dark")
    controller.setSkin(SKIN_DOHNA)
    controller.setHotkey("Ctrl+Shift+F9")
    controller.setHotkeyBehavior(HOTKEY_BEHAVIOR_TOGGLE_SHOW)
    assert load_gui_preferences(config_path).last_profile_id == "second"

    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.profileIds[restored.currentProfileIndex] == "second"
    assert restored.customPrompt == "上次配置的提示词"
    assert (restored.captureLeft, restored.captureTop, restored.captureWidth, restored.captureHeight) == (30, 40, 900, 250)
    assert restored.currentPage == "HOME"


def test_missing_last_profile_falls_back_and_updates_preference(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    save_gui_preferences(config_path, GuiPreferences(last_profile_id="missing"))
    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.profileIds[restored.currentProfileIndex] == "game"
    assert load_gui_preferences(config_path).last_profile_id == "game"


def test_create_profile_is_remembered_on_restart(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    controller.createProfile("ZZ 新配置")
    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.currentProfileName == "ZZ 新配置"


def test_delete_selected_profile_selects_survivor_then_clears_empty_state(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    second = create_game_profile(config_path, load_config(config_path), "second")
    controller.refreshProfiles()
    controller.selectProfile(controller.profileIds.index("second"))
    controller.deleteProfile("second")
    assert not second.directory.exists()
    assert controller.profileIds == ["game"]
    assert load_gui_preferences(config_path).last_profile_id == "game"
    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.currentProfileName == "测试游戏"

    controller.setCustomPrompt("待删除草稿")
    controller.deleteProfile("game")
    assert controller.profileIds == []
    assert controller.currentProfileIndex == -1
    assert controller.hasProfile is False
    assert controller.canStart is False
    assert controller.customPrompt == ""
    assert load_gui_preferences(config_path).last_profile_id == ""
    assert WorkbenchController(config_path, probe_ocr_devices=False).hasProfile is False


@pytest.mark.parametrize("stopping", [False, True])
def test_delete_profile_is_blocked_while_running_or_stopping(tmp_path: Path, stopping: bool) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    controller._live_process = SimpleNamespace(poll=lambda: 0 if stopping else None)
    controller._live_stop_requested = stopping
    errors = []
    controller.errorRaised.connect(lambda title, detail: errors.append((title, detail)))
    controller.deleteProfile("game")
    assert (config_path.parent / "profiles/game/settings.toml").is_file()
    assert controller.hasProfile is True
    assert "请先停止翻译" in errors[-1][1]


def test_delete_failure_keeps_selected_profile_and_preference(tmp_path: Path, monkeypatch) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    errors = []
    controller.errorRaised.connect(lambda title, detail: errors.append((title, detail)))
    def fail(*args):
        raise PermissionError("文件被占用")
    monkeypatch.setattr(controller_module, "delete_game_profile", fail)
    controller.deleteProfile("game")
    assert controller.profileIds == ["game"]
    assert controller.currentProfileName == "测试游戏"
    assert load_gui_preferences(config_path).last_profile_id == "game"
    assert "文件被占用" in errors[-1][1]


def test_partial_delete_failure_clears_invalid_state_and_reports_residual_files(tmp_path: Path, monkeypatch) -> None:
    from game_screen_translator import profiles as profiles_module
    controller, config_path = _controller_with_profile(tmp_path)
    controller.setCustomPrompt("不能保留的草稿")
    errors = []
    controller.errorRaised.connect(lambda title, detail: errors.append((title, detail)))
    def fail(holding):
        (holding / "game/profile.toml").unlink()
        (holding / "game/settings.toml").unlink()
        raise PermissionError("缓存被占用")
    monkeypatch.setattr(profiles_module.shutil, "rmtree", fail)
    controller.deleteProfile("game")
    assert controller.hasProfile is False
    assert controller.canStart is False
    assert controller.profileIds == []
    assert controller.customPrompt == ""
    assert controller._last_run_snapshot is None
    assert load_gui_preferences(config_path).last_profile_id == ""
    assert errors[-1][0] == "配置已移除，文件清理未完成"
    assert ".deleting-" in errors[-1][1]
    assert "缓存被占用" in errors[-1][1]
    assert WorkbenchController(config_path, probe_ocr_devices=False).hasProfile is False


def test_delete_success_refresh_failure_clears_old_state_and_keeps_error(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    second = create_game_profile(config_path, load_config(config_path), "second")
    controller.refreshProfiles()
    controller.setCustomPrompt("旧草稿")
    second.manifest_path.write_text('id = "wrong"\n', encoding="utf-8")
    errors = []
    controller.errorRaised.connect(lambda title, detail: errors.append((title, detail)))
    controller.deleteProfile("game")
    assert not (config_path.parent / "profiles/game").exists()
    assert controller.hasProfile is False
    assert controller.canStart is False
    assert controller.profileIds == []
    assert controller.currentProfileIndex == -1
    assert controller.customPrompt == ""
    assert controller._last_run_snapshot is None
    assert load_gui_preferences(config_path).last_profile_id == ""
    assert errors[-1][0] == "无法读取配置"
    assert errors[-1][1] in controller.statusText


def test_delete_stale_confirmation_cannot_delete_another_profile(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    second = create_game_profile(config_path, load_config(config_path), "second")
    controller.refreshProfiles()
    controller.selectProfile(controller.profileIds.index("second"))
    controller.deleteProfile("game")
    assert second.directory.is_dir()
    assert (config_path.parent / "profiles/game").is_dir()
    assert load_gui_preferences(config_path).last_profile_id == "second"


def test_failed_profile_load_does_not_replace_remembered_selection(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    second = create_game_profile(config_path, load_config(config_path), "second")
    controller.refreshProfiles()
    second.manifest_path.write_text('id = "wrong"\n', encoding="utf-8")
    controller.selectProfile(controller.profileIds.index("second"))
    assert controller.currentProfileName == "测试游戏"
    assert load_gui_preferences(config_path).last_profile_id == "game"


def test_profile_preference_save_failure_is_reported_without_losing_settings(tmp_path: Path, monkeypatch) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    create_game_profile(config_path, load_config(config_path), "second")
    controller.refreshProfiles()
    errors = []
    controller.errorRaised.connect(lambda title, detail: errors.append((title, detail)))
    def fail(*args):
        raise OSError("磁盘已满")
    monkeypatch.setattr(controller_module, "save_gui_preferences", fail)
    controller.selectProfile(controller.profileIds.index("second"))
    assert controller.profileIds[controller.currentProfileIndex] == "second"
    assert load_gui_preferences(config_path).last_profile_id == "game"
    assert errors == [("保存上次使用的配置失败", "磁盘已满")]


def test_controller_projects_real_profile_data_and_truthful_telemetry_empty_state(
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    config = load_config(config_path)
    profile = create_game_profile(
        config_path,
        config,
        "game",
        display_name="测试游戏",
    )
    save_profile_capture_settings(
        profile,
        ProfileCaptureSettings(monitor_index=0, region_ratio=_region_ratio((100, 200, 800, 300))),
    )
    save_profile_glossary(profile, (GlossaryEntry("仕事", "委托"),))
    profile.cache.set_manual_correction(
        "待て。",
        "等等。",
        source_language=config.ocr.language,
        target_language=config.translation.target_language,
    )

    controller = WorkbenchController(config_path, probe_ocr_devices=False)

    assert controller.profileIds == ["game"]
    assert controller.currentProfileName == "测试游戏"
    assert controller.captureLeft == 100
    assert controller.captureTop == 200
    assert controller.captureWidth == 800
    assert controller.captureHeight == 300
    assert controller.glossaryEntries == [{"source": "仕事", "target": "委托"}]
    assert controller.correctionEntries == [{"source": "待て。", "target": "等等。"}]
    assert controller.manualCorrections == 1
    assert controller.telemetryAvailable is False
    assert "未向设置工作台提供结构化遥测" in controller.telemetryUnavailableText
    assert controller.lastRunAvailable is False
    assert "尚无上次正常且有效运行结果" in controller.lastRunStatus
    assert "测试游戏" in controller.infoText

    controller.shutdown()


def test_controller_persists_windows_startup_and_hotkey_preferences(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    startup_calls: list[tuple[Path, bool]] = []
    monkeypatch.setattr(
        controller_module,
        "set_startup_enabled",
        lambda root, enabled: startup_calls.append((root, enabled)),
    )
    monkeypatch.setattr(controller_module, "startup_entry", lambda: None)

    controller.setHotkeyBehavior(HOTKEY_BEHAVIOR_TOGGLE_SHOW)

    def assert_saved_behavior() -> None:
        assert load_gui_preferences(config_path).hotkey_behavior == (
            HOTKEY_BEHAVIOR_TOGGLE_SHOW
        )

    assert_saved_behavior()
    controller.setTheme(THEME_DARK)
    assert_saved_behavior()
    controller.setSkin(SKIN_DOHNA)
    assert_saved_behavior()
    controller.setStartWithWindows(True)
    assert_saved_behavior()
    controller.setHotkey("Shift+Ctrl+T")
    assert_saved_behavior()

    preferences = load_gui_preferences(config_path)
    assert startup_calls == [(tmp_path, True)]
    assert controller.themePreference == THEME_DARK
    assert controller.skinPreference == SKIN_DOHNA
    assert controller.startWithWindows is True
    assert controller.hotkeyPreference == "Ctrl+Shift+T"
    assert controller.hotkeyBehaviorPreference == HOTKEY_BEHAVIOR_TOGGLE_SHOW
    assert preferences.start_with_windows is True
    assert preferences.hotkey == "Ctrl+Shift+T"
    assert preferences.hotkey_behavior == HOTKEY_BEHAVIOR_TOGGLE_SHOW

    reloaded = WorkbenchController(config_path, probe_ocr_devices=False)
    assert reloaded.hotkeyBehaviorPreference == HOTKEY_BEHAVIOR_TOGGLE_SHOW
    reloaded.shutdown()
    controller.shutdown()


def test_controller_keeps_previous_hotkey_when_new_registration_conflicts(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    errors: list[tuple[str, str]] = []
    notices: list[str] = []
    controller.errorRaised.connect(
        lambda title, message: errors.append((title, message)),
    )
    controller.noticeRaised.connect(notices.append)

    def reject_hotkey(_value: str) -> None:
        raise controller_module.GuiRuntimeError("快捷键已被其他程序占用")

    controller.set_hotkey_registrar(reject_hotkey)
    controller.setHotkey("Ctrl+Alt+G")

    assert controller.hotkeyPreference == "Ctrl+Alt+T"
    assert load_gui_preferences(config_path).hotkey == "Ctrl+Alt+T"
    assert errors == [("保存全局快捷键失败", "快捷键已被其他程序占用")]
    assert notices == []
    controller.shutdown()


def test_controller_restores_startup_entry_when_preferences_save_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    startup_calls: list[tuple[Path, bool]] = []
    startup_state = {"value": "old command"}

    def read_startup_entry() -> str:
        return startup_state["value"]

    def set_startup_entry(root: Path, enabled: bool) -> None:
        startup_calls.append((root, enabled))
        startup_state["value"] = "new command"

    monkeypatch.setattr(controller_module, "startup_entry", read_startup_entry)
    monkeypatch.setattr(
        controller_module,
        "set_startup_enabled",
        set_startup_entry,
    )
    monkeypatch.setattr(
        controller_module,
        "restore_startup_entry",
        lambda value: startup_state.__setitem__("value", value),
    )
    monkeypatch.setattr(
        controller_module,
        "save_gui_preferences",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk full")),
    )
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(
        lambda title, message: errors.append((title, message)),
    )

    controller.setStartWithWindows(True)

    assert startup_calls == [(tmp_path, True)]
    assert startup_state["value"] == "old command"
    assert controller.startWithWindows is False
    assert errors == [("保存开机启动设置失败", "disk full")]
    controller.shutdown()


@pytest.mark.skipif(sys.platform != "win32", reason="requires the Windows registry")
@pytest.mark.parametrize(
    "previous_entry", (None, "previous startup command"), ids=("absent", "existing"),
)
def test_controller_startup_settings_transaction_uses_real_winreg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    previous_entry: str | None,
) -> None:
    import winreg

    registry_path = rf"Software\RefraTranslator Startup Test {uuid4().hex}"
    monkeypatch.setattr(runtime, "STARTUP_REGISTRY_PATH", registry_path)
    try:
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, registry_path, 0, winreg.KEY_SET_VALUE)
    except PermissionError as error:
        pytest.skip(f"cannot create an isolated Windows test registry key: {error}")

    controller = None
    try:
        with key:
            if previous_entry is not None:
                winreg.SetValueEx(key, runtime.STARTUP_VALUE_NAME, 0, winreg.REG_SZ, previous_entry)
        controller, config_path = _controller_with_profile(tmp_path)
        errors: list[tuple[str, str]] = []
        controller.errorRaised.connect(lambda title, message: errors.append((title, message)))

        def fail_to_save(*_args, **_kwargs) -> None:
            raise OSError("disk full")

        with monkeypatch.context() as broken_save:
            broken_save.setattr(controller_module, "save_gui_preferences", fail_to_save)
            controller.setStartWithWindows(True)

        assert errors == [("保存开机启动设置失败", "disk full")]
        assert runtime.startup_entry() == previous_entry
        assert controller.startWithWindows is False
        assert load_gui_preferences(config_path).start_with_windows is False

        controller.setStartWithWindows(True)
        assert controller.startWithWindows is True
        assert load_gui_preferences(config_path).start_with_windows is True
        assert runtime.startup_entry() == runtime.startup_command(tmp_path)

        controller.setStartWithWindows(False)
        assert runtime.set_startup_enabled(tmp_path, False) is None
        assert controller.startWithWindows is False
        assert load_gui_preferences(config_path).start_with_windows is False
        assert runtime.startup_entry() is None

        # A real read-only Windows handle forces WinReg to raise a write error.
        with monkeypatch.context() as denied_write:
            denied_write.setattr(
                winreg,
                "CreateKeyEx",
                lambda hive, path, _reserved, _access: winreg.OpenKey(hive, path),
            )
            controller.setStartWithWindows(True)

        assert len(errors) == 2
        assert errors[-1][0] == "保存开机启动设置失败"
        assert errors[-1][1].startswith("开启开机启动失败：")
        assert controller.startWithWindows is False
        assert load_gui_preferences(config_path).start_with_windows is False
        assert runtime.startup_entry() is None
    finally:
        try:
            if controller is not None:
                controller.shutdown()
        finally:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, registry_path)


def test_controller_reads_shared_finished_latency_log_on_refresh_and_profile_switch(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    try:
        assert controller.latencyDiagnostics["available"] is False
        assert controller.lastRunAvailable is False
        stats = LiveLatencyStats()
        stats.record_ocr(0.25)
        stats.record_translation(
            stability_seconds=0.1, queue_seconds=0.02,
            llm_seconds=1.2, total_seconds=1.8, batch_size=2,
        )
        log_path = tmp_path / "output" / "live.log"
        log_path.parent.mkdir(exist_ok=True)
        log_path.write_text(
            "延迟统计：" + stats.render().replace("\n", "；"), encoding="utf-8"
        )
        notifications = []
        controller.stateChanged.connect(lambda: notifications.append(True))
        controller.refreshStats()
        first = controller.latencyDiagnostics
        assert notifications
        assert "最近总延迟：1.80s" in first["summary"]
        assert "所有 Profile 共用" in first["scope"]
        create_game_profile(config_path, load_config(config_path), "second", display_name="另一游戏")
        controller.refreshProfiles()
        controller.selectProfile(controller.profileIds.index("second"))
        assert controller.latencyDiagnostics == first
        assert "另一游戏" not in str(controller.latencyDiagnostics)
        log_path.write_text("[RefraTranslator Live] ready\n", encoding="utf-8")
        controller.refreshStats()
        assert controller.latencyDiagnostics["available"] is False
        assert controller.lastRunAvailable is False
    finally:
        controller.shutdown()


def test_region_save_reload_and_resolution_changes_keep_original_ratios(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    current_size = [1920, 1080]
    monkeypatch.setattr(WorkbenchController, "_selected_display_size", lambda self: tuple(current_size))
    controller, config_path = _controller_with_profile(tmp_path)
    controller.acceptRegionSelection(192, 756, 1536, 270)
    profile = load_game_profile(config_path, load_config(config_path), "game")
    assert profile.capture_settings.region_ratio == (0.1, 0.7, 0.8, 0.25)
    assert "region_ratio = [0.1, 0.7, 0.8, 0.25]" in profile.settings_path.read_text(encoding="utf-8")

    current_size[:] = [3840, 2160]
    controller._display_geometry_changed()
    assert (controller.captureLeft, controller.captureTop, controller.captureWidth, controller.captureHeight) == (
        384, 1512, 3072, 540,
    )
    assert controller.settingsDirty is False
    assert controller.saveCapture() is True

    # Viewing, saving and reopening on a different resolution must not round
    # the saved fractions through the displayed pixel fields.
    current_size[:] = [1365, 767]
    controller._display_geometry_changed()
    assert controller.saveCapture() is True
    reloaded = WorkbenchController(config_path, probe_ocr_devices=False)
    assert reloaded._live_candidate().region_ratio == (0.1, 0.7, 0.8, 0.25)
    current_size[:] = [1920, 1080]
    reloaded._display_geometry_changed()
    assert (reloaded.captureLeft, reloaded.captureTop, reloaded.captureWidth, reloaded.captureHeight) == (
        192, 756, 1536, 270,
    )
    controller.shutdown()
    reloaded.shutdown()


def test_switching_monitors_keeps_the_region_proportions(tmp_path: Path, monkeypatch) -> None:
    controller, _ = _controller_with_profile(tmp_path)
    controller._monitor_values = [0, 1]
    monkeypatch.setattr(controller, "_selected_display_size", lambda: [(1920, 1080), (3840, 2160)][controller.monitorIndex])
    controller.acceptRegionSelection(192, 756, 1536, 270)
    controller.setMonitorIndex(1)
    assert (controller.captureLeft, controller.captureTop, controller.captureWidth, controller.captureHeight) == (
        384, 1512, 3072, 540,
    )
    assert controller._live_candidate().region_ratio == (0.1, 0.7, 0.8, 0.25)
    controller.shutdown()


def test_invalid_selection_does_not_save_the_previous_region(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    profile = load_game_profile(config_path, load_config(config_path), "game")
    before = profile.settings_path.read_bytes()
    errors = []
    controller.errorRaised.connect(lambda *args: errors.append(args))
    controller.acceptRegionSelection(1900, 1000, 200, 200)
    assert errors[-1][0] == "捕获区域无效"
    assert profile.settings_path.read_bytes() == before
    controller.shutdown()


def test_controller_exposes_selected_display_size_in_capture_pixels(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)

    screen = SimpleNamespace(
        geometry=lambda: SimpleNamespace(width=lambda: 1707, height=lambda: 960),
        devicePixelRatio=lambda: 1.5,
    )
    application = SimpleNamespace(screens=lambda: [screen])
    monkeypatch.setattr(
        controller_module,
        "QApplication",
        SimpleNamespace(instance=lambda: application),
    )

    assert controller.captureDisplayWidth == 2560
    assert controller.captureDisplayHeight == 1440
    assert controller._selected_display_long_side() == 2560
    controller.shutdown()


def test_controller_monitor_label_uses_capture_pixel_size(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)

    screen = SimpleNamespace(
        name=lambda: "DISPLAY1",
        geometry=lambda: SimpleNamespace(width=lambda: 2048, height=lambda: 1152),
        devicePixelRatio=lambda: 1.25,
    )
    unnamed_screen = SimpleNamespace(
        name=lambda: "",
        geometry=lambda: SimpleNamespace(width=lambda: 1920, height=lambda: 1080),
        devicePixelRatio=lambda: 1,
    )
    application = SimpleNamespace(screens=lambda: [screen, unnamed_screen])
    monkeypatch.setattr(
        controller_module,
        "QApplication",
        SimpleNamespace(instance=lambda: application),
    )

    controller._refresh_monitors()

    assert controller.monitorNames == ["0: DISPLAY1 · 2560×1440 · 1.25x", "1:  · 1920×1080 · 1x"]
    assert controller.monitorDisplayNames == ["显示器 1 · DISPLAY1 · 2560×1440 · 1.25x", "显示器 2 · 1920×1080"]
    controller.shutdown()


def test_controller_loads_last_run_snapshot_and_reloads_on_profile_switch(
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    config = load_config(config_path)
    first = create_game_profile(config_path, config, "first", display_name="第一组")
    create_game_profile(config_path, config, "second", display_name="第二组")
    save_snapshot(
        first.directory,
        new_snapshot(
            (SnapshotEntry("a", 1, "第一条", "First", 0.9, (1, 2, 30, 40)),),
            (CacheHit("第一条", 2),),
            ocr_peak_seconds=0.2,
            llm_peak_seconds=1.2,
            canvas_size=(100, 80),
        ),
    )

    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    assert controller.lastRunAvailable is True
    assert controller.lastRunTranslationResults[0]["translatedText"] == "First"
    assert controller.lastRunCacheHits == [{"sourceText": "第一条", "hits": 2}]
    assert controller.lastRunOcrPeakText == "200 ms"
    assert controller.lastRunLlmPeakText == "1.20 s"
    assert controller.lastRunCanvasWidth == 100
    assert controller.lastRunCanvasHeight == 80

    second_index = controller.profileIds.index("second")
    controller.selectProfile(second_index)
    assert controller.lastRunAvailable is False
    assert controller.lastRunOcrResults == []
    controller.shutdown()


def test_controller_reloads_snapshot_when_live_process_finishes(
    tmp_path: Path,
) -> None:
    controller, _ = _controller_with_profile(tmp_path)

    class _FinishedProcess:
        def poll(self) -> int:
            return 0

    save_snapshot(
        controller._profile.directory,
        new_snapshot(
            (SnapshotEntry("a", 1, "结束后原文", "结束后译文", 1.0, (0, 0, 20, 20)),),
            (),
            ocr_peak_seconds=0.1,
            llm_peak_seconds=None,
        ),
    )
    controller._live_process = _FinishedProcess()
    controller._live_stop_requested = True
    controller._check_live_process()

    assert controller.lastRunAvailable is True
    assert controller.lastRunOcrResults[0]["sourceText"] == "结束后原文"
    controller.shutdown()


def test_overlay_screen_results_use_the_historical_capture_origin_and_clip_to_that_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _ = _controller_with_profile(tmp_path)
    monkeypatch.setattr(controller, "_display_size", lambda _index: (2560, 1440))
    assert controller.setCaptureRegion(650, 700, 800, 300)
    assert controller.saveCapture()
    entries = (
        SnapshotEntry("a", 4, "原文", "译文", 0.9, (10, 20, 110, 60)),
        SnapshotEntry("b", 1, "贴边", "边缘", 0.8, (760, 280, 900, 330)),
        SnapshotEntry("c", 2, "画布外", "画布外", 0.9, (800, 290, 900, 310)),
    )
    save_snapshot(controller._profile.directory, new_snapshot(
        entries, (), ocr_peak_seconds=None, llm_peak_seconds=None,
        canvas_size=(800, 300),
        capture_geometry=SnapshotCaptureGeometry((1920, 1200), (100, 200, 900, 500)),
    ))
    controller._reload_last_run_snapshot()

    assert (controller.lastRunOverlayScreenWidth, controller.lastRunOverlayScreenHeight) == (1920, 1200)
    assert controller.lastRunOverlayPlacementNote == ""
    raw = controller.lastRunOverlayResults
    projected = controller.lastRunOverlayScreenResults
    assert len(raw) == 3 and len(projected) == 2
    coordinates = ("left", "top", "right", "bottom")
    assert [raw[0][axis] for axis in coordinates] == [10, 20, 110, 60]
    assert [projected[0][axis] for axis in coordinates] == pytest.approx([
        110 / 1920, 220 / 1200, 210 / 1920, 260 / 1200,
    ])
    assert [projected[1][axis] for axis in coordinates] == pytest.approx([
        860 / 1920, 480 / 1200, 900 / 1920, 500 / 1200,
    ])
    assert {key: value for key, value in projected[0].items() if key not in coordinates} == {
        key: value for key, value in raw[0].items() if key not in coordinates
    }
    controller.shutdown()


@pytest.mark.parametrize("canvas", [(1920, 1080), (800, 300), (640, 480), None])
def test_legacy_overlay_screen_results_require_matching_saved_geometry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, canvas,
) -> None:
    controller, _ = _controller_with_profile(tmp_path)
    monkeypatch.setattr(controller, "_display_size", lambda _index: (1920, 1080))
    assert controller.setCaptureRegion(100, 200, 800, 300)
    assert controller.saveCapture()
    # Unsaved edits must not provide or displace the legacy estimate.
    assert controller.setCaptureRegion(300, 400, 800, 300)
    save_snapshot(controller._profile.directory, new_snapshot(
        (SnapshotEntry("a", 1, "原文", "译文", 0.9, (10, 20, 110, 60)),),
        (), ocr_peak_seconds=None, llm_peak_seconds=None, canvas_size=canvas,
    ))
    controller._reload_last_run_snapshot()

    results = controller.lastRunOverlayScreenResults
    note = controller.lastRunOverlayPlacementNote
    if canvas == (1920, 1080):
        assert results[0]["left"] == pytest.approx(10 / 1920)
        assert results[0]["top"] == pytest.approx(20 / 1080)
        assert note == "旧记录按当前显示器尺寸推算。"
    elif canvas == (800, 300):
        assert results[0]["left"] == pytest.approx(110 / 1920)
        assert results[0]["top"] == pytest.approx(220 / 1080)
        assert "已保存的捕获范围推算" in note
    else:
        assert results == [] and controller.lastRunOverlayScreenWidth == 0
        assert "无法确定" in note
    assert controller.lastRunOverlayResults[0]["translatedText"] == "译文"
    controller.shutdown()


@pytest.mark.parametrize(
    ("created_at", "convert_to_local"),
    (
        ("2026-02-03T04:05:06+00:00", True),
        ("2026-02-03T04:05:06+05:30", True),
        ("2026-02-03T04:05:06Z", True),
        ("legacy-run-time", False),
    ),
)
def test_controller_formats_snapshot_time_for_local_display_and_keeps_invalid_text(
    tmp_path: Path,
    created_at: str,
    convert_to_local: bool,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    profile = controller._profile
    assert profile is not None
    snapshot = new_snapshot(
        (SnapshotEntry("a", 1, "原文", "译文", 0.9, (1, 2, 30, 40)),),
        (),
        ocr_peak_seconds=0.2,
        llm_peak_seconds=1.2,
    )
    save_snapshot(profile.directory, replace(snapshot, created_at=created_at))
    controller._reload_last_run_snapshot()

    if convert_to_local:
        expected_time = datetime.fromisoformat(created_at).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        assert "T" not in expected_time
        assert "+05:30" not in expected_time
    else:
        expected_time = created_at
    assert controller.lastRunStatus == f"上次运行：{expected_time}"
    controller.shutdown()


@pytest.mark.parametrize(
    ("exit_code", "force_stop", "expected_run_state", "expected_status"),
    (
        (0, False, "已停止", "实时翻译已关闭"),
        (7, False, "异常退出", "实时翻译进程异常退出"),
        (1, True, "已强制停止", "已强制停止，保留上次快照。"),
    ),
)
def test_live_exit_refreshes_profile_cache_stats_without_replacing_exit_notice(
    tmp_path: Path,
    exit_code: int,
    force_stop: bool,
    expected_run_state: str,
    expected_status: str,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    profile = controller._profile
    assert profile is not None
    save_snapshot(
        profile.directory,
        new_snapshot(
            (SnapshotEntry("old", 1, "上次原文", "上次译文", 0.9, (0, 0, 20, 20)),),
            (),
            ocr_peak_seconds=0.1,
            llm_peak_seconds=None,
        ),
    )
    controller._reload_last_run_snapshot()
    previous_snapshot = controller._last_run_snapshot
    assert (
        controller.automaticEntries,
        controller.automaticHits,
        controller.manualCorrections,
        controller.manualHits,
    ) == (0, 0, 0, 0)

    # A second SQLite cache object stands in for the live translation process.
    live_cache = TranslationCache(profile.cache.database_path)
    environment = CacheEnvironment(
        profile_id=profile.profile_id,
        source_language=controller._config.ocr.language,
        target_language=controller._config.translation.target_language,
        model=controller._config.translation.model,
        prompt_version="test-prompt-v1",
        glossary_revision=profile.glossary_revision,
    )
    live_cache.store_automatic("自动缓存原文", "自动缓存译文", environment, ())
    live_cache.lookup("自动缓存原文", environment, ())
    live_cache.set_manual_correction(
        "人工修订原文",
        "人工修订译文",
        source_language=environment.source_language,
        target_language=environment.target_language,
    )
    live_cache.lookup("人工修订原文", environment, ())

    notices: list[str] = []
    errors: list[tuple[str, str]] = []
    state_stats: list[tuple[int, int, int, int]] = []
    terminal_stats: list[tuple[int, int, int, int]] = []

    def current_stats() -> tuple[int, int, int, int]:
        return (
            controller.automaticEntries,
            controller.automaticHits,
            controller.manualCorrections,
            controller.manualHits,
        )

    controller.noticeRaised.connect(notices.append)
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))
    controller.stateChanged.connect(lambda: state_stats.append(current_stats()))
    controller.liveFinished.connect(lambda: terminal_stats.append(current_stats()))
    controller.liveFailed.connect(lambda: terminal_stats.append(current_stats()))
    controller._live_process = SimpleNamespace(poll=lambda: exit_code)
    controller._live_force_stop_requested = force_stop
    if exit_code != 0 and not force_stop:
        controller._live_log_path.parent.mkdir(parents=True, exist_ok=True)
        controller._live_log_path.write_text("test live exit", encoding="utf-8")
    if exit_code == 0:
        save_snapshot(
            profile.directory,
            new_snapshot(
                (SnapshotEntry("new", 1, "本次原文", "本次译文", 0.9, (0, 0, 20, 20)),),
                (),
                ocr_peak_seconds=0.2,
                llm_peak_seconds=None,
            ),
        )

    controller._check_live_process()

    assert (
        controller.automaticEntries,
        controller.automaticHits,
        controller.manualCorrections,
        controller.manualHits,
    ) == (1, 1, 1, 1)
    assert controller.runState == expected_run_state
    assert expected_status in controller.statusText
    assert notices == []
    assert (1, 1, 1, 1) in state_stats
    assert terminal_stats == [(1, 1, 1, 1)]
    if exit_code == 0:
        assert controller.lastRunOcrResults[0]["sourceText"] == "本次原文"
    elif force_stop:
        assert controller._last_run_snapshot is previous_snapshot
    if exit_code != 0 and not force_stop:
        assert errors and errors[0][0] == "实时翻译进程异常退出"
    controller.shutdown()


def test_select_profile_reloads_owned_state_and_saves_only_selected_profile(
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    config = load_config(config_path)
    game = create_game_profile(
        config_path,
        config,
        "game",
        display_name="游戏配置",
    )
    web = create_game_profile(
        config_path,
        config,
        "web",
        display_name="网页配置",
    )
    save_profile_custom_prompt(game, "保持游戏角色口吻。")
    save_profile_custom_prompt(web, "保持技术文档术语。")
    save_profile_capture_settings(
        game,
        ProfileCaptureSettings(monitor_index=0, region_ratio=_region_ratio((10, 20, 800, 300))),
    )
    save_profile_capture_settings(
        web,
        ProfileCaptureSettings(monitor_index=0, region_ratio=_region_ratio((30, 40, 900, 320))),
    )
    save_profile_runtime_settings(
        game,
        replace(
            config,
            translation=replace(config.translation, model="game-model"),
            ocr=replace(config.ocr, device="gpu:0"),
            preview=replace(config.preview, overlay_opacity=0.0),
            live=replace(config.live, change_poll_fps=8, debug_border=True),
        ),
    )
    save_profile_runtime_settings(
        web,
        replace(
            config,
            translation=replace(config.translation, model="web-model"),
            ocr=replace(config.ocr, device="gpu:1"),
            preview=replace(config.preview, overlay_opacity=0.7),
            live=replace(config.live, change_poll_fps=12, debug_border=False),
        ),
    )

    machine_config_bytes = config_path.read_bytes()
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.selectProfile(controller.profileIds.index("game"))
    assert controller.customPrompt == "保持游戏角色口吻。"
    assert controller.model == "game-model"
    assert controller.ocrDevice == "gpu:0"
    assert controller.overlayOpacity == 0.0
    assert controller.changePollFps == 8
    assert controller.debugEnabled is True
    assert (
        controller.captureLeft,
        controller.captureTop,
        controller.captureWidth,
        controller.captureHeight,
    ) == (10, 20, 800, 300)

    revision = controller.profileRevision
    controller.selectProfile(controller.profileIds.index("web"))
    assert controller.profileRevision > revision
    assert controller.customPrompt == "保持技术文档术语。"
    assert controller.model == "web-model"
    assert controller.ocrDevice == "gpu:1"
    assert controller.overlayOpacity == 0.7
    assert controller.changePollFps == 12
    assert controller.debugEnabled is False
    assert (
        controller.captureLeft,
        controller.captureTop,
        controller.captureWidth,
        controller.captureHeight,
    ) == (30, 40, 900, 320)

    controller.setCustomPrompt("改为简洁书面语。")
    assert controller.saveCustomPrompt() is True
    assert load_game_profile(config_path, load_config(config_path), "web").custom_prompt == (
        "改为简洁书面语。"
    )
    assert load_game_profile(config_path, load_config(config_path), "game").custom_prompt == (
        "保持游戏角色口吻。"
    )
    controller.selectProfile(controller.profileIds.index("game"))
    assert controller.debugEnabled is True
    assert controller.model == "game-model"
    assert config_path.read_bytes() == machine_config_bytes
    controller.shutdown()


def test_controller_preserves_runtime_prompt_and_capture_save_boundaries(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    machine_config_bytes = config_path.read_bytes()

    controller.setBaseUrl("https://example.test/v1")
    controller.setModel("real-model")
    controller.setCustomPrompt("保持角色口吻。")
    controller.setCaptureRegion(10, 20, 800, 300)
    controller.setDebugEnabled(True)
    assert controller.settingsDirty is True

    assert controller.saveRuntimeSettings() is True
    saved_config = load_config(config_path)
    saved_profile = load_game_profile(config_path, saved_config, "game")
    effective = apply_profile_runtime_settings(saved_config, saved_profile)
    assert saved_config.translation.base_url == "http://127.0.0.1:1234/v1"
    assert saved_config.translation.model == "hy-mt1.5-7b"
    assert effective.translation.base_url == "https://example.test/v1"
    assert effective.translation.model == "real-model"
    assert effective.live.debug_border is True
    assert saved_profile.custom_prompt == ""
    assert saved_profile.capture_settings.region_ratio == _region_ratio((1, 2, 3, 4))
    assert config_path.read_bytes() == machine_config_bytes
    assert saved_config.live.debug_border is False
    assert controller.settingsDirty is True

    assert controller.saveCustomPrompt() is True
    saved_profile = load_game_profile(config_path, load_config(config_path), "game")
    assert saved_profile.custom_prompt == "保持角色口吻。"
    assert saved_profile.capture_settings.region_ratio == _region_ratio((1, 2, 3, 4))
    assert config_path.read_bytes() == machine_config_bytes
    assert controller.settingsDirty is True

    assert controller.saveCapture() is True
    saved_profile = load_game_profile(config_path, load_config(config_path), "game")
    assert saved_profile.capture_settings.region_ratio == _region_ratio((10, 20, 800, 300))
    assert config_path.read_bytes() == machine_config_bytes
    assert controller.settingsDirty is False

    controller.shutdown()


def test_overlay_opacity_draft_round_trips_exactly_only_after_save(
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    config_path.write_text(
        config_path.read_text(encoding="utf-8")
        + "\n[preview]\noverlay_opacity = 0.375\n",
        encoding="utf-8",
    )
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)

    assert controller.overlayOpacity == 0.375
    assert controller.settingsDirty is False
    assert controller.saveRuntimeSettings() is True
    assert load_config(config_path).preview.overlay_opacity == 0.375

    controller.setOverlayOpacity(1.2)
    assert controller.overlayOpacity == 1.0
    controller.setOverlayOpacity(-0.2)
    assert controller.overlayOpacity == 0.0
    controller.setOverlayOpacity(0.37000000000000005)

    assert controller.overlayOpacity == 0.37
    assert controller.blurMode == "dark_blur"
    assert controller.settingsDirty is True
    assert load_config(config_path).preview.overlay_opacity == 0.375

    assert controller.saveRuntimeSettings() is True
    machine = load_config(config_path)
    saved_profile = load_game_profile(config_path, machine, "game")
    assert machine.preview.overlay_opacity == 0.375
    assert apply_profile_runtime_settings(
        machine,
        saved_profile,
    ).preview.overlay_opacity == 0.37
    controller.shutdown()

    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.overlayOpacity == 0.37
    assert restored.blurMode == "dark_blur"
    restored.setOverlayOpacity(0.0)
    assert restored.overlayOpacity == 0.0
    assert restored.blurMode == "blur_only"
    restored.shutdown()


def test_overlay_text_style_is_saved_per_profile_and_restored_on_restart(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    machine = load_config(config_path)
    create_game_profile(config_path, machine, "other", display_name="另一个游戏")
    controller.refreshProfiles()
    initial = load_game_profile(config_path, machine, "game").runtime_settings.preview
    missing = tmp_path / "缺失.ttf"
    corrupt = tmp_path / "损坏.otf"
    corrupt.write_text("invalid font", encoding="utf-8")

    for rejected in (QUrl("https://example.invalid/font.ttf"), QUrl.fromLocalFile(str(corrupt))):
        controller.setOverlayFontFile(rejected)
        assert controller.overlayFontPath == ""
        assert not controller.settingsDirty

    controller.setOverlayTextColor(QColor("#16dca2"))
    controller.setOverlayOutlineColor(QColor("#c6ea2266"))
    controller.setOverlayOutlineEnabled(False)
    assert controller.settingsDirty
    assert load_game_profile(config_path, machine, "game").runtime_settings.preview == initial
    assert controller.saveAll()

    game = load_game_profile(config_path, machine, "game")
    assert game.runtime_settings.preview == replace(
        initial, text_color="#ff16dca2", outline_color="#c6ea2266", outline_enabled=False
    )
    assert load_game_profile(config_path, machine, "other").runtime_settings.preview == initial
    saved_config = apply_profile_runtime_settings(machine, game)
    save_profile_runtime_settings(
        game, replace(saved_config, preview=replace(saved_config.preview, font_path=str(missing)))
    )
    assert "inline_font_path" not in game.settings_path.read_text(encoding="utf-8")
    default_font = controller.overlayFont
    controller.shutdown()

    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.overlayTextColor == QColor("#16dca2")
    assert restored.overlayOutlineColor == QColor("#c6ea2266")
    assert not restored.overlayOutlineEnabled
    assert restored.overlayFontPath == str(missing)
    assert "已使用默认字体" in restored.overlayFontLabel
    assert restored.overlayFont == default_font
    assert not restored.settingsDirty
    restored.resetOverlayFont()
    assert restored.settingsDirty
    assert restored.saveAll()
    reset_preview = load_game_profile(config_path, machine, "game").runtime_settings.preview
    assert reset_preview.font_path == str(missing)
    assert reset_preview.inline_font_path == ""
    assert restored.overlayFontPath == ""
    restored.shutdown()


def test_controller_round_trips_complete_runtime_settings_and_preserves_external_api(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    controller._set_ocr_device_choices(
        (
            ("gpu:0", "GPU 0 · NVIDIA RTX 4070"),
            ("gpu:1", "GPU 1 · NVIDIA RTX 4090"),
        ),
        None,
    )
    monkeypatch.setattr(controller, "_selected_display_long_side", lambda: 2560)

    controller.setBaseUrl("https://external.test/v1")
    controller.setApiKey("external-secret")
    controller.setModel("external-model")
    controller.setMaxConcurrency(6)
    controller.setBackend("builtin")
    controller.setBuiltinModel("Hy-MT2-7B-Q4_K_M.gguf")
    controller.setBuiltinCudaDevice("gpu:1")
    controller.setBuiltinParallel(4)
    controller.setBuiltinKvCacheType("q8_0")
    controller.setOcrDevice("gpu:1")
    controller.setOcrFilterEnabled(False)
    controller.setDetectionQualityIndex(2)
    controller.setOcrMergeEnabled(True)
    controller.setBlurMode("blur_only")
    controller.setBrowserOverlayEnabled(True)
    controller.setDynamicRoiEnabled(True)
    controller.setChangePollFps(10)
    controller.setRoiResponseTargetMs(700)
    controller.setClearAfterMs(750)
    controller.setSubtitleRecheckPercent(27)
    controller.setSettleRescanMs(800)
    controller.setIdleRescanMs(4000)
    controller.setOcrCooldownMs(125)

    assert controller.saveRuntimeSettings() is True
    machine = load_config(config_path)
    saved_profile = load_game_profile(config_path, machine, "game")
    saved = apply_profile_runtime_settings(machine, saved_profile)
    assert machine.translation.backend == "external"
    assert machine.ocr.device == "gpu:0"
    assert saved.translation.backend == "builtin"
    assert saved.translation.builtin_model == "Hy-MT2-7B-Q4_K_M.gguf"
    assert saved.translation.builtin_cuda_device == "gpu:1"
    assert saved.translation.builtin_parallel == 4
    assert saved.translation.builtin_total_context == 8192
    assert saved.translation.builtin_max_output_tokens == 512
    assert saved.translation.builtin_kv_cache_type == "q8_0"
    assert saved.translation.builtin_temperature == 0.2
    assert saved.translation.base_url == "https://external.test/v1"
    assert saved.translation.api_key == "external-secret"
    assert saved.translation.model == "external-model"
    assert saved.translation.max_concurrency == 6
    assert saved.ocr.device == "gpu:1"
    assert saved.ocr.detection_max_side == 1920
    assert saved.ocr.text_filter_enabled is False
    assert saved.ocr.text_merge_enabled is True
    assert saved.preview.overlay_opacity == 0.0
    assert saved.recording.browser_overlay_enabled is True
    assert saved.recording.browser_overlay_port == 47831
    assert saved.live.dynamic_roi_enabled is True
    assert saved.live.change_poll_fps == 10
    assert saved.live.capture_fps == 20
    assert saved.live.dynamic_roi_response_target_ms == 700
    assert saved.live.clear_after_ms == 750
    assert saved.live.subtitle_recheck_percent == 27
    assert saved.live.settle_rescan_ms == 800
    assert saved.live.idle_rescan_ms == 4000
    assert saved.live.ocr_cooldown_ms == 125

    controller.shutdown()
    monkeypatch.setattr(
        WorkbenchController,
        "_selected_display_long_side",
        lambda _self: 2560,
    )
    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.backend == "builtin"
    assert restored.builtinModel == "Hy-MT2-7B-Q4_K_M.gguf"
    assert restored.builtinCudaDevice == "gpu:1"
    assert restored.builtinParallel == 4
    assert restored.builtinKvCacheType == "q8_0"
    assert restored.baseUrl == "https://external.test/v1"
    assert restored.model == "external-model"
    assert restored.apiKeyConfigured is True
    assert restored.maxConcurrency == 6
    assert restored.ocrDevice == "gpu:1"
    assert restored.detectionQualityIndex == 2
    assert restored.ocrFilterEnabled is False
    assert restored.ocrMergeEnabled is True
    assert restored.blurMode == "blur_only"
    assert restored.browserOverlayEnabled is True
    assert restored.dynamicRoiEnabled is True
    assert restored.changePollFps == 10
    assert restored.roiResponseTargetMs == 700
    assert restored.clearAfterMs == 750
    assert restored.subtitleRecheckPercent == 27
    assert restored.settleRescanMs == 800
    assert restored.idleRescanMs == 4000
    assert restored.ocrCooldownMs == 125
    restored.shutdown()


@pytest.mark.parametrize("roi_enabled, expected_index", [(False, 0), (True, 1)])
def test_old_roi_setting_maps_to_native_or_dynamic_trigger(
    tmp_path: Path, roi_enabled: bool, expected_index: int,
) -> None:
    QApplication.instance() or QApplication([])
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    with config_path.open("a", encoding="utf-8") as stream:
        stream.write(f"\ndynamic_roi_enabled = {str(roi_enabled).lower()}\n")
    create_game_profile(config_path, load_config(config_path), "game")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    try:
        assert controller.triggerMethodIndex == expected_index
        assert controller.mouseDwellMs == 300
    finally:
        controller.shutdown()


def test_trigger_modes_and_mouse_wait_are_saved_per_profile(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    machine_bytes = config_path.read_bytes()
    assert controller.triggerMethodIndex == 1
    controller.setTriggerMethodIndex(2)
    controller.setMouseDwellMs(750)
    assert controller.dynamicRoiEnabled is True
    assert controller.saveRuntimeSettings() is True
    controller.shutdown()
    machine = load_config(config_path)
    create_game_profile(config_path, machine, "other", display_name="另一游戏")
    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    try:
        restored.selectProfile(restored.profileIds.index("other"))
        assert restored.triggerMethodIndex == 1
        assert restored.mouseDwellMs == 300
        restored.setTriggerMethodIndex(0)
        restored.setMouseDwellMs(1250)
        assert restored.saveRuntimeSettings() is True
        restored.selectProfile(restored.profileIds.index("game"))
        assert restored.triggerMethodIndex == 2
        assert restored.mouseDwellMs == 750
        saved = apply_profile_runtime_settings(machine, load_game_profile(config_path, machine, "game"))
        assert saved.live.trigger_mode == "mouse_dwell"
        assert saved.live.dynamic_roi_enabled is True
        assert saved.live.mouse_dwell_ms == 750
        restored.setTriggerMethodIndex(1)
        assert restored._live_candidate().trigger_mode == "continuous"
        assert restored._live_candidate().dynamic_roi_enabled is True
        restored.selectProfile(restored.profileIds.index("other"))
        assert restored.triggerMethodIndex == 0
        assert restored.mouseDwellMs == 1250
        assert restored._live_candidate().dynamic_roi_enabled is False
        assert config_path.read_bytes() == machine_bytes
    finally:
        restored.shutdown()


def test_han_only_ocr_is_saved_and_restored_per_profile(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    machine = load_config(config_path)
    machine_bytes = config_path.read_bytes()
    second = create_game_profile(config_path, machine, "second", display_name="另一游戏")
    save_profile_runtime_settings(
        second, replace(machine, ocr=replace(machine.ocr, language="en"))
    )
    controller.refreshProfiles()

    assert controller.ocrIsJapanese is True
    assert controller.ocrTranslateHanOnly is False
    controller.setOcrTranslateHanOnly(True)
    assert controller.settingsDirty is True
    assert controller.saveRuntimeSettings() is True
    saved_profile = load_game_profile(config_path, machine, "game")
    effective_ocr = apply_profile_runtime_settings(machine, saved_profile).ocr
    assert effective_ocr.translate_han_only is True
    assert effective_ocr.text_filter_enabled is True
    assert config_path.read_bytes() == machine_bytes
    controller.shutdown()

    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    try:
        assert restored.currentProfileId == "game"
        assert restored.ocrTranslateHanOnly is True
        restored.selectProfile(restored.profileIds.index("second"))
        assert restored.ocrIsJapanese is False
        assert restored.ocrTranslateHanOnly is False
        restored.selectProfile(restored.profileIds.index("game"))
        assert restored.ocrIsJapanese is True
        assert restored.ocrTranslateHanOnly is True
    finally:
        restored.shutdown()


def test_detection_quality_scaling_alignment_and_merge_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolve = controller_module._detection_max_side_for_display
    assert resolve(2560, 0.375) == 960
    assert resolve(2560, 0.5) == 1280
    assert resolve(2560, 0.75) == 1920
    assert resolve(1920, 0.375) == 736
    assert resolve(7680, 0.75) == 4096

    controller, _config_path = _controller_with_profile(tmp_path)
    monkeypatch.setattr(controller, "_selected_display_long_side", lambda: 2560)
    controller.setDetectionQualityIndex(1)
    controller.setOcrMergeEnabled(True)
    assert controller.textMergeAllowed is True
    assert controller._ocr_candidate().text_merge_enabled is True

    controller.setDetectionQualityIndex(0)
    assert controller.detectionQualitySummary.endswith("960 px")
    assert controller.textMergeAllowed is False
    assert controller.ocrMergeEnabled is False
    assert controller._ocr_candidate().text_merge_enabled is False

    controller.setDetectionQualityIndex(2)
    assert controller.detectionQualitySummary.endswith("1920 px")
    assert controller.textMergeAllowed is True
    assert controller.ocrMergeEnabled is False
    controller.setOcrMergeEnabled(True)
    assert controller._ocr_candidate().text_merge_enabled is True
    controller.shutdown()


def test_runtime_save_projects_normalized_values_back_to_qml_state(
    tmp_path: Path,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    controller.setBaseUrl("  https://example.test/v1  ")
    controller.setModel("  normalized-model  ")
    controller.setApiKey("  secret  ")

    assert controller.saveRuntimeSettings() is True

    assert controller.baseUrl == "https://example.test/v1"
    assert controller.model == "normalized-model"
    assert controller.modelNames[0] == "normalized-model"
    assert controller.apiKeyConfigured is True
    assert controller.settingsDirty is False
    controller.shutdown()


def test_theme_preference_persists_next_to_config_and_restores(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    settings_path = gui_settings_path(config_path)
    assert settings_path.parent == tmp_path
    assert load_gui_preferences(config_path).last_profile_id == "game"

    controller.setTheme(THEME_DARK)
    assert controller.themePreference == THEME_DARK
    assert controller.effectiveTheme == THEME_DARK
    assert load_gui_preferences(config_path).theme == THEME_DARK
    assert settings_path.is_file()
    controller.shutdown()

    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.themePreference == THEME_DARK
    assert restored.effectiveTheme == THEME_DARK
    restored.setTheme(THEME_LIGHT)
    assert restored.themePreference == THEME_LIGHT
    assert restored.effectiveTheme == THEME_LIGHT
    assert load_gui_preferences(config_path).theme == THEME_LIGHT
    restored.shutdown()


def test_theme_preference_does_not_change_when_project_save_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    initial_preference = controller.themePreference
    initial_effective = controller.effectiveTheme
    initial_preferences = load_gui_preferences(config_path)
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))
    monkeypatch.setattr(
        controller_module,
        "save_gui_preferences",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk full")),
    )

    controller.setTheme(THEME_DARK)

    assert controller.themePreference == initial_preference
    assert controller.effectiveTheme == initial_effective
    assert load_gui_preferences(config_path) == initial_preferences
    assert errors == [("保存界面主题失败", "disk full")]
    controller.shutdown()


def test_skin_preference_persists_independently_and_dohna_uses_light_canvas(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)

    controller.setTheme(THEME_DARK)
    controller.setSkin(SKIN_DOHNA)

    assert controller.statusText == "界面皮肤已切换为“Dohna”并保存"
    assert controller.themePreference == THEME_DARK
    assert controller.skinPreference == SKIN_DOHNA
    assert controller.effectiveTheme == THEME_LIGHT
    stored = load_gui_preferences(config_path)
    assert stored.theme == THEME_DARK
    assert stored.skin == SKIN_DOHNA

    restored_dohna = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored_dohna.themePreference == THEME_DARK
    assert restored_dohna.skinPreference == SKIN_DOHNA
    assert restored_dohna.effectiveTheme == THEME_LIGHT
    restored_dohna.shutdown()

    controller.setTheme(THEME_LIGHT)
    assert controller.skinPreference == SKIN_DOHNA
    assert load_gui_preferences(config_path).skin == SKIN_DOHNA
    controller.setTheme(THEME_DARK)
    assert controller.skinPreference == SKIN_DOHNA

    controller.setSkin(SKIN_PRISM)

    assert controller.statusText == "界面皮肤已切换为“Prism”并保存"
    assert controller.skinPreference == SKIN_PRISM
    assert controller.themePreference == THEME_DARK
    assert controller.effectiveTheme == THEME_DARK
    controller.shutdown()

    restored = WorkbenchController(config_path, probe_ocr_devices=False)
    assert restored.themePreference == THEME_DARK
    assert restored.skinPreference == SKIN_PRISM
    restored.shutdown()


def test_skin_preference_does_not_change_when_project_save_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    initial_effective = controller.effectiveTheme
    initial_preferences = load_gui_preferences(config_path)
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))
    monkeypatch.setattr(
        controller_module,
        "save_gui_preferences",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk full")),
    )

    controller.setSkin(SKIN_DOHNA)

    assert controller.skinPreference == SKIN_PRISM
    assert controller.effectiveTheme == initial_effective
    assert load_gui_preferences(config_path) == initial_preferences
    assert errors == [("保存界面皮肤失败", "disk full")]
    controller.shutdown()


def test_controller_save_all_keeps_existing_order_and_short_circuit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    calls: list[str] = []

    monkeypatch.setattr(
        controller,
        "_save_runtime_settings",
        lambda *, announce: calls.append("runtime") or True,
    )
    monkeypatch.setattr(
        controller,
        "_save_custom_prompt",
        lambda *, announce: calls.append("prompt") or False,
    )
    monkeypatch.setattr(
        controller,
        "_save_capture",
        lambda *, announce: calls.append("capture") or True,
    )

    assert controller.saveAll() is False
    assert calls == ["runtime", "prompt"]

    controller.shutdown()


def test_controller_create_profile_selects_the_new_profile(tmp_path: Path) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)

    controller.createProfile("第二个游戏")

    assert controller.currentProfileName == "第二个游戏"
    assert controller.currentProfileId != "game"
    assert controller.currentProfileIndex == controller.profileIds.index(
        controller.currentProfileId
    )

    controller.shutdown()


def test_empty_profile_list_clears_profile_owned_drafts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    controller.setCustomPrompt("不应泄漏")
    controller.setCaptureRegion(10, 20, 300, 200)
    controller.setModel("不应泄漏的模型")
    controller.setOverlayOpacity(0.0)
    monkeypatch.setattr(controller_module, "list_game_profiles", lambda *_args: ())

    controller.refreshProfiles()

    assert controller.hasProfile is False
    assert controller.currentProfileIndex == -1
    assert controller.customPrompt == ""
    assert controller.model == "hy-mt1.5-7b"
    assert controller.overlayOpacity == 0.55
    assert controller.customRegion is False
    assert (
        controller.captureLeft,
        controller.captureTop,
        controller.captureWidth,
        controller.captureHeight,
    ) == (0, 0, 0, 0)
    assert controller.glossaryEntries == []
    assert controller.correctionEntries == []
    controller.shutdown()


def test_region_selector_stays_in_the_native_host_boundary(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    requested: list[int] = []
    controller.regionSelectionRequested.connect(requested.append)

    controller.selectRegion()
    assert requested == [controller.monitorIndex]

    controller.acceptRegionSelection(20, 30, 900, 320)
    profile = load_game_profile(config_path, load_config(config_path), "game")
    assert profile.capture_settings.region_ratio == _region_ratio((20, 30, 900, 320))

    controller.shutdown()


def test_use_full_screen_clears_and_persists_profile_region(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    controller.acceptRegionSelection(20, 30, 900, 320)
    assert controller.customRegion is True

    controller.useFullScreen()

    assert controller.customRegion is False
    assert (
        controller.captureLeft,
        controller.captureTop,
        controller.captureWidth,
        controller.captureHeight,
    ) == (0, 0, 0, 0)
    profile = load_game_profile(config_path, load_config(config_path), "game")
    assert profile.capture_settings.region_ratio == FULL_SCREEN_REGION
    controller.shutdown()


def test_missing_profile_monitor_falls_back_without_resaving_stale_index(
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    save_profile_capture_settings(
        profile,
        ProfileCaptureSettings(monitor_index=99, region_ratio=_region_ratio((1, 2, 300, 200))),
    )

    controller = WorkbenchController(config_path, probe_ocr_devices=False)

    assert controller.monitorIndex == 0
    assert "显示器 99 当前不存在" in controller.statusText
    assert controller.saveAll() is True
    saved = load_game_profile(config_path, load_config(config_path), "game")
    assert saved.capture_settings.monitor_index == 0
    controller.shutdown()


def test_model_download_keeps_unsaved_profile_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    controller.setCustomPrompt("尚未保存的提示词")
    controller.setCaptureRegion(30, 40, 700, 260)
    controller.setModel("runtime-model")
    selected_builtin_model = next(
        model for model in controller.builtinModelIds
        if model != controller.builtinModel
    )
    controller.setBuiltinModel(selected_builtin_model)
    # Downloading a machine-level model must remain available even while the
    # selected OCR device makes the unsaved runtime draft invalid.
    controller._ocr_device = ""
    installs: list[tuple[Path, str]] = []
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(
        lambda title, detail: errors.append((title, detail))
    )
    monkeypatch.setattr(
        controller_module,
        "install_local_backend",
        lambda root, model_id, **_kwargs: installs.append((root, model_id)),
    )

    controller.downloadBuiltinModel()
    assert controller._local_install_thread is not None
    controller._local_install_thread.join(timeout=2)
    controller._check_local_install_events()

    machine = load_config(config_path)
    profile = load_game_profile(config_path, machine, "game")
    effective = apply_profile_runtime_settings(machine, profile)
    assert machine.translation.model == "hy-mt1.5-7b"
    assert effective.translation.model == "hy-mt1.5-7b"
    assert machine.translation.builtin_model != selected_builtin_model
    assert effective.translation.builtin_model != selected_builtin_model
    assert installs == [
        (controller_module.local_backend_root(config_path), selected_builtin_model)
    ]
    assert errors == []
    assert profile.custom_prompt == ""
    assert profile.capture_settings.region_ratio == _region_ratio((1, 2, 3, 4))
    assert controller.settingsDirty is True
    assert controller.customPrompt == "尚未保存的提示词"
    assert controller._ocr_device == ""

    controller.shutdown()


def test_model_download_does_not_require_a_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    controller.deleteProfile("game")
    selected_model = next(
        model for model in controller.builtinModelIds
        if model != controller.builtinModel
    )
    controller.setBuiltinModel(selected_model)
    installs: list[tuple[Path, str]] = []
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(
        lambda title, detail: errors.append((title, detail))
    )
    monkeypatch.setattr(
        controller_module,
        "install_local_backend",
        lambda root, model_id, **_kwargs: installs.append((root, model_id)),
    )

    controller.downloadBuiltinModel()
    assert controller._local_install_thread is not None
    controller._local_install_thread.join(timeout=2)
    controller._check_local_install_events()

    assert installs == [
        (controller_module.local_backend_root(_config_path), selected_model)
    ]
    assert errors == []
    controller.shutdown()


def test_controller_emits_live_ready_without_owning_window_visibility(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    controller.setBackend("external")
    controller.setCustomPrompt("启动前保存的提示词")
    controller.setSubtitleRecheckPercent(23)
    controller.setCaptureRegion(20, 30, 800, 300)
    controller.setDebugEnabled(True)
    controller.setOverlayTextColor(QColor("#ff524b"))
    controller.setOverlayOutlineColor(QColor("#99abcdef"))
    controller.setOverlayOutlineEnabled(False)
    ready: list[bool] = []
    controller.liveReady.connect(lambda: ready.append(True))
    fake_process = SimpleNamespace(pid=4321, poll=lambda: None, terminate=lambda: None)
    popen_calls = []
    monkeypatch.setattr(
        controller_module,
        "_validate_ocr_device_isolated",
        lambda _device: "gpu:0 · test",
    )
    monkeypatch.setattr(
        controller_module.subprocess,
        "Popen",
        lambda *args, **kwargs: popen_calls.append(
            (
                args,
                {
                    **kwargs,
                    "stdout_name": Path(kwargs["stdout"].name),
                },
            )
        )
        or fake_process,
    )

    controller.startLive()

    profile = load_game_profile(config_path, load_config(config_path), "game")
    assert profile.runtime_settings.live.subtitle_recheck_percent == 23
    assert profile.runtime_settings.preview.text_color == "#ffff524b"
    assert profile.runtime_settings.preview.outline_color == "#99abcdef"
    assert not profile.runtime_settings.preview.outline_enabled

    assert ready == [True]
    assert controller.runPhase == "running"
    arguments = popen_calls[0][0][0]
    options = popen_calls[0][1]
    assert arguments == [
        sys.executable,
        "-m",
        "game_screen_translator",
        "--config",
        str(config_path.resolve()),
        "live",
        "--profile",
        "game",
        "--debug-border",
    ]
    assert options["cwd"] == tmp_path
    assert options["stdin"] is controller_module.subprocess.DEVNULL
    assert options["stderr"] is controller_module.subprocess.STDOUT
    assert options["stdout_name"] == tmp_path / "output" / "live.log"
    assert options["close_fds"] is True
    assert options["env"]["PYTHONFAULTHANDLER"] == "1"
    assert options["env"]["PYTHONUNBUFFERED"] == "1"
    assert options["env"]["PYTHONUTF8"] == "1"
    assert (tmp_path / "output" / "live.log").read_text(encoding="utf-8").startswith(
        f"{PRODUCT_NAME} live diagnostics"
    )
    saved_profile = load_game_profile(config_path, load_config(config_path), "game")
    assert saved_profile.custom_prompt == "启动前保存的提示词"
    assert saved_profile.capture_settings.region_ratio == _region_ratio((20, 30, 800, 300))

    controller._live_process = None
    controller.shutdown()


def test_stop_live_requests_graceful_close_then_allows_explicit_force_stop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    terminated: list[bool] = []
    exit_code: list[int | None] = [None]

    def terminate() -> None:
        terminated.append(True)
        exit_code[0] = 1

    controller._live_process = SimpleNamespace(
        poll=lambda: exit_code[0],
        terminate=terminate,
    )
    controller._set_run_state("正在翻译", "success", True)
    graceful_calls: list[object] = []
    monkeypatch.setattr(
        controller_module,
        "_request_live_graceful_shutdown",
        lambda process: graceful_calls.append(process) or True,
    )
    finished: list[bool] = []
    controller.liveFinished.connect(lambda: finished.append(True))

    controller.stopLive()

    assert terminated == []
    assert len(graceful_calls) == 1
    assert controller.runPhase == "stopping"
    assert controller.canStart is False
    assert controller.startButtonText == "正在保存并停止…"
    controller._live_stop_started_at = time.monotonic() - 6
    controller._check_live_process()
    assert controller.startButtonText == "强制停止"
    controller.stopLive()
    assert terminated == [True]
    assert len(graceful_calls) == 1
    assert controller.startButtonText == "正在强制停止…"
    controller._check_live_process()
    assert controller._live_process is None
    assert controller.runPhase == "stopped"
    assert controller.canStart is True
    assert controller.startButtonText == "开始翻译"
    assert controller.runState == "已强制停止"
    assert "保留上次快照" in controller.statusText
    assert finished == [True]
    controller.shutdown()


def test_builtin_backend_cannot_start_until_local_model_is_ready(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    assert controller.canStart is True

    controller.setBackend("builtin")
    monkeypatch.setattr(
        controller,
        "_local_model_capabilities",
        lambda: (False, False),
    )
    assert controller.canStart is False

    monkeypatch.setattr(
        controller,
        "_local_model_capabilities",
        lambda: (True, True),
    )
    assert controller.canStart is True
    controller.shutdown()


def test_stop_live_helper_failure_keeps_process_running_and_can_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    process = SimpleNamespace(poll=lambda: None, terminate=lambda: pytest.fail("不得强杀"))
    controller._live_process = process
    controller._set_run_state("正在翻译", "success", True)
    graceful_calls: list[object] = []
    monkeypatch.setattr(
        controller_module,
        "_request_live_graceful_shutdown",
        lambda current: graceful_calls.append(current) or False,
    )

    controller.stopLive()

    assert graceful_calls == [process]
    assert controller.running is True
    assert controller.runPhase == "running"
    assert controller._live_stop_requested is False
    assert "无法请求" in controller.statusText
    controller.shutdown()


def test_live_exit_code_zero_is_the_only_normal_snapshot_refresh_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    controller._live_process = SimpleNamespace(poll=lambda: 0)
    controller._set_run_state("正在翻译", "success", True)
    reloads: list[bool] = []
    finished: list[bool] = []
    monkeypatch.setattr(controller, "_reload_last_run_snapshot", lambda: reloads.append(True))
    controller.liveFinished.connect(lambda: finished.append(True))

    controller._check_live_process()

    assert controller.runState == "已停止"
    assert reloads == [True]
    assert finished == [True]
    controller.shutdown()


def test_graceful_close_requested_but_nonzero_exit_is_unexpected_failure(
    tmp_path: Path,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    controller._live_process = SimpleNamespace(poll=lambda: 7)
    controller._set_run_state("正在保存并停止", "warning", True)
    controller._live_force_stop_requested = False
    controller._live_log_path.parent.mkdir(parents=True, exist_ok=True)
    controller._live_log_path.write_text("close path failed", encoding="utf-8")
    failures: list[bool] = []
    errors: list[tuple[str, str]] = []
    controller.liveFailed.connect(lambda: failures.append(True))
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))

    controller._check_live_process()

    assert controller.runState == "异常退出"
    assert controller.statusTone == "error"
    assert failures == [True]
    assert errors and "退出码：7" in errors[0][1]
    assert "强制停止" not in controller.statusText
    controller.shutdown()


@pytest.mark.skipif(
    os.name != "nt" or os.environ.get("QT_QPA_PLATFORM", "").lower() != "windows",
    reason="requires the native Windows Qt platform and real HWNDs",
)
def test_native_shutdown_targets_real_control_hwnd_and_reaches_qt_close_event() -> None:
    app = QApplication.instance() or QApplication([])
    callbacks: list[str] = []
    about_to_quit: list[bool] = []

    def quit_callback() -> None:
        callbacks.append("quit")
        app.quit()

    overlay = QWidget()
    overlay.setWindowTitle(f"{PRODUCT_NAME} · Overlay")
    overlay.show()
    control = LiveControlWindow(quit_callback)
    control.show()
    app.processEvents()
    app.aboutToQuit.connect(lambda: about_to_quit.append(True))
    process = SimpleNamespace(pid=os.getpid())
    assert controller_module._request_live_graceful_shutdown(process) is True

    QTimer.singleShot(1000, app.quit)
    app.exec()
    assert callbacks == ["quit"]
    assert about_to_quit == [True]
    assert not control.isVisible()
    assert controller_module._request_live_graceful_shutdown(process) is False
    overlay.close()
    app.processEvents()
    control.close()
    app.processEvents()
    assert callbacks == ["quit"]


@pytest.mark.skipif(os.name != "nt", reason="requires the Windows Win32 API")
def test_native_shutdown_rejects_window_text_length_query_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NativeCall:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    failed_hwnd = 100
    exact_hwnd = 200
    posted: list[int] = []

    def enum_windows(callback, _lparam):
        callback(failed_hwnd, 0)
        callback(exact_hwnd, 0)
        return 1

    def get_window_pid(_hwnd, pid_pointer):
        pid_pointer._obj.value = os.getpid()
        return 1

    def get_window_text_length(hwnd):
        if int(hwnd) == failed_hwnd:
            ctypes.set_last_error(5)
            return 0
        ctypes.set_last_error(0)
        return len(PRODUCT_NAME)

    def get_window_text(_hwnd, buffer, _capacity):
        buffer.value = PRODUCT_NAME
        return len(PRODUCT_NAME)

    user32 = SimpleNamespace(
        EnumWindows=NativeCall(enum_windows),
        GetWindowThreadProcessId=NativeCall(get_window_pid),
        GetWindowTextLengthW=NativeCall(get_window_text_length),
        GetWindowTextW=NativeCall(get_window_text),
        PostMessageW=NativeCall(lambda hwnd, *_args: posted.append(int(hwnd)) or 1),
    )
    monkeypatch.setattr(controller_module.ctypes, "WinDLL", lambda *_args, **_kwargs: user32)
    monkeypatch.setattr(
        controller_module,
        "_process_tree_pids",
        lambda pid: {int(pid)},
    )

    process = SimpleNamespace(pid=os.getpid())
    assert controller_module._request_live_graceful_shutdown(process) is False
    assert posted == []


@pytest.mark.skipif(
    os.name != "nt" or os.environ.get("QT_QPA_PLATFORM", "").lower() != "windows",
    reason="requires the native Windows Qt platform and real child HWNDs",
)
def test_native_shutdown_follows_redirected_child_and_rejects_unsafe_targets() -> None:
    child_code = """
import os
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from game_screen_translator.live.runtime import LiveControlWindow

mode = sys.argv[1]
app = QApplication(["native-shutdown-child"])
callbacks = []

def on_close():
    callbacks.append("close")
    app.quit()

windows = [LiveControlWindow(on_close)]
if mode == "ambiguous":
    windows.append(LiveControlWindow(on_close))
for window in windows:
    window.show()
app.processEvents()
print("READY", os.getpid(), *[int(window.winId()) for window in windows], flush=True)
QTimer.singleShot(
    500,
    lambda: print("VISIBLE", *[window.isVisible() for window in windows], flush=True),
)
QTimer.singleShot(4000, app.quit)
exit_code = app.exec()
print("EXIT", exit_code, "callbacks", len(callbacks), flush=True)
"""

    app = QApplication.instance() or QApplication([])
    unrelated = QWidget()
    unrelated.setWindowTitle(PRODUCT_NAME)
    unrelated.show()
    app.processEvents()

    def launch(mode: str):
        process = controller_module.subprocess.Popen(
            [sys.executable, "-c", child_code, mode],
            stdout=controller_module.subprocess.PIPE,
            stderr=controller_module.subprocess.STDOUT,
            text=True,
            creationflags=(
                getattr(controller_module.subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(controller_module.subprocess, "CREATE_NO_WINDOW", 0)
            ),
        )
        lines: queue.Queue[str] = queue.Queue()

        def collect() -> None:
            stream = process.stdout
            if stream is None:
                return
            for line in stream:
                lines.put(line.strip())

        reader = threading.Thread(target=collect, daemon=True)
        reader.start()
        return process, lines, reader

    def drain(lines: queue.Queue[str]) -> list[str]:
        values: list[str] = []
        while True:
            try:
                values.append(lines.get_nowait())
            except queue.Empty:
                return values

    process = None
    reader = None
    try:
        process, lines, reader = launch("single")
        ready = lines.get(timeout=10)
        ready_parts = ready.split()
        assert ready_parts[0] == "READY"
        child_pid = int(ready_parts[1])
        assert child_pid != process.pid

        tree = controller_module._process_tree_pids(process.pid)
        assert tree is not None
        assert process.pid in tree
        assert child_pid in tree
        assert controller_module._request_live_graceful_shutdown(process) is True
        process.wait(timeout=5)
        reader.join(timeout=2)
        output = drain(lines)
        assert "EXIT 0 callbacks 1" in output
        assert unrelated.isVisible() is True
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except controller_module.subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        if reader is not None:
            reader.join(timeout=2)

    process = None
    reader = None
    try:
        process, lines, reader = launch("ambiguous")
        ready = lines.get(timeout=10)
        ready_parts = ready.split()
        assert ready_parts[0] == "READY"
        tree = controller_module._process_tree_pids(process.pid)
        assert tree is not None
        assert controller_module._request_live_graceful_shutdown(process) is False
        visible = lines.get(timeout=2)
        assert visible == "VISIBLE True True"
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except controller_module.subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        if reader is not None:
            reader.join(timeout=2)
        unrelated.close()
        app.processEvents()


def test_missing_builtin_model_fails_before_ocr_probe_or_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    controller.setBackend("builtin")
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))
    monkeypatch.setattr(controller_module, "local_backend_is_ready", lambda *_args: False)
    monkeypatch.setattr(
        controller_module,
        "_validate_ocr_device_isolated",
        lambda _device: pytest.fail("missing model must fail before OCR validation"),
    )
    monkeypatch.setattr(
        controller_module.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("missing model must fail before spawn"),
    )

    controller.startLive()

    assert controller._live_process is None
    assert errors == [("启动实时翻译失败", "请先下载并校验内置模型")]
    controller.shutdown()


def test_shutdown_does_not_terminate_an_existing_live_process(tmp_path: Path) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    terminated: list[bool] = []
    controller._live_process = SimpleNamespace(
        poll=lambda: None,
        terminate=lambda: terminated.append(True),
    )

    controller.shutdown()

    assert terminated == []


class _FakeReply:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self.deleted = False

    def error(self):
        return controller_module.QNetworkReply.NetworkError.NoError

    def readAll(self) -> bytes:
        return self._payload

    def deleteLater(self) -> None:
        self.deleted = True


def test_api_reply_uses_real_payload_and_keeps_the_typed_model(
    tmp_path: Path,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    controller.setModel("manually-entered")
    reply = _FakeReply(b'{"data":[{"id":"server-model"}]}')
    controller._model_reply = reply

    controller._models_loaded(reply, "https://example.test/v1/models")

    assert controller.modelNames == ["manually-entered", "server-model"]
    assert controller.connectionState.startswith("已从 https://example.test")
    assert reply.deleted is True
    controller.shutdown()


def test_empty_model_is_rejected_for_save_but_allowed_for_api_probe(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    controller.setModel("")

    assert controller.saveRuntimeSettings() is False
    assert "translation.model 不能为空" in controller.statusText
    assert controller._translation_candidate(require_model=False).model == "hy-mt1.5-7b"
    assert load_config(config_path).translation.model == "hy-mt1.5-7b"
    controller.shutdown()


def test_api_key_is_write_only_to_qml_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    monkeypatch.delenv(LEGACY_API_KEY_ENV, raising=False)
    controller, _config_path = _controller_with_profile(tmp_path)

    assert controller.metaObject().indexOfProperty("apiKey") == -1
    assert controller.apiKeyConfigured is False
    controller.setApiKey("secret-value")
    assert controller.apiKeyConfigured is True
    assert "secret-value" not in controller.infoText
    assert "secret-value" not in controller.statusText
    controller.clearApiKey()
    assert controller.apiKeyConfigured is False
    controller.shutdown()


def test_api_key_status_reports_environment_source_without_exposing_secret(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(API_KEY_ENV, "environment-secret")
    monkeypatch.delenv(LEGACY_API_KEY_ENV, raising=False)
    controller, _config_path = _controller_with_profile(tmp_path)

    assert controller.apiKeyConfigured is True
    assert controller.apiKeyOverrideConfigured is False
    assert API_KEY_ENV in controller.apiKeyStatusText
    assert "environment-secret" not in controller.apiKeyStatusText

    controller.setApiKey("local-secret")
    assert controller.apiKeyOverrideConfigured is True
    assert "本地配置" in controller.apiKeyStatusText
    controller.clearApiKey()
    assert controller.apiKeyConfigured is True
    assert controller.apiKeyOverrideConfigured is False
    assert API_KEY_ENV in controller.apiKeyStatusText
    controller.shutdown()


def test_ocr_preflight_uses_current_interpreter_and_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[str, ...], dict[str, object]]] = []

    def fake_run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout="Paddle diagnostic\ngpu:1 · Paddle 3.3.1 · CUDA 12.9\n",
            stderr="",
        )

    monkeypatch.setattr(controller_module.subprocess, "run", fake_run)

    description = controller_module._validate_ocr_device_isolated("gpu:1")

    arguments, kwargs = calls[0]
    assert description == "gpu:1 · Paddle 3.3.1 · CUDA 12.9"
    assert arguments[0] == sys.executable
    assert arguments[-1] == "gpu:1"
    assert kwargs["timeout"] == 20
    assert kwargs["check"] is False
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True


def test_ocr_probe_parser_ignores_diagnostics_and_rejects_non_gpu_devices() -> None:
    output = """Paddle diagnostic line
REFRA_OCR_DEVICES=[["gpu:0", "GPU 0 · NVIDIA RTX"], ["gpu:0", "duplicate"]]
"""

    assert controller_module._parse_ocr_device_probe_output(output) == (
        ("gpu:0", "GPU 0 · NVIDIA RTX"),
    )
    with pytest.raises(RuntimeError, match="未知设备"):
        controller_module._parse_ocr_device_probe_output(
            'REFRA_OCR_DEVICES=[["cpu", "CPU"]]'
        )


def test_unavailable_ocr_and_builtin_devices_remain_distinct_and_unselectable(
    tmp_path: Path,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    controller._ocr_device = "gpu:9"
    controller._builtin_cuda_device = "gpu:8"

    controller._set_ocr_device_choices((("gpu:0", "GPU 0"),), None)

    assert controller.ocrDeviceValues == ["gpu:0", "gpu:9"]
    assert controller.builtinDeviceValues == ["follow_ocr", "gpu:0", "gpu:8"]
    assert "gpu:9" not in controller.builtinDeviceValues
    controller.setOcrDevice("gpu:9")
    controller.setBuiltinCudaDevice("gpu:8")
    assert controller.ocrDevice == "gpu:9"
    assert controller.builtinCudaDevice == "gpu:8"
    controller.setOcrDevice("gpu:0")
    controller.setBuiltinCudaDevice("gpu:0")
    assert controller.ocrDevice == "gpu:0"
    assert controller.builtinCudaDevice == "gpu:0"

    controller.setOcrDevice("gpu:9")
    controller.setBuiltinCudaDevice("gpu:8")
    assert controller.ocrDevice == "gpu:0"
    assert controller.builtinCudaDevice == "gpu:0"

    controller._set_ocr_device_choices((), None)
    assert controller.ocrDeviceValues == ["gpu:0"]
    assert controller.ocrDeviceAvailability == [False]
    assert "当前不可用" in controller.ocrDeviceNames[0]
    assert controller.builtinDeviceValues == ["follow_ocr", "gpu:0"]
    assert controller.builtinDeviceAvailability == [True, False]
    assert "未检测到可用的 NVIDIA GPU" in controller.statusText
    controller.shutdown()


def test_model_delete_requires_confirmation_and_rejects_active_download(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    removed: list[str] = []
    monkeypatch.setattr(
        controller_module,
        "remove_builtin_model",
        lambda _root, model_id: removed.append(model_id) or 1024,
    )

    controller.deleteBuiltinModel(False)
    assert removed == []
    controller._local_install_thread = SimpleNamespace(is_alive=lambda: True)
    controller.deleteBuiltinModel(True)
    assert removed == []
    controller._local_install_thread = None
    monkeypatch.setattr(controller, "_local_model_capabilities", lambda: (False, True))
    controller.deleteBuiltinModel(True)
    assert removed == [controller.builtinModel]
    controller.shutdown()


def test_model_capabilities_and_install_lock_follow_real_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    model_file = tmp_path / "model.gguf"
    monkeypatch.setattr(controller_module, "model_path", lambda *_args: model_file)
    monkeypatch.setattr(controller_module, "model_is_ready", lambda *_args: True)
    monkeypatch.setattr(controller_module, "runtime_is_ready", lambda *_args: True)

    assert controller.localModelReady is True
    assert controller.modelFilesExist is False
    assert controller.canDownloadBuiltinModel is False
    assert controller.canDeleteBuiltinModel is False
    assert controller.modelInstallActionText == "已下载"

    model_file.write_bytes(b"verified model")
    assert controller.modelFilesExist is True
    assert controller.canDeleteBuiltinModel is True

    original_backend = controller.backend
    original_model = controller.builtinModel
    controller._local_install_thread = SimpleNamespace(is_alive=lambda: True)
    controller.setBackend("builtin" if original_backend == "external" else "external")
    controller.setBuiltinModel(
        next(model for model in controller.builtinModelIds if model != original_model)
    )
    assert controller.backend == original_backend
    assert controller.builtinModel == original_model
    assert controller.canDeleteBuiltinModel is False
    assert controller.modelInstallActionText == "取消下载"
    controller._local_install_thread = None
    controller.shutdown()


def test_local_model_status_distinguishes_verified_stale_and_absent_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    content = b"legacy model content"
    artifact = DownloadArtifact(
        label="test model",
        filename="local-status.gguf",
        url="https://downloads.test/local-status.gguf",
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
    model = BuiltinModel("local-status.gguf", "Local status", "test", artifact)
    monkeypatch.setitem(local_backend._MODELS_BY_ID, model.model_id, model)
    monkeypatch.setattr(controller_module, "runtime_is_ready", lambda _root: False)
    controller._builtin_model = model.model_id
    root = controller_module.local_backend_root(config_path)
    model_file = controller_module.model_path(root, model)

    assert "需下载" in controller.localModelStatus

    model_file.parent.mkdir(parents=True)
    model_file.write_bytes(content)
    assert "完整模型文件" in controller.localModelStatus

    local_backend._write_verification_marker(model_file, artifact)
    assert "模型已校验；仍需下载并安装" in controller.localModelStatus

    stat = model_file.stat()
    os.utime(
        model_file,
        ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000),
    )
    assert "完整模型文件" in controller.localModelStatus
    controller.shutdown()


def test_qml_arrays_reach_glossary_and_correction_slots(tmp_path: Path) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("workbench", controller)
    component = QQmlComponent(engine)
    component.setData(
        b"""import QtQml
QtObject {
  Component.onCompleted: {
    workbench.saveGlossary([{"source": "quest", "target": "mission"}])
    workbench.saveCorrections([{"source": "wait", "target": "hold"}])
  }
}
""",
        QUrl(),
    )

    root = component.create()

    assert root is not None, [error.toString() for error in component.errors()]
    profile = load_game_profile(config_path, load_config(config_path), "game")
    assert [(entry.source, entry.target) for entry in profile.glossary] == [
        ("quest", "mission")
    ]
    corrections = profile.cache.list_manual_corrections(
        source_language=controller._config.ocr.language,
        target_language=controller._config.translation.target_language,
    )
    assert [(entry.source_text, entry.translated_text) for entry in corrections] == [
        ("wait", "hold")
    ]
    root.deleteLater()
    controller.shutdown()


def test_pair_validation_ignores_blank_rows_and_rejects_half_rows(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))
    initial_revision = controller.profileRevision

    controller.saveGlossary(
        [
            {"source": "   ", "target": ""},
            {"source": "quest", "target": "mission"},
        ]
    )
    assert controller.glossaryEntries == [{"source": "quest", "target": "mission"}]
    assert controller.profileRevision == initial_revision + 1

    successful_revision = controller.profileRevision
    controller.saveGlossary([{"source": "only-source", "target": ""}])
    assert errors[-1][0] == "保存术语表失败"
    assert "必须同时填写" in errors[-1][1]
    assert controller.profileRevision == successful_revision
    profile = load_game_profile(config_path, load_config(config_path), "game")
    assert [(entry.source, entry.target) for entry in profile.glossary] == [
        ("quest", "mission")
    ]

    controller.saveCorrections([{"source": "", "target": "only-target"}])
    assert errors[-1][0] == "保存人工修订失败"
    assert "必须同时填写" in errors[-1][1]
    assert controller.profileRevision == successful_revision
    controller.shutdown()


def test_pair_drafts_survive_refresh_and_failed_save_until_persisted(
    tmp_path: Path,
) -> None:
    controller, config_path = _controller_with_profile(tmp_path)
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))
    glossary_draft = [{"source": "unsaved", "target": ""}]
    correction_draft = [{"source": "draft source", "target": "draft target"}]

    controller.setGlossaryDraft(glossary_draft)
    controller.setCorrectionsDraft(correction_draft)
    revision = controller.profileRevision
    assert controller.glossaryDirty is True
    assert controller.correctionsDirty is True
    assert controller.glossaryEntries == glossary_draft
    assert controller.correctionEntries == correction_draft

    controller.refreshStats()
    controller.refreshProfiles()
    assert controller.glossaryEntries == glossary_draft
    assert controller.correctionEntries == correction_draft
    assert controller.glossaryDirty is True
    assert controller.correctionsDirty is True

    controller.saveGlossary(glossary_draft)
    assert errors[-1][0] == "保存术语表失败"
    assert controller.profileRevision == revision
    assert controller.glossaryEntries == glossary_draft
    assert controller.glossaryDirty is True

    saved_glossary = [{"source": "unsaved", "target": "preserved"}]
    controller.setGlossaryDraft(saved_glossary)
    controller.saveGlossary(saved_glossary)
    controller.saveCorrections(correction_draft)
    assert controller.glossaryDirty is False
    assert controller.correctionsDirty is False
    assert controller.profileRevision == revision + 2
    profile = load_game_profile(config_path, load_config(config_path), "game")
    assert [(entry.source, entry.target) for entry in profile.glossary] == [
        ("unsaved", "preserved")
    ]
    controller.shutdown()


def test_stale_api_reply_cannot_replace_current_models(tmp_path: Path) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    current = _FakeReply(b'{"data":[{"id":"current"}]}')
    stale = _FakeReply(b'{"data":[{"id":"stale"}]}')
    controller._model_reply = current

    controller._models_loaded(stale, "https://stale.test/v1/models")

    assert controller.modelNames == ["hy-mt1.5-7b"]
    assert controller._model_reply is current
    assert stale.deleted is True
    controller.shutdown()


def test_model_install_events_report_real_progress_and_terminal_error(
    tmp_path: Path,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    errors: list[tuple[str, str]] = []
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))
    controller._local_install_thread = SimpleNamespace(is_alive=lambda: True)
    controller._local_install_events.put(
        ("progress", "download", "model.gguf", 50, 100)
    )
    controller._local_install_events.put(("error", "network unavailable"))

    controller._check_local_install_events()

    assert controller.downloadProgress == 50
    assert errors == [("内置模型下载失败", "network unavailable")]
    assert controller._local_install_thread is None
    controller.shutdown()


def test_builtin_live_ready_marker_is_the_only_ready_signal(
    tmp_path: Path,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    ready: list[bool] = []
    controller.liveReady.connect(lambda: ready.append(True))
    controller._live_process = SimpleNamespace(poll=lambda: None)
    controller._live_waiting_for_ready = True
    controller._live_log_path.parent.mkdir(parents=True, exist_ok=True)
    controller._live_log_path.write_text(
        f"[{PRODUCT_NAME} Live] ready\n",
        encoding="utf-8",
    )

    controller._check_live_process()

    assert controller.runPhase == "running"
    assert ready == [True]
    controller._live_process = None
    controller.shutdown()


def test_live_failure_restores_host_through_signal_and_real_log(
    tmp_path: Path,
) -> None:
    controller, _config_path = _controller_with_profile(tmp_path)
    failures: list[bool] = []
    errors: list[tuple[str, str]] = []
    controller.liveFailed.connect(lambda: failures.append(True))
    controller.errorRaised.connect(lambda title, message: errors.append((title, message)))
    controller._live_process = SimpleNamespace(poll=lambda: 7)
    controller._live_log_path.parent.mkdir(parents=True, exist_ok=True)
    controller._live_log_path.write_text("real child failure", encoding="utf-8")

    controller._check_live_process()

    assert controller.runPhase == "failed"
    assert failures == [True]
    assert errors and "退出码：7" in errors[0][1]
    assert "real child failure" in errors[0][1]
    controller.shutdown()
