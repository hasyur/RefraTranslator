from __future__ import annotations

import os
from pathlib import Path

import pytest

from ._support import (
    _application,
    _find_quick_item,
    _find_quick_items,
    _visible_text_items,
    _slider_scene_point,
    _wait_for_page_layout,
    _write_config,
)
from PySide6.QtCore import QMetaObject, QObject, QPointF, QRect, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QFontInfo, QImage
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost, WindowsGlobalHotkey
from game_screen_translator.gui.theme import SKIN_DOHNA, SKIN_PRISM
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.latency import LiveLatencyStats
from game_screen_translator.live.snapshot import SnapshotEntry, new_snapshot, save_snapshot
from game_screen_translator.profiles import create_game_profile, load_game_profile


@pytest.fixture
def prism_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest):
    monkeypatch.setattr(WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config = tmp_path / "config.toml"
    _write_config(config)
    profile = create_game_profile(config, load_config(config), "preview", display_name="界面验收配置")
    if hasattr(request, "param") and request.param != "no-run":
        save_snapshot(profile.directory, new_snapshot(
            (SnapshotEntry("menu", 0, "Continue", "继续游戏", 0.95, (120, 150, 400, 230)),),
            (), ocr_peak_seconds=None, llm_peak_seconds=None,
            canvas_size=request.param,
        ))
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
    frame.setDevicePixelRatio(frame.width() / window.width())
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


def _item_pixels(frame: QImage, item: QQuickItem) -> list[QColor]:
    scale = frame.devicePixelRatio()
    origin = item.mapToScene(QPointF(0, 0))
    area = QRect(round(origin.x() * scale), round(origin.y() * scale),
                 round(item.width() * scale), round(item.height() * scale))
    area = area.intersected(frame.rect())
    return [
        frame.pixelColor(x, y)
        for y in range(area.top(), area.bottom() + 1)
        for x in range(area.left(), area.right() + 1)
    ]


@pytest.mark.parametrize(
    ("skin", "width", "apply_button", "prism_window"),
    [
        (SKIN_PRISM, 980, "darkSaveAllButton", "no-run"),
        (SKIN_DOHNA, 1136, "saveAllButton", None),
    ],
    ids=["prism-no-run", "dohna-legacy-snapshot-without-canvas"],
    indirect=["prism_window"],
)
def test_overlay_text_style_controls_preview_and_apply(
    prism_window, tmp_path: Path, skin: str, width: int, apply_button: str,
) -> None:
    app, controller, host, window, _ = prism_window
    controller.setSkin(skin)
    window.resize(width, 700)
    host.show()
    app.processEvents()
    if skin == SKIN_DOHNA:
        overlay_menu = _item(window, "dohnaHomeMenuButton_overlay")
        _click(window, overlay_menu)
        assert controller.currentPage == "OVERLAY"
    else:
        controller.setPage("OVERLAY")
        app.processEvents()
    sample = _item(window, "overlaySampleSubtitle")
    _wait_for_page_layout(window, sample, app)
    if skin == SKIN_PRISM:
        assert not _item(window, "overlayResetFont").isEnabled()
    if skin == SKIN_DOHNA:
        assert controller.lastRunAvailable and controller.lastRunOverlayResults
        assert controller.lastRunCanvasWidth == controller.lastRunCanvasHeight == 0
    default_font = sample.property("font")
    machine_path = tmp_path / "config.toml"
    machine = load_config(machine_path)
    profile_id = controller.currentProfileId
    initial = load_game_profile(machine_path, machine, profile_id).runtime_settings.preview

    font_source = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "ariali.ttf"
    if not font_source.is_file():
        pytest.skip("requires the Windows Arial Italic TrueType font")
    font = tmp_path / "字幕 字体.TTF"
    font.write_bytes(font_source.read_bytes())
    # Feed the resolved picker results without taking focus from the desktop.
    controller.setOverlayFontFile(QUrl.fromLocalFile(str(font)))
    selected_font = QFontInfo(sample.property("font"))
    assert selected_font.family() == "Arial"
    assert selected_font.italic() and selected_font.styleName() == "Italic"
    assert selected_font.weight() == QFont.Weight.Normal
    assert _item(window, "overlayFontLabel").property("text") == font.name

    invalid_font = tmp_path / "损坏字体.otf"
    invalid_font.write_bytes(b"not an OpenType font")
    controller.setOverlayFontFile(QUrl.fromLocalFile(str(invalid_font)))
    assert controller.statusText == f"无法加载字体：{invalid_font.name}"
    assert controller.overlayFontPath == str(font)
    assert QFontInfo(sample.property("font")).styleName() == "Italic"

    fill = QColor("#ff5733")
    outline = QColor("#f000ec")
    controller.setOverlayTextColor(fill)
    controller.setOverlayOutlineColor(outline)
    assert sample.property("color") == fill and sample.property("styleColor") == outline
    outlined = _item_pixels(_capture(window, f"overlay-style-{skin}-outline"), sample)
    assert any(pixel == fill for pixel in outlined)
    assert any(pixel.red() > 180 and pixel.green() < 70 and pixel.blue() > 160 for pixel in outlined)

    toggle = _item(window, "overlayOutlineToggle")
    panel = _item(window, "overlaySecondaryPanel" if skin == SKIN_DOHNA else "overlayPrimaryPanel")
    toggle_bottom = toggle.mapToScene(QPointF(0, toggle.height())).y()
    panel_bottom = panel.mapToScene(QPointF(0, panel.height())).y()
    assert toggle_bottom <= panel_bottom
    _click(window, toggle)
    assert not controller.overlayOutlineEnabled
    plain = _item_pixels(_capture(window, f"overlay-style-{skin}-plain"), sample)
    assert any(pixel == fill for pixel in plain)
    assert not any(pixel.red() > 180 and pixel.green() < 70 and pixel.blue() > 160 for pixel in plain)
    if skin == SKIN_PRISM:
        outline_row = _item(window, "prismOverlayOutlineColorRow")
        assert toggle.property("trailingIndicator")
        assert not outline_row.isVisible()
        _click(window, toggle)
        assert outline_row.isVisible()
        for name, color, alpha, label in (
            ("Text", fill, 128, "#FF5733 · 50%"),
            ("Outline", outline, 64, "#F000EC · 25%"),
        ):
            button = _item(window, f"overlayPick{name}Color")
            dialog = window.findChild(QObject, f"overlay{name}ColorDialog")
            assert dialog is not None
            # Supply the native picker's result to the production acceptance handler.
            color.setAlpha(alpha)
            assert dialog.setProperty("selectedColor", color)
            assert QMetaObject.invokeMethod(dialog, "accepted")
            assert button.property("colorValue") == label

        assert sample.property("color") == fill and sample.property("styleColor") == outline
        slider = _item(window, "overlayProjectionAction")
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 0.35))
        assert controller.overlayOpacity == pytest.approx(0.35, abs=0.005)
        _capture(window, "overlay-style-prism-alpha")
        _click(window, toggle)
        assert not outline_row.isVisible()

    assert controller.settingsDirty
    assert load_game_profile(machine_path, machine, profile_id).runtime_settings.preview == initial

    def apply_from_workbench() -> None:
        if skin == SKIN_DOHNA:
            home_navigation = _item(window, "navigationButton0")
            _click(window, home_navigation)
            assert controller.currentPage == "HOME"
        _click(window, _item(window, apply_button))
        if skin == SKIN_DOHNA:
            overlay_menu = _item(window, "dohnaHomeMenuButton_overlay")
            _click(window, overlay_menu)
            assert controller.currentPage == "OVERLAY"

    apply_from_workbench()
    preview = load_game_profile(machine_path, machine, profile_id).runtime_settings.preview
    assert preview.font_path == initial.font_path
    assert preview.inline_font_path == str(font)
    assert QColor(preview.text_color) == fill and QColor(preview.outline_color) == outline
    assert not preview.outline_enabled and not controller.settingsDirty
    assert preview.overlay_opacity == controller.overlayOpacity

    _click(window, _item(window, "overlayResetFont"))
    assert sample.property("font") == default_font
    assert _item(window, "overlayFontLabel").property("text") == "默认字体"
    assert controller.settingsDirty
    apply_from_workbench()
    restored = load_game_profile(machine_path, machine, profile_id).runtime_settings.preview
    assert restored.inline_font_path == "" and not controller.settingsDirty


@pytest.mark.parametrize(
    ("prism_window", "theme_name", "size"),
    [("no-run", "dark", (1280, 820)), (None, "light", (980, 700))],
    indirect=["prism_window"],
    ids=["no-run", "missing-canvas"],
)
def test_overlay_without_usable_positions_shows_one_live_sample(
    prism_window, theme_name: str, size: tuple[int, int],
) -> None:
    app, controller, host, window, _ = prism_window
    controller.setTheme(theme_name)
    window.resize(*size)
    host.show()
    navigation = _item(window, "refraDarkNavigationButton4")
    _wait_for_page_layout(window, navigation, app)
    _click(window, navigation)
    assert controller.currentPage == "OVERLAY"
    sample = _item(window, "overlaySampleSubtitle")
    _wait_for_page_layout(window, sample, app)
    page = _item(window, "overlayPage")
    preview = _item(page, "prismOverlayPreviewColumn")
    style = _item(page, "prismOverlayStyleColumn")
    assert preview.y() == pytest.approx(style.y())
    assert preview.x() + preview.width() < style.x()
    for heading in ("PREVIEW", "字幕预览"):
        assert _visible_text_items(preview, heading)
    for heading in ("STYLE", "字幕样式"):
        assert _visible_text_items(style, heading)
    assert not _visible_text_items(page, "样式示例")
    assert not _visible_text_items(page, "上次译文位置")
    assert len(_find_quick_items(page, "overlayCanvas")) == 1
    assert not _find_quick_items(page, "overlayLastRunEntry")
    assert sample.property("text") == "继续游戏　Continue"

    slider = _item(style, "overlayProjectionAction")
    assert slider.property("slanted")
    assert _item(slider, "prismSliderSlantedHandle").isVisible()
    mask = _item(preview, "prismOverlaySampleMask")
    assert mask.property("color").alphaF() == 0
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 0.35))
    assert controller.overlayOpacity == pytest.approx(0.35, abs=0.005)
    assert mask.property("color").alphaF() == pytest.approx(0.35, abs=0.005)
    _capture(window, f"overlay-sample-{theme_name}")


@pytest.mark.parametrize("prism_window", [(800, 600)], indirect=True)
@pytest.mark.parametrize("size", [(1280, 820), (980, 700)])
def test_overlay_mask_changes_only_the_recorded_subtitle(prism_window, size: tuple[int, int]) -> None:
    app, controller, host, window, _ = prism_window
    controller.setPage("OVERLAY")
    controller.setTheme("light")
    window.resize(*size)
    host.show()
    slider = _item(window, "overlayProjectionAction")
    _wait_for_page_layout(window, slider, app)

    page = _item(window, "overlayPage")
    assert len(_find_quick_items(page, "overlayCanvas")) == 1
    scene = _item(page, "overlayCanvas")
    scene_mask = _item(scene, "overlayLastRunEntry")
    subtitle, = _visible_text_items(scene_mask, "继续游戏")
    assert controller.lastRunAvailable
    assert not _item(page, "overlaySampleSubtitle").isVisible()
    assert _visible_text_items(page, "上次译文位置")
    assert scene.width() / scene.height() == pytest.approx(800 / 600)
    assert scene_mask.x() / scene.width() == pytest.approx(120 / 800)
    assert scene_mask.y() / scene.height() == pytest.approx(150 / 600)
    assert scene_mask.width() / scene.width() == pytest.approx(280 / 800)
    assert scene_mask.height() / scene.height() == pytest.approx(80 / 600)
    assert scene_mask.property("maskOpacity") == 0
    at_zero = _capture(window, "overlay-recorded-0")
    left = _sample(at_zero, scene, 0.1, 0.1)
    right = _sample(at_zero, scene, 0.8, 0.8)
    assert right[1] > left[1] and left[2] > left[0]
    original_inside = _sample(at_zero, scene_mask, 0.16, 0.17)
    assert sum(original_inside) > 50
    original_outside = _sample(at_zero, scene, 0.40, 0.62)

    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=_slider_scene_point(slider, 0.55))
    app.processEvents()
    assert controller.overlayOpacity == pytest.approx(0.55, abs=0.005)
    assert controller.settingsDirty
    assert _item(window, "overlayOpacityValue").property("text") == "55%"
    assert scene_mask.property("maskOpacity") == controller.overlayOpacity
    at_current = _capture(window, "overlay-recorded-light")
    assert _sample(at_current, scene, 0.40, 0.62) == original_outside
    assert _sample(at_current, scene_mask, 0.16, 0.17) == pytest.approx(
        [value * 0.45 for value in original_inside], abs=3
    )

    controller.setTheme("dark")
    dark = _capture(window, "overlay-recorded-dark")
    light_pixel = _sample(at_current, scene, 0.1, 0.1)
    dark_pixel = _sample(dark, scene, 0.1, 0.1)
    assert light_pixel[1] > dark_pixel[1] + 45
    assert dark_pixel == pytest.approx((18, 43, 77), abs=3)

    controller.setOverlayTextColor(QColor("#ff5733"))
    controller.setOverlayOutlineColor(QColor("#f000ec"))
    assert subtitle.property("color") == QColor("#ff5733")
    assert subtitle.property("styleColor") == QColor("#f000ec")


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
