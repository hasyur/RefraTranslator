from __future__ import annotations

import ctypes as ctypes
import os
import subprocess as subprocess
from operator import attrgetter
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QFont
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtWidgets import QApplication

from game_screen_translator.branding import API_KEY_ENV, LEGACY_API_KEY_ENV
from game_screen_translator.capture_region import (
    FULL_SCREEN_REGION,
    pixels_to_region_ratio,
    region_to_pixels,
)
from game_screen_translator.config import (
    BUILTIN_CONTEXT_PER_SLOT,
    BUILTIN_KV_CACHE_TYPES,
    BUILTIN_MAX_OUTPUT_TOKENS,
    BUILTIN_PARALLEL_MAX,
    DEFAULT_DARK_OVERLAY_OPACITY,
    MAX_CHANGE_POLL_FPS,
    MAX_SUBTITLE_RECHECK_PERCENT,
    ConfigError,
    LiveConfig,
    OcrConfig,
    TranslationConfig,
    load_config,
)
from game_screen_translator.live.snapshot import SnapshotCaptureGeometry
from game_screen_translator.ocr.text_filter import is_japanese_ocr_language
from game_screen_translator.overlay.fonts import (
    default_overlay_font_family,
    legacy_overlay_font_family,
    make_overlay_font,
    overlay_font_file_face,
)
from game_screen_translator.profiles import delete_game_profile, list_game_profiles
from game_screen_translator.translation.cache import CacheStats
from game_screen_translator.translation.local_backend import (
    BUILTIN_MODELS,
    LocalBackendError,
    get_builtin_model,
    install_local_backend,
    local_backend_is_ready,
    local_backend_root,
    model_is_ready,
    model_path,
    remove_builtin_model,
    runtime_is_ready,
)

from .backend_tasks import ApiModelDiscovery, LocalModelTasks
from .device_probe import (
    FOLLOW_OCR,
    DeviceChoices,
    OcrDeviceProbe,
    _parse_ocr_device_probe_output,
    _validate_ocr_device_isolated,
)
from .last_run import (
    canvas_size,
    estimate_legacy_overlay_geometry,
    peak_text,
    snapshot_cache_hits,
    snapshot_entries,
    snapshot_screen_entries,
    snapshot_status,
)
from .latency_diagnostics import read_latency_diagnostics
from .live_process import (
    LiveProcess,
    _log_tail,
    _process_tree_pids,
    _request_live_graceful_shutdown as _close_live_window,
)
from .profile_drafts import (
    _DETECTION_MIN_SIDE,
    _DETECTION_QUALITY_PRESETS,
    ProfileDrafts,
    _detection_max_side_for_display,
)
from .runtime import GuiRuntimeError, restore_startup_entry, set_startup_enabled, startup_entry
from .theme import (
    HOTKEY_BEHAVIOR_OPTIONS,
    SKIN_DOHNA,
    SKIN_OPTIONS,
    THEME_OPTIONS,
    GuiPreferences,
    GuiSettingsError,
    effective_theme,
    load_gui_preferences,
    save_gui_preferences,
)

_BLUR_MODE_DARK = "dark_blur"
_BLUR_MODE_ONLY = "blur_only"


def _request_live_graceful_shutdown(process: subprocess.Popen) -> bool:
    return _close_live_window(process, process_tree=_process_tree_pids)


def _field_property(qt_type: type, path: str, notify: Signal) -> Property:
    """Declare a field getter with the same Qt metadata as @Property."""
    return Property(qt_type, notify=notify)(attrgetter(path))


def _forwarded_field(path: str) -> property:
    """Keep existing Python test and host hooks pointing at their new owner."""
    owner, field = path.split(".")

    def set_value(controller: WorkbenchController, value: Any) -> None:
        setattr(getattr(controller, owner), field, value)

    return property(attrgetter(path), set_value)


class WorkbenchController(QObject):
    """QML façade for the workbench services and desktop integration."""

    stateChanged = Signal()
    overlayPreviewChanged = Signal()
    subtitleRecheckPercentChanged = Signal()
    settingsDirtyChanged = Signal()
    profilesChanged = Signal()
    errorRaised = Signal(str, str)
    noticeRaised = Signal(str)
    regionSelectionRequested = Signal(int)
    liveReady = Signal()
    liveFinished = Signal()
    liveFailed = Signal()
    workbenchHideRequested = Signal()
    hotkeyChanged = Signal(str)

    # Python-side hooks used by the host tests and existing integrations.
    _builtin_cuda_device = _forwarded_field("_drafts.builtin_cuda_device")
    _builtin_model = _forwarded_field("_drafts.builtin_model")
    _config = _forwarded_field("_drafts.config")
    _last_run_snapshot = _forwarded_field("_drafts.last_run_snapshot")
    _live_force_stop_requested = _forwarded_field("_live.force_stop_requested")
    _live_log_path = _forwarded_field("_live.log_path")
    _live_monitor = _forwarded_field("_live.monitor")
    _live_process = _forwarded_field("_live.process")
    _live_stop_requested = _forwarded_field("_live.stop_requested")
    _live_stop_started_at = _forwarded_field("_live.stop_started_at")
    _live_waiting_for_ready = _forwarded_field("_live.waiting_for_ready")
    _local_install_events = _forwarded_field("_local_models.install_events")
    _local_install_thread = _forwarded_field("_local_models.install_thread")
    _model_reply = _forwarded_field("_api_models.reply")
    _ocr_device = _forwarded_field("_drafts.ocr_device")
    _profile = _forwarded_field("_drafts.profile")

    def __init__(self, config_path: Path, *, probe_ocr_devices: bool = True) -> None:
        super().__init__()
        self._config_path = config_path.resolve()
        machine_config = load_config(self._config_path)
        self._current_page = "HOME"
        try:
            preferences = load_gui_preferences(self._config_path)
            self._preferences_warning: str | None = None
        except (GuiSettingsError, OSError) as exc:
            preferences = GuiPreferences()
            self._preferences_warning = str(exc)

        self._theme_preference = preferences.theme
        self._skin_preference = preferences.skin
        self._start_with_windows = preferences.start_with_windows
        self._hotkey = preferences.hotkey
        self._hotkey_behavior = preferences.hotkey_behavior
        self._last_profile_id = preferences.last_profile_id
        self._hotkey_registrar: Callable[[str], None] | None = None
        app = QApplication.instance()
        self._effective_theme = effective_theme(
            self._theme_preference,
            app,
            skin=self._skin_preference,
        )
        self._reduced_motion = os.environ.get("REFRA_TRANSLATOR_REDUCED_MOTION") == "1"
        self._status_text = "正在读取配置……"
        self._status_tone = "neutral"
        self._monitor_values: list[int] = []
        self._monitor_details: list[tuple[str, int, int, float]] = []
        self._live_start_in_progress = False
        self._ocr_devices = DeviceChoices()
        follow_value, follow_name = FOLLOW_OCR
        self._builtin_devices = DeviceChoices([follow_value], [follow_name], {follow_value})

        self._drafts = ProfileDrafts(
            self._config_path,
            machine_config,
            emit_state=self._emit_draft_state,
            profiles_changed=self._emit_profiles_changed,
            set_status=self._set_status,
            show_error=self._show_error,
            notice=self._notice,
            get_last_profile_id=lambda: self._last_profile_id,
            remember_profile=self._remember_profile,
            monitor_values=lambda: self._monitor_values,
            display_long_side=lambda: self._selected_display_long_side(),
            runtime_loaded=lambda model: self._api_models.keep_current_model(model),
            list_profiles=lambda path, config: list_game_profiles(path, config),
            delete_profile=lambda path, config, profile_id: delete_game_profile(path, config, profile_id),
        )
        self._api_models = ApiModelDiscovery(
            self,
            self._drafts.model,
            get_model=lambda: self._drafts.model,
            get_context=lambda: (
                self.currentProfileId, self._drafts.base_url, self._drafts.api_key
            ),
            select_model=self._apply_discovered_model,
            emit_state=self._emit_state,
            notice=self._notice,
            show_error=self._show_error,
        )
        self._local_models = LocalModelTasks(
            self,
            self._config_path,
            emit_state=self._emit_state,
            notice=self._notice,
            show_error=self._show_error,
            path_for_model=lambda root, model: model_path(root, model),
            is_model_ready=lambda root, model: model_is_ready(root, model),
            is_runtime_ready=lambda root: runtime_is_ready(root),
            install=lambda root, model, **options: install_local_backend(root, model, **options),
            remove=lambda root, model: remove_builtin_model(root, model),
        )
        self._device_probe = OcrDeviceProbe(
            self,
            self._config_path,
            completed=self._set_ocr_device_choices,
            set_status=self._set_status,
            parse_output=lambda output: _parse_ocr_device_probe_output(output),
        )
        self._live = LiveProcess(
            self,
            self._config_path,
            emit_state=self._emit_state,
            set_status=self._set_status,
            show_error=self._show_error,
            read_log=lambda path: _log_tail(path),
            refresh_cache_stats=self._drafts.refresh_cache_stats_silently,
            ready=self.liveReady.emit,
            finished=self._on_live_finished,
            failed=self.liveFailed.emit,
        )

        self._refresh_monitors()
        self._restore_detection_quality_from_config()
        self.refreshProfiles()
        if probe_ocr_devices:
            self.probeOcrDevices()
        if self._preferences_warning:
            self._set_status(
                f"GUI 设置无效，已恢复为跟随系统：{self._preferences_warning}",
                "warning",
            )

        if app is not None:
            for screen in app.screens():
                screen.geometryChanged.connect(self._display_geometry_changed)
                screen.logicalDotsPerInchChanged.connect(self._display_geometry_changed)
            try:
                app.styleHints().colorSchemeChanged.connect(self._system_theme_changed)
            except AttributeError:
                pass

    def _emit_state(self) -> None:
        self.stateChanged.emit()
        self.overlayPreviewChanged.emit()
        self.subtitleRecheckPercentChanged.emit()
        self.settingsDirtyChanged.emit()

    def _emit_draft_state(self) -> None:
        self._api_models.invalidate_stale_reply()
        self._emit_state()

    def _emit_profiles_changed(self) -> None:
        self._api_models.invalidate_stale_reply()
        self.profilesChanged.emit()

    def _mark_runtime_dirty(self) -> None:
        self._drafts.runtime_dirty = True
        self._emit_state()

    def _mark_capture_dirty(self) -> None:
        self._drafts.capture_dirty = True
        self._emit_state()

    def _set_status(self, text: str, tone: str = "neutral") -> None:
        self._status_text = text
        self._status_tone = tone
        self._emit_state()

    def _show_error(self, title: str, error: Exception | str) -> None:
        message = str(error)
        self._set_status(f"{title}：{message}", "error")
        self.errorRaised.emit(title, message)

    @Slot(str, str)
    def reportHostError(self, title: str, message: str) -> None:
        """Project a native-host failure through the same QML error boundary."""

        self._show_error(title, message)

    def _notice(self, message: str, tone: str = "success") -> None:
        self._status_text = message
        self._status_tone = tone
        self.noticeRaised.emit(message)
        self._emit_state()

    # ----- basic state exposed to QML ---------------------------------

    currentPage = _field_property(str, "_current_page", stateChanged)
    statusText = _field_property(str, "_status_text", stateChanged)
    statusTone = _field_property(str, "_status_tone", stateChanged)
    effectiveTheme = _field_property(str, "_effective_theme", stateChanged)
    themePreference = _field_property(str, "_theme_preference", stateChanged)

    @Property(list, notify=stateChanged)
    def themeOptions(self) -> list[str]:
        return [value for value, _label in THEME_OPTIONS]

    skinPreference = _field_property(str, "_skin_preference", stateChanged)

    @Property(list, notify=stateChanged)
    def skinOptions(self) -> list[str]:
        return [value for value, _label in SKIN_OPTIONS]

    startWithWindows = _field_property(bool, "_start_with_windows", stateChanged)
    hotkeyPreference = _field_property(str, "_hotkey", stateChanged)
    hotkeyBehaviorPreference = _field_property(str, "_hotkey_behavior", stateChanged)
    reducedMotion = _field_property(bool, "_reduced_motion", stateChanged)
    runState = _field_property(str, "_live.run_state", stateChanged)
    runTone = _field_property(str, "_live.run_tone", stateChanged)
    running = _field_property(bool, "_live.running", stateChanged)
    startButtonText = _field_property(str, "_live.start_button_text", stateChanged)

    @Property(bool, notify=stateChanged)
    def canStart(self) -> bool:
        return (
            self._drafts.profile is not None
            and not self._live.stop_requested
            and (self._drafts.backend != "builtin" or self.localModelReady)
        )

    runPhase = _field_property(str, "_live.run_phase", stateChanged)
    settingsDirty = _field_property(bool, "_drafts.settings_dirty", settingsDirtyChanged)

    @Property(bool, constant=True)
    def telemetryAvailable(self) -> bool:
        return False

    @Property(str, constant=True)
    def telemetryUnavailableText(self) -> str:
        return "当前实时进程未向设置工作台提供结构化遥测。"

    @Property(list, notify=profilesChanged)
    def profileNames(self) -> list[str]:
        return [profile.display_name for profile in self._drafts.profiles]

    @Property(list, notify=profilesChanged)
    def profileIds(self) -> list[str]:
        return [profile.profile_id for profile in self._drafts.profiles]

    currentProfileIndex = _field_property(int, "_drafts.current_profile_index", profilesChanged)

    @Property(str, notify=stateChanged)
    def currentProfileName(self) -> str:
        return self._drafts.profile.display_name if self._drafts.profile else "尚未创建配置"

    @Property(str, notify=stateChanged)
    def currentProfileId(self) -> str:
        return self._drafts.profile.profile_id if self._drafts.profile else ""

    @Property(bool, notify=stateChanged)
    def hasProfile(self) -> bool:
        return self._drafts.profile is not None

    @Property(bool, notify=stateChanged)
    def lastRunAvailable(self) -> bool:
        return self._drafts.last_run_snapshot is not None

    @Property(str, notify=stateChanged)
    def lastRunStatus(self) -> str:
        return snapshot_status(self._drafts.last_run_snapshot, has_profile=self.hasProfile)

    @Property(list, notify=stateChanged)
    def lastRunOcrResults(self) -> list[dict[str, object]]:
        return self._snapshot_entries()

    @Property(list, notify=stateChanged)
    def lastRunTranslationResults(self) -> list[dict[str, object]]:
        return self._snapshot_entries()

    @Property(list, notify=stateChanged)
    def lastRunOverlayResults(self) -> list[dict[str, object]]:
        return self._snapshot_entries()

    @Property(list, notify=stateChanged)
    def lastRunOverlayScreenResults(self) -> list[dict[str, object]]:
        geometry, _note = self._last_run_overlay_placement()
        return snapshot_screen_entries(self._drafts.last_run_snapshot, geometry)

    @Property(int, notify=stateChanged)
    def lastRunOverlayScreenWidth(self) -> int:
        geometry, _note = self._last_run_overlay_placement()
        return geometry.screen_size[0] if geometry is not None else 0

    @Property(int, notify=stateChanged)
    def lastRunOverlayScreenHeight(self) -> int:
        geometry, _note = self._last_run_overlay_placement()
        return geometry.screen_size[1] if geometry is not None else 0

    @Property(str, notify=stateChanged)
    def lastRunOverlayPlacementNote(self) -> str:
        _geometry, note = self._last_run_overlay_placement()
        return note

    def _last_run_overlay_placement(self) -> tuple[SnapshotCaptureGeometry | None, str]:
        snapshot = self._drafts.last_run_snapshot
        if snapshot is None:
            return None, ""
        if snapshot.capture_geometry is not None:
            return snapshot.capture_geometry, ""
        saved_live = self._drafts.config.live
        return estimate_legacy_overlay_geometry(
            snapshot.canvas_size,
            self._display_size(saved_live.monitor_index),
            saved_live.region_ratio,
        )

    @Property(list, notify=stateChanged)
    def lastRunCacheHits(self) -> list[dict[str, object]]:
        return snapshot_cache_hits(self._drafts.last_run_snapshot)

    @Property(str, notify=stateChanged)
    def lastRunOcrPeakText(self) -> str:
        snapshot = self._drafts.last_run_snapshot
        return peak_text(snapshot.ocr_peak_seconds if snapshot else None)

    @Property(str, notify=stateChanged)
    def lastRunLlmPeakText(self) -> str:
        snapshot = self._drafts.last_run_snapshot
        return peak_text(snapshot.llm_peak_seconds if snapshot else None)

    @Property(int, notify=stateChanged)
    def lastRunCanvasWidth(self) -> int:
        return canvas_size(self._drafts.last_run_snapshot)[0]

    @Property(int, notify=stateChanged)
    def lastRunCanvasHeight(self) -> int:
        return canvas_size(self._drafts.last_run_snapshot)[1]

    def _snapshot_entries(self) -> list[dict[str, object]]:
        return snapshot_entries(self._drafts.last_run_snapshot)

    profileRevision = _field_property(int, "_drafts.profile_revision", stateChanged)

    # ----- monitor and capture ----------------------------------------

    @Property(list, notify=stateChanged)
    def monitorNames(self) -> list[str]:
        return [
            f"{index}: {name} · {width}×{height} · {scale:g}x"
            for index, (name, width, height, scale) in enumerate(self._monitor_details)
        ]

    @Property(list, notify=stateChanged)
    def monitorDisplayNames(self) -> list[str]:
        labels = []
        for index, (name, width, height, scale) in enumerate(self._monitor_details, start=1):
            parts = [f"显示器 {index}"]
            if name.strip():
                parts.append(name.strip())
            parts.append(f"{width}×{height}")
            if scale != 1:
                parts.append(f"{scale:g}x")
            labels.append(" · ".join(parts))
        return labels

    monitorIndex = _field_property(int, "_drafts.monitor_index", stateChanged)
    customRegion = _field_property(bool, "_drafts.custom_region", stateChanged)
    captureDirty = _field_property(bool, "_drafts.capture_dirty", stateChanged)

    @Property(int, notify=stateChanged)
    def captureLeft(self) -> int:
        return self._capture_pixels()[0]

    @Property(int, notify=stateChanged)
    def captureTop(self) -> int:
        return self._capture_pixels()[1]

    @Property(int, notify=stateChanged)
    def captureWidth(self) -> int:
        return self._capture_pixels()[2]

    @Property(int, notify=stateChanged)
    def captureHeight(self) -> int:
        return self._capture_pixels()[3]

    @Property(int, notify=stateChanged)
    def captureDisplayWidth(self) -> int:
        return self._selected_display_size()[0]

    @Property(int, notify=stateChanged)
    def captureDisplayHeight(self) -> int:
        return self._selected_display_size()[1]

    @Property(str, notify=stateChanged)
    def captureSummary(self) -> str:
        if not self._drafts.custom_region:
            return f"显示器 {self._drafts.monitor_index} · 整个显示器"
        return (
            f"显示器 {self._drafts.monitor_index} · "
            f"{self.captureWidth}×{self.captureHeight} · "
            f"左 {self.captureLeft} · 上 {self.captureTop}"
        )

    @Property(list, notify=stateChanged)
    def detectionQualityNames(self) -> list[str]:
        return [label for label, _scale in _DETECTION_QUALITY_PRESETS]

    detectionQualityIndex = _field_property(int, "_drafts.detection_quality_index", stateChanged)

    @Property(int, notify=stateChanged)
    def detectionMaxSide(self) -> int:
        _label, scale = _DETECTION_QUALITY_PRESETS[self._drafts.detection_quality_index]
        return _detection_max_side_for_display(self._selected_display_long_side(), scale)

    @Property(str, notify=stateChanged)
    def detectionQualitySummary(self) -> str:
        label, _scale = _DETECTION_QUALITY_PRESETS[self._drafts.detection_quality_index]
        return f"{label} · {self.detectionMaxSide} px"

    @Property(bool, notify=stateChanged)
    def textMergeAllowed(self) -> bool:
        return self._text_merge_allowed()

    @Property(list, notify=stateChanged)
    def ocrDeviceNames(self) -> list[str]:
        return list(self._ocr_devices.names)

    @Property(list, notify=stateChanged)
    def ocrDeviceValues(self) -> list[str]:
        return list(self._ocr_devices.values)

    @Property(list, notify=stateChanged)
    def ocrDeviceAvailability(self) -> list[bool]:
        return [
            value in self._ocr_devices.available
            for value in self._ocr_devices.values
        ]

    ocrDevice = _field_property(str, "_drafts.ocr_device", stateChanged)

    @Property(str, notify=stateChanged)
    def ocrStatus(self) -> str:
        if self._drafts.ocr_device and self._drafts.ocr_device not in self._ocr_devices.available:
            return f"{self._drafts.ocr_device}（当前不可用）"
        return self._drafts.ocr_device or "检测中"

    ocrFilterEnabled = _field_property(bool, "_drafts.ocr_filter_enabled", stateChanged)

    @Property(bool, notify=stateChanged)
    def ocrIsJapanese(self) -> bool:
        return is_japanese_ocr_language(self._drafts.config.ocr.language)

    ocrTranslateHanOnly = _field_property(bool, "_drafts.ocr_translate_han_only", stateChanged)
    ocrMergeEnabled = _field_property(bool, "_drafts.ocr_merge_enabled", stateChanged)

    # ----- translation and overlay -----------------------------------

    backend = _field_property(str, "_drafts.backend", stateChanged)

    @Property(list, notify=stateChanged)
    def builtinModelNames(self) -> list[str]:
        return [model.display_name for model in BUILTIN_MODELS]

    @Property(list, notify=stateChanged)
    def builtinModelIds(self) -> list[str]:
        return [model.model_id for model in BUILTIN_MODELS]

    builtinModel = _field_property(str, "_drafts.builtin_model", stateChanged)

    @Property(list, notify=stateChanged)
    def builtinDeviceNames(self) -> list[str]:
        return list(self._builtin_devices.names)

    @Property(list, notify=stateChanged)
    def builtinDeviceValues(self) -> list[str]:
        return list(self._builtin_devices.values)

    @Property(list, notify=stateChanged)
    def builtinDeviceAvailability(self) -> list[bool]:
        return [
            value in self._builtin_devices.available
            for value in self._builtin_devices.values
        ]

    builtinCudaDevice = _field_property(str, "_drafts.builtin_cuda_device", stateChanged)
    builtinParallel = _field_property(int, "_drafts.builtin_parallel", stateChanged)

    @Property(list, notify=stateChanged)
    def builtinKvCacheOptions(self) -> list[str]:
        return ["f16", "q8_0"]

    builtinKvCacheType = _field_property(str, "_drafts.builtin_kv_cache_type", stateChanged)

    @Property(str, notify=stateChanged)
    def builtinContextSummary(self) -> str:
        total = self._drafts.builtin_parallel * BUILTIN_CONTEXT_PER_SLOT
        return (
            f"每槽固定 {BUILTIN_CONTEXT_PER_SLOT} tokens · "
            f"总 ctx-size {total} · 最大输出固定 {BUILTIN_MAX_OUTPUT_TOKENS} tokens"
        )

    def _environment_api_key_name(self) -> str | None:
        environment_name = self._drafts.config.translation.api_key_env
        if os.environ.get(environment_name, "").strip():
            return environment_name
        if (
            environment_name == API_KEY_ENV
            and os.environ.get(LEGACY_API_KEY_ENV, "").strip()
        ):
            return LEGACY_API_KEY_ENV
        return None

    baseUrl = _field_property(str, "_drafts.base_url", stateChanged)

    @Property(bool, notify=stateChanged)
    def apiKeyConfigured(self) -> bool:
        return (
            bool(self._drafts.api_key.strip())
            or self._environment_api_key_name() is not None
        )

    @Property(bool, notify=stateChanged)
    def apiKeyOverrideConfigured(self) -> bool:
        return bool(self._drafts.api_key.strip())

    @Property(str, notify=stateChanged)
    def apiKeyStatusText(self) -> str:
        if self._drafts.api_key.strip():
            return "已在本地配置中设置 · 输入将替换"
        environment_name = self._environment_api_key_name()
        if environment_name is not None:
            return f"已通过环境变量 {environment_name} 设置"
        return f"未配置 · 也可使用环境变量 {self._drafts.config.translation.api_key_env}"

    model = _field_property(str, "_drafts.model", stateChanged)

    @Property(list, notify=stateChanged)
    def modelNames(self) -> list[str]:
        return list(self._api_models.model_ids)

    maxConcurrency = _field_property(int, "_drafts.max_concurrency", stateChanged)
    customPrompt = _field_property(str, "_drafts.custom_prompt", stateChanged)
    connectionState = _field_property(str, "_api_models.connection_state", stateChanged)

    @Property(str, notify=stateChanged)
    def localModelStatus(self) -> str:
        return self._local_models.status(self._drafts.builtin_model)

    def _local_model_capabilities(self) -> tuple[bool, bool]:
        return self._local_models.capabilities(self._drafts.builtin_model)

    @Property(bool, notify=stateChanged)
    def localModelReady(self) -> bool:
        ready, _files_exist = self._local_model_capabilities()
        return ready

    @Property(bool, notify=stateChanged)
    def modelFilesExist(self) -> bool:
        _ready, files_exist = self._local_model_capabilities()
        return files_exist

    @Property(bool, notify=stateChanged)
    def canDownloadBuiltinModel(self) -> bool:
        return self.downloading or not self.localModelReady

    @Property(bool, notify=stateChanged)
    def canDeleteBuiltinModel(self) -> bool:
        return self.modelFilesExist and not self.downloading

    @Property(str, notify=stateChanged)
    def modelInstallActionText(self) -> str:
        if self.downloading:
            return "取消下载"
        if self.localModelReady:
            return "已下载"
        return "下载并使用"

    downloadProgress = _field_property(int, "_local_models.progress", stateChanged)
    downloading = _field_property(bool, "_local_models.downloading", stateChanged)

    @Property(str, notify=overlayPreviewChanged)
    def blurMode(self) -> str:
        return (
            _BLUR_MODE_DARK
            if self._drafts.overlay_opacity > 0
            else _BLUR_MODE_ONLY
        )

    overlayOpacity = _field_property(float, "_drafts.overlay_opacity", overlayPreviewChanged)
    overlayFontPath = _field_property(str, "_drafts.overlay_font_path", stateChanged)
    overlayOutlineEnabled = _field_property(bool, "_drafts.overlay_outline_enabled", stateChanged)
    browserOverlayEnabled = _field_property(bool, "_drafts.browser_overlay_enabled", stateChanged)
    browserOverlayUrl = _field_property(str, "_drafts.config.recording.browser_overlay_url", stateChanged)

    @Property(QFont, notify=stateChanged)
    def overlayFont(self) -> QFont:
        if self._drafts.inline_font_path is None:
            return make_overlay_font(legacy_overlay_font_family(self.overlayFontPath))
        face = overlay_font_file_face(self.overlayFontPath)
        family = face.family if face else default_overlay_font_family()
        return make_overlay_font(family, face)

    @Slot(QFont, int, result=QFont)
    def overlayFontAtSize(self, font: QFont, pixel_size: int) -> QFont:
        sized_font = QFont(font)
        sized_font.setPixelSize(pixel_size)
        return sized_font

    @Property(str, notify=stateChanged)
    def overlayFontLabel(self) -> str:
        if not self.overlayFontPath:
            return "默认字体"
        filename = Path(self.overlayFontPath).name
        if not overlay_font_file_face(self.overlayFontPath):
            return f"字体不可用，已使用默认字体 · {filename}"
        return filename

    @Property(QColor, notify=stateChanged)
    def overlayTextColor(self) -> QColor:
        return QColor(self._drafts.overlay_text_color)

    @Property(QColor, notify=stateChanged)
    def overlayOutlineColor(self) -> QColor:
        return QColor(self._drafts.overlay_outline_color)

    @Property(str, notify=overlayPreviewChanged)
    def overlayStatus(self) -> str:
        percentage = int(self._drafts.overlay_opacity * 100 + 0.5)
        background = (
            f"模糊 + {percentage}% 黑色遮罩"
            if self._drafts.overlay_opacity > 0
            else "仅模糊"
        )
        return (
            f"背景：{background} · "
            f"OBS 译文源：{'开启' if self._drafts.browser_overlay_enabled else '关闭'}"
        )

    # ----- scheduling, cache and diagnostics -------------------------

    @Property(int, notify=stateChanged)
    def triggerMethodIndex(self) -> int:
        if self._drafts.trigger_mode == "mouse_dwell":
            return 2
        return 1 if self._drafts.dynamic_roi_enabled else 0

    mouseDwellMs = _field_property(int, "_drafts.mouse_dwell_ms", stateChanged)
    dynamicRoiEnabled = _field_property(bool, "_drafts.dynamic_roi_enabled", stateChanged)
    changePollFps = _field_property(int, "_drafts.change_poll_fps", stateChanged)
    roiResponseTargetMs = _field_property(int, "_drafts.roi_response_target_ms", stateChanged)
    clearAfterMs = _field_property(int, "_drafts.clear_after_ms", stateChanged)
    subtitleRecheckPercent = _field_property(
        int, "_drafts.subtitle_recheck_percent", subtitleRecheckPercentChanged
    )
    settleRescanMs = _field_property(int, "_drafts.settle_rescan_ms", stateChanged)
    idleRescanMs = _field_property(int, "_drafts.idle_rescan_ms", stateChanged)
    ocrCooldownMs = _field_property(int, "_drafts.ocr_cooldown_ms", stateChanged)
    debugEnabled = _field_property(bool, "_drafts.debug_enabled", stateChanged)

    @Property(str, notify=stateChanged)
    def profileDirectory(self) -> str:
        return str(self._drafts.profile.directory) if self._drafts.profile else "暂无 Profile"

    automaticEntries = _field_property(int, "_drafts.cache_stats.automatic_entries", stateChanged)
    automaticHits = _field_property(int, "_drafts.cache_stats.automatic_hits", stateChanged)
    manualCorrections = _field_property(int, "_drafts.cache_stats.manual_corrections", stateChanged)
    manualHits = _field_property(int, "_drafts.cache_stats.manual_hits", stateChanged)

    @Property(str, notify=stateChanged)
    def infoText(self) -> str:
        if self._drafts.profile is None:
            return "暂无真实 Profile 数据。请从 HOME 新建或选择一个配置。"
        capture = self._drafts.profile.capture_settings
        region = ", ".join(f"{value:.2%}" for value in capture.region_ratio)
        details = self.profileDiagnosticSummary
        return (
            f"配置：{details['name']}\n"
            f"内部 ID：{details['id']}\n"
            f"目录：{self._drafts.profile.directory}\n"
            f"显示器：{details['monitor']}\n"
            f"字幕区域比例（左、上、宽、高）：{region}\n"
            f"配置提示词：{details['prompt']}\n"
            f"术语：{len(self._drafts.profile.glossary)} 条\n"
            f"模型缓存：{self.automaticEntries} 条，命中 {self.automaticHits} 次\n"
            f"人工修订：{self.manualCorrections} 条，命中 {self.manualHits} 次"
        )

    @Property("QVariantMap", notify=stateChanged)
    def profileDiagnosticSummary(self) -> dict[str, str]:
        profile = self._drafts.profile
        if profile is None:
            return {}
        capture = profile.capture_settings
        return {
            "name": profile.display_name,
            "id": profile.profile_id,
            "monitor": str(capture.monitor_index) if capture.monitor_index is not None else "未设置",
            "region": (
                "整个显示器" if capture.region_ratio == FULL_SCREEN_REGION
                else ", ".join(f"{value:.2%}" for value in capture.region_ratio)
            ),
            "prompt": "已设置" if profile.custom_prompt else "未设置",
        }

    @Property(list, notify=stateChanged)
    def glossaryEntries(self) -> list[dict[str, str]]:
        return [row.copy() for row in self._drafts.glossary]

    glossaryDirty = _field_property(bool, "_drafts.glossary_dirty", stateChanged)

    @Property(list, notify=stateChanged)
    def correctionEntries(self) -> list[dict[str, str]]:
        return [row.copy() for row in self._drafts.corrections]

    correctionsDirty = _field_property(bool, "_drafts.corrections_dirty", stateChanged)

    @Property(str, notify=stateChanged)
    def logTail(self) -> str:
        return _log_tail(self._live.log_path)

    @Property("QVariantMap", notify=stateChanged)
    def latencyDiagnostics(self) -> dict[str, str | bool]:
        return read_latency_diagnostics(self._live.log_path)

    # ----- navigation, profiles and theme ----------------------------

    @Slot(str)
    def setPage(self, page: str) -> None:
        if page not in {"HOME", "CAPTURE", "OCR", "TRANSLATION", "OVERLAY", "CACHE", "SETTINGS"}:
            return
        if page == self._current_page:
            return
        self._current_page = page
        self._emit_state()

    @Slot(int)
    def selectProfile(self, index: int) -> None:
        if not 0 <= index < len(self._drafts.profiles):
            return
        self._drafts.load(self._drafts.profiles[index].profile_id, index)

    @Slot()
    def refreshProfiles(self) -> None:
        self._refresh_profiles()

    def _refresh_profiles(self, preferred_id: str | None = None) -> bool:
        return self._drafts.refresh(preferred_id)

    @Slot(str)
    def createProfile(self, display_name: str) -> None:
        self._drafts.create(display_name)

    @Slot(str)
    def deleteProfile(self, profile_id: str) -> None:
        self._drafts.delete(profile_id, live_active=self.running or self._live.stop_requested)

    @Slot(str)
    def deleteProfileById(self, profile_id: str) -> None:
        """Delete the exact profile entry confirmed from the home list."""
        self._drafts.delete(
            profile_id,
            live_active=self.running or self._live.stop_requested,
            allow_noncurrent=True,
        )

    def _remember_profile(self, profile_id: str) -> None:
        if profile_id == self._last_profile_id:
            return
        try:
            save_gui_preferences(
                self._config_path,
                GuiPreferences(
                    theme=self._theme_preference,
                    skin=self._skin_preference,
                    start_with_windows=self._start_with_windows,
                    hotkey=self._hotkey,
                    hotkey_behavior=self._hotkey_behavior,
                    last_profile_id=profile_id,
                ),
            )
        except (GuiSettingsError, OSError) as exc:
            self._show_error("保存上次使用的配置失败", exc)
            return
        self._last_profile_id = profile_id

    def _reload_last_run_snapshot(self) -> None:
        self._drafts.reload_snapshot()
        self._emit_state()

    @Slot(str)
    def setTheme(self, value: str) -> None:
        if value not in {option[0] for option in THEME_OPTIONS}:
            return
        if value == self._theme_preference:
            return
        try:
            save_gui_preferences(
                self._config_path,
                GuiPreferences(
                    theme=value,
                    skin=self._skin_preference,
                    start_with_windows=self._start_with_windows,
                    hotkey=self._hotkey,
                    hotkey_behavior=self._hotkey_behavior,
                    last_profile_id=self._last_profile_id,
                ),
            )
        except (GuiSettingsError, OSError) as exc:
            self._show_error("保存界面主题失败", exc)
            return
        self._theme_preference = value
        app = QApplication.instance()
        self._effective_theme = effective_theme(
            value,
            app,
            skin=self._skin_preference,
        )
        self._notice(
            f"界面已切换为“{dict(THEME_OPTIONS).get(value, value)}”并保存",
            "success",
        )

    @Slot(str)
    def setSkin(self, value: str) -> None:
        if value not in {option[0] for option in SKIN_OPTIONS}:
            return
        if value == self._skin_preference:
            return
        try:
            save_gui_preferences(
                self._config_path,
                GuiPreferences(
                    theme=self._theme_preference,
                    skin=value,
                    start_with_windows=self._start_with_windows,
                    hotkey=self._hotkey,
                    hotkey_behavior=self._hotkey_behavior,
                    last_profile_id=self._last_profile_id,
                ),
            )
        except (GuiSettingsError, OSError) as exc:
            self._show_error("保存界面皮肤失败", exc)
            return
        self._skin_preference = value
        app = QApplication.instance()
        self._effective_theme = effective_theme(
            self._theme_preference,
            app,
            skin=value,
        )
        self._notice(
            f"界面皮肤已切换为“{dict(SKIN_OPTIONS).get(value, value)}”并保存",
            "success",
        )

    @Slot(bool)
    def setStartWithWindows(self, value: bool) -> None:
        value = bool(value)
        if value == self._start_with_windows:
            return
        try:
            previous_entry = startup_entry()
            registry_changed = False
            set_startup_enabled(self._config_path.parent, value)
            registry_changed = True
            try:
                save_gui_preferences(
                    self._config_path,
                    GuiPreferences(
                        theme=self._theme_preference,
                        skin=self._skin_preference,
                        start_with_windows=value,
                        hotkey=self._hotkey,
                        hotkey_behavior=self._hotkey_behavior,
                        last_profile_id=self._last_profile_id,
                    ),
                )
            except Exception:
                if registry_changed:
                    restore_startup_entry(previous_entry)
                raise
        except (GuiRuntimeError, GuiSettingsError, OSError) as exc:
            self._show_error("保存开机启动设置失败", exc)
            return
        self._start_with_windows = value
        self._notice("已开启登录后进入托盘" if value else "已关闭开机启动", "success")

    @Slot(str)
    def setHotkey(self, value: str) -> None:
        try:
            preferences = GuiPreferences(
                theme=self._theme_preference,
                skin=self._skin_preference,
                start_with_windows=self._start_with_windows,
                hotkey=value,
                hotkey_behavior=self._hotkey_behavior,
                last_profile_id=self._last_profile_id,
            )
            if preferences.hotkey == self._hotkey:
                return
            if self._hotkey_registrar is not None:
                self._hotkey_registrar(preferences.hotkey)
            try:
                save_gui_preferences(self._config_path, preferences)
            except Exception:
                if self._hotkey_registrar is not None:
                    self._hotkey_registrar(self._hotkey)
                raise
        except (GuiRuntimeError, GuiSettingsError, OSError) as exc:
            self._show_error("保存全局快捷键失败", exc)
            return
        self._hotkey = preferences.hotkey
        self.hotkeyChanged.emit(self._hotkey)
        self._notice(f"全局快捷键已设为 {self._hotkey}", "success")

    @Slot(str)
    def setHotkeyBehavior(self, value: str) -> None:
        try:
            preferences = GuiPreferences(
                theme=self._theme_preference,
                skin=self._skin_preference,
                start_with_windows=self._start_with_windows,
                hotkey=self._hotkey,
                hotkey_behavior=value,
                last_profile_id=self._last_profile_id,
            )
            if preferences.hotkey_behavior == self._hotkey_behavior:
                return
            save_gui_preferences(self._config_path, preferences)
        except (GuiSettingsError, OSError) as exc:
            self._show_error("保存快捷键行为失败", exc)
            return
        self._hotkey_behavior = preferences.hotkey_behavior
        label = dict(HOTKEY_BEHAVIOR_OPTIONS).get(
            self._hotkey_behavior,
            self._hotkey_behavior,
        )
        self._notice(f"快捷键行为已设为“{label}”并保存", "success")

    def set_hotkey_registrar(
        self,
        registrar: Callable[[str], None] | None,
    ) -> None:
        """Install the host-owned native registration transaction callback."""

        self._hotkey_registrar = registrar

    @Slot(bool)
    def setReducedMotion(self, value: bool) -> None:
        value = bool(value)
        if value == self._reduced_motion:
            return
        self._reduced_motion = value
        self._emit_state()

    def _system_theme_changed(self, *_args: object) -> None:
        if self._theme_preference != "system" or self._skin_preference == SKIN_DOHNA:
            return
        app = QApplication.instance()
        if app is not None:
            self._effective_theme = effective_theme(
                self._theme_preference,
                app,
                skin=self._skin_preference,
            )
            self._emit_state()

    # ----- capture and OCR --------------------------------------------

    def _display_geometry_changed(self, *_args: Any) -> None:
        self._refresh_monitors()
        self._emit_state()

    def _capture_pixels(self) -> tuple[int, int, int, int]:
        size = self._selected_display_size()
        if not self._drafts.custom_region or min(size) <= 0:
            return 0, 0, 0, 0
        left, top, right, bottom = region_to_pixels(self._drafts.capture_region_ratio, size)
        return left, top, right - left, bottom - top

    def _refresh_monitors(self) -> None:
        app = QApplication.instance()
        screens = app.screens() if app is not None else []
        self._monitor_values = list(range(len(screens)))
        self._monitor_details = []
        for screen in screens:
            geometry = screen.geometry()
            scale = max(1.0, float(screen.devicePixelRatio()))
            capture_width = max(1, round(geometry.width() * scale))
            capture_height = max(1, round(geometry.height() * scale))
            self._monitor_details.append((screen.name(), capture_width, capture_height, scale))
        if self._monitor_values and self._drafts.monitor_index not in self._monitor_values:
            self._drafts.monitor_index = 0

    @Slot(int)
    def setMonitorIndex(self, index: int) -> None:
        if 0 <= index < len(self._monitor_values) and index != self._drafts.monitor_index:
            self._drafts.monitor_index = index
            self._mark_capture_dirty()

    @Slot(bool)
    def setCustomRegion(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._drafts.custom_region:
            return
        self._drafts.custom_region = enabled
        if not self._drafts.custom_region:
            self._drafts.capture_region_ratio = FULL_SCREEN_REGION
        self._mark_capture_dirty()

    @Slot(int, int, int, int, result=bool)
    def setCaptureRegion(self, left: int, top: int, width: int, height: int) -> bool:
        custom = width > 0 and height > 0
        try:
            ratio = (
                pixels_to_region_ratio((left, top, width, height), self._selected_display_size())
                if custom else FULL_SCREEN_REGION
            )
        except ValueError as exc:
            self._show_error("捕获区域无效", exc)
            return False
        if ratio == self._drafts.capture_region_ratio and custom == self._drafts.custom_region:
            return True
        self._drafts.capture_region_ratio = ratio
        self._drafts.custom_region = custom
        self._mark_capture_dirty()
        return True

    @Slot()
    def selectRegion(self) -> None:
        if self._drafts.profile is None:
            self._show_error("无法框选区域", "请先选择一个 Profile")
            return
        if not 0 <= self._drafts.monitor_index < len(self._monitor_values):
            self._show_error("无法框选区域", "当前显示器不可用")
            return
        self.regionSelectionRequested.emit(self._drafts.monitor_index)

    @Slot(int, int, int, int)
    def acceptRegionSelection(
        self,
        left: int,
        top: int,
        width: int,
        height: int,
    ) -> None:
        if self.setCaptureRegion(left, top, width, height):
            self.saveCapture()

    @Slot()
    def cancelRegionSelection(self) -> None:
        self._notice("已取消框选", "neutral")

    @Slot()
    def useFullScreen(self) -> None:
        self.setCustomRegion(False)
        self.saveCapture()

    def _save_capture(self, *, announce: bool) -> bool:
        return self._drafts.save_capture(announce=announce)

    @Slot(result=bool)
    def saveCapture(self) -> bool:
        return self._save_capture(announce=True)

    @Slot()
    def probeOcrDevices(self) -> None:
        self._device_probe.start()

    def _set_ocr_device_choices(self, devices: tuple[tuple[str, str], ...], error: str | None) -> None:
        self._ocr_devices = DeviceChoices.for_selection(devices, self._drafts.ocr_device)
        self._builtin_devices = DeviceChoices.for_selection(
            (FOLLOW_OCR, *devices), self._drafts.builtin_cuda_device,
        )
        if error:
            self._set_status(f"OCR 硬件检测失败：{error}", "warning")
        elif devices:
            self._set_status(f"已发现 {len(devices)} 张 NVIDIA GPU", "success")
        else:
            self._set_status("未检测到可用的 NVIDIA GPU；启动时仍会再次校验", "warning")
        self._emit_state()

    @Slot(str)
    def setOcrDevice(self, value: str) -> None:
        if value in self._ocr_devices.available:
            self._drafts.set_runtime_value("ocr_device", value)

    @Slot(bool)
    def setOcrFilterEnabled(self, value: bool) -> None:
        value = bool(value)
        self._drafts.set_runtime_value("ocr_filter_enabled", value)

    @Slot(bool)
    def setOcrTranslateHanOnly(self, value: bool) -> None:
        value = bool(value)
        self._drafts.set_runtime_value("ocr_translate_han_only", value)

    @Slot(bool)
    def setOcrMergeEnabled(self, value: bool) -> None:
        value = bool(value) and self._text_merge_allowed()
        self._drafts.set_runtime_value("ocr_merge_enabled", value)

    @Slot(int)
    def setDetectionQualityIndex(self, value: int) -> None:
        self._drafts.set_detection_quality_index(value)

    def _selected_display_size(self) -> tuple[int, int]:
        return self._display_size(self._drafts.monitor_index)

    @staticmethod
    def _display_size(monitor_index: int) -> tuple[int, int]:
        app = QApplication.instance()
        screens = app.screens() if app is not None else []
        if 0 <= monitor_index < len(screens):
            screen = screens[monitor_index]
            geometry = screen.geometry()
            scale = max(1.0, float(screen.devicePixelRatio()))
            return (
                max(1, round(geometry.width() * scale)),
                max(1, round(geometry.height() * scale)),
            )
        return 0, 0

    def _selected_display_long_side(self) -> int:
        width, height = self._selected_display_size()
        if width > 0 and height > 0:
            return max(width, height)
        return max(_DETECTION_MIN_SIDE, self._drafts.config.ocr.detection_max_side * 2)

    def _text_merge_allowed(self) -> bool:
        return self._drafts.text_merge_allowed()

    def _restore_detection_quality_from_config(self) -> None:
        self._drafts.restore_detection_quality()

    # ----- translation, overlay and settings drafts ------------------

    @Slot(str)
    def setBackend(self, value: str) -> None:
        if self.downloading:
            return
        if value in {"external", "builtin"}:
            self._drafts.set_runtime_value("backend", value)

    @Slot(str)
    def setBuiltinModel(self, value: str) -> None:
        if self.downloading:
            return
        if value in [model.model_id for model in BUILTIN_MODELS]:
            self._drafts.set_runtime_value("builtin_model", value)

    @Slot(str)
    def setBuiltinCudaDevice(self, value: str) -> None:
        if value in self._builtin_devices.available:
            self._drafts.set_runtime_value("builtin_cuda_device", value)

    @Slot(int)
    def setBuiltinParallel(self, value: int) -> None:
        value = max(1, min(BUILTIN_PARALLEL_MAX, int(value)))
        self._drafts.set_runtime_value("builtin_parallel", value)

    @Slot(str)
    def setBuiltinKvCacheType(self, value: str) -> None:
        if value in BUILTIN_KV_CACHE_TYPES:
            self._drafts.set_runtime_value("builtin_kv_cache_type", value)

    @Slot(str)
    def setBaseUrl(self, value: str) -> None:
        self._drafts.set_runtime_value("base_url", value)

    @Slot(str)
    def setApiKey(self, value: str) -> None:
        self._drafts.set_runtime_value("api_key", value)

    @Slot()
    def clearApiKey(self) -> None:
        self.setApiKey("")

    @Slot(str)
    def setModel(self, value: str) -> None:
        self._drafts.set_runtime_value("model", value)

    @Slot(int)
    def setMaxConcurrency(self, value: int) -> None:
        value = max(1, min(32, int(value)))
        self._drafts.set_runtime_value("max_concurrency", value)

    @Slot(str)
    def setCustomPrompt(self, value: str) -> None:
        if value == self._drafts.custom_prompt:
            return
        self._drafts.custom_prompt = value
        self._drafts.prompt_dirty = True
        self._emit_state()

    @Slot(str)
    def setBlurMode(self, value: str) -> None:
        if value == _BLUR_MODE_DARK:
            self.setOverlayOpacity(DEFAULT_DARK_OVERLAY_OPACITY)
        elif value == _BLUR_MODE_ONLY:
            self.setOverlayOpacity(0.0)

    @Slot(float)
    def setOverlayOpacity(self, value: float) -> None:
        value = round(max(0.0, min(1.0, float(value))), 2)
        was_dirty = self.settingsDirty
        if self._drafts.set_runtime_value("overlay_opacity", value, notify=False):
            self.overlayPreviewChanged.emit()
            if not was_dirty:
                self.settingsDirtyChanged.emit()

    @Slot(QUrl)
    def setOverlayFontFile(self, url: QUrl) -> None:
        if not self.hasProfile:
            return
        path = Path(url.toLocalFile())
        if not url.isLocalFile() or path.suffix.lower() not in {".ttf", ".otf"}:
            self._notice("请选择本地 .ttf 或 .otf 字体文件", "warning")
            return
        if not overlay_font_file_face(path):
            self._notice(f"无法加载字体：{path.name}", "warning")
            return
        self._drafts.set_runtime_value("inline_font_path", str(path))

    @Slot()
    def resetOverlayFont(self) -> None:
        if self.overlayFontPath:
            self._drafts.set_runtime_value("inline_font_path", "")

    @Slot(QColor)
    def setOverlayTextColor(self, value: QColor) -> None:
        if value.isValid() and value != self.overlayTextColor:
            self._drafts.set_runtime_value("overlay_text_color", value.name(QColor.NameFormat.HexArgb))

    @Slot(bool)
    def setOverlayOutlineEnabled(self, value: bool) -> None:
        self._drafts.set_runtime_value("overlay_outline_enabled", value)

    @Slot(QColor)
    def setOverlayOutlineColor(self, value: QColor) -> None:
        if value.isValid() and value != self.overlayOutlineColor:
            self._drafts.set_runtime_value("overlay_outline_color", value.name(QColor.NameFormat.HexArgb))

    @Slot(bool)
    def setBrowserOverlayEnabled(self, value: bool) -> None:
        value = bool(value)
        self._drafts.set_runtime_value("browser_overlay_enabled", value)

    @Slot(bool)
    def setDynamicRoiEnabled(self, value: bool) -> None:
        self.setTriggerMethodIndex(1 if value else 0)

    @Slot(int)
    def setTriggerMethodIndex(self, index: int) -> None:
        if index not in (0, 1, 2):
            return
        mode = "mouse_dwell" if index == 2 else "continuous"
        roi_enabled = index != 0
        if mode == self._drafts.trigger_mode and roi_enabled == self._drafts.dynamic_roi_enabled:
            return
        self._drafts.trigger_mode = mode
        self._drafts.dynamic_roi_enabled = roi_enabled
        self._mark_runtime_dirty()

    @Slot(int)
    def setMouseDwellMs(self, value: int) -> None:
        value = max(0, min(10000, int(value)))
        self._drafts.set_runtime_value("mouse_dwell_ms", value)

    @Slot(int)
    def setChangePollFps(self, value: int) -> None:
        value = max(1, min(MAX_CHANGE_POLL_FPS, int(value)))
        self._drafts.set_runtime_value("change_poll_fps", value)

    @Slot(int)
    def setRoiResponseTargetMs(self, value: int) -> None:
        value = max(100, min(5000, int(value)))
        self._drafts.set_runtime_value("roi_response_target_ms", value)

    @Slot(int)
    def setClearAfterMs(self, value: int) -> None:
        value = max(50, min(1000, int(value)))
        self._drafts.set_runtime_value("clear_after_ms", value)

    @Slot(int)
    def setSubtitleRecheckPercent(self, value: int) -> None:
        value = max(0, min(MAX_SUBTITLE_RECHECK_PERCENT, value))
        was_dirty = self.settingsDirty
        if self._drafts.set_runtime_value("subtitle_recheck_percent", value, notify=False):
            self.subtitleRecheckPercentChanged.emit()
            if not was_dirty:
                self.settingsDirtyChanged.emit()

    @Slot(int)
    def setSettleRescanMs(self, value: int) -> None:
        value = max(0, min(60000, int(value)))
        self._drafts.set_runtime_value("settle_rescan_ms", value)

    @Slot(int)
    def setIdleRescanMs(self, value: int) -> None:
        value = max(0, min(60000, int(value)))
        self._drafts.set_runtime_value("idle_rescan_ms", value)

    @Slot(int)
    def setOcrCooldownMs(self, value: int) -> None:
        value = max(0, min(10000, int(value)))
        self._drafts.set_runtime_value("ocr_cooldown_ms", value)

    @Slot(bool)
    def setDebugEnabled(self, value: bool) -> None:
        value = bool(value)
        self._drafts.set_runtime_value("debug_enabled", value)

    def _translation_candidate(self, *, require_model: bool = True) -> TranslationConfig:
        return self._drafts.translation_candidate(require_model=require_model)

    def _ocr_candidate(self) -> OcrConfig:
        return self._drafts.ocr_candidate()

    def _live_candidate(self) -> LiveConfig:
        return self._drafts.live_candidate()

    def _save_runtime_settings(self, *, announce: bool) -> bool:
        return self._drafts.save_runtime_settings(announce=announce)

    @Slot(result=bool)
    def saveRuntimeSettings(self) -> bool:
        return self._save_runtime_settings(announce=True)

    def _save_custom_prompt(self, *, announce: bool) -> bool:
        return self._drafts.save_custom_prompt(announce=announce)

    @Slot(result=bool)
    def saveCustomPrompt(self) -> bool:
        return self._save_custom_prompt(announce=True)

    @Slot(result=bool)
    def saveAll(self) -> bool:
        if self._drafts.profile is None:
            self._show_error("保存失败", "请先选择一个 Profile")
            return False
        if not self._save_runtime_settings(announce=False):
            return False
        if not self._save_custom_prompt(announce=False):
            return False
        if not self._save_capture(announce=False):
            return False
        self._notice("已应用运行设置、配置提示词和捕获区域")
        return True

    @Slot()
    def resetCustomPrompt(self) -> None:
        self._drafts.custom_prompt = ""
        self._drafts.prompt_dirty = True
        self._notice("已恢复内置默认提示词；保存更改后生效", "neutral")

    @Slot()
    def testConnection(self) -> None:
        self._api_models.start(lambda: self._translation_candidate(require_model=False))

    def _apply_discovered_model(self, model: str) -> None:
        self._drafts.model = model

    def _models_loaded(self, reply: QNetworkReply, requested_url: str) -> None:
        self._api_models.models_loaded(reply, requested_url)

    # ----- local model installation ----------------------------------

    @Slot()
    def downloadBuiltinModel(self) -> None:
        self._local_models.download(self._drafts.builtin_model, lambda: self.localModelReady)

    @Slot(bool)
    def deleteBuiltinModel(self, confirmed: bool) -> None:
        self._local_models.delete(self._drafts.builtin_model, confirmed, lambda: self.modelFilesExist)

    def _check_local_install_events(self) -> None:
        self._local_models.check_install_events()

    # ----- glossary, corrections and cache ----------------------------

    @Slot("QVariantList")
    def setGlossaryDraft(self, value: object) -> None:
        self._drafts.set_glossary_draft(value)

    @Slot("QVariantList")
    def setCorrectionsDraft(self, value: object) -> None:
        self._drafts.set_corrections_draft(value)

    @Slot("QVariantList")
    def saveGlossary(self, value: object) -> None:
        self._drafts.save_glossary(value)

    @Slot("QVariantList")
    def saveCorrections(self, value: object) -> None:
        self._drafts.save_corrections(value)

    @Slot()
    def refreshStats(self) -> None:
        self._drafts.refresh_stats()

    def _set_cache_stats(self, stats: CacheStats) -> None:
        self._drafts.set_cache_stats(stats)

    # ----- live process ------------------------------------------------

    @Slot()
    def hideWorkbench(self) -> None:
        """Request the host to hide the workbench while live translation runs."""

        if self.running:
            self.workbenchHideRequested.emit()

    def _set_run_state(self, text: str, tone: str, running: bool) -> None:
        self._live.set_run_state(text, tone)

    @Slot()
    def toggleLive(self) -> None:
        if self.running:
            self.stopLive()
        else:
            self.startLive()

    @Slot()
    def stopLive(self) -> bool:
        return self._live.stop(_request_live_graceful_shutdown)

    @Slot()
    def startLive(self) -> None:
        if self._live_start_in_progress:
            return
        if self._drafts.profile is None:
            self._show_error("无法开始翻译", "请先选择一个 Profile")
            return
        if self.running:
            self._show_error("实时翻译已在运行", "请先停止现有翻译进程")
            return
        self._live_start_in_progress = True
        try:
            selection_revision = self._drafts.selection_revision
            model = get_builtin_model(self._drafts.builtin_model)
            if self._drafts.backend == "builtin" and not local_backend_is_ready(local_backend_root(self._config_path), model.model_id):
                raise LocalBackendError("请先下载并校验内置模型")
            selected_device = self._ocr_candidate().device
            self._set_status(f"正在检查 OCR 设备 {selected_device}……", "neutral")
            QApplication.processEvents()
            if (
                self._drafts.profile is None
                or self._drafts.selection_revision != selection_revision
            ):
                self._notice("当前 Profile 已改变，本次启动已取消；请重新点击开始。", "warning")
                return
            runtime_description = _validate_ocr_device_isolated(selected_device)
            if not self.saveAll():
                return
            self._live.start(
                self._drafts.profile.profile_id,
                debug_border=self._drafts.debug_enabled,
                wait_for_ready=self._drafts.backend == "builtin",
                runtime_description=runtime_description,
            )
        except (ConfigError, LocalBackendError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("启动实时翻译失败", exc)
        finally:
            self._live_start_in_progress = False

    def _on_live_finished(self, reload_snapshot: bool) -> None:
        if reload_snapshot:
            self._reload_last_run_snapshot()
        self.liveFinished.emit()

    def _check_live_process(self) -> None:
        self._live.poll()

    @Slot()
    def shutdown(self) -> None:
        self._local_models.shutdown()
        self._live.shutdown()
        self._device_probe.shutdown()
