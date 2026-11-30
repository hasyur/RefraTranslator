from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QMetaObject,
    QObject,
    QPointF,
    Qt,
)
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import (
    SKIN_DOHNA,
    SKIN_PRISM,
)
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.snapshot import CacheHit, SnapshotEntry, new_snapshot, save_snapshot
from game_screen_translator.translation.cache import CacheStats
from game_screen_translator.profiles import (
    create_game_profile,
)


from ._support import (
    _application,
    _click_quick_item,
    _find_quick_item,
    _find_quick_items,
    _key_clicks,
    _scroll_control_into_view,
    _visible_text_items,
    _wait_for_page_layout,
    _write_config,
)


def test_dohna_cache_large_metrics_and_multiline_hits_stay_clear_of_scrollbar(
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path, load_config(config_path), "cache-layout", display_name="缓存布局测试夹具",
    )
    save_snapshot(profile.directory, new_snapshot(
        (SnapshotEntry("track", 0, "布局测试原文", "布局测试译文", 0.9, (20, 40, 420, 75)),),
        tuple(CacheHit(f"CONTROLS - BASIC MOVEMENT {i}\n" + "长缓存原文 " * 12, 10882 - i)
                  for i in range(5)), ocr_peak_seconds=None, llm_peak_seconds=None,
    ))
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_DOHNA)
    controller.setReducedMotion(True)
    controller.setPage("CACHE")
    controller._set_cache_stats(CacheStats(
        automatic_entries=4649, automatic_hits=10882, manual_corrections=12345678, manual_hits=0,
    ))
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        host.show()
        panel = _find_quick_item(window, "cachePrimaryPanel")
        assert panel is not None
        scroll = _find_quick_item(window, "cachePageScroll")
        history = _find_quick_item(window, "cacheLastRunHits")
        disclosure = _find_quick_item(window, "cacheToggleLastRun")
        assert scroll is not None and history is not None and disclosure is not None
        for width, height in ((980, 700), (1280, 820), (1600, 900)):
            window.resize(max(width, window.minimumWidth()), height)
            _wait_for_page_layout(window, panel, app)
            corrections = _find_quick_item(window, "correctionsEditor")
            secondary = _find_quick_item(window, "cacheSecondaryPanel")
            assert corrections is not None and corrections.isVisible()
            assert secondary is not None
            assert corrections.isEnabled()
            assert corrections.width() > 0 and corrections.height() > 0
            origin = corrections.mapToItem(secondary, QPointF(0, 0))
            assert origin.x() >= 0 and origin.y() >= 0
            assert origin.x() + corrections.width() <= secondary.width()
            assert origin.y() + corrections.height() <= secondary.height()
            assert _visible_text_items(panel, "人工修订")
            assert not _visible_text_items(window, "自动缓存")
            assert not _visible_text_items(window, "暂不支持浏览自动缓存明细")
            strip = _find_quick_item(panel, "cacheSummaryMetrics")
            assert strip is not None
            values = _find_quick_items(panel, "cacheMetricValue")
            assert {value.property("text") for value in values} == {"4649", "10882", "12345678", "0"}
            for value in values:
                card = value.parentItem()
                origin = value.mapToItem(card, QPointF(0, 0))
                assert origin.x() >= 0
                assert origin.x() + value.width() <= card.width()
                assert value.property("contentWidth") <= value.width() + 0.5
                assert value.property("contentHeight") <= value.height() + 0.5
                assert not value.property("truncated")
            assert not history.isVisible()
            _scroll_control_into_view(window, scroll, disclosure, app)
            _click_quick_item(window, "cacheToggleLastRun")
            _wait_for_page_layout(window, history, app)
            bar = _find_quick_item(scroll, "prismScrollBar")
            assert bar is not None
            lane_left = bar.mapToItem(scroll, QPointF(0, 0)).x()
            for child in history.childItems():
                if child.isVisible():
                    origin = child.mapToItem(scroll, QPointF(0, 0))
                    assert origin.x() + child.width() <= lane_left - 7.5
            for name in ("cacheHitSource", "cacheHitCount"):
                texts = _find_quick_items(history, name)
                assert len(texts) == 5
                for text in texts:
                    origin = text.mapToItem(scroll, QPointF(0, 0))
                    assert origin.x() + text.width() <= lane_left - 7.5
                    assert text.property("lineCount") == 1
                    assert text.property("contentHeight") <= text.parentItem().height() + 0.5
                    if name == "cacheHitCount":
                        assert not text.property("truncated")
            screenshot_dir = os.environ.get("REFRA_CACHE_SCREENSHOT_DIR")
            if screenshot_dir:
                destination = Path(screenshot_dir)
                destination.mkdir(parents=True, exist_ok=True)
                QTest.qWait(80)
                assert window.grabWindow().save(str(destination / f"cache-fixture-dohna-{width}.png"))
            maximum = max(0, scroll.property("contentHeight") - scroll.height())
            scroll.setProperty("contentY", maximum)
            app.processEvents()
            hint = _find_quick_item(history, "cacheSummarySourceHint")
            assert hint is not None
            hint_origin = hint.mapToItem(scroll, QPointF(0, 0))
            assert hint_origin.y() >= -0.5
            assert hint_origin.y() + hint.height() <= scroll.height() + 0.5
            _scroll_control_into_view(window, scroll, disclosure, app)
            _click_quick_item(window, "cacheToggleLastRun")
            assert not history.isVisible()
            scroll.setProperty("contentY", 0)
    finally:
        host.shutdown()


@pytest.mark.parametrize(("theme_name", "width", "height"), [
    ("dark", 980, 700), ("light", 980, 700),
    ("dark", 1280, 820), ("light", 1280, 820),
])
def test_prism_cache_full_width_long_hits_and_collapsed_draft(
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
        config_path, load_config(config_path), "prism-cache-layout",
        display_name="缓存布局验收",
    )
    sources = [
        f"LONG CACHE SOURCE {index}: " + (
            "the translated game line remains intact and wraps naturally across the full row; "
        ) * 9
        for index in range(1, 6)
    ]
    sources[0] = "UNBROKEN_TOKEN_" + ("Z" * 240) + " " + sources[0]
    hit_counts = (12345678, 49, 48, 47, 46)
    save_snapshot(profile.directory, new_snapshot(
        (SnapshotEntry("cache-layout", 0, "布局测试原文", "layout translation",
                       0.9, (20, 40, 420, 75)),),
        tuple(CacheHit(source, hit_counts[index]) for index, source in enumerate(sources)),
        ocr_peak_seconds=None, llm_peak_seconds=None,
    ))
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    controller._set_cache_stats(CacheStats(
        automatic_entries=4649, automatic_hits=10882,
        manual_corrections=12345678, manual_hits=0,
    ))
    draft = [{"source": "DOOR REMAINS SEALED UNTIL SUNSET",
              "target": "This door stays closed until sunset."}]
    controller.setCorrectionsDraft(draft)
    controller.setPage("CACHE")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        host.show()
        window.resize(max(width, window.minimumWidth()), height)
        scroll = _find_quick_item(window, "cachePageScroll")
        _wait_for_page_layout(window, scroll, app)
        cumulative = _find_quick_item(window, "cacheCumulativeLabel")
        summary = _find_quick_item(window, "cacheSummaryStrip")
        hit_list = _find_quick_item(window, "cacheLastRunList")
        correction_panel = _find_quick_item(window, "cacheCorrectionsPanel")
        editor = _find_quick_item(window, "correctionsEditor")
        assert all(item is not None for item in (
            cumulative, summary, hit_list, correction_panel, editor,
        ))
        assert summary.isVisible() and hit_list.isVisible()
        assert correction_panel.height() == pytest.approx(78, abs=1)
        assert editor.isVisible() is False
        assert editor.property("entryCount") == 1 and editor.property("dirty") is True
        assert controller.correctionsDirty is True

        values = [_find_quick_item(window, f"cacheMetricValue-{i}") for i in range(4)]
        assert [value.property("text") for value in values] == ["4,649", "10,882", "12,345,678", "0"]
        refresh = _find_quick_item(window, "cacheRefreshStatsButton")
        assert refresh is not None and refresh.isEnabled()
        refresh_origin = refresh.mapToItem(summary, QPointF(0, 0))
        assert refresh_origin.y() + refresh.height() < 0
        for value in values:
            origin = value.mapToItem(summary, QPointF(0, 0))
            assert origin.x() + value.width() <= summary.width()
            assert value.property("truncated") is False
        assert QColor(values[1].property("color")).name() == (
            "#075bff" if theme_name == "light" else "#00d9ff"
        )
        screenshot_dir = os.environ.get("REFRA_CACHE_SCREENSHOT_DIR")
        if screenshot_dir:
            capture_dir = Path(screenshot_dir) / "stress" / ("minimum" if width == 980 else "normal")
            capture_dir.mkdir(parents=True, exist_ok=True)
            screenshot = capture_dir / f"long-content-collapsed-{theme_name}-{width}x{height}.png"
            assert window.grabWindow().save(str(screenshot))

        observed_lines = []
        axis_maximum = float(hit_list.property("axisMaximum"))
        plot_width = float(hit_list.property("plotWidth"))
        assert axis_maximum >= max(hit_counts)
        for index, expected in enumerate(sources):
            source = _find_quick_item(window, f"cacheHitSource-{index}")
            count = _find_quick_item(window, f"cacheHitCount-{index}")
            bar = _find_quick_item(window, f"cacheHitBar-{index}")
            assert source is not None and count is not None and bar is not None
            assert source.property("text") == expected
            assert source.property("truncated") is False
            assert count.property("text") == f"{hit_counts[index]:,}"
            assert bar.width() == pytest.approx(max(1, plot_width * hit_counts[index] / axis_maximum))
            assert bar.x() == pytest.approx(hit_list.property("plotX"))
            row = source.parentItem()
            source_x = source.mapToItem(row, QPointF(0, 0)).x()
            count_x = count.mapToItem(row, QPointF(0, 0)).x()
            assert source_x + source.width() <= bar.x()
            assert bar.x() + bar.width() < count_x
            assert count_x + count.width() <= row.width()
            assert count.property("contentWidth") <= count.width() + 0.5
            assert float(count.property("paintedWidth")) <= count.width() + 0.5
            assert count.property("truncated") is False
            assert row.height() >= source.height() + 14
            observed_lines.append(int(source.property("lineCount")))
            if index == 0:
                assert int(source.property("lineCount")) >= 2
        assert max(observed_lines) >= 2
        assert scroll.property("contentHeight") > scroll.height()
        assert scroll.property("contentY") == pytest.approx(0, abs=1)
        label_y = cumulative.mapToItem(scroll, QPointF(0, 0)).y()
        assert label_y >= -0.5 and label_y + cumulative.height() <= scroll.height()

        QMetaObject.invokeMethod(refresh, "click")
        app.processEvents()
        assert controller.automaticEntries == 0

        scroll.setProperty("contentY", max(
            0, float(scroll.property("contentHeight")) - scroll.height(),
        ))
        app.processEvents()
        expand = _find_quick_item(window, "cacheCorrectionsExpandButton")
        assert expand is not None and expand.isVisible()
        QMetaObject.invokeMethod(expand, "click")
        QTest.qWait(120)
        app.processEvents()
        scroll.setProperty("contentY", max(
            0, float(scroll.property("contentHeight")) - scroll.height(),
        ))
        app.processEvents()
        if screenshot_dir:
            screenshot = capture_dir / f"long-content-expanded-{theme_name}-{width}x{height}.png"
            assert window.grabWindow().save(str(screenshot))
        assert editor.isVisible() and editor.property("entryCount") == 1
        assert _find_quick_item(window, "pairSourceField-0").property("text") == draft[0]["source"]
        assert _find_quick_item(window, "pairTargetField-0").property("text") == draft[0]["target"]
        QMetaObject.invokeMethod(expand, "click")
        app.processEvents()
        assert not editor.isVisible() and controller.correctionsDirty
        assert _find_quick_item(window, "cacheCorrectionsCollapsedNote").property("text") == (
            "有尚未保存的更改。"
        )
        QMetaObject.invokeMethod(expand, "click")
        QTest.qWait(120)
        app.processEvents()
        assert editor.property("entryCount") == 1

        scroll.setProperty("contentY", max(
            0, float(scroll.property("contentHeight")) - scroll.height(),
        ))
        app.processEvents()
        save_button = next(
            item for item in window.findChildren(QQuickItem)
            if item.isVisible() and item.property("text") == "保存人工修订"
        )
        save_y = save_button.mapToItem(scroll, QPointF(0, 0)).y()
        assert -0.5 <= save_y <= scroll.height() - save_button.height() + 0.5
        QMetaObject.invokeMethod(save_button, "click")
        app.processEvents()
        assert controller.correctionsDirty is False
        assert controller.manualCorrections == 1
    finally:
        host.shutdown()


def test_prism_cache_minimum_window_add_select_delete_and_save_via_real_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    profile = create_game_profile(
        config_path, load_config(config_path), "prism-cache-real-input",
        display_name="缓存交互验收",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("dark")
    controller.setReducedMotion(True)
    controller.setPage("CACHE")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        window = host.window
        assert window is not None
        window.resize(max(980, window.minimumWidth()), 700)
        scroll = _find_quick_item(window, "cachePageScroll")
        _wait_for_page_layout(window, scroll, app)
        assert controller.hasProfile
        editor = _find_quick_item(window, "correctionsEditor")
        expand = _find_quick_item(window, "cacheCorrectionsExpandButton")
        assert editor is not None and not editor.isVisible()
        assert expand is not None and expand.isEnabled()

        def click_in_viewport(item: QQuickItem) -> None:
            _wait_for_page_layout(window, item, app)
            origin = item.mapToItem(scroll, QPointF(0, 0))
            assert item.isVisible() and item.isEnabled()
            assert origin.y() >= -0.5
            assert origin.y() + item.height() <= scroll.height() + 0.5
            center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            assert 0 <= center.x() < window.width()
            assert 0 <= center.y() < window.height()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=center.toPoint())
            app.processEvents()

        _wait_for_page_layout(window, scroll, app)
        click_in_viewport(expand)
        QTest.qWait(80)
        _wait_for_page_layout(window, scroll, app)
        assert editor.isVisible() and editor.property("entryCount") == 0
        scroll.setProperty(
            "contentY",
            max(0, float(scroll.property("contentHeight")) - scroll.height()),
        )
        app.processEvents()

        add_button = _find_quick_item(window, "addPairRowButton")
        assert add_button is not None
        click_in_viewport(add_button)
        assert editor.property("entryCount") == 1

        def wait_for_field(object_name: str) -> QQuickItem:
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                app.processEvents()
                field = _find_quick_item(window, object_name)
                if (field is not None and field.isVisible() and field.isEnabled()
                        and field.width() > 0 and field.height() > 0):
                    return field
                QTest.qWait(10)
            pytest.fail(f"pair editor delegate did not become ready: {object_name}")

        def enter_field(object_name: str, value: str) -> None:
            field = wait_for_field(object_name)
            point = field.mapToScene(QPointF(field.width() / 2, field.height() / 2))
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point.toPoint())
            QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            _key_clicks(window, value)
            app.processEvents()
            assert field.property("text") == value

        enter_field("pairSourceField-0", "KEEP SOURCE")
        enter_field("pairTargetField-0", "Keep translation")
        add_button = _find_quick_item(window, "addPairRowButton")
        assert add_button is not None
        click_in_viewport(add_button)
        assert editor.property("entryCount") == 2
        enter_field("pairSourceField-1", "DELETE SOURCE")
        enter_field("pairTargetField-1", "Delete translation")

        second_source = _find_quick_item(window, "pairSourceField-1")
        assert second_source is not None
        second_row = second_source.parentItem().parentItem()
        assert second_row is not None
        selection_point = second_row.mapToScene(QPointF(33, second_row.height() / 2))
        assert 0 <= selection_point.x() < window.width()
        assert 0 <= selection_point.y() < window.height()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=selection_point.toPoint())
        app.processEvents()
        assert second_row.property("selected") is True

        delete_button = next(
            item for item in window.findChildren(QQuickItem)
            if item.isVisible() and item.property("text") == "删除选中行"
        )
        click_in_viewport(delete_button)
        QTest.qWait(30)
        app.processEvents()
        assert editor.property("entryCount") == 1
        assert _find_quick_item(window, "pairSourceField-0").property("text") == "KEEP SOURCE"
        assert _find_quick_item(window, "pairTargetField-0").property("text") == "Keep translation"
        assert controller.correctionEntries == [
            {"source": "KEEP SOURCE", "target": "Keep translation"},
        ]
        assert controller.correctionsDirty

        save_button = next(
            item for item in window.findChildren(QQuickItem)
            if item.isVisible() and item.property("text") == "保存人工修订"
        )
        click_in_viewport(save_button)
        assert not controller.correctionsDirty
        assert controller.manualCorrections == 1
        with sqlite3.connect(profile.database_path) as connection:
            saved_pairs = connection.execute(
                "SELECT source_text, translated_text FROM manual_corrections",
            ).fetchall()
        assert saved_pairs == [("KEEP SOURCE", "Keep translation")]
    finally:
        host.shutdown()


def test_prism_cache_without_profile_disables_refresh_and_corrections_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    controller.setReducedMotion(True)
    controller.setPage("CACHE")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        window = host.window
        assert window is not None
        window.resize(max(980, window.minimumWidth()), 700)
        scroll = _find_quick_item(window, "cachePageScroll")
        _wait_for_page_layout(window, scroll, app)
        expand = _find_quick_item(window, "cacheCorrectionsExpandButton")
        refresh = _find_quick_item(window, "cacheRefreshStatsButton")
        editor = _find_quick_item(window, "correctionsEditor")
        assert not controller.hasProfile
        assert expand is not None and expand.isVisible() and not expand.isEnabled()
        assert refresh is not None and not refresh.isEnabled()
        assert editor is not None and not editor.isEnabled()
        assert _find_quick_item(window, "cacheNoProfileState").isVisible()
    finally:
        host.shutdown()


def test_prism_cache_empty_last_run_is_compact(tmp_path: Path) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(config_path, load_config(config_path), "prism-cache-empty")
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    controller.setReducedMotion(True)
    controller.setPage("CACHE")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        window = host.window
        assert window is not None
        empty = _find_quick_item(window, "cacheLastRunEmpty")
        _wait_for_page_layout(window, empty, app)
        assert empty is not None and empty.isVisible()
        assert empty.height() < 150
        for label in ("LAST RUN CACHE · UNAVAILABLE", "尚无上次运行结果", controller.lastRunStatus):
            text_item = _visible_text_items(window, label)[0]
            origin = text_item.mapToItem(empty, QPointF(0, 0))
            assert origin.x() >= 0 and origin.y() >= 0
            assert origin.x() + text_item.width() <= empty.width() + 0.5
            assert origin.y() + text_item.height() <= empty.height() - 11.5
        assert _visible_text_items(window, "尚无上次运行结果")
    finally:
        host.shutdown()


@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
def test_cache_page_hides_numeric_metrics_without_a_profile(tmp_path: Path, skin: str) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(skin)
    controller.setPage("CACHE")
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    metrics = _find_quick_item(
        window, "cacheSummaryMetrics" if skin == SKIN_DOHNA else "cacheSummaryStrip",
    )
    assert metrics is not None
    assert metrics.property("visible") is False
    visible_text = {
        str(item.property("text"))
        for item in window.findChildren(QObject)
        if item.property("visible") is True and item.property("text") is not None
    }
    assert "0 条已保存" not in visible_text
    if skin == SKIN_DOHNA:
        state = _find_quick_item(window, "cacheLastRunUnavailable")
        assert state is not None and state.isVisible()
        assert "尚未选择配置" in state.property("text")
        for name in ("cacheRippleAction", "correctionsEditor", "cacheToggleLastRun"):
            item = _find_quick_item(window, name)
            assert item is not None and not item.isEnabled()
    else:
        assert "尚未选择游戏配置" in visible_text
        no_profile = _find_quick_item(window, "cacheNoProfileState")
        assert no_profile is not None and no_profile.isVisible()
        for label in ("CACHE", "尚未选择游戏配置", "请先在总览创建或选择游戏配置。"):
            text_item = _visible_text_items(no_profile, label)[0]
            origin = text_item.mapToItem(no_profile, QPointF(0, 0))
            assert origin.x() >= 0 and origin.y() >= 0
            assert origin.x() + text_item.width() <= no_profile.width() + 0.5
            assert origin.y() + text_item.height() <= no_profile.height() - 11.5
    assert controller.hasProfile is False
    host.shutdown()
