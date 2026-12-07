from __future__ import annotations

import math
import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, Slot
from PySide6.QtGui import QColor, QImage
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import SKIN_DOHNA
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.profiles import create_game_profile

from ._support import _application, _find_quick_item, _wait_for_page_layout, _write_config


class RecordingController(WorkbenchController):
    def __init__(self, config_path: Path) -> None:
        super().__init__(config_path, probe_ocr_devices=False)
        self.page_requests: list[str] = []

    @Slot(str)
    def setPage(self, page: str) -> None:  # noqa: N802
        self.page_requests.append(page)
        super().setPage(page)


@pytest.fixture
def dohna_workbench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(config_path, load_config(config_path), "game", display_name="测试游戏")
    controller = RecordingController(config_path)
    controller.setSkin(SKIN_DOHNA)
    controller.setReducedMotion(False)
    hosts: list[QmlWorkbenchHost] = []

    def show(size: tuple[int, int], *, variant: str = "normal"):
        host = QmlWorkbenchHost(controller, application=app, dohna_home=variant)
        hosts.append(host)
        window = host.window
        assert window is not None
        window.resize(*size)
        host.show()
        app.processEvents()
        return controller, window

    yield show
    for host in hosts:
        host.shutdown()


def _item(window: QQuickWindow, name: str) -> QQuickItem:
    item = _find_quick_item(window, name)
    assert item is not None, name
    return item


def _wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 1.5
    while not condition() and time.monotonic() < deadline:
        QTest.qWait(5)
    assert condition()


def _point(item: QQuickItem, x: float = 0.5, y: float = 0.5) -> QPoint:
    return item.mapToScene(QPointF(item.width() * x, item.height() * y)).toPoint()


def _click(window: QQuickWindow, point: QPoint) -> None:
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point)


def _return_home(window: QQuickWindow) -> None:
    button = _item(window, "navigationButton0")
    _wait_for_page_layout(window, button, _application())
    _click(window, _point(button))


def _position(item: QQuickItem) -> QPointF:
    return item.mapToScene(QPointF())


def _on_screen_color(
    window: QQuickWindow, frame: QImage, item: QQuickItem, x: int, y: int,
) -> QColor:
    point = item.mapToScene(QPointF(x, y))
    px = round(point.x() * frame.width() / window.width())
    py = round(point.y() * frame.height() / window.height())
    assert 0 <= px < frame.width() and 0 <= py < frame.height()
    return frame.pixelColor(px, py)


def _colors_close(actual: QColor, expected: str, tolerance: int = 8) -> bool:
    target = QColor(expected)
    return max(abs(a - b) for a, b in zip(actual.getRgb()[:3], target.getRgb()[:3])) <= tolerance


def test_dohna_accepts_local_artwork_without_requiring_every_image(
    dohna_workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    artwork_dir = tmp_path / "Artwork #1"
    artwork_dir.mkdir()
    portrait = QImage(16, 16, QImage.Format.Format_ARGB32)
    portrait.fill(QColor("cyan"))
    source = artwork_dir / "reimu.png"
    assert portrait.save(str(source))
    monkeypatch.setenv("REFRA_DOHNA_ARTWORK_DIR", str(artwork_dir))

    controller, window = dohna_workbench((1280, 820))
    reimu = _item(window, "dohnaHomeFigure_reimuPortrait")
    assert Path(reimu.property("source").toLocalFile()) == source
    _wait_for(lambda: reimu.property("progress") == 1)
    assert _item(window, "dohnaHomeFigure_reimuSilhouette").property("source").isEmpty()
    assert _item(window, "dohnaHomeFigure_marisaPortrait").property("source").isEmpty()

    controller.setPage("OVERLAY")
    poster = _item(window, "dohnaPosterFigure")
    assert Path(poster.property("source").toLocalFile()) == source
    assert poster.property("progress") == 1


def test_dohna_home_fills_the_window_when_resized(dohna_workbench) -> None:
    _, window = dohna_workbench((1280, 820))
    page = _item(window, "homePage")
    paper = _item(window, "dohnaHomePaper")
    bar = _item(window, "dohnaHomeBottomBar")
    _wait_for(lambda: paper.property("progress") == 1)
    for width, height in ((1280, 820), (1920, 820), (980, 980), (980, 700)):
        window.resize(width, height)
        _wait_for(lambda: (page.width(), page.height()) == (width, height))
        frame = window.grabWindow()
        assert _colors_close(frame.pixelColor(2, 2), "#ff2299", 18)
        for x in (2, frame.width() - 3):
            assert _colors_close(frame.pixelColor(x, frame.height() - 3), "#231927")
        for item in (paper, bar):
            bounds = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
            assert bounds.left() == pytest.approx(0, abs=0.5)
            assert bounds.right() == pytest.approx(width, abs=0.5)
            assert bounds.bottom() == pytest.approx(height, abs=0.5)
        for name in ("dohnaHomeProfileButton", "saveAllButton", "startLiveButton"):
            item = _item(window, name)
            assert page.boundingRect().contains(item.mapRectToItem(page, item.boundingRect()))


@pytest.mark.parametrize("window_size", [(1280, 820), (980, 700)])
def test_dohna_home_menu_hover_recolors_the_strip_and_preserves_its_hit_target(
    dohna_workbench, window_size: tuple[int, int],
) -> None:
    controller, window = dohna_workbench(window_size)
    for key, normal_color, fill_x, icon_x, label_x in (
        ("capture", "#201824", 338, range(141, 168, 2), range(181, 235, 2)),
        ("cache", "#d4146a", 287, range(67, 97, 2), range(111, 168, 2)),
    ):
        button = _item(window, f"dohnaHomeMenuButton_{key}")
        art = _item(window, f"dohnaHomeMenuArtwork_{key}")
        initial_origin = _position(button)
        hit_point = _point(button)
        # The angled transparent corner is inside the bounding box.
        corner = _point(button, 0.997, 0.88) if key == "capture" else _point(button, 0.012, 0.07)
        QTest.mouseMove(window, corner)
        _click(window, corner)
        assert controller.currentPage == "HOME"
        assert controller.page_requests == []
        assert button.property("hovered") is False
        base_frame = window.grabWindow()
        assert _colors_close(_on_screen_color(window, base_frame, art, fill_x, 30), normal_color)

        QTest.mouseMove(window, hit_point)
        _wait_for(lambda: button.property("hovered") is True)
        hover_frame = window.grabWindow()
        assert _position(button) == initial_origin
        assert _colors_close(_on_screen_color(window, hover_frame, art, fill_x, 30), "#65ebe1")
        for x_range in (icon_x, label_x):
            ink_pixels = sum(
                _colors_close(_on_screen_color(window, hover_frame, art, x, y), "#0b1115", 24)
                for x in x_range
                for y in range(19, 52, 2)
            )
            assert ink_pixels >= 10, (key, x_range, ink_pixels)


def test_dohna_home_menu_routes_once_after_exit_and_returns_along_the_same_axis(
    dohna_workbench,
) -> None:
    controller, window = dohna_workbench((1280, 820))
    left = _item(window, "dohnaHomeLeftMenuGroup")
    right = _item(window, "dohnaHomeRightMenuGroup")
    capture = _item(window, "dohnaHomeMenuButton_capture")
    cache = _item(window, "dohnaHomeMenuButton_cache")
    left_start, right_start = _position(left), _position(right)
    capture_point, cache_point = _point(capture), _point(cache)

    _click(window, cache_point)
    _click(window, capture_point)
    assert controller.currentPage == "HOME" and controller.page_requests == []
    assert not capture.isEnabled() and not cache.isEnabled()
    _wait_for(lambda: _position(left).x() < left_start.x() - 2)
    assert controller.currentPage == "HOME"
    left_delta, right_delta = _position(left) - left_start, _position(right) - right_start
    assert left_delta.x() < 0 < right_delta.x()
    assert left_delta.y() < 0 < right_delta.y()
    assert math.degrees(math.atan2(-left_delta.y(), -left_delta.x())) == pytest.approx(14)
    assert math.degrees(math.atan2(right_delta.y(), right_delta.x())) == pytest.approx(14)
    _wait_for(lambda: controller.currentPage == "CACHE")
    assert _item(window, "cachePage").isVisible()
    assert controller.page_requests == ["CACHE"]

    _return_home(window)
    assert controller.currentPage == "HOME"
    assert window.findChild(QObject, "pageContentTranslate").property("x") == 0
    assert _position(left).x() < left_start.x() - 2
    assert _position(right).x() > right_start.x() + 2
    assert not cache.isEnabled()
    _wait_for(cache.isEnabled)
    assert _position(left) == left_start
    assert _position(right) == right_start
    assert controller.page_requests == ["CACHE", "HOME"]


def test_dohna_home_preferences_exit_return_keyboard_and_reduced_motion(dohna_workbench) -> None:
    controller, window = dohna_workbench((1280, 820))
    left = _item(window, "dohnaHomeLeftMenuGroup")
    left_start = _position(left)
    preferences = _item(window, "dohnaHomeMenuButton_preferences")
    dialog = window.findChild(QObject, "refraPreferencesDialog")
    assert dialog is not None
    _click(window, _point(preferences))
    assert dialog.property("visible") is False
    _wait_for(lambda: dialog.property("visible") is True)
    assert controller.currentPage == "HOME"
    assert _position(left).x() < left_start.x() - 500
    QTest.keyClick(window, Qt.Key.Key_Escape)
    _wait_for(lambda: dialog.property("visible") is False)
    assert _position(left).x() < left_start.x() - 2
    assert not preferences.isEnabled()
    _wait_for(preferences.isEnabled)
    assert _position(left) == left_start

    # Turning off motion during departure dispatches the requested page immediately.
    cache = _item(window, "dohnaHomeMenuButton_cache")
    _click(window, _point(cache))
    assert controller.currentPage == "HOME"
    controller.setReducedMotion(True)
    assert controller.currentPage == "CACHE"
    _return_home(window)
    assert controller.currentPage == "HOME"
    _wait_for_page_layout(window, preferences, _application())
    assert _position(left) == left_start
    assert cache.isEnabled()

    QTest.mouseMove(window, QPoint(window.width() // 2, window.height() // 2))
    for _ in range(20):
        if preferences.hasActiveFocus():
            break
        QTest.keyClick(window, Qt.Key.Key_Tab)
    assert preferences.property("visualFocus") is True
    art = _item(window, "dohnaHomeMenuArtwork_preferences")
    assert _colors_close(_on_screen_color(window, window.grabWindow(), art, 285, 30), "#65ebe1")
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert dialog.property("visible") is True
    assert _position(left) == left_start
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert dialog.property("visible") is False
    assert _position(left) == left_start
    assert preferences.isEnabled()
    _wait_for(lambda: preferences.property("visualFocus") is True)
    assert controller.page_requests == ["CACHE", "HOME"]


def test_dohna_home_menu_roundtrip_during_sakuya_spill_keeps_the_catch(dohna_workbench) -> None:
    controller, window = dohna_workbench((1280, 820), variant="sakuya-tea")
    artwork = _item(window, "dohnaHomeArtwork")
    capture = _item(window, "dohnaHomeMenuButton_capture")
    assert artwork.property("sakuyaSpill") is True
    _click(window, _point(capture))
    _wait_for(lambda: controller.currentPage == "CAPTURE")
    assert artwork.property("sakuyaSequenceFinished") is True
    _return_home(window)
    assert controller.currentPage == "HOME"
    _wait_for(capture.isEnabled)
    assert artwork.property("sakuyaSpill") is False
    assert artwork.property("sakuyaSequenceConsumed") is True
