from pathlib import Path

import pytest

from game_screen_translator.config import (
    ConfigError,
    DEFAULT_BROWSER_OVERLAY_PORT,
    DEFAULT_DARK_OVERLAY_OPACITY,
    LiveConfig,
    PreviewConfig,
    RecordingConfig,
    TranslationConfig,
    load_config,
)


def _write(path: Path, extra: str = "") -> None:
    path.write_text(
        """
[translation]
provider = "openai_compatible"
base_url = "http://127.0.0.1:1234/v1"
model = "hy-mt1.5-7b"
max_concurrency = 3
"""
        + extra,
        encoding="utf-8",
    )


def test_preview_defaults_preserve_legacy_font_path_and_live_style(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, '\n[preview]\nfont_path = "C:/Fonts/old-font.ttc"\n')

    preview = load_config(path).preview

    assert preview.font_path == "C:/Fonts/old-font.ttc"
    assert preview.inline_font_path is None
    assert preview.text_color == "#ffffff"
    assert preview.outline_enabled is True
    assert preview.outline_color == "#e6000000"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("text_color", '"white"'),
        ("outline_color", '"#gg555555"'),
        ("outline_enabled", "1"),
        ("inline_font_path", "1"),
    ],
)
def test_preview_rejects_invalid_style(tmp_path: Path, field: str, value: str) -> None:
    path = tmp_path / "config.toml"
    _write(path, f"\n[preview]\n{field} = {value}\n")
    with pytest.raises(ConfigError, match=rf"preview\.{field}"):
        load_config(path)


def test_load_config_uses_ratios_and_discards_legacy_pixel_regions(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, '\n[live]\nleft="obsolete"\nwidth=-100\nchange_poll_fps=9\n')
    legacy = load_config(path)
    assert legacy.live.region_ratio == (0.0, 0.0, 1.0, 1.0)
    assert legacy.live.change_poll_fps == 9
    assert not hasattr(legacy.live, "left")

    _write(path, '\n[live]\nregion_ratio=[0.1, 0.7, 0.8, 0.25]\n')
    assert load_config(path).live.region_ratio == (0.1, 0.7, 0.8, 0.25)


@pytest.mark.parametrize("value", ['[0, 0, 0, 1]', '[0.8, 0, 0.3, 1]', '[0, 0, nan, 1]', '"pixels"'])
def test_config_rejects_invalid_region_ratios(tmp_path: Path, value: str) -> None:
    path = tmp_path / "config.toml"
    _write(path, f'\n[live]\nregion_ratio={value}\n')
    with pytest.raises(ConfigError, match="region_ratio"):
        load_config(path)


def test_load_config_normalizes_base_url(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path)

    config = load_config(path)

    assert not hasattr(config.translation, "provider")
    assert config.translation.normalized_base_url == "http://127.0.0.1:1234/v1/"
    assert config.translation.max_concurrency == 3
    assert config.translation.backend == "external"
    assert config.translation.builtin_model == "Hy-MT2-1.8B-Q8_0.gguf"
    assert config.translation.builtin_cuda_device == "follow_ocr"
    assert config.translation.builtin_parallel == 4
    assert config.translation.builtin_total_context == 8192
    assert config.translation.builtin_max_output_tokens == 512
    assert config.translation.builtin_kv_cache_type == "f16"
    assert config.translation.builtin_temperature == 0.2
    assert config.translation.api_key == ""
    assert config.translation.api_key_env == "REFRA_TRANSLATOR_API_KEY"
    assert config.ocr.language == "japan"
    assert config.ocr.cache_dir == ".cache/paddlex"
    assert config.ocr.detection_model == "PP-OCRv6_small_det"
    assert config.ocr.recognition_model == "PP-OCRv6_small_rec"
    assert config.ocr.device == "gpu:0"
    assert config.ocr.detection_max_side == 1280
    assert config.ocr.text_filter_enabled is True
    assert config.ocr.text_merge_enabled is True
    assert config.ocr.text_merge_llm_arbitration_enabled is True
    assert config.ocr.translate_latin is True
    assert config.ocr.translate_han_only is False
    assert config.preview.overlay_opacity == DEFAULT_DARK_OVERLAY_OPACITY
    assert config.recording.browser_overlay_enabled is False
    assert config.recording.browser_overlay_port == DEFAULT_BROWSER_OVERLAY_PORT
    assert config.recording.browser_overlay_url.endswith(":47831/overlay")
    assert config.live.capture_backend == "dxgi"
    assert config.live.trigger_mode == "continuous"
    assert config.live.mouse_dwell_ms == 300
    assert config.live.stable_observations == 1
    assert config.live.stable_ms == 0
    assert config.live.capture_fps == 12
    assert config.live.change_poll_fps == 6
    assert config.live.ocr_cooldown_ms == 0
    assert config.live.settle_rescan_ms == 500
    assert config.live.idle_rescan_ms == 2000
    assert config.live.dynamic_roi_enabled is True
    assert config.live.debug_border is False
    assert config.live.dynamic_roi_response_target_ms == 350
    assert not hasattr(config.live, "dynamic_roi_settle_ms")
    assert not hasattr(config.live, "dynamic_roi_ocr_interval_ms")
    assert not hasattr(config.live, "dynamic_roi_max_coalesce_ms")
    assert config.profiles.root_dir == "profiles"


def test_load_config_accepts_legacy_dynamic_roi_timing_without_runtime_fields(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.toml"
    _write(
        path,
        """
[live]
dynamic_roi_settle_ms = 0
dynamic_roi_ocr_interval_ms = 50
dynamic_roi_max_coalesce_ms = 10000
""",
    )

    config = load_config(path)

    assert config.live.dynamic_roi_response_target_ms == 350
    assert not hasattr(config.live, "dynamic_roi_settle_ms")
    assert not hasattr(config.live, "dynamic_roi_ocr_interval_ms")
    assert not hasattr(config.live, "dynamic_roi_max_coalesce_ms")


def test_fresh_config_and_installer_template_share_runtime_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        '[translation]\nbase_url="http://server.test/v1"\nmodel="model"\n',
        encoding="utf-8",
    )
    template = Path(__file__).resolve().parents[1] / "config.example.toml"

    for config in (load_config(path), load_config(template)):
        assert config.translation.max_concurrency == 4
        assert config.translation.builtin_parallel == 4
        assert config.live.dynamic_roi_enabled is True
        assert config.live.trigger_mode == "continuous"
        assert config.live.mouse_dwell_ms == 300
        assert config.live.clear_after_ms == 150
        assert config.live.subtitle_recheck_percent == 12
        assert config.live.dynamic_roi_response_target_ms == 350


def test_saved_runtime_choices_override_new_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
[translation]
base_url = "http://server.test/v1"
model = "model"
max_concurrency = 2
builtin_parallel = 1
[live]
dynamic_roi_enabled = false
clear_after_ms = 900
subtitle_recheck_percent = 0
dynamic_roi_response_target_ms = 500
""",
        encoding="utf-8",
    )

    config = load_config(path)
    assert config.translation.max_concurrency == 2
    assert config.translation.builtin_parallel == 1
    assert config.live.dynamic_roi_enabled is False
    assert config.live.clear_after_ms == 900
    assert config.live.subtitle_recheck_percent == 0
    assert config.live.dynamic_roi_response_target_ms == 500


def test_subtitle_recheck_percent_accepts_upper_bound() -> None:
    assert LiveConfig(subtitle_recheck_percent=50).subtitle_recheck_percent == 50


@pytest.mark.parametrize("value", [-1, 51, 12.5, True, "12"])
def test_subtitle_recheck_percent_rejects_non_integer_or_out_of_range_values(value) -> None:
    with pytest.raises(ConfigError, match="live.subtitle_recheck_percent"):
        LiveConfig(subtitle_recheck_percent=value)


def test_mouse_dwell_config_is_persisted_and_requires_roi(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(
        path,
        """
[live]
trigger_mode = "mouse_dwell"
mouse_dwell_ms = 450
dynamic_roi_enabled = true
""",
    )

    config = load_config(path)

    assert config.live.trigger_mode == "mouse_dwell"
    assert config.live.mouse_dwell_ms == 450

    _write(
        path,
        """
[live]
trigger_mode = "mouse_dwell"
dynamic_roi_enabled = false
""",
    )
    with pytest.raises(ConfigError, match="必须启用 dynamic_roi_enabled"):
        load_config(path)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("trigger_mode", '"hover"'),
        ("trigger_mode", "true"),
        ("mouse_dwell_ms", "-1"),
        ("mouse_dwell_ms", "10001"),
        ("mouse_dwell_ms", "true"),
        ("mouse_dwell_ms", "300.5"),
    ],
)
def test_load_config_rejects_invalid_mouse_trigger_settings(
    tmp_path: Path,
    key: str,
    value: str,
) -> None:
    path = tmp_path / "config.toml"
    _write(path, f"\n[live]\n{key} = {value}\n")

    with pytest.raises(ConfigError, match="trigger_mode|mouse_dwell_ms"):
        load_config(path)


def test_default_api_key_name_falls_back_to_legacy_name(monkeypatch) -> None:
    monkeypatch.delenv("REFRA_TRANSLATOR_API_KEY", raising=False)
    monkeypatch.setenv("GAME_SCREEN_TRANSLATOR_API_KEY", "legacy-secret")
    config = TranslationConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="model",
    )

    assert config.resolved_api_key == "legacy-secret"


def test_new_api_key_name_takes_priority(monkeypatch) -> None:
    monkeypatch.setenv("REFRA_TRANSLATOR_API_KEY", "new-secret")
    monkeypatch.setenv("GAME_SCREEN_TRANSLATOR_API_KEY", "legacy-secret")
    config = TranslationConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="model",
    )

    assert config.resolved_api_key == "new-secret"


def test_explicit_api_key_takes_priority_over_environment(monkeypatch) -> None:
    monkeypatch.setenv("REFRA_TRANSLATOR_API_KEY", "environment-secret")
    config = TranslationConfig(
        base_url="http://127.0.0.1:1234/v1",
        model="model",
        api_key=" explicit-secret ",
    )

    assert config.api_key == "explicit-secret"
    assert config.resolved_api_key == "explicit-secret"


def test_load_config_rejects_unknown_field(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[ocr]\nunknown = true\n")

    with pytest.raises(ConfigError, match="未知字段"):
        load_config(path)


def test_load_config_requires_translation_section(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[ocr]\nlanguage='japan'\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="translation"):
        load_config(path)


@pytest.mark.parametrize("provider", ["unsupported", 123])
def test_load_config_rejects_invalid_legacy_provider(
    tmp_path: Path,
    provider: object,
) -> None:
    path = tmp_path / "config.toml"
    _write(path)
    provider_literal = (
        f'"{provider}"' if isinstance(provider, str) else repr(provider)
    )
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            'provider = "openai_compatible"',
            f"provider = {provider_literal}",
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="provider"):
        load_config(path)


def test_profile_root_must_stay_below_config_directory(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[profiles]\nroot_dir='../shared'\n")

    with pytest.raises(ConfigError, match="相对路径"):
        load_config(path)


def test_load_config_rejects_removed_cpu_threads_option(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[ocr]\ncpu_threads=2\n")

    with pytest.raises(ConfigError, match="未知字段"):
        load_config(path)


def test_load_config_rejects_excessive_translation_concurrency(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.toml"
    _write(path)
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "max_concurrency = 3",
            "max_concurrency = 33",
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="max_concurrency"):
        load_config(path)


def test_load_config_rejects_invalid_ocr_device(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[ocr]\ndevice='cuda'\n")

    with pytest.raises(ConfigError, match="ocr.device"):
        load_config(path)


def test_load_config_rejects_removed_cpu_ocr_device(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[ocr]\ndevice='cpu'\n")

    with pytest.raises(ConfigError, match="仅支持 NVIDIA GPU"):
        load_config(path)


def test_load_config_rejects_non_boolean_text_filter_option(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[ocr]\ntext_filter_enabled='yes'\n")

    with pytest.raises(ConfigError, match="text_filter_enabled"):
        load_config(path)


def test_load_config_rejects_non_boolean_text_merge_option(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[ocr]\ntext_merge_enabled='yes'\n")

    with pytest.raises(ConfigError, match="text_merge_enabled"):
        load_config(path)


def test_load_config_rejects_non_boolean_text_merge_arbitration_option(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[ocr]\ntext_merge_llm_arbitration_enabled='yes'\n")

    with pytest.raises(ConfigError, match="text_merge_llm_arbitration_enabled"):
        load_config(path)


def test_load_config_rejects_non_boolean_dynamic_roi_option(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[live]\ndynamic_roi_enabled='yes'\n")

    with pytest.raises(ConfigError, match="dynamic_roi_enabled"):
        load_config(path)


def test_live_config_rejects_non_boolean_debug_border() -> None:
    with pytest.raises(ConfigError, match="debug_border"):
        LiveConfig(debug_border=1)  # type: ignore[arg-type]


def test_recording_config_rejects_invalid_browser_overlay_values() -> None:
    with pytest.raises(ConfigError, match="browser_overlay_enabled"):
        RecordingConfig(browser_overlay_enabled=1)  # type: ignore[arg-type]
    with pytest.raises(ConfigError, match="browser_overlay_port"):
        RecordingConfig(browser_overlay_port=1023)


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("dynamic_roi_response_target_ms", 99),
        ("dynamic_roi_settle_ms", -1),
        ("dynamic_roi_ocr_interval_ms", 49),
        ("dynamic_roi_max_coalesce_ms", 10_001),
    ),
)
def test_load_config_rejects_invalid_dynamic_roi_timing(
    tmp_path: Path,
    field: str,
    value: int,
) -> None:
    path = tmp_path / "config.toml"
    _write(path, f"\n[live]\n{field}={value}\n")

    with pytest.raises(ConfigError, match=field):
        load_config(path)


@pytest.mark.parametrize("field", ("settle_rescan_ms", "idle_rescan_ms"))
def test_load_config_rejects_excessive_rescan_interval(
    tmp_path: Path,
    field: str,
) -> None:
    path = tmp_path / "config.toml"
    _write(path, f"\n[live]\n{field}=60001\n")

    with pytest.raises(ConfigError, match=field):
        load_config(path)


@pytest.mark.parametrize("backend", ["local", "cuda", ""])
def test_translation_config_rejects_unknown_backend(backend: str) -> None:
    with pytest.raises(ConfigError, match="backend"):
        TranslationConfig(
            backend=backend,
            base_url="http://127.0.0.1:1234/v1",
            model="model",
        )


def test_translation_config_rejects_non_string_builtin_model() -> None:
    with pytest.raises(ConfigError, match="builtin_model"):
        TranslationConfig(
            base_url="http://127.0.0.1:1234/v1",
            model="model",
            builtin_model=123,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("builtin_cuda_device", "CUDA0", "builtin_cuda_device"),
        ("builtin_parallel", 0, "builtin_parallel"),
        ("builtin_parallel", 33, "builtin_parallel"),
        ("builtin_kv_cache_type", "q4_0", "builtin_kv_cache_type"),
        ("builtin_temperature", -0.1, "builtin_temperature"),
        ("builtin_temperature", 2.1, "builtin_temperature"),
    ],
)
def test_translation_config_rejects_invalid_builtin_cuda_setting(
    field: str,
    value: object,
    message: str,
) -> None:
    with pytest.raises(ConfigError, match=message):
        TranslationConfig(
            base_url="http://127.0.0.1:1234/v1",
            model="model",
            **{field: value},
        )


def test_live_capture_fps_follows_change_poll_frequency(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    _write(
        path,
        '\n[live]\ncapture_fps="legacy value ignored"\nchange_poll_fps=7\n',
    )

    config = load_config(path)

    assert config.live.change_poll_fps == 7
    assert config.live.capture_fps == 14


def test_load_config_rejects_change_poll_frequency_above_derived_limit(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.toml"
    _write(path, "\n[live]\nchange_poll_fps=121\n")

    with pytest.raises(ConfigError, match="change_poll_fps"):
        load_config(path)


def test_preview_config_accepts_continuous_gui_background_opacity_range() -> None:
    for opacity in (0.0, 0.23, DEFAULT_DARK_OVERLAY_OPACITY):
        assert PreviewConfig(overlay_opacity=opacity).overlay_opacity == opacity
