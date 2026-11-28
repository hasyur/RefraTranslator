"""Live process startup, capture geometry, and resource assembly."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
from types import ModuleType

from PySide6.QtWidgets import QApplication

from game_screen_translator.branding import PRODUCT_NAME
from game_screen_translator.capture.dxcam_capture import DxcamCapture
from game_screen_translator.config import AppConfig
from game_screen_translator.ocr.paddle import PaddleOcrEngine
from game_screen_translator.profiles import GameProfile

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def _live_message(message: str) -> None:
    print(f"[{PRODUCT_NAME} Live] {message}", flush=True)


def prefer_game_process_priority() -> bool:
    """Lower only this translator process so the game wins CPU contention."""
    if os.name != "nt":
        return False
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_current_process = kernel32.GetCurrentProcess
        get_current_process.argtypes = ()
        get_current_process.restype = wintypes.HANDLE
        set_priority_class = kernel32.SetPriorityClass
        set_priority_class.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        set_priority_class.restype = wintypes.BOOL
        return bool(
            set_priority_class(get_current_process(), BELOW_NORMAL_PRIORITY_CLASS)
        )
    except (AttributeError, OSError, ValueError):
        return False


def _overlay_geometry(app: QApplication, capture: DxcamCapture, config: AppConfig):
    screens = app.screens()
    if config.live.monitor_index >= len(screens):
        raise RuntimeError(
            f"Qt 只发现 {len(screens)} 个显示器，无法选择 monitor_index={config.live.monitor_index}"
        )
    if capture.output_size is None or capture.region is None:
        raise RuntimeError("采集器没有返回显示器尺寸或区域")
    screen = screens[config.live.monitor_index]
    geometry = screen.geometry()
    output_width, output_height = capture.output_size
    left, top, right, bottom = capture.region
    scale_x = geometry.width() / output_width
    scale_y = geometry.height() / output_height
    return screen, (
        geometry.x() + round(left * scale_x),
        geometry.y() + round(top * scale_y),
        max(1, round((right - left) * scale_x)),
        max(1, round((bottom - top) * scale_y)),
    )


def run_live(
    runtime: ModuleType,
    config: AppConfig,
    config_path: Path,
    *,
    duration_seconds: float | None = None,
    debug_border: bool | None = None,
    test_source: Path | None = None,
    profile: GameProfile | None = None,
) -> int:
    if debug_border is None:
        debug_border = config.live.debug_border
    if not runtime.prefer_game_process_priority():
        print("警告：未能将翻译器进程调整为低于游戏的 CPU 优先级。")
    runtime._live_message("creating QApplication")
    app = runtime.QApplication.instance() or runtime.QApplication([runtime.LIVE_PROCESS_NAME])
    app.setApplicationName(runtime.PRODUCT_NAME)
    app.setApplicationDisplayName(runtime.PRODUCT_NAME)
    app.setQuitOnLastWindowClosed(False)

    runtime._live_message(f"initializing OCR on {config.ocr.device}")
    ocr = runtime.PaddleOcrEngine(
        language=config.ocr.language,
        min_score=config.ocr.min_score,
        cache_dir=(config_path.resolve().parent / config.ocr.cache_dir),
        detection_model=config.ocr.detection_model,
        recognition_model=config.ocr.recognition_model,
        model_source=config.ocr.model_source,
        device=config.ocr.device,
        detection_max_side=config.ocr.detection_max_side,
    )
    runtime._live_message(f"OCR ready: {ocr.runtime_description}")
    if config.translation.backend == "builtin":
        runtime._live_message(
            f"starting managed local model: {config.translation.builtin_model}"
        )
    with runtime.managed_translation_backend(config, config_path) as runtime_config:
        if config.translation.backend == "builtin":
            runtime._live_message(
                f"managed local model ready: {runtime_config.translation.model}"
            )
        return runtime._run_live_ready(
            runtime_config,
            config_path,
            app=app,
            ocr=ocr,
            duration_seconds=duration_seconds,
            debug_border=debug_border,
            test_source=test_source,
            profile=profile,
        )


def _run_live_ready(
    runtime: ModuleType,
    config: AppConfig,
    config_path: Path,
    *,
    app: QApplication,
    ocr: PaddleOcrEngine,
    duration_seconds: float | None = None,
    debug_border: bool = False,
    test_source: Path | None = None,
    profile: GameProfile | None = None,
) -> int:
    runtime._live_message(
        f"starting capture: monitor={config.live.monitor_index} "
        f"fps={config.live.capture_fps} "
        f"region_ratio={config.live.region_ratio} "
        f"mode={config.live.trigger_mode}"
    )
    capture = runtime.DxcamCapture(
        monitor_index=config.live.monitor_index,
        region_ratio=config.live.region_ratio,
        target_fps=config.live.capture_fps,
        backend=config.live.capture_backend,
        continuous=config.live.trigger_mode != "mouse_dwell",
    )
    capture.start()
    runtime._live_message(f"capture ready: backend={capture.active_backend}")
    screen, geometry = runtime._overlay_geometry(app, capture, config)
    browser_overlay = None
    if config.recording.browser_overlay_enabled:
        if capture.output_size is None or capture.region is None:
            capture.close()
            raise RuntimeError("采集器没有返回 OBS Browser Source 所需的画布信息")
        browser_overlay = runtime.BrowserOverlayServer(
            canvas_size=capture.output_size,
            capture_region=capture.region,
            port=config.recording.browser_overlay_port,
        )
        try:
            browser_overlay.start()
        except OSError as exc:
            capture.close()
            raise RuntimeError(
                "无法启动 OBS Browser Source："
                f"{config.recording.browser_overlay_url}（{exc}）。"
                "请更换 recording.browser_overlay_port 或关闭该功能。"
            ) from exc
        runtime._live_message(f"browser overlay ready: {browser_overlay.url}")
    test_window = None
    if test_source is not None:
        from PySide6.QtGui import QPixmap

        source_path = test_source.resolve()
        pixmap = QPixmap(str(source_path))
        if pixmap.isNull():
            capture.close()
            raise FileNotFoundError(f"无法加载实时测试图片：{source_path}")
        test_window = runtime.QLabel()
        test_window.setWindowTitle(f"{runtime.PRODUCT_NAME} Live Test Source")
        test_window.setWindowFlags(
            runtime.Qt.WindowType.FramelessWindowHint | runtime.Qt.WindowType.WindowStaysOnTopHint
        )
        scaled = pixmap.scaled(
            geometry[2],
            geometry[3],
            runtime.Qt.AspectRatioMode.KeepAspectRatio,
            runtime.Qt.TransformationMode.SmoothTransformation,
        )
        test_window.setPixmap(scaled)
        test_window.setFixedSize(scaled.size())
        test_window.move(geometry[0], geometry[1])
        test_window.show()
    overlay = runtime.TranslationOverlay(
        geometry=geometry,
        style=runtime.OverlayStyle(
            blur_radius=config.preview.blur_radius,
            overlay_opacity=config.preview.overlay_opacity,
            font_path=config.preview.font_path,
            inline_font_path=config.preview.inline_font_path,
            text_color=config.preview.text_color,
            outline_enabled=config.preview.outline_enabled,
            outline_color=config.preview.outline_color,
        ),
        debug_border=debug_border,
    )
    control = runtime.LiveControlWindow(
        app.quit,
        profile_name=profile.display_name if profile is not None else "会话模式",
        theme=runtime._read_live_theme(config_path, app),
    )
    runtime._position_live_control(control, screen)
    controller = runtime.LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=control,
        app=app,
        browser_overlay=browser_overlay,
        profile=profile,
        debug=debug_border,
    )
    app.aboutToQuit.connect(controller.close)
    runtime._live_message("showing overlay and control windows")
    overlay.show()
    control.show()
    controller.start()
    runtime._live_message("ready")
    if duration_seconds is not None:
        if duration_seconds <= 0:
            raise ValueError("--duration 必须大于 0")
        runtime.QTimer.singleShot(round(duration_seconds * 1000), app.quit)
    exit_code = app.exec()
    if test_window is not None:
        test_window.close()
    return exit_code
