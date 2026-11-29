from __future__ import annotations

import math
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    Slot,
)
from PySide6.QtGui import QColor, QFont, QFontInfo, QFontMetricsF, QPolygonF
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from game_screen_translator.config import load_config
from game_screen_translator.gui import qml_workbench as host_module
from game_screen_translator.gui.qml_workbench import QmlWorkbenchHost
from game_screen_translator.gui.theme import (
    SKIN_DOHNA,
    SKIN_PRISM,
)
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.profiles import (
    create_game_profile,
    load_game_profile,
)


from ._support import (
    _SelectorStub,
    _application,
    _click_quick_item,
    _find_quick_item,
    _find_quick_items,
    _theme_for_skin,
    _wait_for_page_layout,
    _workbench_save_button_name,
    _workbench_start_button_name,
    _write_config,
)


def _navigation_motion_rect(
    motion: QQuickItem,
    *,
    target: bool = False,
) -> tuple[float, float, float, float]:
    prefix = "target" if target else ""
    names = ("X", "Y", "Width", "Height") if target else ("x", "y", "width", "height")
    return tuple(float(motion.property(prefix + name)) for name in names)  # type: ignore[return-value]


def _max_geometry_delta(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> float:
    return max(abs(left - right) for left, right in zip(first, second, strict=True))


def _wait_for_navigation_motion_progress(
    window: QQuickWindow,
    motion: QQuickItem,
    app: QApplication,
    *,
    expected_presentation: float,
    start: tuple[float, float, float, float],
    toward_latest_target: bool = False,
    timeout_ms: int = 2500,
) -> tuple[float, float, float, float]:
    deadline = time.monotonic() + timeout_ms / 1000
    current = _navigation_motion_rect(motion)
    target = _navigation_motion_rect(motion, target=True)
    while time.monotonic() < deadline:
        app.processEvents()
        current = _navigation_motion_rect(motion)
        target = _navigation_motion_rect(motion, target=True)
        target_presentation = float(motion.property("targetPresentation"))
        running = bool(motion.property("positionAnimationRunning"))
        moved = _max_geometry_delta(start, current) > 1.0
        away_from_target = _max_geometry_delta(current, target) > 1.0
        toward_target = (
            _max_geometry_delta(start, target)
            - _max_geometry_delta(current, target)
            > 1.0
        )
        if (
            math.isclose(target_presentation, expected_presentation, abs_tol=0.01)
            and running
            and moved
            and away_from_target
            and (not toward_latest_target or toward_target)
        ):
            return current
        QTest.qWait(20)

    raise AssertionError(
        "Prism navigation motion did not show an intermediate position: "
        f"presentation={motion.property('presentation')}, "
        f"target_presentation={motion.property('targetPresentation')}, "
        f"current={current}, target={target}, "
        f"position_running={motion.property('positionAnimationRunning')}, "
        f"window_transitioning={window.property('pageTransitioning')}"
    )


def _wait_for_navigation_subtitle_fade(
    window: QQuickWindow,
    motion: QQuickItem,
    subtitle: QQuickItem,
    app: QApplication,
    *,
    timeout_ms: int = 1500,
) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        app.processEvents()
        presentation = float(motion.property("presentation"))
        opacity = float(subtitle.property("opacity"))
        if (
            0.2 <= presentation <= 0.8
            and subtitle.isVisible()
            and bool(subtitle.property("text"))
            and opacity <= 0.02
        ):
            return
        QTest.qWait(10)

    raise AssertionError(
        "Prism navigation subtitle did not fade while its visible label crossed "
        f"the middle presentation range: presentation={motion.property('presentation')}, "
        f"opacity={subtitle.property('opacity')}, text={subtitle.property('text')!r}, "
        f"visible={subtitle.isVisible()}, window_visible={window.isVisible()}"
    )


def _wait_for_navigation_motion_settled(
    window: QQuickWindow,
    motion: QQuickItem,
    app: QApplication,
    *,
    expected_presentation: float,
    motion_enabled: bool,
    timeout_ms: int = 3000,
) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    previous: tuple[float, float, float, float, float, float] | None = None
    stable_frames = 0
    current = _navigation_motion_rect(motion)
    target = _navigation_motion_rect(motion, target=True)
    while time.monotonic() < deadline:
        app.processEvents()
        current = _navigation_motion_rect(motion)
        target = _navigation_motion_rect(motion, target=True)
        presentation = float(motion.property("presentation"))
        target_presentation = float(motion.property("targetPresentation"))
        tilt = float(motion.property("tilt"))
        target_tilt = float(motion.property("targetTilt"))
        state = (*current, presentation, tilt)
        settled = (
            bool(motion.property("positionMotionEnabled")) is motion_enabled
            and math.isclose(target_presentation, expected_presentation, abs_tol=0.01)
            and math.isclose(presentation, expected_presentation, abs_tol=0.02)
            and math.isclose(tilt, target_tilt, abs_tol=0.1)
            and _max_geometry_delta(current, target) <= 0.75
            and not bool(motion.property("positionAnimationRunning"))
            and not bool(motion.property("presentationAnimationRunning"))
            and window.property("navigationResizeActive") is False
            and window.property("pageTransitioning") is False
            and window.property("pageContentReady") is True
        )
        if settled and previous is not None and _max_geometry_delta(current, previous[:4]) <= 0.1:
            stable_frames += 1
            if stable_frames >= 3:
                return
        else:
            stable_frames = 0
        previous = state
        QTest.qWait(20)

    raise AssertionError(
        "Prism navigation motion did not converge: "
        f"current={current}, target={target}, "
        f"presentation={motion.property('presentation')}, "
        f"target_presentation={motion.property('targetPresentation')}, "
        f"enabled={motion.property('positionMotionEnabled')}, "
        f"position_running={motion.property('positionAnimationRunning')}, "
        f"presentation_running={motion.property('presentationAnimationRunning')}, "
        f"resize_active={window.property('navigationResizeActive')}, "
        f"page_transitioning={window.property('pageTransitioning')}"
    )


def _wait_for_action_motion_progress(
    window: QQuickWindow,
    motion: QQuickItem,
    app: QApplication,
    *,
    start: tuple[float, float, float, float],
    toward_latest_target: bool = False,
    timeout_ms: int = 2500,
) -> tuple[float, float, float, float]:
    deadline = time.monotonic() + timeout_ms / 1000
    current = _navigation_motion_rect(motion)
    target = _navigation_motion_rect(motion, target=True)
    while time.monotonic() < deadline:
        app.processEvents()
        current = _navigation_motion_rect(motion)
        target = _navigation_motion_rect(motion, target=True)
        moved = _max_geometry_delta(start, current) > 1.0
        away_from_target = _max_geometry_delta(current, target) > 1.0
        toward_target = (
            _max_geometry_delta(start, target)
            - _max_geometry_delta(current, target)
            > 1.0
        )
        if (
            bool(motion.property("positionMotionEnabled"))
            and moved
            and away_from_target
            and (not toward_latest_target or toward_target)
        ):
            return current
        QTest.qWait(20)

    raise AssertionError(
        "Prism CTA motion did not show an intermediate position: "
        f"current={current}, target={target}, "
        f"enabled={motion.property('positionMotionEnabled')}, "
        f"page_transitioning={window.property('pageTransitioning')}"
    )


def _wait_for_action_motion_settled(
    window: QQuickWindow,
    motion: QQuickItem,
    app: QApplication,
    *,
    motion_enabled: bool,
    timeout_ms: int = 3000,
) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    previous: tuple[float, float, float, float] | None = None
    stable_frames = 0
    current = _navigation_motion_rect(motion)
    target = _navigation_motion_rect(motion, target=True)
    while time.monotonic() < deadline:
        app.processEvents()
        current = _navigation_motion_rect(motion)
        target = _navigation_motion_rect(motion, target=True)
        settled = (
            bool(motion.property("positionMotionEnabled")) is motion_enabled
            and _max_geometry_delta(current, target) <= 0.75
            and window.property("navigationResizeActive") is False
            and window.property("pageTransitioning") is False
            and window.property("pageContentReady") is True
        )
        if settled and previous is not None and _max_geometry_delta(current, previous) <= 0.1:
            stable_frames += 1
            if stable_frames >= 3:
                return
        else:
            stable_frames = 0
        previous = current
        QTest.qWait(20)

    raise AssertionError(
        "Prism CTA motion did not converge: "
        f"current={current}, target={target}, "
        f"enabled={motion.property('positionMotionEnabled')}, "
        f"page_transitioning={window.property('pageTransitioning')}"
    )


def _assert_item_inside_window_viewport(
    window: QQuickWindow,
    item: QQuickItem,
) -> None:
    origin = item.mapToItem(window.contentItem(), QPointF(0, 0))
    viewport_width = float(window.contentItem().width())
    viewport_height = float(window.contentItem().height())
    bounds = (
        float(origin.x()),
        float(origin.y()),
        float(item.width()),
        float(item.height()),
    )
    assert item.isVisible() and item.isEnabled()
    assert bounds[0] >= -0.5 and bounds[1] >= -0.5, (
        item.objectName(),
        bounds,
        viewport_width,
        viewport_height,
    )
    assert bounds[0] + bounds[2] <= viewport_width + 0.5, (
        item.objectName(),
        bounds,
        viewport_width,
        viewport_height,
    )
    assert bounds[1] + bounds[3] <= viewport_height + 0.5, (
        item.objectName(),
        bounds,
        viewport_width,
        viewport_height,
    )


def _assert_item_center_inside_window_viewport(
    window: QQuickWindow,
    item: QQuickItem,
) -> None:
    center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    assert item.isVisible() and item.isEnabled()
    assert 0 <= center.x() < window.width(), (
        item.objectName(),
        center.x(),
        window.width(),
        center.y(),
        window.height(),
    )
    assert 0 <= center.y() < window.height(), (
        item.objectName(),
        center.x(),
        window.width(),
        center.y(),
        window.height(),
    )


def _assert_zero_progress_retarget_stops_old_animation(
    motion: QQuickItem,
    app: QApplication,
) -> None:
    assert QMetaObject.invokeMethod(motion, "settle") is True
    app.processEvents()
    start = _navigation_motion_rect(motion)
    animation_children = [
        child
        for child in motion.children()
        if child.metaObject().indexOfProperty("running") >= 0
        and child.metaObject().indexOfProperty("duration") >= 0
    ]
    assert animation_children, motion.objectName()

    def animation_running() -> bool:
        aggregate = motion.property("positionAnimationRunning")
        if aggregate is not None:
            return bool(aggregate)
        return any(bool(animation.property("running")) for animation in animation_children)

    assert animation_running() is False
    stale_target_x = start[0] + 100.0
    motion.setProperty("targetX", stale_target_x)
    assert float(motion.property("targetX")) == pytest.approx(stale_target_x)
    assert animation_running() is True
    assert _max_geometry_delta(_navigation_motion_rect(motion), start) <= 0.05

    # Return to the current x before delivering another event. The target is
    # now within the component's near-equality threshold, so it must stop the
    # old animation instead of returning while that stale target keeps moving.
    motion.setProperty("targetX", start[0])
    app.processEvents()
    assert float(motion.property("targetX")) == pytest.approx(start[0])
    assert _max_geometry_delta(_navigation_motion_rect(motion), start) <= 0.05
    assert animation_running() is False

    QTest.qWait(280)
    app.processEvents()
    assert _max_geometry_delta(_navigation_motion_rect(motion), start) <= 0.75
    assert animation_running() is False


def test_real_dohna_titles_enter_opposite_content_on_every_page(tmp_path: Path) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_DOHNA)
    controller.setTheme("light")
    controller.setReducedMotion(False)
    controller.setPage("SETTINGS")
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        host.show()
        header = window.findChild(QObject, "pageHeaderTranslate")
        content = window.findChild(QObject, "pageContentTranslate")
        title = window.findChild(QQuickItem, "pageDisplayTitleLight")
        header_bar = window.findChild(QObject, "pageHeaderBar")
        assert header_bar.property("clip") is True
        # The new HOME canvas has no shared inner-page header title. Keep the
        # opposite-direction title/content motion checks on the actual pages.
        for page in ("CAPTURE", "OCR", "TRANSLATION", "OVERLAY", "CACHE", "SETTINGS"):
            controller.setPage(page)
            QTest.qWait(10)
            assert window.property("pageTransitioning") is True
            samples = [(float(header.property("x")), float(content.property("x")))]
            title_positions = [title.mapToScene(QPointF(0, 0)).x()]
            assert samples[0][0] < 0 < samples[0][1], page
            deadline = time.monotonic() + 1.2
            while window.property("pageTransitioning"):
                QTest.qWait(20)
                app.processEvents()
                samples.append((float(header.property("x")), float(content.property("x"))))
                title_positions.append(title.mapToScene(QPointF(0, 0)).x())
                assert time.monotonic() < deadline, page
            # The title travels right and the controls travel left throughout
            # the animation; both finish at their normal layout positions.
            assert all(h <= 0 <= c for h, c in samples), page
            assert all(h1 <= h2 and c1 >= c2
                       for (h1, c1), (h2, c2) in zip(samples, samples[1:])), page
            assert samples[-1] == pytest.approx((0, 0)), page
            assert all(x1 <= x2 for x1, x2 in zip(title_positions, title_positions[1:])), page

        controller.setPage("HOME")
        controller.setReducedMotion(True)
        QTest.qWait(20)
        assert window.property("pageTransitioning") is False
        assert header.property("x") == content.property("x") == 0
        home_stage = _find_quick_item(window, "dohnaHomeStage")
        assert home_stage is not None and home_stage.isVisible()
        assert header_bar.isVisible() is False
        controller.setPage("CAPTURE")
        app.processEvents()
        assert header.property("x") == content.property("x") == 0
        assert header_bar.isVisible() is True
        controller.setSkin(SKIN_PRISM)
        app.processEvents()
        assert header_bar.property("clip") is True
    finally:
        host.shutdown()


def test_real_dohna_uses_local_control_feedback_and_settles_on_switch_or_hide(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setTheme("dark")
    controller.setSkin(SKIN_DOHNA)
    controller.setReducedMotion(False)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    theme = window.findChild(QObject, "dohnaTheme")
    motion_feedback = window.findChild(QObject, "prismMotionFeedback")
    feedback = window.findChild(QObject, "dohnaFeedbackLayer")
    page_content = window.findChild(QObject, "pageContentMotion")
    content_translate = window.findChild(QObject, "pageContentTranslate")
    page_header = window.findChild(QObject, "pageHeaderSlice")
    page_title = window.findChild(QObject, "pageDisplayTitle")
    panel_body = window.findChild(QObject, "prismPanelDohnaBody")
    toggle_cut = window.findChild(QObject, "prismToggleDohnaCut")
    save_button = (
        window.findChild(QObject, "refraDarkApplyButton")
        or window.findChild(QObject, "darkSaveAllButton")
        or window.findChild(QObject, "saveAllButton")
    )
    nav_button = _find_quick_item(window, "navigationButton1")
    required_items = {
        "theme": theme,
        "feedback": feedback,
        "page_content": page_content,
        "content_translate": content_translate,
        "page_header": page_header,
        "page_title": page_title,
        "panel_body": panel_body,
        "toggle_cut": toggle_cut,
        "save_button": save_button,
        "nav_button": nav_button,
    }
    assert all(item is not None for item in required_items.values()), [
        name for name, item in required_items.items() if item is None
    ]
    assert motion_feedback is None
    assert window.findChild(QObject, "prismTheme") is None
    assert theme.property("dohna") is True
    for decoration in (
        "dohnaPageImpact",
        "dohnaPageImpactShadow",
        "prismPanelDohnaStamp",
        "prismPanelDohnaStampShadow",
        "prismButtonDohnaFocusSlash",
        "dohnaActionImpact",
        "dohnaActionImpactShadow",
        "dohnaActionImpactTag",
        "dohnaStartImpact",
        "dohnaStartImpactTag",
    ):
        assert not window.findChildren(QObject, decoration)
    assert feedback.property("motionEnabled") is True
    assert window.findChild(QObject, "pageTransitionSweep") is None
    assert float(page_content.property("opacity")) == 1
    assert float(page_header.property("opacity")) == 1
    assert float(page_title.property("opacity")) == 1

    preferences_button = _find_quick_item(window, "dohnaHomeMenuButton_preferences")
    assert preferences_button is not None and preferences_button.isVisible()
    preferences_point = preferences_button.mapToScene(
        QPointF(preferences_button.width() / 2, preferences_button.height() / 2),
    ).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=preferences_point)
    preferences_dialog = window.findChild(QObject, "refraPreferencesDialog")
    assert preferences_dialog is not None
    preferences_deadline = time.monotonic() + 1
    while not preferences_dialog.property("visible") and time.monotonic() < preferences_deadline:
        QTest.qWait(10)
    assert preferences_dialog.property("visible") is True
    skin_selector = window.findChild(QObject, "refraHomeSkinSelector")
    assert skin_selector is not None and skin_selector.isVisible()
    selector_center = skin_selector.mapToScene(
        QPointF(skin_selector.width() / 2, skin_selector.height() / 2)
    ).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=selector_center)
    QTest.qWait(30)
    app.processEvents()
    popup_bodies = window.findChildren(QObject, "prismComboBoxDohnaPopupBody")
    assert popup_bodies
    assert any(item.property("visible") is True for item in popup_bodies)
    delegate_cuts = _find_quick_items(
        window, "prismComboBoxDohnaDelegateCut"
    )
    assert delegate_cuts
    assert any(
        item.property("visible") is True
        and item.property("x") >= 4
        and item.property("x") + item.property("width") <= skin_selector.width() - 13
        and item.property("height") > 0
        for item in delegate_cuts
    )
    QTest.keyClick(window, Qt.Key.Key_Escape)
    app.processEvents()
    accept = _find_quick_item(window, "refraPreferencesDialogAcceptButton")
    assert accept is not None and accept.isVisible()
    accept_point = accept.mapToScene(
        QPointF(accept.width() / 2, accept.height() / 2),
    ).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=accept_point)
    app.processEvents()
    assert preferences_dialog.property("visible") is False

    controller.setPage("CAPTURE")
    app.processEvents()
    assert window.property("pageContentReady") is True
    assert window.property("pageTransitioning") is True
    backdrop = window.findChild(QObject, "dohnaBackdrop")
    assert backdrop is not None and backdrop.isVisible()
    print_facet = backdrop.findChild(QObject, "dohnaPrintFacet")
    assert print_facet is not None and print_facet.property("visible") is True
    capture_panels = [
        window.findChild(QObject, "capturePrimaryPanel"),
        window.findChild(QObject, "captureSecondaryPanel"),
    ]
    assert all(panel is not None for panel in capture_panels)
    visible_capture_panels = [panel for panel in capture_panels if panel.isVisible()]
    assert visible_capture_panels

    def find_visible_text(item: QQuickItem) -> QQuickItem | None:
        pending = list(item.childItems())
        while pending:
            candidate = pending.pop()
            if candidate.isVisible() and candidate.metaObject().indexOfProperty("text") >= 0:
                value = candidate.property("text")
                if isinstance(value, str) and value:
                    return candidate
            pending.extend(candidate.childItems())
        return None

    capture_text = find_visible_text(visible_capture_panels[0])
    assert capture_text is not None

    def opacity_chain(item: QQuickItem) -> list[QQuickItem]:
        chain = []
        current = item
        while current is not None:
            chain.append(current)
            if current is page_content:
                break
            current = current.parentItem()
        assert chain[-1] is page_content
        return chain

    capture_chains = [
        opacity_chain(panel) for panel in visible_capture_panels
    ] + [opacity_chain(capture_text)]

    def assert_opaque_capture_tree() -> None:
        for chain in capture_chains:
            for item in chain:
                assert float(item.property("opacity")) == pytest.approx(1.0), (
                    item.objectName(),
                    float(item.property("opacity")),
                )

    assert_opaque_capture_tree()
    assert float(page_content.property("opacity")) == 1
    assert float(page_header.property("opacity")) == 1
    assert float(page_title.property("opacity")) == 1
    assert float(content_translate.property("x")) > 40
    sampled_content_x = []
    sample_deadline = time.monotonic() + 1.2
    while window.property("pageTransitioning"):
        app.processEvents()
        assert_opaque_capture_tree()
        sampled_content_x.append(float(content_translate.property("x")))
        if time.monotonic() >= sample_deadline:
            raise AssertionError("Dohna page transition did not settle")
        QTest.qWait(40)
    # The transition can finish during qWait; include its settled frame.
    sampled_content_x.append(float(content_translate.property("x")))
    assert len(sampled_content_x) >= 3
    assert sampled_content_x[0] > 0
    assert sampled_content_x[-1] == pytest.approx(0.0)
    assert_opaque_capture_tree()
    assert float(content_translate.property("x")) == pytest.approx(0.0)
    QTest.qWait(
        int(theme.property("dohnaTitleDelay"))
        + int(theme.property("dohnaTitleMotion"))
        + 80
    )
    app.processEvents()
    assert window.property("pageTransitioning") is False
    assert float(page_content.property("opacity")) == 1
    assert float(page_header.property("opacity")) == 1
    assert float(page_title.property("opacity")) == 1

    # The inner page is fully laid out now; its local component shapes remain
    # at their designed size throughout the route from the full-canvas HOME.
    assert panel_body.property("visible") is True
    assert panel_body.property("width") > 0
    assert panel_body.property("height") > 0
    assert float(panel_body.property("opacity")) == 1
    assert toggle_cut.property("width") == 34
    assert toggle_cut.property("height") == 18
    for path_name in (
        "prismToggleDohnaPathTopRight",
        "prismToggleDohnaPathBottomRight",
        "prismToggleDohnaPathBottomLeft",
    ):
        path = toggle_cut.findChild(QObject, path_name)
        assert path is not None
        assert 0 <= float(path.property("x")) <= float(toggle_cut.property("width"))
        assert 0 <= float(path.property("y")) <= float(toggle_cut.property("height"))
    visible_save_buttons = [
        item
        for item in _find_quick_items(window, "saveAllButton")
        if item.isVisible()
    ]
    assert len(visible_save_buttons) == 1
    save_button = visible_save_buttons[0]
    dohna_shape = save_button.findChild(QObject, "prismButtonDohnaCut")
    assert dohna_shape is not None
    assert dohna_shape.property("visible") is True

    # The selected navigation face and ordinary action face are both slanted;
    # pressing an ordinary real button gives a local offset without rotating
    # its text hit target.
    nav_cut = nav_button.findChild(QObject, "prismNavigationCut")
    assert nav_cut is not None
    assert nav_cut.property("visible") is True
    nav_path = nav_cut.findChild(QObject, "prismNavigationDohnaPath")
    assert nav_path.property("strokeWidth") == 0
    assert QColor(nav_path.property("fillColor")) == QColor(theme.property("violet"))
    assert nav_button.findChild(QObject, "prismButtonDohnaShadow").property("visible") is False

    # Keyboard focus uses the same flat highlight as hovering, without a frame.
    other_nav = _find_quick_item(window, "navigationButton2")
    other_nav.forceActiveFocus()
    app.processEvents()
    other_path = other_nav.findChild(QObject, "prismNavigationDohnaPath")
    assert other_path.property("strokeWidth") == 0
    assert QColor(other_path.property("fillColor")) == QColor(theme.property("violet"))
    button_center = save_button.mapToScene(
        QPointF(save_button.width() / 2, save_button.height() / 2)
    ).toPoint()
    QTest.mouseMove(window, button_center)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=button_center)
    app.processEvents()
    assert save_button.property("down") is True
    assert save_button.findChild(QObject, "prismButtonDohnaFocusSlash") is None
    assert float(save_button.property("dohnaImpact")) >= 0
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=button_center)
    QTest.qWait(int(theme.property("popPressMotion")) + 50)
    app.processEvents()
    assert float(save_button.property("dohnaImpact")) == 0

    # Switches keep their feedback inside the control. The knob moves and
    # changes color without creating a page-wide action strip.
    controller.setPage("SETTINGS")
    QTest.qWait(int(theme.property("popPageMotion")) + 40)
    app.processEvents()
    settings_toggle = _find_quick_item(window, "settingsCalibrationAction")
    assert settings_toggle is not None
    toggle_knob = settings_toggle.findChild(QQuickItem, "prismToggleDohnaKnob")
    assert toggle_knob is not None
    original_checked = bool(settings_toggle.property("checked"))
    original_knob_x = float(toggle_knob.property("x"))
    _click_quick_item(window, "settingsCalibrationAction")
    QTest.qWait(int(theme.property("popPressMotion")) + 30)
    app.processEvents()
    assert bool(settings_toggle.property("checked")) is not original_checked
    assert float(toggle_knob.property("x")) != original_knob_x
    expected_knob_color = theme.property("violet") if settings_toggle.property("checked") else theme.property("ink")
    assert QColor(toggle_knob.property("color")) == QColor(expected_knob_color)
    for decoration in (
        "dohnaActionImpact",
        "dohnaActionImpactShadow",
        "dohnaActionImpactTag",
    ):
        assert not window.findChildren(QObject, decoration)

    controller.reportHostError("测试错误", "反馈动画")
    app.processEvents()
    assert feedback.property("warningPulseRunning") is True
    error_dialog = window.findChild(QObject, "errorDialog")
    assert error_dialog is not None
    _click_quick_item(window, "errorDialogAcceptButton")
    QTest.qWait(int(theme.property("popWarningMotion")) + 60)
    app.processEvents()
    assert feedback.property("warningPulseRunning") is False

    # Reduced motion and hiding the window immediately stop warning feedback.
    controller.reportHostError("测试错误", "立即停止反馈")
    app.processEvents()
    assert feedback.property("warningPulseRunning") is True
    controller.setReducedMotion(True)
    app.processEvents()
    assert feedback.property("reducedMotion") is True
    assert feedback.property("warningPulseRunning") is False
    controller.setReducedMotion(False)
    controller.setPage("HOME")
    app.processEvents()
    window.hide()
    app.processEvents()
    assert feedback.property("motionEnabled") is False
    window.show()
    app.processEvents()

    controller.setPage("OCR")
    app.processEvents()
    assert window.property("pageTransitioning") is True
    controller.setPage("OVERLAY")
    app.processEvents()
    assert window.property("pageTransitioning") is True
    assert float(content_translate.property("x")) > 0
    assert float(page_content.property("opacity")) == 1
    assert float(page_header.property("opacity")) == 1
    QTest.qWait(
        int(theme.property("dohnaTitleDelay"))
        + int(theme.property("dohnaTitleMotion"))
        + 80
    )
    app.processEvents()
    assert window.property("pageTransitioning") is False
    assert float(content_translate.property("x")) == 0
    assert float(page_content.property("opacity")) == 1
    assert float(page_header.property("opacity")) == 1
    controller.setSkin(SKIN_PRISM)
    app.processEvents()
    prism_motion_feedback = window.findChild(QObject, "prismMotionFeedback")
    assert prism_motion_feedback is not None
    assert prism_motion_feedback.property("motionEnabled") is True
    assert window.findChild(QObject, "pageTransitionSweep") is None
    assert feedback.property("visible") is False
    transition_deadline = time.monotonic() + 1.2
    while window.property("pageTransitioning"):
        app.processEvents()
        assert time.monotonic() < transition_deadline
        QTest.qWait(20)
    assert window.property("pageTransitioning") is False
    assert window.property("pageContentReady") is True
    host.shutdown()


def test_real_workbench_uses_responsive_titles_and_settling_page_motion(
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    controller.setReducedMotion(False)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    title = window.findChild(QObject, "pageHeaderSlice")
    title_light = window.findChild(QObject, "refraEnglishPageTitle")
    title_heavy = window.findChild(QObject, "refraChinesePageTitle")
    header_rule = window.findChild(QObject, "prismPageHeaderRule")
    divider_line = header_rule.findChild(QObject, "prismDividerLine")
    page_subtitle = window.findChild(QObject, "pageSubtitle")
    header_bar = window.findChild(QObject, "pageHeaderBar")
    theme = window.findChild(QObject, "prismTheme")
    save_button = (
        window.findChild(QObject, "refraDarkApplyButton")
        or window.findChild(QObject, "darkSaveAllButton")
        or window.findChild(QObject, "saveAllButton")
    )
    required_items = {
        "title": title,
        "title_light": title_light,
        "title_heavy": title_heavy,
        "header_rule": header_rule,
        "divider_line": divider_line,
        "header_bar": header_bar,
        "theme": theme,
    }
    assert all(item is not None for item in required_items.values()), [
        name for name, item in required_items.items() if item is None
    ]
    assert page_subtitle is None

    display_fonts = theme.property("displayFonts")
    if hasattr(display_fonts, "toVariant"):
        display_fonts = display_fonts.toVariant()
    assert list(display_fonts)[:2] == ["Arial Narrow", "Bahnschrift"]
    assert theme.property("refraStyle") is True
    refra_english_title = window.findChild(QObject, "refraEnglishPageTitle")
    refra_chinese_title = window.findChild(QObject, "refraChinesePageTitle")
    # Home uses the full-canvas layout, so the shared header is hidden until
    # the test switches to a settings page below.
    assert refra_english_title is not None
    assert refra_chinese_title is not None
    assert refra_english_title.isVisible() is False
    assert refra_chinese_title.isVisible() is False
    assert refra_english_title.property("font").family() == "Arial Black"
    assert refra_english_title.property("font").weight() >= int(QFont.Weight.Black)
    assert refra_english_title.property("font").italic() is True
    assert window.findChild(QObject, "pageTitleCyanSlice") is None
    assert window.findChild(QObject, "pageTitleSpectrumSlice") is None
    assert window.findChild(QObject, "opticalStage") is None
    assert window.findChild(QObject, "pageTransitionSweep") is None
    assert window.findChild(QObject, "prismFoldRuleFacet") is None
    assert 40 <= refra_english_title.property("font").pixelSize() <= 76

    page_titles = {
        "HOME": ("HOME", "总览"),
        "CAPTURE": ("CAPTURE", "捕获"),
        "OCR": ("OCR", "文字识别"),
        "TRANSLATION": ("TRANSLATE", "翻译"),
        "OVERLAY": ("OVERLAY", "覆盖层"),
        "CACHE": ("CACHE", "缓存"),
        "SETTINGS": ("SETTINGS", "设置"),
    }
    for page, (english_title, chinese_title) in page_titles.items():
        controller.setPage(page)
        app.processEvents()
        assert title_light.property("text") == english_title
        assert title_heavy.property("text") == chinese_title
        assert refra_english_title.property("text") == english_title
        assert refra_chinese_title.property("text") == chinese_title
        if page == "HOME":
            assert header_bar.isVisible() is False
            assert header_rule.isVisible() is False
            assert refra_english_title.isVisible() is False
            assert refra_chinese_title.isVisible() is False
        else:
            assert header_bar.isVisible() is True
            assert header_rule.isVisible() is True
            assert refra_english_title.isVisible() is True
            assert refra_chinese_title.isVisible() is True

    assert divider_line.property("height") == 1
    assert divider_line.property("width") == header_rule.property("width")
    assert divider_line.property("color") == theme.property("line")
    assert divider_line.isVisible() is True

    def assert_subtitle_clearance() -> None:
        if theme.property("refraStyle"):
            assert page_subtitle is None
            return
        subtitle_top = page_subtitle.mapToItem(header_bar, QPointF(0, 0)).y()
        subtitle_bottom = subtitle_top + float(page_subtitle.property("height"))
        rule_bottom = header_rule.mapToItem(
            header_bar,
            QPointF(0, float(header_rule.property("height"))),
        ).y()
        assert subtitle_top >= rule_bottom + 3
        assert subtitle_bottom <= float(header_bar.property("height")) - 4

    def assert_title_fits() -> None:
        if theme.property("refraStyle"):
            active_title = window.findChild(QObject, "refraEnglishPageTitle")
            profile_name = window.findChild(QObject, "darkHeaderProfileName")
            assert active_title is not None and profile_name is not None
            assert active_title is title_light
            assert active_title.property("visible") is True
            title_right = active_title.mapToItem(
                header_bar,
                QPointF(float(active_title.property("width")), 0),
            ).x()
            profile_left = profile_name.mapToItem(header_bar, QPointF(0, 0)).x()
            assert title_right + 8 <= profile_left
            return
        title_right = title_light.mapToItem(
            header_bar,
            QPointF(float(title_light.property("width")), 0),
        ).x()
        assert save_button is not None
        save_left = save_button.mapToItem(header_bar, QPointF(0, 0)).x()
        assert title_light.property("y") >= 0
        assert title_light.property("y") + title_light.property("height") <= title.property("height")
        assert title_right + 8 <= save_left

    window.resize(980, 700)
    controller.setTheme("dark")
    controller.setPage("OVERLAY")
    app.processEvents()
    compact_title = window.findChild(QObject, "refraEnglishPageTitle")
    assert compact_title is not None
    compact_title_size = compact_title.property("font").pixelSize()
    assert 48 <= compact_title_size <= 60
    assert_title_fits()
    assert_subtitle_clearance()

    window.resize(1280, 820)
    controller.setPage("SETTINGS")
    app.processEvents()
    assert 68 <= compact_title.property("font").pixelSize() <= 76
    assert_title_fits()
    assert_subtitle_clearance()

    QTest.qWait(int(theme.property("pageMotion")) + 30)
    controller.setPage("CAPTURE")
    app.processEvents()
    QTest.qWait(1)
    content_translate = window.findChild(QObject, "pageContentTranslate")
    page_content = window.findChild(QObject, "pageContentMotion")
    header_translate = window.findChild(QObject, "pageHeaderTranslate")
    page_header = window.findChild(QObject, "pageHeaderSlice")
    primary_panel = window.findChild(QObject, "capturePrimaryPanel")
    secondary_panel = window.findChild(QObject, "captureSecondaryPanel")
    assert content_translate is not None
    assert page_content is not None
    assert header_translate is not None
    assert page_header is not None
    assert primary_panel is not None
    assert secondary_panel is not None
    assert window.property("pageTransitioning") is True
    assert window.property("pageContentReady") is True
    assert abs(float(content_translate.property("x"))) > 0.5
    assert abs(float(header_translate.property("x"))) > 0.5
    assert float(page_content.property("opacity")) == 1
    assert primary_panel.property("entryRunning") is True
    assert secondary_panel.property("entryRunning") is True

    QTest.qWait(int(theme.property("pageMotion")) + 40)
    app.processEvents()
    assert window.property("pageTransitioning") is False
    assert window.property("pageContentReady") is True
    assert content_translate.property("x") == 0
    assert header_translate.property("x") == 0
    assert primary_panel.property("entryRunning") is False
    assert secondary_panel.property("entryRunning") is False
    assert float(primary_panel.property("opacity")) == 1
    assert float(secondary_panel.property("opacity")) == 1
    assert_subtitle_clearance()
    host.shutdown()


def test_real_prism_button_feedback_tracks_pointer_and_reduced_motion(
    tmp_path: Path,
) -> None:
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    controller.setReducedMotion(False)
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()

    window = host.window
    assert window is not None
    button = _find_quick_item(window, "refraDarkNavigationButton0")
    theme = window.findChild(QObject, "prismTheme")
    assert button is not None
    assert theme is not None
    QTest.qWait(int(theme.property("pageMotion")) + 60)
    app.processEvents()

    button_point = button.mapToScene(
        QPointF(button.width() / 2, button.height() / 2)
    ).toPoint()
    outside_point = QPoint(window.width() - 4, window.height() - 4)
    fast = int(theme.property("fast"))
    QTest.mouseMove(window, outside_point)
    QTest.qWait(fast + 20)
    app.processEvents()
    assert button.property("hovered") is False
    assert abs(float(button.property("scale")) - 1.0) < 0.001

    QTest.mouseMove(window, button_point)
    app.processEvents()
    assert button.property("hovered") is True
    QTest.qWait(max(5, fast // 2))
    hover_midpoint = float(button.property("scale"))
    assert 1.0 < hover_midpoint < 1.004
    QTest.qWait(fast + 20)
    assert abs(float(button.property("scale")) - 1.004) < 0.001

    QTest.mousePress(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        button_point,
    )
    app.processEvents()
    assert button.property("down") is True
    QTest.qWait(max(5, fast // 2))
    press_midpoint = float(button.property("scale"))
    assert 0.994 < press_midpoint < 1.004
    QTest.qWait(fast + 20)
    assert abs(float(button.property("scale")) - 0.994) < 0.001

    controller.setReducedMotion(True)
    app.processEvents()
    assert theme.property("fast") == 0
    assert abs(float(button.property("scale")) - 0.994) < 0.001
    QTest.mouseRelease(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        button_point,
    )
    app.processEvents()
    assert button.property("down") is False
    assert abs(float(button.property("scale")) - 1.004) < 0.001
    QTest.mouseMove(window, outside_point)
    app.processEvents()
    assert button.property("hovered") is False
    assert abs(float(button.property("scale")) - 1.0) < 0.001

    button.setProperty("enabled", False)
    app.processEvents()
    QTest.mouseMove(window, button_point)
    QTest.mousePress(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        button_point,
    )
    app.processEvents()
    assert button.property("down") is False
    QTest.mouseRelease(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        button_point,
    )
    app.processEvents()
    assert controller.currentPage == "HOME"
    assert abs(float(button.property("scale")) - 1.0) < 0.001
    host.shutdown()


def test_real_page_operations_show_local_feedback_and_settle(tmp_path: Path) -> None:
    class ActionController(WorkbenchController):
        def __init__(self, config_path: Path) -> None:
            super().__init__(config_path, probe_ocr_devices=False)
            self.probe_calls = 0

        @Slot()
        def probeOcrDevices(self) -> None:  # noqa: N802
            self.probe_calls += 1

    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = ActionController(config_path)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("light")
    selectors: list[_SelectorStub] = []
    selector_failure: list[Exception] = []

    def make_selector(_screen) -> _SelectorStub:
        if selector_failure:
            raise selector_failure.pop()
        selector = _SelectorStub()
        selectors.append(selector)
        return selector

    host = QmlWorkbenchHost(
        controller,
        application=app,
        selector_factory=make_selector,
    )
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    motion_feedback = window.findChild(QObject, "prismMotionFeedback")
    feedback_layer = window.findChild(QObject, "prismFeedbackLayer")
    action_rule = window.findChild(QObject, "prismActionFeedbackRule")
    warning_rule = window.findChild(QObject, "prismWarningFeedbackRule")
    theme = window.findChild(QObject, "prismTheme")
    assert motion_feedback is not None
    assert feedback_layer is not None
    assert action_rule is not None
    assert warning_rule is not None
    assert theme is not None
    assert window.findChild(QObject, "opticalStage") is None
    assert window.findChild(QObject, "transientFeedbackLayer") is None
    assert feedback_layer.property("enabled") is False
    assert feedback_layer.parent() == motion_feedback.parent()
    assert feedback_layer.property("z") > motion_feedback.property("z")

    previous_sequence = int(motion_feedback.property("actionSequence"))
    controller.setPage("CAPTURE")
    app.processEvents()
    custom_action = _click_quick_item(window, "captureCustomAction")
    assert int(motion_feedback.property("actionSequence")) == previous_sequence
    assert motion_feedback.property("actionPulseRunning") is False
    assert selectors[-1].opened is True
    assert window.isVisible() is False
    selectors[-1].selected_region = (10, 20, 640, 180)
    selectors[-1].finished.emit(int(QDialog.DialogCode.Accepted))
    app.processEvents()
    QTest.qWait(1)
    app.processEvents()
    assert window.isVisible() is True
    assert controller.captureLeft == 10
    assert controller.captureTop == 20
    assert controller.captureWidth == 640
    assert controller.captureHeight == 180
    assert motion_feedback.property("actionKind") == "scan"
    assert int(motion_feedback.property("actionSequence")) == previous_sequence + 1
    assert motion_feedback.property("actionPulseRunning") is True
    assert feedback_layer.property("visible") is True
    assert action_rule.property("visible") is True
    assert float(action_rule.property("width")) > 0
    previous_sequence += 1
    QTest.qWait(int(theme.property("actionMotion")) + 20)
    app.processEvents()
    assert motion_feedback.property("actionPulseRunning") is False
    assert action_rule.property("visible") is False

    _click_quick_item(window, "captureCustomAction")
    assert window.isVisible() is False
    selectors[-1].finished.emit(int(QDialog.DialogCode.Rejected))
    app.processEvents()
    QTest.qWait(1)
    app.processEvents()
    assert window.isVisible() is True
    assert int(motion_feedback.property("actionSequence")) == previous_sequence
    assert motion_feedback.property("actionPulseRunning") is False

    selector_failure.append(RuntimeError("selector unavailable"))
    _click_quick_item(window, "captureCustomAction")
    app.processEvents()
    QTest.qWait(1)
    app.processEvents()
    assert window.isVisible() is True
    assert int(motion_feedback.property("actionSequence")) == previous_sequence
    assert motion_feedback.property("actionPulseRunning") is False
    error_dialog = window.findChild(QObject, "errorDialog")
    assert error_dialog is not None
    assert error_dialog.property("visible") is True
    _click_quick_item(window, "errorDialogAcceptButton")
    QTest.qWait(int(theme.property("warningMotion")) + 20)
    app.processEvents()
    assert warning_rule.property("visible") is False

    assert custom_action.property("text") == "重新框选区域"
    assert window.findChild(QObject, "captureRegionSelectAction") is None
    assert not any(
        str(item.property("text")) in {"框选区域", "保存区域"}
        for item in window.findChildren(QObject)
    )

    operations = (
        ("OCR", "ocrProbeAction", "focus"),
        ("TRANSLATION", "translationTraceAction", "trace"),
        ("CACHE", "cacheRefreshStatsButton", "ripple"),
        ("SETTINGS", None, "calibrate"),
    )
    for page, button_name, action_kind in operations:
        controller.setPage(page)
        app.processEvents()
        if button_name is None:
            button_name = _workbench_save_button_name(window)
        _click_quick_item(window, button_name)
        assert motion_feedback.property("actionKind") == action_kind
        assert int(motion_feedback.property("actionSequence")) == previous_sequence + 1
        assert motion_feedback.property("actionPulseRunning") is True
        assert feedback_layer.property("visible") is True
        assert action_rule.property("visible") is True
        assert float(action_rule.property("width")) > 0
        previous_sequence += 1
    assert controller.probe_calls == 1

    QTest.qWait(int(theme.property("actionMotion")) + 30)
    app.processEvents()
    assert motion_feedback.property("actionPulseRunning") is False
    assert feedback_layer.property("visible") is False
    assert action_rule.property("visible") is False
    assert motion_feedback.property("actionProgress") == 1

    controller.setReducedMotion(True)
    controller.setPage("OCR")
    app.processEvents()
    assert controller.reducedMotion is True
    assert window.property("reduceMotion") is True
    assert motion_feedback.property("reducedMotion") is True
    QTest.qWait(16)
    app.processEvents()
    assert motion_feedback.property("actionPulseRunning") is False
    _click_quick_item(window, "ocrProbeAction")
    assert motion_feedback.property("actionKind") == "focus"
    assert int(motion_feedback.property("actionSequence")) == previous_sequence + 1
    assert motion_feedback.property("actionPulseRunning") is False
    assert motion_feedback.property("actionProgress") == 1
    assert feedback_layer.property("visible") is False
    assert action_rule.property("visible") is False
    assert window.property("pageTransitioning") is False
    host.shutdown()


@pytest.mark.parametrize("skin", [SKIN_PRISM, SKIN_DOHNA])
def test_start_button_waits_for_prelude_and_reduced_motion_runs_immediately(
    tmp_path: Path,
    skin: str,
) -> None:
    class RecordingController(WorkbenchController):
        def __init__(self, config_path: Path) -> None:
            super().__init__(config_path, probe_ocr_devices=False)
            self.toggle_calls = 0

        @Slot()
        def toggleLive(self) -> None:  # noqa: N802
            self.toggle_calls += 1

    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = RecordingController(config_path)
    controller.setSkin(skin)
    controller.setTheme("light")
    host = QmlWorkbenchHost(controller, application=app)
    host.show()
    app.processEvents()
    window = host.window
    assert window is not None
    theme = _theme_for_skin(window, skin)
    motion_feedback = window.findChild(QObject, "prismMotionFeedback")
    start_feedback = window.findChild(QObject, "prismStartProgressRule")
    feedback_layer = window.findChild(QObject, "prismFeedbackLayer")
    dohna_feedback = window.findChild(QObject, "dohnaFeedbackLayer")
    assert theme is not None
    if skin == SKIN_PRISM:
        assert motion_feedback is not None
        assert start_feedback is not None
        assert feedback_layer is not None
        assert dohna_feedback is None
    else:
        assert motion_feedback is None
        assert start_feedback is None
        assert feedback_layer is None
        assert dohna_feedback is not None

    _click_quick_item(window, _workbench_start_button_name(window))
    assert window.property("startPreludePending") is True
    assert controller.toggle_calls == 0
    if skin == SKIN_DOHNA:
        assert dohna_feedback.property("warningPulseRunning") is False
        assert not window.findChildren(QObject, "dohnaStartImpact")
        assert not window.findChildren(QObject, "dohnaStartImpactTag")
    else:
        assert motion_feedback.property("startPreludeRunning") is True
        assert start_feedback.property("visible") is True
        assert motion_feedback.property("startPreludeSequence") == 1
    QTest.qWait(280)
    assert controller.toggle_calls == 0
    QTest.qWait(100)
    app.processEvents()
    assert controller.toggle_calls == 1
    assert window.property("startPreludePending") is False
    QTest.qWait(80)
    assert controller.toggle_calls == 1

    _click_quick_item(window, _workbench_start_button_name(window))
    assert window.property("startPreludePending") is True
    assert controller.toggle_calls == 1
    controller.setReducedMotion(True)
    app.processEvents()
    assert controller.toggle_calls == 2
    assert window.property("startPreludePending") is False
    if skin == SKIN_PRISM:
        assert start_feedback.property("visible") is False
        assert feedback_layer.property("visible") is False
    else:
        assert dohna_feedback.property("warningPulseRunning") is False
    assert not window.findChildren(QObject, "dohnaStartImpact")
    assert not window.findChildren(QObject, "dohnaStartImpactTag")
    QTest.qWait(16)
    app.processEvents()
    if skin == SKIN_PRISM:
        assert motion_feedback.property("startPreludeRunning") is False
    else:
        assert dohna_feedback.property("warningPulseRunning") is False

    _click_quick_item(window, _workbench_start_button_name(window))
    assert controller.toggle_calls == 3
    assert window.property("startPreludePending") is False

    # Switching skins during the pending prelude must settle only the visual
    # pulse; the one-shot timer still toggles the real controller exactly once.
    controller.setReducedMotion(False)
    controller.setSkin(SKIN_DOHNA if skin == SKIN_PRISM else SKIN_PRISM)
    app.processEvents()
    _click_quick_item(window, _workbench_start_button_name(window))
    assert window.property("startPreludePending") is True
    pending_calls = controller.toggle_calls
    controller.setSkin(skin)
    app.processEvents()
    assert window.property("startPreludePending") is True
    QTest.qWait(int(theme.property("startPreludeMotion")) + 70)
    app.processEvents()
    assert controller.toggle_calls == pending_calls + 1
    assert window.property("startPreludePending") is False
    host.shutdown()


@pytest.mark.parametrize("theme_name", ("light", "dark"))
def test_prism_navigation_highlight_follows_rendered_text_width(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme_name: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        host.show()
        for width, height in ((980, 700), (1280, 820)):
            window.resize(width, height)
            for page in ("HOME", "CAPTURE"):
                controller.setPage(page)
                QTest.qWait(50)
                hero = page == "HOME"
                prefix = "refraDarkNavigationButton" if hero else "navigationButton"
                widths = []
                for index in range(7):
                    button = _find_quick_item(window, f"{prefix}{index}")
                    assert button is not None
                    text_right = max(
                        label.mapToItem(
                            button, QPointF(min(label.width(), float(label.property("contentWidth"))), 0)
                        ).x()
                        for name in ("navigationTitleLabel", "navigationSubtitleLabel")
                        if (label := button.findChild(QQuickItem, name)) is not None
                    )
                    names = (
                        ("prismNavigationHeroActiveWedge", "prismNavigationHeroMagentaWedge")
                        if hero else ("prismNavigationActivePlate", "prismNavigationMagentaOffset")
                    )
                    for name in names:
                        shape = button.findChild(QQuickItem, name)
                        assert shape is not None
                        # The plate leaves a small, consistent margin for its
                        # slanted end rather than filling the whole click target.
                        margin = shape.width() - text_right
                        assert 24 <= margin <= 46
                    widths.append(button.findChild(QQuickItem, names[0]).width())
                # The rail fits each title to its available width; the hero
                # uses one font size, so longer titles must have longer plates.
                if hero:
                    assert widths[0] < widths[1] < widths[3]

        controller.setPage("HOME")
        QTest.qWait(50)
        button = _find_quick_item(window, "refraDarkNavigationButton0")
        assert button is not None
        shape = button.findChild(QQuickItem, "prismNavigationHeroActiveWedge")
        assert shape is not None
        original_width = shape.width()
        hit_width = button.width()
        button.setProperty("navigationSubtitle", "总览与运行状态")
        app.processEvents()
        assert shape.width() > original_width
        longer_width = shape.width()
        button.setProperty("text", "HI")
        app.processEvents()
        assert shape.width() < longer_width
        assert button.width() == hit_width
        assert controller.currentPage == "HOME"
    finally:
        host.shutdown()


@pytest.mark.parametrize("theme_name", ("light", "dark"))
def test_prism_home_navigation_highlights_clear_adjacent_lettering(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme_name: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        host.show()
        window = host.window
        assert window is not None
        names = [f"refraDarkNavigationButton{i}" for i in range(7)] + ["refraDarkPreferencesButton"]

        def scene_polygon(item: QQuickItem, rectangle: QRectF) -> QPolygonF:
            return QPolygonF([
                item.mapToScene(point) for point in (
                    rectangle.topLeft(), rectangle.topRight(),
                    rectangle.bottomRight(), rectangle.bottomLeft(),
                )
            ])

        def assert_clear(badge_index: int) -> None:
            button = buttons[badge_index]
            for layer in ("prismNavigationHeroActiveWedge", "prismNavigationHeroMagentaWedge"):
                badge = button.findChild(QQuickItem, layer)
                assert badge is not None and badge.isVisible()
                pad = badge.property("edgePadding")
                outline = scene_polygon(badge, badge.boundingRect().adjusted(pad, pad, -pad, -pad))
                for neighbor_index in (badge_index - 1, badge_index + 1):
                    if not 0 <= neighbor_index < len(buttons):
                        continue
                    neighbor = buttons[neighbor_index]
                    for label_name in ("navigationNumberLabel", "navigationTitleLabel", "navigationSubtitleLabel"):
                        label = neighbor.findChild(QQuickItem, label_name)
                        assert label is not None and label.isVisible()
                        ink = QFontMetricsF(label.property("font")).tightBoundingRect(label.property("text"))
                        ink.translate(0, label.property("baselineOffset"))
                        assert outline.intersected(scene_polygon(label, ink)).isEmpty(), (
                            size, layer, names[badge_index], names[neighbor_index], label_name
                        )

        for size in ((980, 700), (1100, 700), (1280, 820), (1551, 1014)):
            window.resize(*size)
            window.contentItem().forceActiveFocus()
            QTest.mouseMove(window, QPoint(size[0] - 15, size[1] - 15))
            QTest.qWait(50)
            buttons = [_find_quick_item(window, name) for name in names]
            assert all(button is not None and button.isVisible() for button in buttons)
            assert_clear(0)
            for index, button in enumerate(buttons):
                button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
                assert button.property("navigationHighlighted") is True
                assert_clear(index)
            window.contentItem().forceActiveFocus()
            for index, button in enumerate(buttons):
                center = button.mapToScene(button.boundingRect().center()).toPoint()
                QTest.mouseMove(window, center)
                app.processEvents()
                assert button.property("hovered") is True
                assert_clear(index)
    finally:
        host.shutdown()


@pytest.mark.parametrize("theme_name", ("light", "dark"))
def test_prism_navigation_hover_previews_selection_until_clicked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme_name: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(True)
    host = QmlWorkbenchHost(controller, application=app)
    try:
        window = host.window
        assert window is not None
        host.show()
        window.resize(1280, 820)
        app.processEvents()
        theme = window.findChild(QObject, "prismTheme")
        assert theme is not None

        def assert_appearance(button: QQuickItem, highlighted: bool, hero: bool) -> None:
            names = (
                ("prismNavigationHeroActiveWedge", "prismNavigationHeroMagentaWedge")
                if hero else ("prismNavigationActivePlate", "prismNavigationMagentaOffset")
            )
            for name in names:
                shape = button.findChild(QQuickItem, name)
                assert shape is not None
                assert shape.isVisible() is highlighted
            if highlighted:
                for name in ("navigationNumberLabel", "navigationTitleLabel", "navigationSubtitleLabel"):
                    label = button.findChild(QObject, name)
                    assert label is not None
                    assert label.property("color") == theme.property("ink")

        for index, page in enumerate(
            ("HOME", "CAPTURE", "OCR", "TRANSLATION", "OVERLAY", "CACHE", "SETTINGS")
        ):
            if index == 0:
                continue
            controller.setPage("HOME")
            QTest.mouseMove(window, QPoint(2, 2))
            QTest.qWait(50)
            home = _find_quick_item(window, "refraDarkNavigationButton0")
            button = _find_quick_item(window, f"refraDarkNavigationButton{index}")
            assert home is not None and button is not None
            assert_appearance(home, True, True)
            assert_appearance(button, False, True)
            title = button.findChild(QObject, "navigationTitleLabel")
            original_color = title.property("color")
            point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
            QTest.mouseMove(window, point)
            app.processEvents()
            assert button.property("hovered") is True
            assert button.property("primary") is False
            assert home.property("primary") is True
            assert controller.currentPage == "HOME"
            assert_appearance(home, True, True)
            assert_appearance(button, True, True)

            QTest.mouseMove(window, QPoint(2, 2))
            app.processEvents()
            assert_appearance(button, False, True)
            assert title.property("color") == original_color
            assert controller.currentPage == "HOME"

            QTest.mouseMove(window, point)
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point)
            QTest.mouseMove(window, QPoint(2, 2))
            app.processEvents()
            assert controller.currentPage == page
            assert button.property("primary") is True
            assert_appearance(button, True, False)
            assert_appearance(home, False, False)

            # The same feedback remains available in the compact navigation rail.
            _wait_for_page_layout(window, home, app)
            home_point = home.mapToScene(QPointF(home.width() / 2, home.height() / 2)).toPoint()
            QTest.mouseMove(window, home_point)
            app.processEvents()
            assert_appearance(home, True, False)
            assert home.property("primary") is False
            assert controller.currentPage == page
            QTest.mouseMove(window, QPoint(2, 2))
            app.processEvents()
            assert_appearance(home, False, False)
    finally:
        host.shutdown()


def test_refra_dark_home_keeps_one_enabled_navigation_tree_and_shared_preferences(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "dark-home-layout",
        display_name="长配置名称用于暗色首页检查配置字段可读性与错误状态分布",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme("dark")
    controller.setReducedMotion(True)
    controller.setPage("HOME")
    host = QmlWorkbenchHost(controller, application=app)

    try:
        window = host.window
        assert window is not None
        host.show()
        window.resize(980, 700)
        app.processEvents()

        def item(name: str) -> QQuickItem:
            result = _find_quick_item(window, name)
            assert result is not None, name
            return result

        theme = window.findChild(QObject, "prismTheme")
        assert theme is not None
        dark_home = item("refraDarkHome")
        assert dark_home.isVisible() and dark_home.isEnabled()
        assert _find_quick_item(window, "homePrimaryPanel") is None
        assert _find_quick_item(window, "homePrimaryScroll") is None
        controller.setPage("SETTINGS")
        app.processEvents()
        brand = item("refraBrandWordmark")
        assert brand.isVisible()
        assert brand.property("truncated") is False
        controller.setPage("HOME")
        app.processEvents()
        assert _find_quick_item(window, "homePrimaryPanel") is None
        assert _find_quick_item(window, "homePrimaryScroll") is None
        assert item("refraDarkHeroImage").isVisible()
        assert item("prismHomeProfileButton").isVisible()
        assert item("refraDarkApplyButton").isEnabled()

        navigation = [item(f"refraDarkNavigationButton{i}") for i in range(7)]
        assert all(button.isVisible() and button.isEnabled() for button in navigation)
        assert navigation[0].property("primary") is True
        assert navigation[0].property("navigationSubtitle") == "总览"
        if app.platformName() == "windows":
            english_menu_title = navigation[0].findChild(
                QObject, "navigationTitleLabel"
            )
            assert english_menu_title is not None
            actual_menu_font = QFontInfo(english_menu_title.property("font"))
            assert actual_menu_font.family().casefold() == "arial black"
            assert actual_menu_font.weight() >= int(QFont.Weight.Black)
            assert actual_menu_font.italic() is True

        window.resize(1280, 820)
        app.processEvents()

        start_button = item("refraDarkStartButton")
        apply_button = item("refraDarkApplyButton")
        assert apply_button.isEnabled() is controller.hasProfile
        assert start_button.isEnabled() is (
            controller.runPhase != "stopping"
            and not bool(window.property("startPreludePending"))
            and (controller.canStart or controller.running)
        )
        assert item("prismHomeStartTitle").property("text") == "START"
        assert item("prismHomeStartLabel").property("text") == "开始翻译"
        controller._set_run_state("正在停止", "warning", False)
        app.processEvents()
        assert controller.runPhase == "stopping"
        assert not start_button.isEnabled()
        assert item("prismHomeStartTitle").property("text") == "STOP"
        assert item("prismHomeStartLabel").property("text") == "正在保存并停止…"
        controller._set_run_state("待启动", "neutral", False)
        app.processEvents()
        assert start_button.isEnabled() is controller.canStart

        # Exercise the actual dark menu hit targets, not only their bound
        # page labels. Reduced motion keeps the page transition immediate.
        page_ids = ("HOME", "CAPTURE", "OCR", "TRANSLATION", "OVERLAY", "CACHE", "SETTINGS")
        for page_id, button in zip(page_ids, navigation, strict=True):
            controller.setPage("HOME")
            app.processEvents()
            point = button.mapToScene(
                QPointF(button.width() / 2, button.height() / 2)
            )
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point.toPoint())
            app.processEvents()
            assert controller.currentPage == page_id
        controller.setPage("HOME")
        app.processEvents()

        long_model = "preview-model/" + "long-model-segment-" * 48
        controller.setModel(long_model)
        app.processEvents()
        model_text = item("refraDarkModelName")
        assert model_text.property("text") == long_model
        assert model_text.property("truncated")

        controller._set_run_state("连接失败：" + "诊断信息较长。" * 12, "error", False)
        app.processEvents()
        run_state = item("refraDarkRunState")
        assert run_state.property("text") == controller.runState
        assert run_state.property("color") == theme.property("danger")
        controller._set_run_state("待启动", "neutral", False)
        app.processEvents()

        display_fonts = theme.property("displayFonts")
        if hasattr(display_fonts, "toVariant"):
            display_fonts = display_fonts.toVariant()
        assert list(display_fonts)[0] == "Arial Narrow"
        assert theme.property("displayCjkFont") == "Microsoft YaHei UI"

        assert _find_quick_item(window, "homeThemeSelector") is None
        preferences_button = item("refraDarkPreferencesButton")
        assert preferences_button.property("navigationNumber") == "08"
        assert preferences_button.property("text") == "PREFERENCES"
        assert preferences_button.property("navigationSubtitle") == "工作台偏好"
        preferences_button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        assert preferences_button.property("navigationHighlighted") is True
        QTest.keyClick(window, Qt.Key.Key_Space)
        app.processEvents()
        preferences_dialog = window.findChild(QObject, "refraPreferencesDialog")
        assert preferences_dialog is not None
        assert preferences_dialog.property("visible") is True
        assert controller.currentPage == "HOME"
        dark_theme_selector = item("refraHomeThemeSelector")
        dark_skin_selector = item("refraHomeSkinSelector")
        reduced_motion_toggle = item("refraHomeReducedMotionToggle")
        assert dark_theme_selector.isVisible()
        assert dark_skin_selector.isVisible()
        assert reduced_motion_toggle.isVisible()
        assert reduced_motion_toggle.property("checked") is True
        dark_theme_selector.forceActiveFocus()
        app.processEvents()
        assert dark_theme_selector.property("activeFocus") is True

        # Toggle reduced motion through the real preferences control and make
        # sure its setting remains connected to the shared controller.
        toggle = reduced_motion_toggle.property("indicator")
        assert isinstance(toggle, QQuickItem)
        toggle_point = toggle.mapToScene(QPointF(toggle.width() / 2, toggle.height() / 2))
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=toggle_point.toPoint())
        app.processEvents()
        assert controller.reducedMotion is False
        assert reduced_motion_toggle.property("checked") is False
        controller.setReducedMotion(True)
        app.processEvents()
        assert reduced_motion_toggle.property("checked") is True

        # The active skin's preferences dialog stays bound to the shared
        # Workbench theme preference.
        theme_point = dark_theme_selector.mapToScene(
            QPointF(dark_theme_selector.width() / 2, dark_theme_selector.height() / 2)
        )
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=theme_point.toPoint())
        app.processEvents()
        QTest.keyClick(window, Qt.Key.Key_Down)
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()
        assert controller.themePreference == "light"
        assert dark_home.isVisible() and dark_home.isEnabled()
        assert _find_quick_item(window, "homePrimaryPanel") is None
        assert _find_quick_item(window, "homePrimaryScroll") is None
        assert theme.property("refraDark") is False
        assert theme.property("refraStyle") is True
        controller.setTheme("dark")
        app.processEvents()
        assert dark_home.isVisible() and dark_home.isEnabled()
        assert _find_quick_item(window, "homePrimaryPanel") is None
        assert _find_quick_item(window, "homePrimaryScroll") is None

        # The dark preferences dialog can also change skin through its actual
        # selector; Dohna remains fixed-light and Prism restores the approved
        # dark workbench branch with the same current page.
        position = item("refraDarkPreferencesButton").mapToScene(
            QPointF(
                item("refraDarkPreferencesButton").width() / 2,
                item("refraDarkPreferencesButton").height() / 2,
            )
        )
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position.toPoint())
        app.processEvents()
        dark_skin_selector = item("refraHomeSkinSelector")
        dark_skin_selector.forceActiveFocus()
        assert dark_skin_selector.property("activeFocus") is True
        skin_point = dark_skin_selector.mapToScene(
            QPointF(dark_skin_selector.width() / 2, dark_skin_selector.height() / 2)
        )
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=skin_point.toPoint())
        app.processEvents()
        QTest.keyClick(window, Qt.Key.Key_Down)
        QTest.keyClick(window, Qt.Key.Key_Return)
        app.processEvents()
        assert controller.skinPreference == SKIN_DOHNA
        assert controller.effectiveTheme == "light"
        dohna_theme = _theme_for_skin(window, SKIN_DOHNA)
        assert dohna_theme is not None
        assert dohna_theme.property("dohna") is True
        assert item("dohnaHomeStage").isVisible()
        profile_button = _find_quick_item(window, "dohnaHomeProfileButton")
        assert profile_button is not None and profile_button.isVisible()
        controller.setSkin(SKIN_PRISM)
        controller.setTheme("dark")
        controller.setPage("HOME")
        app.processEvents()
        prism_theme = _theme_for_skin(window, SKIN_PRISM)
        assert prism_theme is not None
        assert prism_theme.property("refraDark") is True
        assert item("refraDarkHome").isVisible()
    finally:
        host.shutdown()


@pytest.mark.parametrize("theme_name", ("dark", "light"))
def test_prism_navigation_motion_retargets_and_settles_across_lifecycle_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme_name: str,
) -> None:
    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = WorkbenchController(config_path, probe_ocr_devices=False)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(False)
    controller.setPage("HOME")
    host = QmlWorkbenchHost(controller, application=app)

    try:
        host.show()
        window = host.window
        assert window is not None
        window.resize(1280, 820)
        app.processEvents()
        motion = _find_quick_item(window, "prismNavigationMotion0")
        overlay = _find_quick_item(window, "sharedNavigationOverlay")
        theme = _theme_for_skin(window, SKIN_PRISM)
        assert motion is not None
        assert overlay is not None
        assert theme is not None and theme.property("refraStyle") is True

        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=1.0,
            motion_enabled=True,
        )
        home_buttons = []
        for index in range(7):
            visible = [
                item
                for item in _find_quick_items(
                    window,
                    f"refraDarkNavigationButton{index}",
                )
                if item.isVisible()
            ]
            assert len(visible) == 1, (index, len(visible))
            _assert_item_center_inside_window_viewport(window, visible[0])
            home_buttons.append(visible[0])
        home_subtitle = home_buttons[0].findChild(QQuickItem, "navigationSubtitleLabel")
        assert home_subtitle is not None and home_subtitle.isVisible()
        assert home_subtitle.property("text") == "总览"
        assert home_subtitle.property("opacity") == pytest.approx(1.0)
        home_start = _navigation_motion_rect(motion)
        hero_button = home_buttons[2]
        assert len(_find_quick_items(window, "refraDarkNavigationButton2")) == 1
        click_point = hero_button.mapToScene(
            QPointF(hero_button.width() / 2, hero_button.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=click_point)
        app.processEvents()
        assert controller.currentPage == "OCR"
        first_midpoint = _wait_for_navigation_motion_progress(
            window,
            motion,
            app,
            expected_presentation=0.0,
            start=home_start,
        )
        assert _max_geometry_delta(home_start, first_midpoint) > 1
        assert _max_geometry_delta(
            first_midpoint,
            _navigation_motion_rect(motion, target=True),
        ) > 1
        _wait_for_navigation_subtitle_fade(window, motion, home_subtitle, app)
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=0.0,
            motion_enabled=True,
        )
        rail_buttons = []
        for index in range(7):
            visible = [
                item
                for item in _find_quick_items(window, f"navigationButton{index}")
                if item.isVisible()
            ]
            assert len(visible) == 1, (index, len(visible))
            _assert_item_center_inside_window_viewport(window, visible[0])
            rail_buttons.append(visible[0])
        rail_subtitle = rail_buttons[0].findChild(QQuickItem, "navigationSubtitleLabel")
        assert rail_subtitle is not None and rail_subtitle.isVisible()
        assert rail_subtitle.property("text") == "总览"
        assert rail_subtitle.property("opacity") == pytest.approx(1.0)

        rail_start = _navigation_motion_rect(motion)
        rail_button = rail_buttons[0]
        assert len(_find_quick_items(window, "navigationButton0")) == 1
        click_point = rail_button.mapToScene(
            QPointF(rail_button.width() / 2, rail_button.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=click_point)
        app.processEvents()
        assert controller.currentPage == "HOME"
        rail_to_home_midpoint = _wait_for_navigation_motion_progress(
            window,
            motion,
            app,
            expected_presentation=1.0,
            start=rail_start,
        )
        assert _max_geometry_delta(rail_start, rail_to_home_midpoint) > 1
        assert _max_geometry_delta(
            rail_to_home_midpoint,
            _navigation_motion_rect(motion, target=True),
        ) > 1
        _wait_for_navigation_subtitle_fade(window, motion, rail_subtitle, app)
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=1.0,
            motion_enabled=True,
        )
        assert home_subtitle.property("opacity") == pytest.approx(1.0)

        reversal_start = _navigation_motion_rect(motion)
        next_hero_button = home_buttons[1]
        click_point = next_hero_button.mapToScene(
            QPointF(next_hero_button.width() / 2, next_hero_button.height() / 2),
        ).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=click_point)
        app.processEvents()
        assert controller.currentPage == "CAPTURE"
        _wait_for_navigation_motion_progress(
            window,
            motion,
            app,
            expected_presentation=0.0,
            start=reversal_start,
        )
        reversal_start = _navigation_motion_rect(motion)
        controller.setPage("HOME")
        app.processEvents()
        assert controller.currentPage == "HOME"
        reverse_midpoint = _wait_for_navigation_motion_progress(
            window,
            motion,
            app,
            expected_presentation=1.0,
            start=reversal_start,
            toward_latest_target=True,
        )
        assert _max_geometry_delta(reverse_midpoint, reversal_start) > 1
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=1.0,
            motion_enabled=True,
        )

        window.resize(1100, 760)
        app.processEvents()
        assert window.property("navigationResizeActive") is True
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=1.0,
            motion_enabled=True,
        )

        window.hide()
        app.processEvents()
        assert window.isVisible() is False
        controller.setPage("OVERLAY")
        app.processEvents()
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=0.0,
            motion_enabled=False,
        )
        host.show()
        app.processEvents()
        assert window.isVisible() is True
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=0.0,
            motion_enabled=True,
        )

        controller.setReducedMotion(True)
        controller.setPage("HOME")
        app.processEvents()
        assert window.property("navigationMotionEnabled") is False
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=1.0,
            motion_enabled=False,
        )
        controller.setPage("SETTINGS")
        app.processEvents()
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=0.0,
            motion_enabled=False,
        )

        controller.setSkin(SKIN_DOHNA)
        app.processEvents()
        dohna_theme = _theme_for_skin(window, SKIN_DOHNA)
        assert dohna_theme is not None
        assert dohna_theme.property("refraStyle") is False
        assert overlay.property("visible") is False
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=0.0,
            motion_enabled=False,
        )
        visible_dohna_buttons = [
            item
            for item in _find_quick_items(window, "navigationButton0")
            if item.isVisible()
        ]
        assert len(visible_dohna_buttons) == 1

        controller.setSkin(SKIN_PRISM)
        app.processEvents()
        prism_theme = _theme_for_skin(window, SKIN_PRISM)
        assert prism_theme is not None
        assert prism_theme.property("refraStyle") is True
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=0.0,
            motion_enabled=False,
        )
        assert overlay.property("visible") is True
        assert window.property("navigationMotionEnabled") is False

        controller.setReducedMotion(False)
        controller.setPage("HOME")
        app.processEvents()
        _wait_for_navigation_motion_settled(
            window,
            motion,
            app,
            expected_presentation=1.0,
            motion_enabled=True,
        )
        _assert_zero_progress_retarget_stops_old_animation(motion, app)
    finally:
        host.shutdown()


@pytest.mark.parametrize("theme_name", ("dark", "light"))
def test_prism_action_motion_preserves_start_and_apply_handlers_on_both_pages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    theme_name: str,
) -> None:
    class RecordingController(WorkbenchController):
        def __init__(self, config_path: Path) -> None:
            super().__init__(config_path, probe_ocr_devices=False)
            self.toggle_calls = 0

        @Slot()
        def toggleLive(self) -> None:  # noqa: N802
            self.toggle_calls += 1

    monkeypatch.setattr(host_module.WindowsGlobalHotkey, "register", lambda *_args: None)
    app = _application()
    config_path = tmp_path / "config.toml"
    _write_config(config_path)
    create_game_profile(
        config_path,
        load_config(config_path),
        "game",
        display_name="测试游戏",
    )
    controller = RecordingController(config_path)
    controller.setSkin(SKIN_PRISM)
    controller.setTheme(theme_name)
    controller.setReducedMotion(False)
    controller.setPage("HOME")
    host = QmlWorkbenchHost(controller, application=app)

    try:
        host.show()
        window = host.window
        assert window is not None
        app.processEvents()
        start_motion = _find_quick_item(window, "prismActionMotion0")
        apply_motion = _find_quick_item(window, "prismActionMotion1")
        assert start_motion is not None and apply_motion is not None
        _wait_for_action_motion_settled(
            window,
            start_motion,
            app,
            motion_enabled=True,
        )
        _wait_for_action_motion_settled(
            window,
            apply_motion,
            app,
            motion_enabled=True,
        )
        _assert_item_inside_window_viewport(
            window,
            _find_quick_item(window, "refraDarkStartButton"),
        )
        _assert_item_inside_window_viewport(
            window,
            _find_quick_item(window, "refraDarkApplyButton"),
        )

        def visible_button(object_name: str) -> QQuickItem:
            matches = [
                item
                for item in _find_quick_items(window, object_name)
                if item.isVisible()
            ]
            assert len(matches) == 1, (object_name, len(matches))
            assert matches[0].isEnabled(), object_name
            return matches[0]

        def click(target: QQuickItem) -> None:
            assert target.isVisible() and target.isEnabled()
            position = target.mapToScene(
                QPointF(target.width() / 2, target.height() / 2),
            ).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
            app.processEvents()

        def wait_for_toggle_calls(expected: int) -> None:
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                app.processEvents()
                if controller.toggle_calls == expected:
                    return
                QTest.qWait(20)
            assert controller.toggle_calls == expected

        home_start_rect = _navigation_motion_rect(start_motion)
        home_apply_rect = _navigation_motion_rect(apply_motion)
        click(visible_button("refraDarkNavigationButton1"))
        assert controller.currentPage == "CAPTURE"
        _wait_for_action_motion_progress(
            window,
            start_motion,
            app,
            start=home_start_rect,
        )
        _wait_for_action_motion_progress(
            window,
            apply_motion,
            app,
            start=home_apply_rect,
        )
        _wait_for_action_motion_settled(
            window,
            start_motion,
            app,
            motion_enabled=True,
        )
        _wait_for_action_motion_settled(
            window,
            apply_motion,
            app,
            motion_enabled=True,
        )

        _assert_item_inside_window_viewport(
            window,
            visible_button("darkStartLiveButton"),
        )
        _assert_item_inside_window_viewport(
            window,
            visible_button("darkSaveAllButton"),
        )
        assert len(_find_quick_items(window, "darkStartLiveButton")) == 1
        assert len(_find_quick_items(window, "darkSaveAllButton")) == 1
        previous_debug = controller.debugEnabled
        controller.setDebugEnabled(not previous_debug)
        assert controller.settingsDirty is True
        click(visible_button("darkSaveAllButton"))
        assert controller.settingsDirty is False
        saved_profile = load_game_profile(
            config_path,
            load_config(config_path),
            "game",
        )
        assert saved_profile.runtime_settings.live.debug_border is not previous_debug

        click(visible_button("darkStartLiveButton"))
        assert window.property("startPreludePending") is True
        wait_for_toggle_calls(1)
        assert controller._live_process is None
        assert window.property("startPreludePending") is False

        rail_start_rect = _navigation_motion_rect(start_motion)
        rail_apply_rect = _navigation_motion_rect(apply_motion)
        click(visible_button("navigationButton0"))
        assert controller.currentPage == "HOME"
        _wait_for_action_motion_progress(
            window,
            start_motion,
            app,
            start=rail_start_rect,
        )
        _wait_for_action_motion_progress(
            window,
            apply_motion,
            app,
            start=rail_apply_rect,
        )
        _wait_for_action_motion_settled(
            window,
            start_motion,
            app,
            motion_enabled=True,
        )
        _wait_for_action_motion_settled(
            window,
            apply_motion,
            app,
            motion_enabled=True,
        )

        _assert_item_inside_window_viewport(
            window,
            visible_button("refraDarkStartButton"),
        )
        _assert_item_inside_window_viewport(
            window,
            visible_button("refraDarkApplyButton"),
        )
        assert len(_find_quick_items(window, "refraDarkStartButton")) == 1
        assert len(_find_quick_items(window, "refraDarkApplyButton")) == 1
        controller.setDebugEnabled(previous_debug)
        assert controller.settingsDirty is True
        click(visible_button("refraDarkApplyButton"))
        assert controller.settingsDirty is False
        saved_profile = load_game_profile(
            config_path,
            load_config(config_path),
            "game",
        )
        assert saved_profile.runtime_settings.live.debug_border is previous_debug

        click(visible_button("refraDarkStartButton"))
        assert window.property("startPreludePending") is True
        wait_for_toggle_calls(2)
        assert controller._live_process is None
        assert window.property("startPreludePending") is False
        _assert_zero_progress_retarget_stops_old_animation(start_motion, app)
        _assert_zero_progress_retarget_stops_old_animation(apply_motion, app)
    finally:
        host.shutdown()
