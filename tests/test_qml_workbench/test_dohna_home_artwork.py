from __future__ import annotations

import os
import time
import tomllib
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QSize, QUrl, Qt
from PySide6.QtGui import QImageReader
from PySide6.QtQml import QQmlComponent, QQmlContext, QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from ._support import _application


PROJECT_ROOT = Path(__file__).resolve().parents[2]
QML_ROOT = PROJECT_ROOT / "src" / "game_screen_translator" / "gui" / "qml"
COMPONENTS = QML_ROOT / "skins" / "dohna" / "components"
ASSETS = QML_ROOT / "skins" / "dohna" / "assets" / "home"

ARTWORK_IMAGES = {
    "yukari.png": (485, 728),
    "yukari-ink.png": (485, 728),
    "marisa.png": (614, 562),
    "marisa-ink.png": (614, 562),
    "sakuya.png": (652, 977),
    "sakuya-ink.png": (652, 977),
    "remilia.png": (518, 778),
    "remilia-ink.png": (518, 778),
    "flandre.png": (443, 664),
    "flandre-ink.png": (443, 664),
    "cirno.png": (466, 579),
    "cirno-ink.png": (466, 579),
    "reimu.png": (800, 800),
    "reimu-ink.png": (800, 800),
    "cirno-fumo.png": (466, 579),
    "sakuya-spill.png": (850, 780),
    "sakuya-spill-ink.png": (850, 780),
    "sakuya-catch.png": (850, 780),
    "sakuya-catch-ink.png": (850, 780),
    "wordmark.png": (630, 252),
}

FIGURE_GEOMETRY = {
    "yukari": (331.667, 79, 242.667, 364),
    "marisa": (540, 12, 307, 280.667),
    "sakuya": (846.667, 159.667, 325.667, 488.333),
    "remilia": (749.667, 248, 259, 388.667),
    "flandre": (904.333, 289, 221.333, 331.667),
    "cirno": (82, 358.333, 233, 289.333),
    "reimu": (363, 292.333, 400, 400),
}


def _load_component(engine: QQmlEngine) -> tuple[QQmlComponent, QQuickItem]:
    component = QQmlComponent(engine)
    component.loadUrl(QUrl.fromLocalFile(str(COMPONENTS / "DohnaHomeArtwork.qml")))
    assert not component.isError(), "\n".join(
        error.toString() for error in component.errors()
    )
    artwork = component.create()
    assert artwork is not None, "\n".join(
        error.toString() for error in component.errors()
    )
    return component, artwork


def _create_scene(
    *,
    motion_enabled: bool = True,
    scene_presented: bool = True,
) -> tuple[object, QQmlEngine, QQuickWindow, QQuickItem, QQmlComponent]:
    app = _application()
    engine = QQmlEngine()
    window = QQuickWindow()
    window.resize(1320, 860)
    component, artwork = _load_component(engine)
    artwork.setParentItem(window.contentItem())
    artwork.setProperty("motionEnabled", motion_enabled)
    artwork.setProperty("scenePresented", scene_presented)
    window.show()
    app.processEvents()
    return app, engine, window, artwork, component


def _wait_until(app: object, condition, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if condition():
            return
        QTest.qWait(10)
    assert condition(), "condition did not become true before the timeout"


def _wait_for_images(app: object, artwork: QQuickItem) -> None:
    names = [
        f"dohnaHomeFigure_{figure}{layer}"
        for figure in FIGURE_GEOMETRY
        for layer in ("Silhouette", "Portrait")
    ] + ["dohnaHomePaper", "dohnaHomeWordmark"]
    images = [artwork.findChild(QObject, name) for name in names]
    assert all(images), (
        f"Missing QML images: {[name for name, image in zip(names, images) if not image]}"
    )
    _wait_until(app, lambda: all(image.property("progress") >= 1 for image in images))


def _close_scene(
    engine: QQmlEngine,
    window: QQuickWindow,
    artwork: QQuickItem,
    component: QQmlComponent,
) -> None:
    window.close()
    artwork.setParentItem(None)
    artwork.deleteLater()
    engine.deleteLater()
    del component
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_dohna_home_artwork_bundle_uses_only_optimized_product_pngs() -> None:
    expected = {"paper.png", *ARTWORK_IMAGES}
    actual = {path.name for path in ASSETS.glob("*.png")}
    assert expected <= actual
    assert all(
        path.suffix.lower() == ".png" for path in ASSETS.iterdir() if path.is_file()
    )

    paper = QImageReader(str(ASSETS / "paper.png"))
    assert paper.canRead()
    assert paper.size() == QSize(1280, 820)
    assert not paper.read().hasAlphaChannel()

    for name, (width, height) in ARTWORK_IMAGES.items():
        reader = QImageReader(str(ASSETS / name))
        assert reader.canRead(), name
        assert reader.size() == QSize(width, height), name
        image = reader.read()
        assert not image.isNull(), name
        assert image.hasAlphaChannel(), name
        assert image.pixelColor(0, 0).alpha() <= 2, name


def test_dohna_home_artwork_assets_are_in_sdist_and_wheel_metadata() -> None:
    manifest = (PROJECT_ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    project = tomllib.loads(
        (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    package_data = project["tool"]["setuptools"]["package-data"][
        "game_screen_translator.gui"
    ]

    assert (
        "recursive-include src/game_screen_translator/gui/qml/skins/dohna/assets/home *.png"
        in manifest
    )
    assert "qml/skins/dohna/assets/home/*.png" in package_data


def test_cirno_fumo_export_changes_only_the_clipped_face_area() -> None:
    normal = QImageReader(str(ASSETS / "cirno.png")).read()
    fumo = QImageReader(str(ASSETS / "cirno-fumo.png")).read()
    assert not normal.isNull() and not fumo.isNull()
    assert normal.size() == fumo.size() == QSize(466, 579)

    changed = [
        (x, y)
        for y in range(normal.height())
        for x in range(normal.width())
        if normal.pixelColor(x, y) != fumo.pixelColor(x, y)
    ]
    assert changed
    # The HTML uses inset(6% 28% 66% 24%), which is mirrored with Cirno.
    # The exported source is not mirrored; QML mirrors it along with the base
    # figure. The two-pixel allowance covers edge filtering when the 2x art is
    # scaled for display.
    assert all(110 <= x <= 338 and 33 <= y <= 199 for x, y in changed)


def test_dohna_home_artwork_loads_at_design_geometry_and_keeps_paper_and_wordmark_fixed() -> (
    None
):
    app, engine, window, artwork, component = _create_scene(scene_presented=False)
    try:
        _wait_for_images(app, artwork)
        assert artwork.property("width") == 1280
        assert artwork.property("height") == 820

        for name, (x, y, width, height) in FIGURE_GEOMETRY.items():
            figure = artwork.findChild(QQuickItem, f"dohnaHomeFigure_{name}")
            assert figure is not None
            assert figure.x() == pytest.approx(x, abs=0.002)
            assert figure.y() == pytest.approx(y, abs=0.002)
            assert figure.width() == pytest.approx(width, abs=0.002)
            assert figure.height() == pytest.approx(height, abs=0.002)

        paper = artwork.findChild(QQuickItem, "dohnaHomePaper")
        wordmark = artwork.findChild(QQuickItem, "dohnaHomeWordmark")
        reimu = artwork.findChild(QQuickItem, "dohnaHomeFigure_reimu")
        assert paper is not None and wordmark is not None and reimu is not None
        assert (paper.x(), paper.y(), paper.width(), paper.height()) == (
            0,
            0,
            1280,
            820,
        )
        assert (wordmark.x(), wordmark.y(), wordmark.width(), wordmark.height()) == (
            43,
            552,
            315,
            126,
        )
        assert wordmark.z() > reimu.z()
    finally:
        _close_scene(engine, window, artwork, component)


def test_cirno_variant_swaps_one_mirrored_portrait_without_moving_its_figure() -> None:
    app, engine, window, artwork, component = _create_scene(scene_presented=False)
    try:
        _wait_for_images(app, artwork)
        figure = artwork.findChild(QQuickItem, "dohnaHomeFigure_cirno")
        portrait = artwork.findChild(QObject, "dohnaHomeFigure_cirnoPortrait")
        silhouette = artwork.findChild(QObject, "dohnaHomeFigure_cirnoSilhouette")
        assert figure is not None and portrait is not None and silhouette is not None
        original_geometry = (figure.x(), figure.y(), figure.width(), figure.height())
        original_silhouette = silhouette.property("source")

        artwork.setProperty("variant", "cirno-fumo")
        assert portrait.property("source").toString().endswith("cirno-fumo.png")
        _wait_until(app, lambda: portrait.property("progress") >= 1)
        assert (
            figure.x(),
            figure.y(),
            figure.width(),
            figure.height(),
        ) == original_geometry
        assert silhouette.property("source") == original_silhouette
        assert portrait.property("mirror") is True
        timer = artwork.findChild(QObject, "dohnaHomeSakuyaOneShot")
        assert timer is not None and timer.property("running") is False
    finally:
        _close_scene(engine, window, artwork, component)


def test_mouse_hover_click_and_touch_pass_through_atop_transparent_art() -> None:
    app, engine, window, artwork, artwork_component = _create_scene(
        scene_presented=False
    )
    context = QQmlContext(engine.rootContext())
    context.setContextProperty("artworkRef", artwork)
    control_component = QQmlComponent(engine)
    control_component.setData(
        b"""import QtQuick
Item {
    id: stage
    objectName: "dohnaHomeInputStage"
    width: 1280
    height: 820
    property int tapCount: 0
    property bool forwardPointer: true

    HoverHandler {
        acceptedDevices: PointerDevice.Mouse
        blocking: false
        onPointChanged: {
            if (hovered && stage.forwardPointer)
                artworkRef.setPointerNormalized(point.position.x / stage.width,
                                               point.position.y / stage.height)
        }
        onHoveredChanged: {
            if (!hovered && stage.forwardPointer)
                artworkRef.resetPointer()
        }
    }

    Rectangle {
        objectName: "dohnaHomeProfileControl"
        x: 536
        y: 714
        width: 248
        height: 32
        color: "transparent"
        TapHandler {
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchScreen
            onTapped: stage.tapCount += 1
        }
    }
}""",
        QUrl("file:///DohnaHomeInputStage.qml"),
    )
    assert not control_component.isError(), "\n".join(
        error.toString() for error in control_component.errors()
    )
    stage = control_component.create(context)
    assert stage is not None, "\n".join(
        error.toString() for error in control_component.errors()
    )
    stage.setParentItem(window.contentItem())
    stage.setProperty("z", 10)
    try:
        _wait_for_images(app, artwork)
        artwork.setProperty("scenePresented", True)

        # With no upper-stage forwarding, the component handler tracks a blank
        # transparent area when the controls are not currently visible.
        stage.setProperty("visible", False)
        QTest.mouseMove(window, QPoint(1100, 700))
        _wait_until(
            app,
            lambda: (
                artwork.property("pointerX") == pytest.approx(1100 / 1280, abs=0.01)
            ),
        )

        # The upper, passive stage handler forwards movement over an active
        # control. Its click still reaches the control. This point is below the
        # artwork and sits in a transparent patch of the character layers.
        stage.setProperty("visible", True)
        stage.setProperty("forwardPointer", True)
        control_point = QPoint(760, 730)
        QTest.mouseMove(window, control_point)
        _wait_until(
            app,
            lambda: artwork.property("pointerX") == pytest.approx(760 / 1280, abs=0.01),
        )
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=control_point)
        assert stage.property("tapCount") == 1

        reimu = artwork.findChild(QQuickItem, "dohnaHomeFigure_reimu")
        reimu_portrait = artwork.findChild(QQuickItem, "dohnaHomeFigure_reimuPortrait")
        reimu_ink = artwork.findChild(QQuickItem, "dohnaHomeFigure_reimuSilhouette")
        assert reimu is not None
        assert reimu_portrait is not None and reimu_ink is not None
        _wait_until(app, lambda: reimu.x() == pytest.approx(363 + 1.125, abs=0.08))
        pointer_y = artwork.property("pointerY")
        _wait_until(
            app,
            lambda: (
                reimu.y() == pytest.approx(292.333 + (pointer_y - 0.5) * 8, abs=0.08)
            ),
        )
        assert reimu_portrait.x() == 0
        assert reimu_ink.x() == 7
        assert artwork.findChild(QQuickItem, "dohnaHomePaper").x() == 0
        assert artwork.findChild(QQuickItem, "dohnaHomeWordmark").x() == 43

        # Leaving the stage returns the artwork to its centered pose before a
        # touchscreen gesture begins.
        QTest.mouseMove(window, QPoint(1290, 830))
        _wait_until(
            app, lambda: artwork.property("pointerX") == pytest.approx(0.5, abs=0.001)
        )
        _wait_until(app, lambda: reimu.x() == pytest.approx(363, abs=0.08))

        # Equal normalized motion in X and Y uses the requested 6px/4px
        # front-layer amplitudes, while both parts of the Reimu pair share x/y.
        pointer_before_touch = (
            artwork.property("pointerX"),
            artwork.property("pointerY"),
        )
        device = QTest.createTouchDevice()
        sequence = QTest.touchEvent(window, device, autoCommit=False)
        sequence.press(0, control_point)
        sequence.commit()
        app.processEvents()
        sequence.release(0, control_point)
        sequence.commit()
        del sequence
        _wait_until(app, lambda: stage.property("tapCount") == 2)
        assert artwork.property("pointerX") == pytest.approx(
            pointer_before_touch[0], abs=0.001
        )
        assert artwork.property("pointerY") == pytest.approx(
            pointer_before_touch[1], abs=0.001
        )

        # With the overlay control hidden, verify equal normalized deltas use
        # the front-layer 6px/4px amplitudes (two thirds in Y).
        stage.setProperty("visible", False)
        artwork.resetPointer()
        artwork.setPointerNormalized(0.8, 0.8)
        _wait_until(app, lambda: reimu.x() == pytest.approx(366.6, abs=0.08))
        _wait_until(app, lambda: reimu.y() == pytest.approx(294.733, abs=0.08))
    finally:
        window.close()
        stage.setParentItem(None)
        stage.deleteLater()
        artwork.setParentItem(None)
        artwork.deleteLater()
        engine.deleteLater()
        del artwork_component
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_sakuya_tea_flashes_once_and_reduced_motion_stays_on_catch_pose() -> None:
    app, engine, window, artwork, component = _create_scene()
    try:
        artwork.setProperty("variant", "sakuya-tea")
        timer = artwork.findChild(QObject, "dohnaHomeSakuyaOneShot")
        assert timer is not None
        assert artwork.property("sakuyaSpill") is True
        assert timer.property("running") is True

        started_at = time.monotonic()
        _wait_until(app, lambda: artwork.property("sakuyaSpill") is False, timeout=2.0)
        assert time.monotonic() - started_at >= 0.85
        assert artwork.property("sakuyaSequenceFinished") is True
        assert timer.property("running") is False

        QTest.qWait(1100)
        app.processEvents()
        assert artwork.property("sakuyaSpill") is False
        assert timer.property("running") is False

        artwork.setProperty("scenePresented", False)
        assert timer.property("running") is False
        artwork.setProperty("scenePresented", True)
        artwork.setProperty("motionEnabled", False)
        artwork.setProperty("motionEnabled", True)
        assert artwork.property("sakuyaSpill") is False
        assert timer.property("running") is False
    finally:
        _close_scene(engine, window, artwork, component)


def test_sakuya_timer_stops_on_leave_and_a_new_variant_selection_restarts_it() -> None:
    app, engine, window, artwork, component = _create_scene(scene_presented=False)
    try:
        artwork.setProperty("variant", "sakuya-tea")
        timer = artwork.findChild(QObject, "dohnaHomeSakuyaOneShot")
        assert timer is not None and timer.property("running") is False
        assert artwork.property("sakuyaSequenceConsumed") is False

        # Selecting the variant before the stage is presented must not start or
        # consume its single appearance.
        QTest.qWait(1100)
        app.processEvents()
        assert timer.property("running") is False
        assert artwork.property("sakuyaSequenceConsumed") is False

        artwork.setProperty("scenePresented", True)
        assert timer.property("running") is True
        assert artwork.property("sakuyaSpill") is True
        assert artwork.property("sakuyaSequenceConsumed") is True
        QTest.qWait(100)

        artwork.setProperty("scenePresented", False)
        assert timer.property("running") is False
        assert artwork.property("sakuyaSpill") is False
        assert artwork.property("sakuyaSequenceFinished") is True
        artwork.setProperty("scenePresented", True)
        assert artwork.property("sakuyaSpill") is False
        assert timer.property("running") is False

        # Changing to another variant and selecting Sakuya again starts a new
        # appearance round; ordinary page re-entry above did not.
        artwork.setProperty("variant", "normal")
        assert timer.property("running") is False
        artwork.setProperty("variant", "sakuya-tea")
        assert artwork.property("sakuyaSpill") is True
        assert timer.property("running") is True
    finally:
        _close_scene(engine, window, artwork, component)


def test_sakuya_reduced_motion_enters_directly_at_catch_without_replaying() -> None:
    app, engine, window, artwork, component = _create_scene(
        motion_enabled=False,
        scene_presented=False,
    )
    try:
        artwork.setProperty("variant", "sakuya-tea")
        timer = artwork.findChild(QObject, "dohnaHomeSakuyaOneShot")
        assert timer is not None
        assert timer.property("running") is False
        assert artwork.property("sakuyaSequenceConsumed") is False

        artwork.setProperty("scenePresented", True)
        assert artwork.property("sakuyaSpill") is False
        assert artwork.property("sakuyaSequenceConsumed") is True
        assert artwork.property("sakuyaSequenceFinished") is True
        assert timer.property("running") is False

        artwork.setProperty("motionEnabled", True)
        assert artwork.property("sakuyaSpill") is False
        assert timer.property("running") is False
    finally:
        _close_scene(engine, window, artwork, component)
