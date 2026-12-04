from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

from game_screen_translator.capture_region import FULL_SCREEN_REGION
from game_screen_translator.config import (
    AppConfig,
    ConfigError,
    LiveConfig,
    OcrConfig,
    TranslationConfig,
)
from game_screen_translator.domain import GlossaryEntry
from game_screen_translator.live.snapshot import LastRunSnapshot, load_snapshot
from game_screen_translator.profiles import (
    GameProfile,
    ProfileCaptureSettings,
    ProfileDeletionCleanupError,
    ProfileError,
    apply_profile_runtime_settings,
    create_named_game_profile,
    delete_game_profile,
    list_game_profiles,
    load_game_profile,
    save_profile_capture_settings,
    save_profile_custom_prompt,
    save_profile_glossary,
    save_profile_runtime_settings,
)
from game_screen_translator.translation.cache import CacheStats


_DETECTION_QUALITY_PRESETS = (
    ("性能", 0.375),
    ("平衡", 0.5),
    ("质量", 0.75),
)
_DETECTION_MIN_SIDE = 640
_DETECTION_MAX_SIDE = 4096
_DETECTION_ALIGNMENT = 32
_TEXT_MERGE_MIN_DETECTION_SCALE = 0.5


def _detection_max_side_for_display(display_long_side: int, scale: float) -> int:
    target = max(
        _DETECTION_MIN_SIDE,
        min(_DETECTION_MAX_SIDE, display_long_side * scale),
    )
    return (
        int((target + _DETECTION_ALIGNMENT / 2) // _DETECTION_ALIGNMENT)
        * _DETECTION_ALIGNMENT
    )


def _iter_editor_pairs(value: object) -> Iterator[tuple[str, str]]:
    if value is None:
        return
    if not isinstance(value, (list, tuple)):
        raise ValueError("编辑器数据不是列表")
    for row in value:
        if not isinstance(row, dict):
            raise ValueError("编辑器行不是对象")
        source = row.get("source", row.get("sourceText", ""))
        target = row.get("target", row.get("translatedText", ""))
        if not isinstance(source, str) or not isinstance(target, str):
            raise ValueError("编辑器行必须包含文本")
        yield source, target


def draft_rows_from_variant(value: object) -> list[dict[str, str]]:
    return [
        {"source": source, "target": target}
        for source, target in _iter_editor_pairs(value)
    ]


def pairs_from_variant(
    value: object, *, correction: bool = False
) -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    for source, target in _iter_editor_pairs(value):
        filled_source, filled_target = bool(source.strip()), bool(target.strip())
        if filled_source != filled_target:
            pair_name = "人工修订" if correction else "术语"
            raise ValueError(f"{pair_name}的原文和译文必须同时填写")
        if filled_source:
            pairs.append((source, target))
    return tuple(pairs)


class ProfileDrafts:
    """Own the selected profile, its editable settings, and persistence."""

    def __init__(
        self,
        config_path: Path,
        machine_config: AppConfig,
        *,
        emit_state: Callable[[], None],
        profiles_changed: Callable[[], None],
        set_status: Callable[[str, str], None],
        show_error: Callable[[str, Exception | str], None],
        notice: Callable[[str, str], None],
        get_last_profile_id: Callable[[], str],
        remember_profile: Callable[[str], None],
        monitor_values: Callable[[], list[int]],
        display_long_side: Callable[[], int],
        runtime_loaded: Callable[[str], None],
        list_profiles: Callable[
            [Path, AppConfig], tuple[GameProfile, ...]
        ] = list_game_profiles,
        delete_profile: Callable[[Path, AppConfig, str], None] = delete_game_profile,
    ) -> None:
        self.config_path = config_path
        self.machine_config = machine_config
        self.config = machine_config
        self._emit_state = emit_state
        self._profiles_changed = profiles_changed
        self._set_status = set_status
        self._show_error = show_error
        self._notice = notice
        self._get_last_profile_id = get_last_profile_id
        self._remember_profile = remember_profile
        self._monitor_values = monitor_values
        self._display_long_side = display_long_side
        self._runtime_loaded = runtime_loaded
        self._list_profiles = list_profiles
        self._delete_profile = delete_profile
        self.profile: GameProfile | None = None
        self.profiles: tuple[GameProfile, ...] = ()
        self.current_profile_index = -1
        self.profile_revision = 0
        self.selection_revision = 0
        self.last_run_snapshot: LastRunSnapshot | None = None
        self.cache_stats = CacheStats(0, 0, 0, 0)
        self.monitor_index = machine_config.live.monitor_index
        self.capture_region_ratio = machine_config.live.region_ratio
        self.custom_region = self.capture_region_ratio != FULL_SCREEN_REGION
        self.detection_quality_index = 1
        self.custom_prompt = ""
        self.glossary: list[dict[str, str]] = []
        self.corrections: list[dict[str, str]] = []
        self.glossary_dirty = False
        self.corrections_dirty = False
        self.runtime_dirty = False
        self.prompt_dirty = False
        self.capture_dirty = False
        self._copy_runtime_fields()

    @property
    def settings_dirty(self) -> bool:
        return self.runtime_dirty or self.prompt_dirty or self.capture_dirty

    @property
    def overlay_font_path(self) -> str:
        if self.inline_font_path is None:
            return self.config.preview.font_path
        return self.inline_font_path

    def _copy_runtime_fields(self) -> None:
        translation = self.config.translation
        ocr = self.config.ocr
        live = self.config.live
        preview = self.config.preview
        self.backend = translation.backend
        self.builtin_model = translation.builtin_model
        self.builtin_cuda_device = translation.builtin_cuda_device
        self.builtin_parallel = translation.builtin_parallel
        self.builtin_kv_cache_type = translation.builtin_kv_cache_type
        self.base_url = translation.base_url
        self.api_key = translation.api_key
        self.model = translation.model
        self.max_concurrency = translation.max_concurrency
        self.ocr_device = ocr.device
        self.ocr_filter_enabled = ocr.text_filter_enabled
        self.ocr_translate_han_only = ocr.translate_han_only
        self.ocr_merge_enabled = ocr.text_merge_enabled
        self.overlay_opacity = preview.overlay_opacity
        self.inline_font_path = preview.inline_font_path
        self.overlay_text_color = preview.text_color
        self.overlay_outline_enabled = preview.outline_enabled
        self.overlay_outline_color = preview.outline_color
        self.browser_overlay_enabled = self.config.recording.browser_overlay_enabled
        self.dynamic_roi_enabled = live.dynamic_roi_enabled
        self.trigger_mode = live.trigger_mode
        self.mouse_dwell_ms = live.mouse_dwell_ms
        self.debug_enabled = live.debug_border
        self.change_poll_fps = live.change_poll_fps
        self.roi_response_target_ms = live.dynamic_roi_response_target_ms
        self.clear_after_ms = live.clear_after_ms
        self.subtitle_recheck_percent = live.subtitle_recheck_percent
        self.settle_rescan_ms = live.settle_rescan_ms
        self.idle_rescan_ms = live.idle_rescan_ms
        self.ocr_cooldown_ms = live.ocr_cooldown_ms

    def _sync_runtime(self) -> None:
        self._copy_runtime_fields()
        self._runtime_loaded(self.model)
        self.restore_detection_quality()

    def _reload_effective_config(self) -> None:
        assert self.profile is not None
        self.profile = load_game_profile(
            self.config_path, self.machine_config, self.profile.profile_id
        )
        self.config = apply_profile_runtime_settings(self.machine_config, self.profile)

    def text_merge_allowed(self) -> bool:
        return (
            _DETECTION_QUALITY_PRESETS[self.detection_quality_index][1]
            >= _TEXT_MERGE_MIN_DETECTION_SCALE
        )

    def reload_snapshot(self) -> None:
        self.last_run_snapshot = (
            load_snapshot(self.profile.directory) if self.profile else None
        )

    def set_runtime_value(
        self, field: str, value: str | int | float | bool, *, notify: bool = True
    ) -> bool:
        if value == getattr(self, field):
            return False
        setattr(self, field, value)
        self.runtime_dirty = True
        if notify:
            self._emit_state()
        return True

    def set_detection_quality_index(self, index: int) -> None:
        index = max(0, min(len(_DETECTION_QUALITY_PRESETS) - 1, int(index)))
        scale = _DETECTION_QUALITY_PRESETS[index][1]
        merge_enabled = (
            self.ocr_merge_enabled and scale >= _TEXT_MERGE_MIN_DETECTION_SCALE
        )
        if (
            index != self.detection_quality_index
            or merge_enabled != self.ocr_merge_enabled
        ):
            self.detection_quality_index = index
            self.ocr_merge_enabled = merge_enabled
            self.runtime_dirty = True
            self._emit_state()

    def refresh(self, preferred_id: str | None = None) -> bool:
        current_id = preferred_id or (
            self.profile.profile_id if self.profile else self._get_last_profile_id()
        )
        try:
            profiles = self._list_profiles(self.config_path, self.machine_config)
        except (ProfileError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("无法读取配置", exc)
            return False
        index = next(
            (
                index
                for index, profile in enumerate(profiles)
                if profile.profile_id == current_id
            ),
            0 if profiles else -1,
        )
        if profiles:
            selected_id = profiles[index].profile_id
            preserve_drafts = (
                self.profile is not None
                and self.profile.profile_id == selected_id
                and (
                    self.settings_dirty or self.glossary_dirty or self.corrections_dirty
                )
            )
            if preserve_drafts:
                self.profiles = profiles
                self.current_profile_index = index
                self._profiles_changed()
                self._notice("配置列表已刷新；未保存的当前配置草稿已保留", "neutral")
            else:
                return self.load(selected_id, index, profiles=profiles)
        else:
            self.clear()
        return True

    def clear(self) -> None:
        if self.profile is not None:
            self.selection_revision += 1
        self.profiles = ()
        self.current_profile_index = -1
        self.profile = None
        self._profiles_changed()
        self.config = self.machine_config
        self._sync_runtime()
        self.last_run_snapshot = None
        self.profile_revision += 1
        self.glossary = []
        self.corrections = []
        self.glossary_dirty = False
        self.corrections_dirty = False
        self.custom_prompt = ""
        monitors = self._monitor_values()
        self.monitor_index = (
            self.config.live.monitor_index
            if self.config.live.monitor_index in monitors
            else (0 if monitors else self.config.live.monitor_index)
        )
        self.capture_region_ratio = FULL_SCREEN_REGION
        self.custom_region = False
        self.cache_stats = CacheStats(0, 0, 0, 0)
        self.prompt_dirty = False
        self.capture_dirty = False
        self.runtime_dirty = False
        self._set_status("请先在 HOME 创建一个 Profile", "warning")
        self._emit_state()
        self._remember_profile("")

    def load(
        self,
        profile_id: str,
        index: int,
        *,
        profiles: tuple[GameProfile, ...] | None = None,
    ) -> bool:
        try:
            profile = load_game_profile(
                self.config_path,
                self.machine_config,
                profile_id,
            )
            effective_config = apply_profile_runtime_settings(
                self.machine_config,
                profile,
            )
            corrections = profile.cache.list_manual_corrections(
                source_language=effective_config.ocr.language,
                target_language=effective_config.translation.target_language,
            )
            stats = profile.cache.stats()
        except (ProfileError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("加载配置失败", exc)
            return False
        if self.profile is None or self.profile.profile_id != profile.profile_id:
            self.selection_revision += 1
        self.profile = profile
        self.config = effective_config
        self.reload_snapshot()
        self.profile_revision += 1
        if profiles is not None:
            self.profiles = profiles
        self.current_profile_index = index
        self.custom_prompt = profile.custom_prompt
        capture = profile.capture_settings
        configured_monitor = self.config.live.monitor_index
        monitors = self._monitor_values()
        monitor_warning = configured_monitor not in monitors
        self.monitor_index = 0 if monitor_warning and monitors else configured_monitor
        self.capture_region_ratio = capture.region_ratio
        self.custom_region = self.capture_region_ratio != FULL_SCREEN_REGION
        self._sync_runtime()
        self.glossary = [
            {"source": entry.source, "target": entry.target}
            for entry in profile.glossary
        ]
        self.corrections = [
            {"source": entry.source_text, "target": entry.translated_text}
            for entry in corrections
        ]
        self.glossary_dirty = False
        self.corrections_dirty = False
        self.set_cache_stats(stats)
        self.prompt_dirty = False
        self.capture_dirty = False
        self.runtime_dirty = False
        self._profiles_changed()
        self._emit_state()
        if monitor_warning:
            self._notice(
                f"已加载 {profile.display_name}；配置中的显示器 "
                f"{configured_monitor} 当前不存在，已临时选择显示器 0",
                "warning",
            )
        else:
            self._notice(f"已加载 {profile.display_name}", "neutral")
        self._remember_profile(profile.profile_id)
        return True

    def create(self, display_name: str) -> None:
        try:
            profile = create_named_game_profile(
                self.config_path,
                self.machine_config,
                display_name,
            )
        except (ProfileError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("新建配置失败", exc)
            return
        self.profile = None
        self.refresh(profile.profile_id)
        self._notice(f"已创建 {profile.display_name}", "success")

    def delete(
        self,
        profile_id: str,
        *,
        live_active: bool,
        allow_noncurrent: bool = False,
    ) -> None:
        if live_active:
            self._show_error("删除配置失败", "请先停止翻译，再删除配置")
            return
        if not allow_noncurrent and (
            self.profile is None or self.profile.profile_id != profile_id
        ):
            self._show_error("删除配置失败", "当前配置已改变，请重新选择并确认删除")
            return
        if not any(profile.profile_id == profile_id for profile in self.profiles):
            self._show_error("删除配置失败", "配置列表已改变，请刷新后重试")
            return
        target = next(profile for profile in self.profiles if profile.profile_id == profile_id)
        name = target.display_name
        current_id = self.profile.profile_id if self.profile else ""
        cleanup_error = None
        try:
            self._delete_profile(self.config_path, self.machine_config, profile_id)
        except ProfileDeletionCleanupError as exc:
            cleanup_error = exc
        except (ProfileError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("删除配置失败", exc)
            return

        if allow_noncurrent and current_id != profile_id:
            try:
                profiles = self._list_profiles(self.config_path, self.machine_config)
            except (ProfileError, OSError, RuntimeError, ValueError) as exc:
                self._show_error("配置已删除，但列表刷新失败", exc)
                return
            current_index = next(
                (index for index, profile in enumerate(profiles) if profile.profile_id == current_id),
                -1,
            ) if current_id else -1
            if current_id and current_index < 0:
                self._show_error("配置已删除，但当前配置已不存在", "请刷新配置列表")
                return
            self.profiles = profiles
            self.current_profile_index = current_index
            self._profiles_changed()
            self._emit_state()
            if cleanup_error is not None:
                self._show_error("配置已移除，文件清理未完成", cleanup_error)
            else:
                self._notice(f"已删除 {name}", "success")
            return

        self.clear()
        refreshed = self.refresh()
        if cleanup_error is not None:
            self._show_error("配置已移除，文件清理未完成", cleanup_error)
        elif refreshed:
            self._notice(f"已删除 {name}", "success")

    def translation_candidate(self, *, require_model: bool = True) -> TranslationConfig:
        model = self.model.strip()
        if not model and not require_model:
            model = self.config.translation.model
        return replace(
            self.config.translation,
            backend=self.backend,
            builtin_model=self.builtin_model,
            builtin_cuda_device=self.builtin_cuda_device,
            builtin_parallel=self.builtin_parallel,
            builtin_kv_cache_type=self.builtin_kv_cache_type,
            base_url=self.base_url.strip(),
            model=model,
            api_key=self.api_key,
            max_concurrency=self.max_concurrency,
        )

    def ocr_candidate(self) -> OcrConfig:
        if not self.ocr_device:
            raise ConfigError("当前没有可用的 OCR 设备")
        scale = _DETECTION_QUALITY_PRESETS[self.detection_quality_index][1]
        return replace(
            self.config.ocr,
            device=self.ocr_device,
            detection_max_side=_detection_max_side_for_display(
                self._display_long_side(), scale
            ),
            text_filter_enabled=self.ocr_filter_enabled,
            translate_han_only=self.ocr_translate_han_only,
            text_merge_enabled=self.ocr_merge_enabled and self.text_merge_allowed(),
        )

    def live_candidate(self) -> LiveConfig:
        return replace(
            self.config.live,
            settle_rescan_ms=self.settle_rescan_ms,
            idle_rescan_ms=self.idle_rescan_ms,
            ocr_cooldown_ms=self.ocr_cooldown_ms,
            clear_after_ms=self.clear_after_ms,
            subtitle_recheck_percent=self.subtitle_recheck_percent,
            dynamic_roi_enabled=self.dynamic_roi_enabled,
            trigger_mode=self.trigger_mode,
            mouse_dwell_ms=self.mouse_dwell_ms,
            debug_border=self.debug_enabled,
            change_poll_fps=self.change_poll_fps,
            dynamic_roi_response_target_ms=self.roi_response_target_ms,
            monitor_index=self.monitor_index,
            region_ratio=self.capture_region_ratio,
        )

    def restore_detection_quality(self) -> None:
        configured = self.config.ocr.detection_max_side
        long_side = self._display_long_side()
        self.detection_quality_index = min(
            range(len(_DETECTION_QUALITY_PRESETS)),
            key=lambda index: abs(
                _detection_max_side_for_display(
                    long_side, _DETECTION_QUALITY_PRESETS[index][1]
                )
                - configured
            ),
        )

    def save_capture(self, *, announce: bool) -> bool:
        if self.profile is None:
            self._show_error("保存区域失败", "请先选择一个 Profile")
            return False
        try:
            settings = ProfileCaptureSettings(
                monitor_index=self.monitor_index,
                region_ratio=self.capture_region_ratio,
            )
            save_profile_capture_settings(self.profile, settings)
            self._reload_effective_config()
        except (ProfileError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("保存区域失败", exc)
            return False
        self.capture_dirty = False
        if announce:
            self._notice(f"区域已保存到 {self.profile.display_name}", "success")
        else:
            self._emit_state()
        return True

    def save_runtime_settings(self, *, announce: bool) -> bool:
        if self.profile is None:
            self._show_error("保存运行设置失败", "请先选择一个 Profile")
            return False
        try:
            translation = self.translation_candidate()
            ocr = self.ocr_candidate()
            live = self.live_candidate()
            candidate = replace(
                self.config,
                translation=translation,
                ocr=ocr,
                preview=replace(
                    self.config.preview,
                    overlay_opacity=self.overlay_opacity,
                    inline_font_path=self.inline_font_path,
                    text_color=self.overlay_text_color,
                    outline_enabled=self.overlay_outline_enabled,
                    outline_color=self.overlay_outline_color,
                ),
                recording=replace(
                    self.config.recording,
                    browser_overlay_enabled=self.browser_overlay_enabled,
                ),
                live=live,
            )
            save_profile_runtime_settings(self.profile, candidate)
            self._reload_effective_config()
        except (ConfigError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("保存运行设置失败", exc)
            return False
        self._sync_runtime()
        self.runtime_dirty = False
        if announce:
            self._notice("运行设置已保存", "success")
        else:
            self._emit_state()
        return True

    def save_custom_prompt(self, *, announce: bool) -> bool:
        if self.profile is None:
            self._show_error("保存配置提示词失败", "请先选择一个 Profile")
            return False
        try:
            save_profile_custom_prompt(self.profile, self.custom_prompt)
            self._reload_effective_config()
            self.custom_prompt = self.profile.custom_prompt
        except (ProfileError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("保存配置提示词失败", exc)
            return False
        self.prompt_dirty = False
        if announce:
            self._notice(f"{self.profile.display_name} 的配置提示词已保存", "success")
        else:
            self._emit_state()
        return True

    def set_glossary_draft(self, value: object) -> None:
        if self.profile is None:
            return
        try:
            rows = draft_rows_from_variant(value)
        except ValueError as exc:
            self._show_error("更新术语表草稿失败", exc)
            return
        self.glossary = rows
        self.glossary_dirty = True
        self._emit_state()

    def set_corrections_draft(self, value: object) -> None:
        if self.profile is None:
            return
        try:
            rows = draft_rows_from_variant(value)
        except ValueError as exc:
            self._show_error("更新人工修订草稿失败", exc)
            return
        self.corrections = rows
        self.corrections_dirty = True
        self._emit_state()

    def save_glossary(self, value: object) -> None:
        if self.profile is None:
            self._show_error("保存术语表失败", "请先选择一个 Profile")
            return
        try:
            entries = tuple(
                GlossaryEntry(source, target)
                for source, target in pairs_from_variant(value)
            )
            save_profile_glossary(self.profile, entries)
            self.profile = load_game_profile(
                self.config_path, self.config, self.profile.profile_id
            )
            self.profile_revision += 1
            self.glossary = [
                {"source": entry.source, "target": entry.target}
                for entry in self.profile.glossary
            ]
            self.glossary_dirty = False
        except (ProfileError, OSError, RuntimeError, ValueError) as exc:
            self._show_error("保存术语表失败", exc)
            return
        self._notice(f"术语表已保存，共 {len(self.glossary)} 条", "success")
        self._emit_state()

    def save_corrections(self, value: object) -> None:
        if self.profile is None:
            self._show_error("保存人工修订失败", "请先选择一个 Profile")
            return
        try:
            corrections = pairs_from_variant(value, correction=True)
            self.profile.cache.replace_manual_corrections(
                corrections,
                source_language=self.config.ocr.language,
                target_language=self.config.translation.target_language,
            )
            stats = self.profile.cache.stats()
            self.profile_revision += 1
            self.corrections = [
                {"source": source, "target": target} for source, target in corrections
            ]
            self.corrections_dirty = False
            self.set_cache_stats(stats)
        except (OSError, RuntimeError, ValueError) as exc:
            self._show_error("保存人工修订失败", exc)
            return
        self._notice(f"人工修订已保存，共 {len(self.corrections)} 条", "success")
        self._emit_state()

    def set_cache_stats(self, stats: CacheStats) -> None:
        self.cache_stats = stats

    def refresh_cache_stats_silently(self) -> None:
        profile = self.profile
        if profile is None:
            return
        try:
            stats = profile.cache.stats()
        except (OSError, RuntimeError, ValueError):
            # Keep the process-exit status visible if the cache cannot be read.
            return
        self.set_cache_stats(stats)

    def refresh_stats(self) -> None:
        if self.profile is None:
            self._set_status("暂无可刷新的 Profile 数据", "warning")
            return
        try:
            stats = self.profile.cache.stats()
        except (OSError, RuntimeError, ValueError) as exc:
            self._show_error("刷新统计失败", exc)
            return
        self.set_cache_stats(stats)
        self._notice("已刷新当前 Profile 的真实缓存统计", "neutral")
