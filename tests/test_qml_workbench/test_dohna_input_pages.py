from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QWheelEvent
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QSignalSpy, QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui import workbench_controller as controller_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.region_selector import RegionSelector
from game_screen_translator.gui.theme import SKIN_DOHNA, SKIN_PRISM
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.snapshot import SnapshotEntry, new_snapshot, save_snapshot, snapshot_path
from game_screen_translator.profiles import create_game_profile, load_game_profile

from ._support import (
    _application,
    _find_quick_item,
    _key_clicks,
    _quick_popup,
    _scroll_control_into_view,
    _wait_for_page_layout,
    _workbench_save_button_name,
    _write_config,
)


@pytest.fixture
def dohna_workbench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    path = tmp_path / "config.toml"
    _write_config(path)
    profile = create_game_profile(path, load_config(path), "game", display_name="测试游戏")
    save_snapshot(
        profile.directory,
        new_snapshot(
            (SnapshotEntry("selected-line", 0, "設定", "游戏设置", 0.91, (20, 30, 100, 60)),),
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
        ),
    )
    controller = WorkbenchController(path, probe_ocr_devices=False)
    controller.setSkin(SKIN_DOHNA)
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        window.resize(980, 700)
        host.show()
        app.processEvents()
        yield app, controller, window, path
    finally:
        for widget in app.topLevelWidgets():
            if isinstance(widget, RegionSelector) and widget.isVisible():
                widget.close()
        host.shutdown()


def item(parent: QQuickWindow | QQuickItem, name: str) -> QQuickItem:
    control = _find_quick_item(parent, name)
    assert control is not None, name
    return control


def click(window: QQuickWindow, control: QQuickItem, *, offset: QPoint | None = None) -> None:
    assert control.isVisible() and control.isEnabled(), control.objectName()
    position = control.mapToScene(QPointF(control.width() / 2, control.height() / 2)).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position + (offset or QPoint()))
    _application().processEvents()


def replace_text(window: QQuickWindow, control: QQuickItem, value: str) -> None:
    click(window, control)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _key_clicks(window, value)
    _application().processEvents()


def visible_text(root: QQuickItem) -> list[str]:
    texts = []
    pending = [root]
    while pending:
        next_item = pending.pop()
        if next_item.isVisible():
            if next_item.inherits("QQuickText"):
                texts.append(next_item.property("text"))
            pending.extend(next_item.childItems())
    return texts


def assert_selector_label_fits(label: QQuickItem, expected: str) -> None:
    assert label.property("text") == expected
    assert not label.property("truncated")
    horizontal_padding = float(label.property("leftPadding")) + float(label.property("rightPadding"))
    assert label.property("contentWidth") <= label.width() - horizontal_padding + 1
    assert label.property("contentHeight") <= label.height() + 1


def assert_popup_labels_fit(selector: QQuickItem, expected: list[str]) -> None:
    popup = _quick_popup(selector)
    assert popup.property("visible") is True
    view = popup.property("contentItem")
    delegates = view.property("contentItem").childItems()
    for text in expected:
        delegate = next(child for child in delegates if child.property("modelData") == text)
        label = delegate.property("contentItem")
        assert label.isVisible()
        assert_selector_label_fits(label, text)


def test_dohna_capture_projects_edits_and_saves_custom_region(dohna_workbench) -> None:
    app, controller, window, path = dohna_workbench
    controller.setCaptureRegion(240, 780, 1440, 216)
    controller.setPage("CAPTURE")
    diagram = item(window, "captureGeometrySurface")
    field_row = item(window, "captureRegionFields")
    _wait_for_page_layout(window, field_row, app)
    assert window.width() == 980
    assert field_row.mapToScene(QPointF(0, field_row.height())).y() <= 638
    assert diagram.width() == pytest.approx(field_row.width(), abs=1)

    stage = item(window, "captureGeometryStage")
    projection = item(window, "captureRegionPreview")
    assert stage.width() / stage.height() == pytest.approx(1920 / 1080)
    assert projection.x() / stage.width() == pytest.approx(240 / 1920)
    assert projection.y() / stage.height() == pytest.approx(780 / 1080)
    assert projection.width() / stage.width() == pytest.approx(1440 / 1920)
    assert projection.height() / stage.height() == pytest.approx(216 / 1080)
    fields = [field for field in field_row.childItems() if field.property("settingKey")]
    assert len(fields) == 4
    assert len({round(field.y()) for field in fields}) == 1
    left = next(field for field in fields if field.property("settingKey") == "capture-left")
    editor = _find_quick_item(left, "numberStepperEditor")
    assert editor is not None
    replace_text(window, editor, "300")
    QTest.keyClick(window, Qt.Key.Key_Return)
    app.processEvents()
    assert controller.captureLeft == 300
    assert item(window, "captureRegionHeader").property("meta") == "• 未保存"
    click(window, item(window, _workbench_save_button_name(window)))
    saved = load_game_profile(path, load_config(path), "game")
    assert saved.capture_settings.region_ratio == pytest.approx((300 / 1920, 780 / 1080, 1440 / 1920, 216 / 1080))
    assert not controller.captureDirty

    custom = item(window, "captureCustomAction")
    assert custom.property("text") == "自定义区域"
    assert custom.property("selected") is True
    assert "重新框选区域 ↗" not in visible_text(item(window, "capturePage"))
    feedback = QSignalSpy(item(window, "capturePage").visualAction)

    click(window, custom)
    QTest.qWait(35)
    selector = next(
        widget for widget in app.topLevelWidgets()
        if isinstance(widget, RegionSelector) and widget.isVisible()
    )
    assert not window.isVisible()
    QTest.keyClick(selector, Qt.Key.Key_Escape)
    QTest.qWait(40)
    assert window.isVisible() and controller.captureLeft == 300
    assert feedback.count() == 0

    click(window, item(window, "captureScanAction"))
    assert not controller.customRegion and not editor.isEnabled()
    assert projection.width() == stage.width() and projection.height() == stage.height()

    assert custom.property("selected") is False
    click(window, custom)
    QTest.qWait(35)
    selector = next(
        widget for widget in app.topLevelWidgets()
        if isinstance(widget, RegionSelector) and widget.isVisible()
    )
    origin = QPoint(25, 35)
    end = QPoint(185, 165)
    QTest.mousePress(selector, Qt.MouseButton.LeftButton, pos=origin)
    QTest.mouseMove(selector, end)
    QTest.mouseRelease(selector, Qt.MouseButton.LeftButton, pos=end)
    QTest.qWait(40)
    assert window.isVisible() and controller.customRegion and not controller.captureDirty
    assert editor.isEnabled()
    assert feedback.count() == 2
    assert feedback.at(1) == ["scan"]


def test_dohna_capture_uses_same_readable_monitor_labels_in_both_states(
    dohna_workbench, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, controller, window, _path = dohna_workbench
    controller._monitor_values = [0, 1]
    long_name = "DisplayPort Monitor High Resolution Extended Hardware Description"
    controller._monitor_details = [("H27T22C", 2560, 1440, 1), (long_name, 3840, 2160, 1.25)]
    monkeypatch.setattr(
        controller, "_selected_display_size",
        lambda: controller._monitor_details[controller.monitorIndex][1:3]
        if controller._monitor_details else (0, 0),
    )
    expected = ["显示器 1 · H27T22C · 2560×1440", f"显示器 2 · {long_name} · 3840×2160 · 1.25x"]
    controller.setPage("CAPTURE")
    controller.stateChanged.emit()
    selector = item(window, "captureMonitorSelector")
    label = selector.property("contentItem")
    for width, height, target, key in (
        (980, 700, 1, Qt.Key.Key_End),
        (1360, 840, 0, Qt.Key.Key_Home),
    ):
        window.resize(width, height)
        _wait_for_page_layout(window, selector, app)
        assert_selector_label_fits(label, expected[controller.monitorIndex])
        click(window, selector)
        QTest.qWait(40)
        assert_popup_labels_fit(selector, expected)
        QTest.keyClick(window, key)
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()
        assert controller.monitorIndex == target
        _wait_for_page_layout(window, selector, app)
        assert_selector_label_fits(label, expected[target])
        if target == 1:
            assert label.property("lineCount") > 1
            page = item(window, "capturePage")
            coordinates = item(page, "captureRegionFields")
            bottom = coordinates.mapToItem(page, QPointF(0, coordinates.height())).y()
            assert bottom == pytest.approx(page.height() - 2, abs=1)

    controller._monitor_values = []
    controller._monitor_details = []
    controller.stateChanged.emit()
    app.processEvents()
    assert selector.property("currentIndex") == -1 and not selector.isEnabled()
    assert_selector_label_fits(label, "没有可用的显示器")
    assert not item(window, "captureCustomAction").isEnabled()
    assert not item(window, "captureGeometryStage").isVisible()


def test_dohna_capture_gives_spare_space_to_the_diagram_without_scrolling(
    dohna_workbench,
) -> None:
    app, controller, window, _path = dohna_workbench
    controller.setPage("CAPTURE")
    page = item(window, "capturePage")
    diagram = item(page, "captureGeometrySurface")
    stage = item(diagram, "captureGeometryStage")
    heading = item(page, "captureMonitorSelector").parentItem()
    mode = item(page, "captureRegionHeader")
    coordinates = item(page, "captureRegionFields")
    assert _find_quick_item(page, "captureSettingsScroll") is None

    stage_widths = []
    for width, height in ((980, 700), (1360, 840), (1360, 1120)):
        window.resize(width, height)
        _wait_for_page_layout(window, diagram, app)
        assert not any(
            control.isVisible() and control.inherits("QQuickFlickable")
            for control in page.findChildren(QQuickItem)
        )
        heading_bounds = heading.mapRectToItem(page, heading.boundingRect())
        diagram_bounds = diagram.mapRectToItem(page, diagram.boundingRect())
        mode_bounds = mode.mapRectToItem(page, mode.boundingRect())
        coordinate_bounds = coordinates.mapRectToItem(page, coordinates.boundingRect())
        assert heading_bounds.top() == pytest.approx(0, abs=1)
        assert 0 <= diagram_bounds.top() - heading_bounds.bottom() <= 12
        assert 0 <= mode_bounds.top() - diagram_bounds.bottom() <= 42
        assert 0 <= coordinate_bounds.top() - mode_bounds.bottom() <= 10
        assert coordinate_bounds.bottom() == pytest.approx(page.height() - 2, abs=1)
        assert diagram.width() == pytest.approx(page.width(), abs=1)
        assert stage.width() / stage.height() == pytest.approx(1920 / 1080)
        assert diagram.boundingRect().contains(stage.mapRectToItem(diagram, stage.boundingRect()))
        for tick in stage.findChildren(QQuickItem, "captureAxisTick"):
            if tick.isVisible():
                assert diagram.boundingRect().contains(tick.mapRectToItem(diagram, tick.boundingRect()))
        stage_widths.append(stage.width())

    assert stage_widths[0] > 500
    assert stage_widths[1] > stage_widths[0]
    assert stage_widths[2] > stage_widths[1]
    assert diagram.width() - stage_widths[2] < 55


def test_dohna_capture_contains_a_portrait_display_and_keeps_the_small_region_clear(
    dohna_workbench, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, controller, window, _path = dohna_workbench
    monkeypatch.setattr(controller, "_selected_display_size", lambda: (1080, 1920))
    controller.setCaptureRegion(40, 1700, 150, 45)
    controller.setPage("CAPTURE")
    diagram = item(window, "captureGeometrySurface")
    stage = item(diagram, "captureGeometryStage")
    selection = item(stage, "captureRegionPreview")
    plate = item(diagram, "captureSizeReadoutPlate")
    readout = item(plate, "captureSizeReadout")

    for width, height in ((980, 700), (1360, 840), (1360, 1120)):
        window.resize(width, height)
        _wait_for_page_layout(window, diagram, app)
        assert stage.width() / stage.height() == pytest.approx(1080 / 1920)
        assert diagram.height() - stage.height() < 65
        assert diagram.boundingRect().contains(stage.mapRectToItem(diagram, stage.boundingRect()))
        assert readout.property("text") == "150 × 45 px"
        plate_bounds = plate.mapRectToItem(diagram, plate.boundingRect())
        region_bounds = selection.mapRectToItem(diagram, selection.boundingRect())
        assert not plate_bounds.intersects(region_bounds)


def test_dohna_capture_readout_keeps_small_and_edge_regions_visible(dohna_workbench) -> None:
    app, controller, window, _path = dohna_workbench
    controller.setPage("CAPTURE")
    stage = item(window, "captureGeometryStage")
    region = item(window, "captureRegionPreview")
    plate = item(window, "captureSizeReadoutPlate")
    readout = item(window, "captureSizeReadout")
    _wait_for_page_layout(window, stage, app)

    for left, top, width, height, inside in (
        (740, 780, 180, 35, False),
        (0, 0, 180, 35, False),
        (1740, 1045, 180, 35, False),
        (0, 0, 90, 1080, False),
        (240, 780, 1440, 216, True),
    ):
        controller.setCaptureRegion(left, top, width, height)
        app.processEvents()
        plate_rect = plate.mapRectToItem(stage, plate.boundingRect())
        region_rect = region.mapRectToItem(stage, region.boundingRect())
        assert readout.property("text") == f"{width} × {height} px"
        stage_bounds = stage.boundingRect().adjusted(-0.01, -0.01, 0.01, 0.01)
        assert plate.isVisible() and stage_bounds.contains(plate_rect)
        if inside:
            assert region_rect.contains(plate_rect)
            assert plate_rect.center().x() == pytest.approx(region_rect.center().x())
            assert plate_rect.center().y() == pytest.approx(region_rect.center().y())
        else:
            assert not plate_rect.intersects(region_rect)


def test_dohna_ocr_presets_diagnostics_switches_and_results(
    dohna_workbench, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, controller, window, _path = dohna_workbench
    probe_calls = []

    def probe_devices() -> None:
        probe_calls.append(True)
        controller._set_ocr_device_choices((("gpu:1", "GPU 1"),), None)

    monkeypatch.setattr(controller._device_probe, "start", probe_devices)
    controller.setDetectionQualityIndex(1)
    controller.setPage("OCR")
    scroll = item(window, "ocrSettingsScroll")
    _wait_for_page_layout(window, scroll, app)
    assert scroll.property("contentHeight") <= scroll.height()
    click(window, item(window, "ocrProbeAction"))
    assert probe_calls == [True]
    assert "NVIDIA GPU" in controller.statusText

    fast = item(window, "ocrQualityPreset0")
    balanced = item(window, "ocrQualityPreset1")
    quality_summary = item(window, "ocrQualitySummary")
    assert window.width() == 980 and quality_summary.isVisible()
    summary_bounds = quality_summary.mapRectToScene(quality_summary.boundingRect())
    assert summary_bounds.right() < fast.mapToScene(QPointF()).x()
    initial_summary = controller.detectionQualitySummary
    assert quality_summary.property("text") == initial_summary
    fast_face = fast.findChild(QObject, "dohnaInputActionFace")
    balanced_face = balanced.findChild(QObject, "dohnaInputActionFace")
    assert fast_face is not None and balanced_face is not None
    assert QColor(fast_face.property("fillColor")).alpha() == 0
    ink = QColor(balanced_face.property("fillColor"))
    assert ink.alpha() == 255
    center = fast.mapToScene(QPointF(fast.width() / 2, fast.height() / 2)).toPoint()
    QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=center)
    assert QColor(fast_face.property("fillColor")) == ink
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=center)
    app.processEvents()
    assert controller.detectionQualityIndex == 0
    assert quality_summary.property("text") == controller.detectionQualitySummary != initial_summary
    assert quality_summary.property("text").endswith(f"{controller.detectionMaxSide} px")
    assert QColor(fast_face.property("fillColor")) == ink
    assert QColor(balanced_face.property("fillColor")) != ink
    merge = item(window, "textMergeToggle")
    assert not merge.isEnabled()
    click(window, item(window, "ocrQualityPreset1"))
    assert controller.detectionQualityIndex == 1 and merge.isEnabled()

    filter_toggle = item(window, "ocrFilterToggle")
    han_toggle = item(window, "translateHanOnlyToggle")
    if not controller.ocrFilterEnabled:
        click(window, filter_toggle)
    initial_han = controller.ocrTranslateHanOnly
    click(window, han_toggle)
    assert controller.ocrTranslateHanOnly is not initial_han
    click(window, filter_toggle)
    assert not controller.ocrFilterEnabled and not han_toggle.isEnabled()

    selector = item(window, "triggerMethodSelector")
    click(window, selector)
    QTest.keyClick(window, Qt.Key.Key_End)
    QTest.keyClick(window, Qt.Key.Key_Return)
    app.processEvents()
    assert controller.triggerMethodIndex == 2
    assert item(window, "mouseDwellMsStepper").isVisible()

    click(window, item(window, "dohnaOcrHistoryTab"))
    results = item(window, "ocrLastRunList")
    _wait_for_page_layout(window, results, app)
    texts = visible_text(results)
    assert "設定" in texts
    assert "置信度 0.91 · 位置 (20, 30) — (100, 60)" in texts
    assert not scroll.isVisible()


def test_dohna_ocr_device_names_remain_readable_closed_and_open(dohna_workbench) -> None:
    app, controller, window, _path = dohna_workbench
    device_names = [
        "GPU 0 · NVIDIA GeForce RTX 5060 Ti",
        "GPU 1 · NVIDIA GeForce RTX 5090 " + "OEM Special Edition With Additional Adapter Metadata " * 3,
    ]
    device_names[1] = device_names[1].strip()
    controller._set_ocr_device_choices(tuple(zip(("gpu:0", "gpu:1"), device_names)), None)
    controller.setPage("OCR")
    selector = item(window, "ocrDeviceSelector")
    label = selector.property("contentItem")
    for width, height, target, key in (
        (980, 700, 1, Qt.Key.Key_End),
        (1360, 840, 0, Qt.Key.Key_Home),
    ):
        window.resize(width, height)
        _wait_for_page_layout(window, selector, app)
        assert_selector_label_fits(label, device_names[1 - target])
        click(window, selector)
        QTest.qWait(40)
        assert_popup_labels_fit(selector, device_names)
        QTest.keyClick(window, key)
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()
        assert controller.ocrDevice == f"gpu:{target}"
        _wait_for_page_layout(window, selector, app)
        assert_selector_label_fits(label, device_names[target])
        if target == 1:
            assert label.property("lineCount") > 1
        selector_bounds = selector.mapRectToScene(selector.boundingRect())
        probe = item(window, "ocrProbeAction")
        assert selector_bounds.right() < probe.mapToScene(QPointF()).x()


def test_dohna_translation_api_glossary_prompt_and_history(
    dohna_workbench, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, controller, window, path = dohna_workbench
    controller.setPage("TRANSLATION")
    click(window, item(window, "externalBackendAction"))
    scroll = item(window, "translationSettingsScroll")
    _wait_for_page_layout(window, scroll, app)
    assert item(window, "profilePromptEditor").mapToScene(QPointF(0, 66)).y() <= 638
    replace_text(window, item(window, "externalApiUrlEditor"), "http://127.0.0.1:9876/v1")
    replace_text(window, item(window, "externalApiKeyEditor"), "test-secret")
    assert controller.baseUrl == "http://127.0.0.1:9876/v1" and controller.apiKeyOverrideConfigured
    click(window, item(window, "externalApiKeyClear"))
    assert not controller.apiKeyOverrideConfigured
    replace_text(window, item(window, "externalModelEditor"), "custom-model")
    assert controller.model == "custom-model"

    def load_models(_settings) -> None:
        reply = SimpleNamespace(
            error=lambda: controller_module.QNetworkReply.NetworkError.NoError,
            readAll=lambda: b'{"data":[{"id":"server-a"},{"id":"server-b"}]}',
            deleteLater=lambda: None,
        )
        controller._model_reply = reply
        controller._models_loaded(reply, controller.baseUrl + "/models")

    monkeypatch.setattr(controller._api_models, "start", load_models)
    click(window, item(window, "externalTestConnection"))
    assert controller.modelNames == ["custom-model", "server-a", "server-b"]
    assert item(window, "externalConnectionState").property("text") == controller.connectionState
    models = item(window, "externalModelSelector")
    click(window, models, offset=QPoint(round(models.width() / 2) - 12, 0))
    QTest.keyClick(window, Qt.Key.Key_Down)
    QTest.keyClick(window, Qt.Key.Key_Return)
    app.processEvents()
    assert controller.model == "server-a"

    replace_text(window, item(window, "profilePromptEditor"), "Keep names consistent.")
    assert controller.customPrompt == "Keep names consistent."
    click(window, item(window, _workbench_save_button_name(window)))
    assert not controller.settingsDirty

    click(window, item(window, "translationTab-glossary"))
    glossary = item(window, "glossaryEditor")
    results = item(window, "translationLastRunList")
    _wait_for_page_layout(window, glossary, app)
    assert item(window, "translationTab-glossary").property("text") == "术语与上次译文"
    assert _find_quick_item(window, "translationTab-history") is None
    assert results.isVisible() and glossary.isVisible()
    assert "設定" in visible_text(results)
    assert "游戏设置" in visible_text(results)
    assert results.mapToScene(QPointF(0, results.height())).y() < glossary.mapToScene(QPointF()).y()
    assert item(glossary, "saveGlossaryAction").mapToScene(QPointF()).y() < 638
    assert {"＋ 添加一行", "删除选中行", "保存术语表"} <= set(visible_text(glossary))

    click(window, item(glossary, "addPairRowButton"))
    assert glossary.property("entryCount") == 1
    QTest.qWait(50)
    assert item(glossary, "pairSourceField-0").hasActiveFocus()
    replace_text(window, item(glossary, "pairSourceField-0"), "start")
    click(window, item(glossary, "saveGlossaryAction"))
    assert glossary.property("errorText") == "原文和译文必须同时填写。"
    replace_text(window, item(glossary, "pairTargetField-0"), "begin")
    click(window, item(glossary, "addPairRowButton"))
    QTest.qWait(50)
    replace_text(window, item(glossary, "pairSourceField-1"), "remove")
    click(window, item(glossary, "deleteGlossaryRow"))
    assert glossary.property("entryCount") == 1
    click(window, item(glossary, "saveGlossaryAction"))
    saved = load_game_profile(path, load_config(path), "game")
    assert [(term.source, term.target) for term in saved.glossary] == [("start", "begin")]
    assert saved.custom_prompt == "Keep names consistent."

    click(window, item(window, "translationTab-settings"))
    click(window, item(window, "translationTraceAction"))
    assert controller.backend == "builtin" and item(window, "builtinSettings").isVisible()
    assert not item(window, "externalSettings").isVisible()
    prompt = item(window, "profilePromptEditor")
    _scroll_control_into_view(window, scroll, prompt, app)
    assert prompt.property("text") == "Keep names consistent."
    reset = item(window, "resetPromptAction")
    save = item(window, "savePromptAction")
    _scroll_control_into_view(window, scroll, save, app)
    click(window, reset)
    assert controller.customPrompt == ""
    click(window, save)
    assert load_game_profile(path, load_config(path), "game").custom_prompt == ""

    deleted = []
    monkeypatch.setattr(controller._local_models, "capabilities", lambda _model: (True, True))
    monkeypatch.setattr(
        controller._local_models,
        "delete",
        lambda model, confirmed, files_exist: deleted.append((model, confirmed, files_exist())),
    )
    controller.stateChanged.emit()
    delete = item(window, "openDeleteModelDialogButton")
    _scroll_control_into_view(window, scroll, delete, app)
    click(window, delete)
    dialog = window.findChild(QObject, "deleteModelDialog")
    assert dialog is not None and dialog.property("visible")
    QTest.keyClick(window, Qt.Key.Key_Escape)
    app.processEvents()
    assert not dialog.property("visible") and deleted == []
    click(window, delete)
    click(window, item(window, "deleteModelDialogAcceptButton"))
    assert deleted == [(controller.builtinModel, True, True)]


def test_dohna_translation_long_history_and_glossary_have_independent_wheel_scrolling(
    dohna_workbench,
) -> None:
    app, controller, window, path = dohna_workbench
    profile = load_game_profile(path, load_config(path), "game")
    save_snapshot(
        profile.directory,
        new_snapshot(
            tuple(
                SnapshotEntry(f"line-{index}", 0, f"原文 {index}", f"译文 {index}", 0.9, (20, 30, 100, 60))
                for index in range(16)
            ),
            (),
            ocr_peak_seconds=None,
            llm_peak_seconds=None,
        ),
    )
    controller.selectProfile(controller.profileIds.index("game"))
    controller.saveGlossary([
        {"source": f"source {index}", "target": f"target {index}"} for index in range(16)
    ])
    controller.setPage("TRANSLATION")
    click(window, item(window, "translationTab-glossary"))
    history = item(window, "translationLastRunList")
    editor = item(window, "glossaryEditor")
    table = item(editor, "glossaryTableRows")
    _wait_for_page_layout(window, table, app)
    assert "译文 0" in visible_text(history)
    assert editor.property("entryCount") == 16

    def wheel_to_end(viewport: QQuickItem) -> None:
        assert viewport.property("contentHeight") > viewport.height()
        origin = viewport.property("originY")
        bottom = origin + viewport.property("contentHeight") - viewport.height()
        point = viewport.mapToScene(QPointF(viewport.width() / 2, viewport.height() / 2))
        for _ in range(32):
            event = QWheelEvent(
                point, QPointF(window.mapToGlobal(point.toPoint())), QPoint(), QPoint(0, -120),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
            )
            app.sendEvent(window, event)
            app.processEvents()
            if viewport.property("contentY") >= bottom - 1:
                break
        assert viewport.property("contentY") == pytest.approx(bottom, abs=1)

    wheel_to_end(history)
    assert table.property("contentY") == 0
    history_position = history.property("contentY")
    wheel_to_end(table)
    assert history.property("contentY") == history_position
    assert item(editor, "pairSourceField-15").isVisible()
    assert item(editor, "saveGlossaryAction").mapToScene(QPointF()).y() < 638


def test_dohna_translation_empty_and_invalid_history_keeps_unsaved_glossary_across_skins(
    dohna_workbench,
) -> None:
    app, controller, window, path = dohna_workbench
    profile = create_game_profile(path, load_config(path), "empty", display_name="无运行历史")
    controller.refreshProfiles()
    controller.selectProfile(controller.profileIds.index(profile.profile_id))
    controller.setPage("TRANSLATION")
    click(window, item(window, "translationTab-glossary"))
    empty = item(window, "translationLastRunUnavailable")
    glossary = item(window, "glossaryEditor")
    _wait_for_page_layout(window, glossary, app)
    assert not controller.lastRunAvailable
    assert controller.lastRunStatus in visible_text(empty)
    assert "尚无翻译结果" in visible_text(empty)
    assert "尚无术语。添加一行后填写原文和固定译法。" in visible_text(glossary)
    assert empty.mapToScene(QPointF(0, empty.height())).y() < glossary.mapToScene(QPointF()).y()

    snapshot_path(profile.directory).write_text("invalid snapshot", encoding="utf-8")
    controller.selectProfile(controller.profileIds.index(profile.profile_id))
    app.processEvents()
    assert not controller.lastRunAvailable
    assert controller.lastRunStatus in visible_text(empty)
    assert not item(window, "translationLastRunList").isVisible()
    click(window, item(glossary, "addPairRowButton"))
    QTest.qWait(50)
    replace_text(window, item(glossary, "pairSourceField-0"), "name")
    replace_text(window, item(glossary, "pairTargetField-0"), "draft")
    click(window, item(window, "translationTab-settings"))
    assert not glossary.isVisible()
    click(window, item(window, "translationTab-glossary"))
    assert item(glossary, "pairTargetField-0").property("text") == "draft"

    controller.setPage("HOME")
    controller.setSkin(SKIN_PRISM)
    app.processEvents()
    assert window.property("translationSideMode") == "glossary"
    controller.setSkin(SKIN_DOHNA)
    controller.setPage("TRANSLATION")
    glossary = item(window, "glossaryEditor")
    _wait_for_page_layout(window, glossary, app)
    assert window.property("translationSideMode") == "glossary"
    assert controller.glossaryDirty
    assert item(glossary, "pairTargetField-0").property("text") == "draft"
    assert item(window, "translationLastRunUnavailable").isVisible()
    assert not load_game_profile(path, load_config(path), profile.profile_id).glossary
