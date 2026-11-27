from __future__ import annotations

import os
from pathlib import Path

import pytest

from ._support import (
    _application,
    _find_quick_item,
    _slider_scene_point,
    _wait_for_page_layout,
    _write_config,
)
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost, WindowsGlobalHotkey
from game_screen_translator.gui.theme import SKIN_PRISM
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.latency import LiveLatencyStats
from game_screen_translator.profiles import create_game_profile


@pytest.fixture
def prism_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config = tmp_path / "config.toml"
    _write_config(config)
    create_game_profile(config, load_config(config), "preview", display_name="界面验收配置")
    log = tmp_path / "output" / "live.log"
    log.parent.mkdir()
    latency = LiveLatencyStats()
    latency.record_ocr_pipeline(
        scan_kind="roi", scan_label="局部 ROI",
        change_activity_seconds=0.08, scheduling_seconds=0.012,
        preparation_seconds=0.003, worker_queue_seconds=0,
        ocr_seconds=0.086, collection_seconds=0.001, processing_seconds=0.002,
    )
    latency.record_translation(
        stability_seconds=0.1, queue_seconds=0.002,
        llm_seconds=1.2, total_seconds=1.8, batch_size=2,
    )
    log.write_text(
        "界面测试数据\n实时统计：OCR 1 次\n延迟统计："
        + latency.render().replace("\n", "；") + "\n"
        + latency.render_ocr_summary() + "\n",
        encoding="utf-8",
    )
    controller = WorkbenchController(config, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("dark")
    controller.setReducedMotion(True)
    controller.setOverlayOpacity(0)
    controller.setTriggerMethodIndex(1)
    controller.setChangePollFps(6)
    controller.setClearAfterMs(150)
    controller.setRoiResponseTargetMs(350)
    assert controller.saveRuntimeSettings()

    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        yield app, controller, host, window, log
    finally:
        host.shutdown()
        app.processEvents()


def _item(owner: QQuickWindow | QQuickItem, name: str) -> QQuickItem:
    item = _find_quick_item(owner, name)
    assert item is not None, name
    return item


def _click(window: QQuickWindow, item: QQuickItem) -> None:
    assert item.isVisible() and item.isEnabled()
    center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center.toPoint())
    QTest.qWait(45)


def _capture(window: QQuickWindow, name: str) -> QImage:
    window.update()
    QTest.qWait(40)
    frame = window.grabWindow()
    assert not frame.isNull()
    if output := os.environ.get("REFRA_OVERLAY_SETTINGS_EVIDENCE"):
        destination = Path(output)
        destination.mkdir(parents=True, exist_ok=True)
        assert frame.save(str(destination / f"{name}-{window.width()}x{window.height()}.png"))
    return frame


def _sample(frame: QImage, item: QQuickItem, x: float, y: float) -> tuple[int, int, int]:
    point = item.mapToScene(QPointF(item.width() * x, item.height() * y))
    scale = frame.devicePixelRatio()
    color = frame.pixelColor(round(point.x() * scale), round(point.y() * scale))
    return color.red(), color.green(), color.blue()


@pytest.mark.parametrize("size", [(1280, 820), (980, 700)])
def test_overlay_mask_changes_subtitle_only(prism_window, size: tuple[int, int]) -> None:
    app, controller, host, window, _ = prism_window
    controller.setPage("OVERLAY")
    window.resize(*size)
    host.show()
    slider = _item(window, "overlayProjectionAction")
    _wait_for_page_layout(window, slider, app)

    scene = _item(window, "prismOverlaySceneImage")
    assert "overlay-scene.jpg" in scene.property("source").toString()
    blur_detail = _item(window, "prismOverlayBlurOnly")
    current_detail = _item(window, "prismOverlayCurrent")
    blur_mask = _item(blur_detail, "prismOverlayExampleMask")
    current_mask = _item(current_detail, "prismOverlayExampleMask")
    scene_mask = _item(_item(window, "overlayLastRunCanvas"), "prismOverlayExampleMask")
    assert not controller.lastRunAvailable
    assert current_mask.property("maskOpacity") == blur_mask.property("maskOpacity") == 0

    at_zero = _capture(window, "overlay-0")
    original_inside = _sample(at_zero, scene_mask, 0.16, 0.17)
    assert sum(original_inside) > 50
    original_outside = _sample(at_zero, scene, 0.40, 0.62)
    assert _sample(at_zero, blur_mask, 0.16, 0.17) == pytest.approx(
        _sample(at_zero, current_mask, 0.16, 0.17), abs=5
    )

    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 0.55))
    app.processEvents()
    assert controller.overlayOpacity == pytest.approx(0.55, abs=0.005)
    assert controller.settingsDirty
    assert _item(window, "overlayOpacityValue").property("text") == "55%"
    assert current_mask.property("maskOpacity") == controller.overlayOpacity
    assert blur_mask.property("maskOpacity") == 0
    at_current = _capture(window, "overlay-55")
    assert _sample(at_current, scene, 0.40, 0.62) == original_outside
    assert _sample(at_current, scene_mask, 0.16, 0.17) == pytest.approx(
        [value * 0.45 for value in original_inside], abs=3
    )
    assert _sample(at_current, blur_mask, 0.16, 0.17) == _sample(
        at_zero, blur_mask, 0.16, 0.17
    )


@pytest.mark.parametrize("size", [(1280, 820), (980, 700)])
def test_settings_tabs_values_and_mouse_schedule(prism_window, size: tuple[int, int]) -> None:
    app, controller, host, window, log = prism_window
    controller.setPage("SETTINGS")
    window.resize(*size)
    host.show()
    refresh = _item(window, "settingsRefreshDiagnostics")
    _wait_for_page_layout(window, refresh, app)
    details = _item(window, "prismSettingsDiagnosticDetails")
    latency = _item(window, "settingsLatencyScroll")
    profile = _item(window, "settingsProfileScroll")
    metrics = [_item(window, f"prismSettingsMetric{index}") for index in range(3)]
    assert all(metric.isVisible() for metric in metrics)
    assert [metric.property("text") for metric in metrics] == ["86 ms", "1.20 s", "184 ms"]
    assert not latency.isVisible() and not profile.isVisible()
    _capture(window, "settings-latency")
    _click(window, details)
    assert latency.isVisible() and not profile.isVisible()
    assert "86ms" in _item(latency, "settingsOcrLatency").property("text")
    _capture(window, "settings-latency-full")

    _click(window, _item(window, "prismSettingsProfileTab"))
    assert details.property("text") == "查看完整配置详情"
    assert not latency.isVisible() and not profile.isVisible()
    assert controller.profileDiagnosticSummary["name"] == "界面验收配置"
    assert controller.profileDiagnosticSummary["region"] == "整个显示器"
    _capture(window, "settings-profile")
    _click(window, details)
    assert profile.isVisible() and not latency.isVisible()
    assert _item(profile, "settingsProfileDiagnostic").property("text") == controller.infoText
    _capture(window, "settings-profile-full")

    _click(window, _item(window, "prismSettingsLatencyTab"))
    assert latency.isVisible() and details.property("text") == "返回摘要"
    _click(window, details)
    assert not latency.isVisible()
    log.write_text("等待运行结束\n", encoding="utf-8")
    _click(window, refresh)
    assert all(_item(window, f"prismSettingsMetric{index}").property("text") == "—" for index in range(3))

    controller.setTriggerMethodIndex(2)
    app.processEvents()
    assert not _item(window, "settingsCalibrationStepper").isVisible()
    assert not _item(window, "settingsClearAfterStepper").isVisible()
    assert _item(window, "settingsRoiResponseStepper").isVisible()
    assert not _item(window, "fullFrameSchedule").isVisible()
    _capture(window, "settings-mouse")
