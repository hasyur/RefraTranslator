from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest

from game_screen_translator.gui import qml_workbench

from ._support import _application


def _sample(frame: QImage, x: float, y: float) -> QColor:
    return frame.pixelColor(round(x * frame.width()), round(y * frame.height()))


def _dot_count(frame: QImage, x: float, y: float, *, dark: bool) -> int:
    def is_dot(pixel: QColor) -> bool:
        return pixel.green() > 55 if dark else pixel.red() < 215

    left = round(x * frame.width())
    top = round(y * frame.height())
    width = round(0.03 * frame.width())
    height = round(0.16 * frame.height())
    return sum(
        is_dot(frame.pixelColor(column, row))
        for row in range(top, top + height)
        for column in range(left, left + width)
    )


@pytest.mark.parametrize(("width", "height"), [(980, 700), (1551, 1014)])
def test_prism_home_backdrop_renders_the_full_field_in_both_themes(
    width: int, height: int
) -> None:
    _application()
    backdrop_path = (
        Path(qml_workbench.__file__).parent
        / "qml/skins/prism/components/PrismHomeBackdrop.qml"
    )
    view = QQuickView()
    try:
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.resize(width, height)
        view.setInitialProperties(
            {"dark": True, "prismTipX": width * 0.768, "prismTipY": height * 0.274}
        )
        view.setSource(QUrl.fromLocalFile(str(backdrop_path)))
        assert view.status() == QQuickView.Status.Ready, view.errors()
        view.show()
        QTest.qWait(75)

        backdrop = view.rootObject()
        assert (backdrop.width(), backdrop.height()) == (width, height)
        assert not backdrop.isEnabled()
        dark = view.grabWindow()
        assert not dark.isNull()
        base = _sample(dark, 0.05, 0.12)
        bottom = _sample(dark, 0.95, 0.90)
        assert base.blue() > base.green() + 40
        assert abs(base.blue() - bottom.blue()) < 20
        assert _sample(dark, 0.66, 0.39).blue() > base.blue() + 55
        assert _sample(dark, 0.5, 0.86).blue() > bottom.blue() + 35

        blue = _sample(dark, 0.78, 0.42)
        violet = _sample(dark, 0.85, 0.56)
        assert blue.blue() > base.blue() + 55
        assert violet.red() > blue.red() + 5
        assert violet.blue() > bottom.blue() + 35
        assert _sample(dark, 0.87, 0.76).blue() < bottom.blue() + 20

        left_dots = _dot_count(dark, 0.003, 0.38, dark=True)
        assert left_dots > 25
        assert _dot_count(dark, 0.04, 0.38, dark=True) < left_dots / 4
        assert _dot_count(dark, 0.003, 0.68, dark=True) == 0

        backdrop.setProperty("startTopY", height * 0.53)
        QTest.qWait(75)
        short_fan = view.grabWindow()
        assert _sample(short_fan, 0.85, 0.56).blue() < violet.blue() - 30

        backdrop.setProperty("startTopY", height * 0.68)
        backdrop.setProperty("dark", False)
        QTest.qWait(75)
        light = view.grabWindow()
        light_base = _sample(light, 0.05, 0.12)
        assert light_base.red() > 235
        assert _sample(light, 0.95, 0.90).red() > 235
        assert _sample(light, 0.66, 0.39).red() < light_base.red() - 40
        assert _sample(light, 0.85, 0.56).red() < light_base.red() - 40
        left_dots = _dot_count(light, 0.003, 0.38, dark=False)
        assert left_dots > 25
        assert _dot_count(light, 0.04, 0.38, dark=False) < left_dots / 4
        assert _dot_count(light, 0.003, 0.68, dark=False) == 0
    finally:
        view.close()
        view.deleteLater()
