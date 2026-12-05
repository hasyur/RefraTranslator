import os
import threading
import time
from concurrent.futures import Future, wait
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from game_screen_translator.config import (
    AppConfig,
    LiveConfig,
    OcrConfig,
    TranslationConfig,
)
from game_screen_translator.live import launch
from game_screen_translator.live import runtime as live_runtime
from game_screen_translator.live.models import _SourceLatencyOrigin
from game_screen_translator.live.runtime import LiveController
from game_screen_translator.ocr.types import OcrText
from game_screen_translator.overlay.window import OverlayStyle, TranslationOverlay
from game_screen_translator.profiles import (
    create_game_profile,
    load_game_profile,
    save_profile_custom_prompt,
)
from game_screen_translator.domain import (
    SourceText,
    TranslationBatch,
    TranslationResult,
)
from game_screen_translator.translation.cached import CachedTranslationOutcome
from game_screen_translator.translation.hy_mt import TranslationProtocolError
from game_screen_translator.translation.service import TranslationOutcome
from game_screen_translator.translation.transport import TranslationTransportError


class FakeCapture:
    region = (0, 0, 320, 120)
    output_size = (320, 120)
    active_backend = "fake"

    def __init__(self) -> None:
        self.closed = False
        self.latest_frame_calls = 0
        self.capture_once_calls = 0

    def latest_frame(self):
        self.latest_frame_calls += 1
        return np.zeros((120, 320, 3), dtype=np.uint8)

    def capture_once(self):
        self.capture_once_calls += 1
        return np.zeros((120, 320, 3), dtype=np.uint8)

    def close(self) -> None:
        self.closed = True


class MutableCapture:
    region = (0, 0, 1600, 900)
    output_size = (1600, 900)
    active_backend = "fake"

    def __init__(self, frame: np.ndarray) -> None:
        self.frame = frame
        self.closed = False
        self.latest_frame_calls = 0
        self.capture_once_calls = 0

    def latest_frame(self):
        self.latest_frame_calls += 1
        return self.frame.copy()

    def capture_once(self):
        self.capture_once_calls += 1
        return self.frame.copy()

    def close(self) -> None:
        self.closed = True


class FakeOcr:
    def recognize_frame(self, frame):
        return (
            OcrText("待って。", 0.99, ((10, 20), (200, 20), (200, 60), (10, 60))),
        )


def test_run_live_initializes_cuda_ocr_before_managed_local_model(
    tmp_path: Path,
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    events = []
    config = AppConfig(
        translation=TranslationConfig(
            backend="builtin",
            builtin_model="Hy-MT2-1.8B-Q8_0.gguf",
            base_url="http://external.test/v1",
            model="external-model",
        ),
        live=LiveConfig(debug_border=True),
    )

    class OrderedOcr:
        runtime_description = "gpu:0 test"

        def __init__(self, **_kwargs) -> None:
            events.append("ocr")

    @contextmanager
    def ordered_backend(runtime_config, _config_path):
        events.append("backend-enter")
        yield runtime_config
        events.append("backend-exit")

    def ready(*_args, **kwargs):
        assert kwargs["app"] is app
        assert isinstance(kwargs["ocr"], OrderedOcr)
        assert kwargs["debug_border"] is True
        events.append("runtime")
        return 7

    monkeypatch.setattr(live_runtime, "prefer_game_process_priority", lambda: True)
    monkeypatch.setattr(live_runtime, "PaddleOcrEngine", OrderedOcr)
    monkeypatch.setattr(live_runtime, "managed_translation_backend", ordered_backend)
    monkeypatch.setattr(live_runtime, "_run_live_ready", ready)

    assert live_runtime.run_live(config, tmp_path / "config.toml") == 7
    assert events == ["ocr", "backend-enter", "runtime", "backend-exit"]

    without_profile_debug = replace(config, live=replace(config.live, debug_border=False))
    assert (
        live_runtime.run_live(
            without_profile_debug,
            tmp_path / "config.toml",
            debug_border=True,
        )
        == 7
    )
    assert events == [
        "ocr",
        "backend-enter",
        "runtime",
        "backend-exit",
        "ocr",
        "backend-enter",
        "runtime",
        "backend-exit",
    ]


def test_live_ready_assembles_components_through_runtime_hooks(
    tmp_path: Path,
    monkeypatch,
) -> None:
    assert live_runtime.prefer_game_process_priority is launch.prefer_game_process_priority
    assert live_runtime._overlay_geometry is launch._overlay_geometry

    events = Mock()
    app = events.app
    capture = events.capture
    overlay = events.overlay
    control = events.control
    controller = events.controller
    app.exec.return_value = 7
    screen = object()
    geometry = (10, 20, 320, 120)
    config = AppConfig(
        translation=TranslationConfig(base_url="http://server.test/v1", model="test"),
    )
    config_path = tmp_path / "config.toml"
    ocr = FakeOcr()
    capture_factory = Mock(return_value=capture)
    overlay_factory = Mock(return_value=overlay)
    control_factory = Mock(return_value=control)
    controller_factory = Mock(return_value=controller)
    position = Mock()
    theme = Mock(return_value="light")
    monkeypatch.setattr(live_runtime, "DxcamCapture", capture_factory)
    monkeypatch.setattr(live_runtime, "_overlay_geometry", lambda *_: (screen, geometry))
    monkeypatch.setattr(live_runtime, "TranslationOverlay", overlay_factory)
    monkeypatch.setattr(live_runtime, "_read_live_theme", theme)
    monkeypatch.setattr(live_runtime, "LiveControlWindow", control_factory)
    monkeypatch.setattr(live_runtime, "_position_live_control", position)
    monkeypatch.setattr(live_runtime, "LiveController", controller_factory)

    assert live_runtime._run_live_ready(config, config_path, app=app, ocr=ocr) == 7
    assert capture_factory.call_args.kwargs["target_fps"] == config.live.capture_fps
    assert overlay_factory.call_args.kwargs["geometry"] == geometry
    assert control_factory.call_args.kwargs["theme"] == "light"
    theme.assert_called_once_with(config_path, app)
    position.assert_called_once_with(control, screen)
    assert controller_factory.call_args.kwargs["capture"] is capture
    assert controller_factory.call_args.kwargs["ocr"] is ocr
    assert [event[0] for event in events.mock_calls] == [
        "capture.start",
        "app.aboutToQuit.connect",
        "overlay.show",
        "control.show",
        "controller.start",
        "app.exec",
    ]
    app.aboutToQuit.connect.assert_called_once_with(controller.close)


class FakeEmptyOcr:
    def recognize_frame(self, frame):
        return ()


class FakeFailingOcr:
    def recognize_frame(self, frame):
        raise RuntimeError("temporary OCR failure")


class FakeNoisyOcr:
    def recognize_frame(self, frame):
        return (
            OcrText("设置", 0.99, ((10, 10), (80, 10), (80, 30), (10, 30))),
            OcrText("⚙", 0.99, ((90, 10), (110, 10), (110, 30), (90, 30))),
            OcrText("待って。", 0.99, ((10, 50), (200, 50), (200, 90), (10, 90))),
        )


class FakeSplitVerticalOcr:
    def recognize_frame(self, frame):
        return (
            OcrText("希望", 0.99, ((800, 100), (840, 100), (840, 200), (800, 200))),
            OcrText("はある", 0.99, ((800, 195), (840, 195), (840, 330), (800, 330))),
        )


class ColorBlockOcr:
    _TEXT_BY_VALUE = {
        100: "待って。",
        150: "先へ進め。",
        220: "止まれ。",
    }

    def __init__(self) -> None:
        self.input_shapes: list[tuple[int, ...]] = []

    def recognize_frame(self, frame):
        self.input_shapes.append(tuple(frame.shape))
        observations = []
        for value, text in self._TEXT_BY_VALUE.items():
            ys, xs = np.nonzero(frame[:, :, 0] == value)
            if not len(xs):
                continue
            left, right = int(xs.min()), int(xs.max()) + 1
            top, bottom = int(ys.min()), int(ys.max()) + 1
            observations.append(
                OcrText(
                    text,
                    0.99,
                    ((left, top), (right, top), (right, bottom), (left, bottom)),
                )
            )
        return tuple(observations)


class ScriptedEmptyColorBlockOcr(ColorBlockOcr):
    def __init__(self, *empty_calls: int) -> None:
        super().__init__()
        self.empty_calls = frozenset(empty_calls)
        self.call_count = 0

    def recognize_frame(self, frame):
        self.call_count += 1
        if self.call_count in self.empty_calls:
            self.input_shapes.append(tuple(frame.shape))
            return ()
        return super().recognize_frame(frame)


class FakeOverlay:
    def __init__(self) -> None:
        self.scenes = 0
        self.last_frame = None
        self.last_tracks = ()
        self.roi_debug_snapshots = []
        self.geometries: list[tuple[int, int, int, int]] = []

    def set_scene(self, frame, tracks) -> None:
        self.scenes += 1
        self.last_frame = frame
        self.last_tracks = tuple(tracks)

    def setGeometry(self, x, y, width, height) -> None:  # noqa: N802 - Qt API
        self.geometries.append((x, y, width, height))

    def set_roi_debug_snapshot(self, snapshot) -> None:
        self.roi_debug_snapshots.append(snapshot)


class FakeBrowserOverlay:
    url = "http://127.0.0.1:47831/overlay"

    def __init__(self) -> None:
        self.published: list[tuple[object, ...]] = []
        self.closed = False

    def publish(self, tracks) -> None:
        self.published.append(tuple(tracks))

    def close(self) -> None:
        self.closed = True


class FakeControl:
    def __init__(self) -> None:
        self.status = ""
        self.detail = ""
        self.latency = ""
        self.filter_status = ""
        self.cost_status = ""
        self.coverage_count = 0

    def set_status(self, status, detail="") -> None:
        self.status = status
        self.detail = detail

    def set_latency(self, summary) -> None:
        self.latency = summary

    def set_filter_status(self, summary) -> None:
        self.filter_status = summary

    def set_cost_status(self, summary) -> None:
        self.cost_status = summary

    def set_coverage_count(self, count) -> None:
        self.coverage_count = count


def _ambiguous_atomic_observations() -> tuple[OcrText, ...]:
    return (
        OcrText(
            "静かな夜に僕たちは",
            0.99,
            ((40, 40), (400, 40), (400, 80), (40, 80)),
        ),
        OcrText(
            "古い約束の意味を探し",
            0.99,
            ((40, 86), (400, 86), (400, 126), (40, 126)),
        ),
        OcrText(
            "歩き続けていた。",
            0.99,
            ((40, 132), (360, 132), (360, 172), (40, 172)),
        ),
    )


def test_debug_tick_preserves_ocr_result_and_overlay_state() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=99),
    )
    capture = FakeCapture()
    overlay = FakeOverlay()
    controller = LiveController(
        config,
        capture=capture,
        ocr=FakeOcr(),
        overlay=overlay,
        control=FakeControl(),
        app=app,
        debug=True,
    )

    controller._tick()
    controller._ocr_future.result(timeout=2)
    controller._tick()

    assert controller._ocr_scan_count == 1
    assert overlay.scenes == 2
    controller.close()
    assert capture.closed


def test_capture_stall_reports_recovery_and_forces_fresh_scan(
    monkeypatch,
    capsys,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(change_poll_fps=15, stable_observations=99),
    )

    class StallingCapture:
        region = (0, 0, 320, 120)
        output_size = (320, 120)
        active_backend = "dxgi"

        def __init__(self) -> None:
            self.frames = [
                None,
                None,
                np.zeros((120, 320, 3), dtype=np.uint8),
            ]
            self.closed = False

        def latest_frame(self):
            return self.frames.pop(0) if self.frames else None

        def close(self) -> None:
            self.closed = True

    capture = StallingCapture()
    control = FakeControl()
    controller = LiveController(
        config,
        capture=capture,  # type: ignore[arg-type]
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=control,
        app=app,
    )
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    clock[0] = 11.01
    controller._tick()

    assert control.status == "屏幕采集恢复中"
    assert "界面和已完成的翻译不会被阻塞" in control.detail

    clock[0] = 11.1
    controller._tick()

    assert control.status == "实时翻译运行中"
    assert "屏幕采集已恢复" in control.detail
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    assert "屏幕采集已恢复" in capsys.readouterr().out
    controller.close()
    assert capture.closed


def test_capture_geometry_clears_scene_drops_old_translation_and_rescans(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
            max_concurrency=1,
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0),
    )

    class GeometryCapture:
        output_size = (2560, 1440)
        region = (0, 0, 2560, 1440)
        active_backend = "fake"
        geometry_generation = 0

        def __init__(self) -> None:
            self.frame = np.zeros((1440, 2560, 3), dtype=np.uint8)
            self.closed = False

        def resize(self, width: int, height: int) -> None:
            self.output_size = (width, height)
            self.region = (
                (100, 80, 1100, 900)
                if (width, height) == (1280, 1024)
                else (200, 120, 2200, 1300)
            )
            self.frame = np.zeros((height, width, 3), dtype=np.uint8)
            self.geometry_generation += 1

        def latest_frame(self):
            return self.frame.copy()

        def close(self) -> None:
            self.closed = True

    class RecordingOcr:
        def __init__(self) -> None:
            self.input_shapes: list[tuple[int, ...]] = []

        def recognize_frame(self, frame):
            self.input_shapes.append(tuple(frame.shape))
            return ()

    capture = GeometryCapture()
    ocr = RecordingOcr()
    overlay = FakeOverlay()
    browser_overlay = FakeBrowserOverlay()
    controller = LiveController(
        config,
        capture=capture,  # type: ignore[arg-type]
        ocr=ocr,  # type: ignore[arg-type]
        overlay=overlay,  # type: ignore[arg-type]
        control=FakeControl(),
        app=app,
        browser_overlay=browser_overlay,  # type: ignore[arg-type]
    )
    release = threading.Event()
    started = threading.Event()

    def translate(batch, context):
        del context
        started.set()
        release.wait(timeout=5)
        return _successful_worker_result(batch)

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    old_update = controller._tracker.observe(
        (
            OcrText(
                "旧场景。",
                0.99,
                ((10, 10), (180, 10), (180, 40), (10, 40)),
            ),
        ),
        now=1.0,
    )
    controller._submit_translations(old_update.stable_sources)
    old_future = next(iter(controller._translation_futures))
    assert started.wait(timeout=2)
    controller._publish_scene(capture.frame, controller._tracker.visible_tracks)
    assert overlay.last_tracks

    try:
        capture.resize(1280, 1024)
        controller._completion_timer.timeout.emit()

        assert controller._session_epoch == 1
        assert controller._tracker.visible_tracks == ()
        assert overlay.last_tracks == ()
        assert browser_overlay.published[-1] == ()

        release.set()
        old_future.result(timeout=2)
        controller._collect_translations()
        assert controller._translation_futures == {}
        assert controller._tracker.visible_tracks == ()

        first_resize_geometry_calls = len(overlay.geometries)
        controller._tick()
        assert len(overlay.geometries) == first_resize_geometry_calls + 1
        assert controller._ocr_future is not None
        controller._ocr_future.result(timeout=2)
        controller._collect_completed_work()
        assert ocr.input_shapes == [(1024, 1280, 3)]
        assert overlay.last_tracks == ()

        capture.resize(2560, 1440)
        controller._completion_timer.timeout.emit()
        assert overlay.last_tracks == ()
        second_resize_geometry_calls = len(overlay.geometries)
        controller._tick()
        assert len(overlay.geometries) == second_resize_geometry_calls + 1
        assert overlay.geometries[-1] != overlay.geometries[-2]
        assert controller._ocr_future is not None
        controller._ocr_future.result(timeout=2)
        controller._collect_completed_work()
        assert ocr.input_shapes == [
            (1024, 1280, 3),
            (1440, 2560, 3),
        ]
        assert overlay.last_tracks == ()
    finally:
        release.set()
        controller.close()
        assert capture.closed


def test_same_size_pixel_change_does_not_reset_capture_scene() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=99, stable_ms=0),
    )
    capture = MutableCapture(np.zeros((900, 1600, 3), dtype=np.uint8))
    controller = LiveController(
        config,
        capture=capture,
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )

    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    controller._collect_completed_work()
    epoch = controller._session_epoch

    capture.frame = np.full_like(capture.frame, 80)
    controller._tick()

    assert controller._session_epoch == epoch
    controller.close()


def test_live_controller_publishes_and_closes_browser_overlay() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        )
    )
    frame = np.zeros((900, 1600, 3), dtype=np.uint8)
    capture = MutableCapture(frame)
    overlay = FakeOverlay()
    browser_overlay = FakeBrowserOverlay()
    control = FakeControl()
    controller = LiveController(
        config,
        capture=capture,
        ocr=FakeOcr(),
        overlay=overlay,
        control=control,
        app=app,
        browser_overlay=browser_overlay,  # type: ignore[arg-type]
    )

    controller.start()
    controller._publish_scene(frame, ())

    assert browser_overlay.url in control.detail
    assert overlay.scenes == 1
    assert browser_overlay.published == [()]
    controller.close()
    assert browser_overlay.closed
    assert capture.closed


def test_live_controller_uses_configured_translation_concurrency() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
            max_concurrency=6,
        )
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )

    assert controller._translation_executor._max_workers == 6
    controller.close()


def test_live_controller_collects_completed_work_on_independent_timer(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(change_poll_fps=5),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    stages = Mock()
    monkeypatch.setattr(controller, "_collect_ocr", stages.ocr)
    monkeypatch.setattr(controller, "_collect_layout_arbitrations", stages.layout)
    monkeypatch.setattr(controller, "_collect_translations", stages.translation)
    monkeypatch.setattr(controller, "_dispatch_translation_work", stages.dispatch)
    monkeypatch.setattr(controller, "_queue_untranslated_visible_sources", stages.refill)

    assert controller._timer.interval() == 200
    assert controller._completion_timer.interval() == 25

    controller._completion_timer.timeout.emit()

    assert [(entry[0], entry.kwargs) for entry in stages.mock_calls] == [
        ("ocr", {"advance_processing": False}),
        ("layout", {"advance_processing": False}),
        ("translation", {"advance_processing": False}),
        ("dispatch", {}),
        ("refill", {"dispatch": False}),
        ("dispatch", {}),
    ]
    controller.close()


@pytest.mark.parametrize("retry_translation", [False, True])
def test_worker_completions_publish_without_change_tick(monkeypatch, retry_translation) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
    )
    capture = FakeCapture()
    overlay = FakeOverlay()
    controller = LiveController(
        config,
        capture=capture,
        ocr=FakeOcr(),
        overlay=overlay,
        control=FakeControl(),
        app=app,
    )
    qt_thread = threading.get_ident()
    publication_threads = []
    translation_threads = []
    loop = QEventLoop()
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)

    def set_scene(frame, tracks):
        FakeOverlay.set_scene(overlay, frame, tracks)
        if any(track.display_translation for track in tracks):
            publication_threads.append(threading.get_ident())
            loop.quit()

    def translate(batch, _context):
        translation_threads.append(threading.get_ident())
        if retry_translation and len(translation_threads) == 1:
            raise TranslationTransportError("HTTP 503")
        return _successful_worker_result(batch)

    monkeypatch.setattr(overlay, "set_scene", set_scene)
    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    monkeypatch.setattr(live_runtime, "_TRANSLATION_RETRY_BASE_SECONDS", 0.05)

    try:
        frame = capture.latest_frame()
        controller._latest_frame = frame
        controller._submit_ocr(frame)
        controller._ocr_future.result(timeout=2)
        assert controller._ocr_scan_count == 0
        assert not controller._completion_timer.isActive()

        timeout.start(2000)
        loop.exec()

        assert timeout.isActive(), "the worker pipeline timed out before publishing"
        assert controller._ocr_future is None
        assert controller._ocr_scan_count == 1
        assert [track.text for track in overlay.last_tracks] == ["待って。"]
        assert len(translation_threads) == 1 + retry_translation
        assert all(thread != qt_thread for thread in translation_threads)
        assert publication_threads == [qt_thread]
        assert capture.latest_frame_calls == 1
        assert not controller._completion_timer.isActive()
    finally:
        timeout.stop()
        controller.close()


def test_stale_retry_releases_buffered_translation_without_capture_tick(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    capture = FakeCapture()
    overlay = FakeOverlay()
    control = FakeControl()
    controller = LiveController(
        AppConfig(
            translation=TranslationConfig(
                base_url="http://server.test/v1", model="test", max_concurrency=2
            ),
            live=LiveConfig(change_poll_fps=1, max_batch_size=1, clear_after_ms=0),
        ),
        capture=capture,
        ocr=FakeOcr(),
        overlay=overlay,
        control=control,
        app=app,
    )
    earlier = OcrText("待って。", 0.99, ((10, 10), (150, 10), (150, 40), (10, 40)))
    later = OcrText("急げ。", 0.99, ((10, 60), (150, 60), (150, 90), (10, 90)))
    requests = []
    loop = QEventLoop()
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)

    def translate(batch, _context):
        text = batch.items[0].text
        requests.append(text)
        if text == earlier.text:
            raise TranslationTransportError("HTTP 503")
        return _successful_worker_result(batch)

    def set_status(status, detail=""):
        FakeControl.set_status(control, status, detail)
        if status == "翻译请求失败，正在自动重试":
            loop.quit()

    def set_scene(frame, tracks):
        FakeOverlay.set_scene(overlay, frame, tracks)
        if any(track.display_translation for track in tracks):
            loop.quit()

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    monkeypatch.setattr(control, "set_status", set_status)
    monkeypatch.setattr(overlay, "set_scene", set_scene)
    monkeypatch.setattr(live_runtime, "_TRANSLATION_RETRY_BASE_SECONDS", 0.1)

    try:
        controller._latest_frame = capture.latest_frame()
        initial = controller._tracker.observe((earlier, later), now=1.0)
        controller._submit_translations(initial.stable_sources)
        futures = set(controller._translation_futures)
        assert len(futures) == 2
        assert wait(futures, timeout=2).done == futures

        timeout.start(2000)
        loop.exec()

        assert len(controller._translation_retries) == 1
        assert len(controller._completed_translations) == 1
        assert controller._next_publishable_translation_key() is None
        assert controller._completion_timer.isActive()
        assert overlay.last_tracks == ()

        # The earlier subtitle disappears before its retry is due.
        controller._tracker.observe((later,), now=1.05)
        timeout.start(2000)
        loop.exec()

        assert controller._translation_retries == []
        assert controller._translation_futures == {}
        published = [(track.text, track.display_translation) for track in overlay.last_tracks]
        assert published == [(later.text, f"译文：{later.text}")]
        assert sorted(requests) == sorted((earlier.text, later.text))
        assert capture.latest_frame_calls == 1
        assert not controller._timer.isActive()
        assert not controller._completion_timer.isActive()
    finally:
        timeout.stop()
        controller.close()


@pytest.mark.parametrize(
    ("clear_after_ms", "recovers"), [(0, False), (80, False), (250, True)]
)
def test_missing_subtitle_clears_at_grace_deadline_without_capture_tick(
    monkeypatch, clear_after_ms, recovers
) -> None:
    app = QApplication.instance() or QApplication([])
    capture = FakeCapture()
    overlay = FakeOverlay()
    browser_overlay = FakeBrowserOverlay()
    ocr = FakeOcr()
    controller = LiveController(
        AppConfig(
            translation=TranslationConfig(base_url="http://server.test/v1", model="test"),
            live=LiveConfig(
                stable_observations=99,
                dynamic_roi_enabled=False,
                change_poll_fps=1,
                clear_after_ms=clear_after_ms,
            ),
        ),
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=FakeControl(),
        app=app,
        browser_overlay=browser_overlay,
    )
    frame = capture.latest_frame()
    observations = ocr.recognize_frame(frame)
    loop = QEventLoop()
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(loop.quit)

    def set_scene(frame, tracks):
        FakeOverlay.set_scene(overlay, frame, tracks)
        if not tracks:
            loop.quit()

    def apply_scan(result):
        monkeypatch.setattr(ocr, "recognize_frame", lambda _frame: result)
        controller._submit_ocr(frame)
        controller._ocr_future.result(timeout=2)
        controller._collect_completed_work()

    try:
        controller._latest_frame = frame
        apply_scan(observations)
        (original,) = controller._tracker.visible_tracks
        controller._tracker.apply_translations(
            (TranslationResult(original.source(controller._tracker.zone_id), "译文"),)
        )
        controller._publish_scene(frame, controller._tracker.visible_tracks)
        monkeypatch.setattr(overlay, "set_scene", set_scene)

        apply_scan(())
        if clear_after_ms:
            (missing,) = controller._tracker.visible_tracks
            assert missing.missing_since is not None
            assert overlay.last_tracks[0].display_translation == "译文"
            if recovers:
                apply_scan(observations)
                assert controller._tracker.visible_tracks[0].missing_since is None
                assert not controller._track_expiry_timer.isActive()
            watchdog.start(clear_after_ms + 50 if recovers else 1000)
            loop.exec()
            if not recovers:
                assert watchdog.isActive(), "the overlay waited for another capture tick"
                assert time.monotonic() - missing.missing_since >= clear_after_ms / 1000

        if recovers:
            (restored,) = overlay.last_tracks
            assert restored.track_id == original.track_id
            assert restored.display_translation == "译文"
        else:
            assert overlay.last_tracks == ()
        assert browser_overlay.published[-1] == overlay.last_tracks
        assert capture.latest_frame_calls == 1
        assert not controller._timer.isActive()
    finally:
        watchdog.stop()
        controller.close()


@pytest.mark.parametrize("reset_attempt", [False, True])
def test_subtitle_tolerance_uses_missing_deadline_without_new_frames(monkeypatch, reset_attempt) -> None:
    app = QApplication.instance() or QApplication([])
    capture = FakeCapture()
    overlay = FakeOverlay()
    ocr = FakeOcr()
    controller = LiveController(
        AppConfig(
            translation=TranslationConfig(base_url="http://server.test/v1", model="test"),
            ocr=OcrConfig(text_merge_enabled=False, translate_latin=True),
            live=LiveConfig(
                stable_observations=99, dynamic_roi_enabled=False,
                clear_after_ms=220, subtitle_recheck_percent=12,
            ),
        ),
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=FakeControl(),
        app=app,
    )
    frame = capture.latest_frame()
    polygon = ((10, 20), (300, 20), (300, 60), (10, 60))
    original = "The store closes at 15 hours today."
    first_change = "The store closes at 16 hours today."
    second_change = "The store closes at 17 hours today."
    loop = QEventLoop()
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(loop.quit)
    second_scan = QTimer()
    second_scan.setSingleShot(True)
    hidden_at = []
    repeated = []

    def set_scene(frame, tracks):
        FakeOverlay.set_scene(overlay, frame, tracks)
        if not any(track.display_translation for track in tracks):
            hidden_at.append(time.monotonic())
            loop.quit()

    def apply_scan(text):
        observation = OcrText(text, 0.99, polygon)
        monkeypatch.setattr(ocr, "recognize_frame", lambda _frame: (observation,))
        controller._submit_ocr(frame)
        controller._ocr_future.result(timeout=2)
        controller._collect_ocr(advance_processing=False)

    def change_reading_again():
        apply_scan(second_change)
        (track,) = controller._tracker.visible_tracks
        repeated.append((track.missing_since, track.last_seen, track.display_translation))

    try:
        if reset_attempt:
            controller._reset_processing_attempt()
        controller._latest_frame = frame
        apply_scan(original)
        (track,) = controller._tracker.visible_tracks
        source = track.source(controller._tracker.zone_id)
        controller._tracker.apply_translations((TranslationResult(source, "已有译文"),))
        controller._publish_scene(frame, controller._tracker.visible_tracks)

        apply_scan(first_change)
        (held,) = controller._tracker.visible_tracks
        (raw_line,) = controller._ocr_line_tracker.visible_tracks
        assert raw_line.text == first_change
        assert raw_line.revision == 2
        assert held.source(controller._tracker.zone_id) == source
        assert held.display_translation == "已有译文"
        assert held.last_seen == track.last_seen
        assert held.missing_since is not None
        assert controller._track_expiry_timer.isActive()

        monkeypatch.setattr(overlay, "set_scene", set_scene)
        second_scan.timeout.connect(change_reading_again)
        second_scan.start(75)
        watchdog.start(1500)
        loop.exec()

        assert repeated == [(held.missing_since, held.last_seen, "已有译文")]
        assert watchdog.isActive(), "translation waited for another capture or OCR result"
        deadline = held.missing_since + 0.22
        assert deadline <= hidden_at[0] < deadline + 0.25
        assert overlay.last_tracks == ()
        assert not controller._tracker.has_pending_revisions
        assert capture.latest_frame_calls == 1
        assert not controller._timer.isActive()
    finally:
        second_scan.stop()
        watchdog.stop()
        controller.close()


@pytest.mark.parametrize("ocr_factory", [FakeOcr, FakeFailingOcr])
def test_capture_reset_drains_previous_epoch_ocr_without_updating_pipeline(
    ocr_factory,
) -> None:
    app = QApplication.instance() or QApplication([])
    capture = FakeCapture()
    control = FakeControl()
    controller = LiveController(
        AppConfig(
            translation=TranslationConfig(base_url="http://server.test/v1", model="test"),
            live=LiveConfig(dynamic_roi_enabled=True),
        ),
        capture=capture,
        ocr=ocr_factory(),
        overlay=FakeOverlay(),
        control=control,
        app=app,
    )

    try:
        controller._submit_ocr(capture.latest_frame())
        future = controller._ocr_future
        assert future is not None
        assert wait((future,), timeout=2).done == {future}

        capture.region = (0, 0, 300, 120)
        controller._completion_timer.timeout.emit()

        assert controller._ocr_future is None
        assert controller._active_ocr_frame is None
        assert controller._ocr_scan_count == 0
        assert controller._next_ocr_allowed == 0
        assert controller._tracker.visible_tracks == ()
        assert not controller._roi_scheduler.primed
        assert control.status == ""
        assert control.cost_status == ""
    finally:
        controller.close()


def test_live_controller_only_runs_capture_timer_while_idle() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        )
    )
    controller = LiveController(
        config,
        capture=MutableCapture(np.zeros((900, 1600, 3), dtype=np.uint8)),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )

    controller.start()

    assert controller._timer.isActive()
    assert not controller._completion_timer.isActive()

    controller.close()

    assert not controller._timer.isActive()
    assert not controller._completion_timer.isActive()


def test_ocr_filter_rejects_noise_before_tracking_and_translation() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=99),
    )
    control = FakeControl()
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeNoisyOcr(),
        overlay=FakeOverlay(),
        control=control,
        app=app,
    )

    controller._tick()
    controller._ocr_future.result(timeout=2)
    controller._tick()

    assert [track.text for track in controller._tracker.visible_tracks] == ["待って。"]
    assert controller._translation_futures == {}
    assert controller._ocr_text_count == 3
    assert controller._filtered_text_count == 2
    assert "本轮检测 3 框" in control.filter_status
    assert "保留 1 条，过滤 2 条" in control.filter_status
    controller.close()


def test_layout_fragments_merge_before_language_filtering() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=99),
    )
    control = FakeControl()
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeSplitVerticalOcr(),
        overlay=FakeOverlay(),
        control=control,
        app=app,
    )

    result = controller._run_ocr(np.zeros((400, 900, 3), dtype=np.uint8), 1.0)
    controller._ocr_line_tracker.observe(result.observations, now=1.0)
    layout = controller._build_translation_layout(controller._active_ocr_lines())

    assert [item.text for item in result.observations] == ["希望", "はある"]
    assert [item.text for item in layout.observations] == ["希望はある"]
    assert layout.candidate_count == 1
    assert layout.rejected == ()
    controller.close()


def test_layout_fragments_remain_separate_when_text_merge_is_disabled() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        ocr=OcrConfig(text_filter_enabled=False, text_merge_enabled=False),
        live=LiveConfig(stable_observations=99),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeSplitVerticalOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )

    result = controller._run_ocr(np.zeros((400, 900, 3), dtype=np.uint8), 1.0)
    controller._ocr_line_tracker.observe(result.observations, now=1.0)
    layout = controller._build_translation_layout(controller._active_ocr_lines())

    assert [item.text for item in result.observations] == ["希望", "はある"]
    assert [item.text for item in layout.observations] == ["希望", "はある"]
    assert layout.candidate_count == 2
    assert layout.rejected == ()
    controller.close()


def test_ambiguous_layout_uses_shared_llm_slot_before_translation(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
            max_concurrency=1,
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(
        controller,
        "_arbitrate_layout_blocking",
        lambda request: ((0, 1, 2),),
    )
    monkeypatch.setattr(
        controller,
        "_translate_blocking_timed",
        lambda batch, context: _successful_worker_result(batch),
    )
    controller._ocr_line_tracker.observe(_ambiguous_atomic_observations(), now=1.0)
    layout = controller._build_translation_layout(controller._active_ocr_lines())

    assert layout.arbitration_pending_count == 1
    assert layout.arbitration_pending_member_ids
    controller._observe_translation_layout(
        layout,
        1.0,
        default_origin=live_runtime._SourceLatencyOrigin(1.0, 1.0),
    )

    assert len(controller._layout_arbitration_futures) == 1
    assert controller._translation_futures == {}
    next(iter(controller._layout_arbitration_futures)).result(timeout=2)

    controller._collect_layout_arbitrations()

    assert [track.text for track in controller._tracker.visible_tracks] == [
        "静かな夜に僕たちは\n古い約束の意味を探し\n歩き続けていた。"
    ]
    assert controller._layout_arbitration_change_count == 1
    assert controller._layout_arbitration_blocked_member_ids == set()
    assert len(controller._translation_futures) == 1
    next(iter(controller._translation_futures)).result(timeout=2)
    controller._collect_translations()
    assert controller._tracker.visible_tracks[0].translated_text is not None
    controller.close()


def test_layout_arbitration_failure_caches_rule_fallback(
    monkeypatch,
    capsys,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
            max_concurrency=1,
        ),
        live=LiveConfig(stable_observations=1),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )

    def fail(_request):
        raise RuntimeError("classifier unavailable")

    monkeypatch.setattr(controller, "_arbitrate_layout_blocking", fail)
    monkeypatch.setattr(
        controller,
        "_translate_blocking_timed",
        lambda batch, context: _successful_worker_result(batch),
    )
    controller._ocr_line_tracker.observe(_ambiguous_atomic_observations(), now=1.0)
    layout = controller._build_translation_layout(controller._active_ocr_lines())
    controller._observe_translation_layout(
        layout,
        1.0,
        default_origin=live_runtime._SourceLatencyOrigin(1.0, 1.0),
    )
    submission = next(iter(controller._layout_arbitration_futures.values()))
    next(iter(controller._layout_arbitration_futures)).exception(timeout=2)

    controller._collect_layout_arbitrations()

    assert controller._layout_arbitration_cache[submission.request.key] == (
        (0,),
        (1, 2),
    )
    assert controller._layout_arbitration_fallback_count == 1
    assert controller._layout_arbitration_blocked_member_ids == set()
    assert len(controller._translation_futures) == 1
    assert "版面仲裁失败，沿用规则结果" in capsys.readouterr().err
    controller.close()


def test_stale_layout_arbitration_result_is_discarded(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
            max_concurrency=1,
        ),
        live=LiveConfig(stable_observations=99),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    started = threading.Event()
    release = threading.Event()

    def arbitrate(_request):
        started.set()
        release.wait(timeout=5)
        return ((0, 1, 2),)

    monkeypatch.setattr(controller, "_arbitrate_layout_blocking", arbitrate)
    controller._ocr_line_tracker.observe(_ambiguous_atomic_observations(), now=1.0)
    controller._build_translation_layout(controller._active_ocr_lines())
    controller._dispatch_translation_work()
    future = next(iter(controller._layout_arbitration_futures))
    old_key = next(iter(controller._layout_arbitration_futures.values())).request.key

    try:
        assert started.wait(timeout=2)
        controller._ocr_line_tracker.observe(
            (
                OcrText(
                    "一つ目の文章。",
                    0.99,
                    ((40, 40), (400, 40), (400, 80), (40, 80)),
                ),
                OcrText(
                    "二つ目の文章。",
                    0.99,
                    ((40, 86), (400, 86), (400, 126), (40, 126)),
                ),
                OcrText(
                    "三つ目の文章。",
                    0.99,
                    ((40, 132), (360, 132), (360, 172), (40, 172)),
                ),
            ),
            now=2.0,
        )
        controller._build_translation_layout(controller._active_ocr_lines())
        assert controller._active_layout_arbitration_keys == set()
        release.set()
        future.result(timeout=2)

        controller._collect_layout_arbitrations()

        assert old_key not in controller._layout_arbitration_cache
        assert controller._layout_arbitration_stale_count == 1
    finally:
        release.set()
        controller.close()


def test_layout_arbitration_worker_uses_deterministic_short_request(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
            temperature=0.8,
            top_p=0.6,
            max_output_tokens=2048,
        )
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    seen_configs = []

    class FakeTransport:
        def __init__(self, transport_config):
            seen_configs.append(transport_config)

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def complete(self, prompt):
            assert "allowed_joins" in prompt
            return '{"groups":[[1,2,3]]}'

    monkeypatch.setattr(live_runtime, "OpenAICompatibleTransport", FakeTransport)
    controller._ocr_line_tracker.observe(_ambiguous_atomic_observations(), now=1.0)
    controller._build_translation_layout(controller._active_ocr_lines())
    request = controller._pending_layout_arbitrations[0].request

    result = controller._arbitrate_layout_blocking(request)

    assert result == ((0, 1, 2),)
    assert seen_configs[0].model == config.translation.model
    assert seen_configs[0].base_url == config.translation.base_url
    assert seen_configs[0].temperature == 0
    assert seen_configs[0].top_p == 1
    assert seen_configs[0].max_output_tokens == 256
    controller.close()


def test_layout_arbitration_can_be_disabled_without_disabling_rule_merge() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        ocr=OcrConfig(text_merge_llm_arbitration_enabled=False),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    controller._ocr_line_tracker.observe(_ambiguous_atomic_observations(), now=1.0)

    layout = controller._build_translation_layout(controller._active_ocr_lines())

    assert [item.text for item in layout.observations] == [
        "静かな夜に僕たちは",
        "古い約束の意味を探し\n歩き続けていた。",
    ]
    assert layout.arbitration_pending_count == 0
    assert controller._pending_layout_arbitrations == []
    controller.close()


def test_live_v2_keeps_atomic_lines_below_one_translation_group() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=99),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeSplitVerticalOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )

    controller._tick()
    controller._ocr_future.result(timeout=2)
    controller._tick()

    line_tracks = controller._active_ocr_lines()
    assert [track.text for track in line_tracks] == ["希望", "はある"]
    assert [track.text for track in controller._tracker.visible_tracks] == ["希望はある"]
    assert controller._tracker.visible_tracks[0].source_track_ids == tuple(
        track.track_id for track in line_tracks
    )
    controller.close()


def test_native_subtitle_resize_requires_fresh_ocr_from_the_group_members(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    frame = np.full((320, 320, 3), 85, dtype=np.uint8)
    overlay = TranslationOverlay(geometry=(0, 0, 320, 320), style=OverlayStyle())
    browser = FakeBrowserOverlay()
    controller = LiveController(
        AppConfig(
            translation=TranslationConfig(base_url="http://server.test/v1", model="fixture"),
            live=LiveConfig(stable_observations=99, clear_after_ms=2000),
            ocr=OcrConfig(text_filter_enabled=False, text_merge_llm_arbitration_enabled=False),
        ),
        capture=MutableCapture(frame), ocr=FakeEmptyOcr(), overlay=overlay,
        control=FakeControl(), app=app, browser_overlay=browser,
    )
    controller._latest_frame = frame
    atomic = controller._ocr_line_tracker

    def line(text, left, top, right, bottom):
        return OcrText(text, 0.99, ((left, top), (right, top), (right, bottom), (left, bottom)))

    first = line("希望", 30, 30, 70, 130)
    cropped = line("希望", 30, 48, 70, 130)
    second = line("はある", 30, 125, 70, 260)
    unrelated = line("別の字幕", 160, 230, 275, 270)
    full_bounds = (30, 30, 70, 260)
    cropped_bounds = (30, 48, 70, 260)

    def publish_layout(now):
        layout = controller._build_translation_layout(controller._active_ocr_lines())
        controller._observe_translation_layout(
            layout, now, default_origin=_SourceLatencyOrigin(now, now), advance_processing=False,
        )
        controller._publish_scene(frame, controller._tracker.visible_tracks)

    def paint_bounds():
        assert not overlay.grab().isNull()
        return next(track.bounds for track in overlay._tracks if track.text == "希望はある")

    try:
        atomic.observe((first, second), now=1.0)
        publish_layout(1.0)
        [group] = controller._tracker.visible_tracks
        assert len(group.source_track_ids) == 2
        controller._tracker.apply_translations((
            TranslationResult(group.source(controller._tracker.zone_id), "译文"),
        ))
        controller._publish_scene(frame, controller._tracker.visible_tracks)
        assert paint_bounds() == full_bounds

        [first_id, second_id] = group.source_track_ids
        atomic.observe_partial((cropped,), now=1.1, replace_track_ids={first_id})
        publish_layout(1.1)
        assert paint_bounds() == full_bounds

        atomic.observe_partial((unrelated,), now=1.45, replace_track_ids=set())
        publish_layout(1.45)
        assert paint_bounds() == full_bounds

        for now in (1.8, 2.0):
            future = Future()
            future.set_result(None)
            controller._layout_arbitration_futures[future] = SimpleNamespace(
                pipeline_started_at=now - 0.1, first_recognized_at=now - 0.05,
            )
            with monkeypatch.context() as patch:
                patch.setattr(controller, "_accept_layout_arbitration", lambda *_: True)
                patch.setattr(live_runtime.time, "monotonic", lambda: now)
                controller._collect_layout_arbitrations(advance_processing=False)
            assert paint_bounds() == full_bounds

        for now in (2.1, 2.4):
            atomic.observe_partial((cropped,), now=now, replace_track_ids={first_id})
            publish_layout(now)
            assert paint_bounds() == full_bounds

        atomic.observe((cropped, second, unrelated), now=2.6)
        publish_layout(2.6)
        assert paint_bounds() == full_bounds
        atomic.observe_partial((second,), now=2.8, replace_track_ids={second_id})
        publish_layout(2.8)
        assert paint_bounds() == full_bounds

        atomic.observe_partial((cropped,), now=3.0, replace_track_ids={first_id})
        publish_layout(3.0)
        assert paint_bounds() == cropped_bounds
        raw = next(track for track in controller._tracker.visible_tracks if track.text == group.text)
        assert raw.bounds == cropped_bounds and raw.last_seen == 3.0
        assert any(track is raw for track in browser.published[-1])

        lower = line("はある", 30, 125, 70, 272)
        atomic.observe_partial((lower,), now=3.2, replace_track_ids={second_id})
        publish_layout(3.2)
        assert paint_bounds() == (30, 48, 70, 272)
    finally:
        controller.close()
        overlay.close()


def test_live_translation_path_uses_profile_manual_correction(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://127.0.0.1:1/v1",
            model="hy-mt1.5-7b",
        )
    )
    profile = create_game_profile(tmp_path / "config.toml", config, "game")
    profile.cache.set_manual_correction(
        "待て。",
        "等等。",
        source_language=config.ocr.language,
        target_language=config.translation.target_language,
    )
    capture = FakeCapture()
    controller = LiveController(
        config,
        capture=capture,
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
        profile=profile,
    )

    translated = controller._translate_blocking(
        TranslationBatch((SourceText("live", "line", 1, "待て。"),)),
        (),
    )

    assert [item.translated_text for item in translated.outcome.results] == ["等等。"]
    assert translated.origins == ("manual",)
    controller.close()
    assert capture.closed


def test_live_translation_path_includes_profile_custom_prompt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        )
    )
    config_path = tmp_path / "config.toml"
    profile = create_game_profile(config_path, config, "game")
    save_profile_custom_prompt(profile, "这是一款黑色幽默游戏。角色对话偏口语。")
    profile = load_game_profile(config_path, config, "game")
    prompts = []

    class FakeTransport:
        def __init__(self, transport_config):
            self.completion_durations = (0.01,)

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def complete(self, prompt):
            prompts.append(prompt)
            return '<target><sn id="1">等等。</sn></target>'

    monkeypatch.setattr(live_runtime, "OpenAICompatibleTransport", FakeTransport)
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
        profile=profile,
    )

    translated = controller._translate_blocking(
        TranslationBatch((SourceText("live", "line", 1, "待って。"),)),
        (),
    )

    assert [item.translated_text for item in translated.outcome.results] == ["等等。"]
    assert "这是一款黑色幽默游戏" in prompts[0]
    controller.close()


def test_ocr_backlog_waits_for_cooldown_after_completion(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            dynamic_roi_enabled=False,
            stable_observations=99,
            ocr_cooldown_ms=350,
        ),
    )
    capture = FakeCapture()
    ocr = FakeOcr()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [100.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])
    frame = capture.latest_frame()
    controller._submit_ocr(frame)
    controller._pending_ocr_frame = frame
    controller._ocr_future.result(timeout=2)

    controller._collect_ocr()

    assert controller._ocr_scan_count == 1
    assert controller._ocr_future is None
    assert controller._pending_ocr_frame is frame
    assert controller._next_ocr_allowed == 100.35

    clock[0] = 100.1
    controller._tick()
    assert controller._ocr_future is None

    clock[0] = 100.36
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    controller.close()


def test_live_controller_confirms_once_after_scene_settles(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            dynamic_roi_enabled=False,
            settle_rescan_ms=500,
            idle_rescan_ms=0,
        ),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeEmptyOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.1
    controller._tick()
    assert controller._ocr_scan_count == 1
    assert controller._ocr_future is None

    clock[0] = 10.49
    controller._tick()
    assert controller._ocr_future is None

    clock[0] = 10.5
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.6
    controller._tick()
    assert controller._ocr_scan_count == 2
    assert controller._ocr_future is None

    clock[0] = 11.5
    controller._tick()
    assert controller._ocr_future is None
    controller.close()


def test_live_controller_rechecks_an_unchanged_frame_at_idle_interval(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            dynamic_roi_enabled=False,
            settle_rescan_ms=0,
            idle_rescan_ms=2000,
        ),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeEmptyOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [20.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 20.1
    controller._tick()

    clock[0] = 22.09
    controller._tick()
    assert controller._ocr_future is None

    clock[0] = 22.1
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    clock[0] = 22.2
    controller._tick()
    assert controller._ocr_scan_count == 2
    assert controller._ocr_future is None
    controller.close()


def test_failed_ocr_retries_on_idle_interval_without_new_frame_change(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            dynamic_roi_enabled=False,
            settle_rescan_ms=0,
            idle_rescan_ms=2000,
        ),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeFailingOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [30.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.exception(timeout=2)
    clock[0] = 30.1
    controller._tick()
    assert controller._last_ocr_completed == 30.1

    clock[0] = 32.09
    controller._tick()
    assert controller._ocr_future is None

    clock[0] = 32.1
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.exception(timeout=2)
    controller.close()


def _dynamic_roi_frame(*, changed: bool = False) -> np.ndarray:
    frame = np.zeros((900, 1600, 3), dtype=np.uint8)
    frame[200:260, 200:600] = 220 if changed else 100
    frame[700:760, 200:600] = 150
    return frame


def _dynamic_roi_frame_with_background_change() -> np.ndarray:
    frame = _dynamic_roi_frame()
    frame[180:280, 180:620] = 50
    frame[200:260, 200:600] = 100
    return frame


def test_mouse_dwell_mode_has_no_idle_capture_and_static_frame_uses_cache(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            trigger_mode="mouse_dwell",
            mouse_dwell_ms=0,
            dynamic_roi_enabled=True,
            settle_rescan_ms=0,
            idle_rescan_ms=0,
        ),
    )
    capture = MutableCapture(np.zeros((900, 1600, 3), dtype=np.uint8))
    ocr = FakeEmptyOcr()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [30.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller.start()
    try:
        assert controller._timer.interval() == 20
        assert not controller._completion_timer.isActive()
        controller._tick_mouse_dwell((100, 100))
        clock[0] = 30.02
        controller._tick_mouse_dwell((100, 100))
        assert capture.capture_once_calls == 1
        assert capture.latest_frame_calls == 0
        assert controller._ocr_future is not None

        controller._ocr_future.result(timeout=2)
        clock[0] = 30.04
        controller._advance_processing_transaction()
        assert controller._dwell_request is None
        assert not controller._completion_timer.isActive()
        assert controller._ocr_scan_count == 1

        # A 30px move to the same frozen pixels reuses the accepted ROI baseline.
        clock[0] = 30.06
        controller._tick_mouse_dwell((130, 100))
        assert capture.capture_once_calls == 2
        assert controller._dwell_request is None
        assert controller._ocr_scan_count == 1

        clock[0] = 40.0
        controller._tick_mouse_dwell((130, 100))
        assert capture.capture_once_calls == 2
        assert capture.latest_frame_calls == 0
        assert controller._ocr_scan_count == 1
    finally:
        controller.close()


def test_mouse_dwell_changed_frame_dispatches_existing_local_roi_job(monkeypatch):
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            trigger_mode="mouse_dwell",
            mouse_dwell_ms=0,
            dynamic_roi_enabled=True,
            stable_observations=1,
            dynamic_roi_response_target_ms=500,
        ),
    )
    baseline = _dynamic_roi_frame()
    capture = MutableCapture(_dynamic_roi_frame(changed=True))
    controller = LiveController(
        config,
        capture=capture,
        ocr=ColorBlockOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])
    assert controller._roi_scheduler is not None
    controller._ocr_line_tracker.observe(
        ColorBlockOcr().recognize_frame(baseline),
        clock[0],
    )
    controller._roi_scheduler.prime(baseline, clock[0])

    controller._tick_mouse_dwell((100, 100))
    clock[0] = 10.2
    controller._tick_mouse_dwell((100, 100))

    assert capture.capture_once_calls == 1
    assert capture.latest_frame_calls == 0
    assert controller._ocr_future is None
    clock[0] = 10.4
    controller._advance_processing_transaction()
    assert controller._ocr_future is not None
    assert controller._active_roi_plan is not None
    assert not controller._active_roi_plan.fallback_full_frame
    assert controller._active_roi_plan.candidate_region_count == 1
    assert controller._active_roi_plan.regions
    controller.close()


def test_stale_mouse_dwell_result_drains_without_publishing_then_accepts_next_input(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            trigger_mode="mouse_dwell",
            mouse_dwell_ms=0,
            dynamic_roi_enabled=True,
        ),
    )
    capture = FakeCapture()
    overlay = FakeOverlay()
    controller = LiveController(
        config,
        capture=capture,
        ocr=FakeOcr(),
        overlay=overlay,
        control=FakeControl(),
        app=app,
    )
    clock = [50.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller.start()
    try:
        controller._tick_mouse_dwell((100, 100))
        controller._tick_mouse_dwell((100, 100))
        assert capture.capture_once_calls == 1
        assert overlay.scenes == 1
        assert not controller.processing_session.snapshot().terminal
        first_future = controller._ocr_future
        assert first_future is not None

        clock[0] = 50.01
        controller._tick_mouse_dwell((200, 100))
        stale_snapshot = controller.processing_session.snapshot()
        assert stale_snapshot.pending
        assert stale_snapshot.stale
        assert not stale_snapshot.terminal

        first_future.result(timeout=2)
        clock[0] = 50.02
        controller._advance_processing_transaction()
        assert controller._dwell_request is None
        assert overlay.scenes == 1
        assert not controller._tracker.visible_tracks
        assert controller._roi_scheduler is not None
        assert not controller._roi_scheduler.primed

        # A fresh trigger starts from a clean frame/OCR baseline; the old
        # source cannot briefly appear as if it belonged to the new input.
        clock[0] = 50.03
        controller._tick_mouse_dwell((200, 100))
        assert capture.capture_once_calls == 2
        assert controller._dwell_request is not None
        assert controller._ocr_future is not None
        assert overlay.scenes == 2
    finally:
        controller.close()


def test_dynamic_roi_runtime_uses_local_ocr_and_preserves_outside_tracks(
    monkeypatch,
    capsys,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=5,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    ocr = ColorBlockOcr()
    overlay = FakeOverlay()
    control = FakeControl()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=control,
        app=app,
        debug=True,
    )
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.05
    controller._tick()
    assert controller._roi_scheduler is not None
    assert controller._roi_scheduler.primed
    assert controller._roi_scheduler.settle_interval_s == 0.05
    assert controller._roi_scheduler.min_ocr_interval_s == 0.1
    assert controller._roi_scheduler.max_coalesce_s == 0.5
    assert controller._roi_scheduler.response_target_s == 0.5
    assert controller._timer.interval() == 200
    assert [track.text for track in controller._tracker.visible_tracks] == [
        "待って。",
        "先へ進め。",
    ]

    recognize_rois = Mock(wraps=live_runtime.recognize_ocr_rois)
    monkeypatch.setattr(live_runtime, "recognize_ocr_rois", recognize_rois)
    monkeypatch.setattr(live_runtime, "_ROI_INTERNAL_EDGE_MARGIN", 13)
    capture.frame = _dynamic_roi_frame(changed=True)
    clock[0] = 10.2
    controller._tick()
    assert controller._ocr_future is None

    clock[0] = 10.4
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_plan is not None
    assert not controller._active_roi_plan.fallback_full_frame
    assert controller._active_roi_plan.candidate_coverage_fraction > 0.0
    assert controller._active_roi_plan.candidate_region_count == 1
    assert len(overlay.roi_debug_snapshots) == 1
    debug_snapshot = overlay.roi_debug_snapshots[0]
    assert debug_snapshot.job_id == 1
    assert debug_snapshot.change_rois
    assert debug_snapshot.candidate_rois
    assert debug_snapshot.executed_rois == tuple(
        region.roi for region in controller._active_roi_plan.regions
    )
    assert not debug_snapshot.fallback_full_frame
    controller._ocr_future.result(timeout=2)
    recognize_rois.assert_called_once()
    engine, roi_frame, rois = recognize_rois.call_args.args
    assert engine is ocr
    assert roi_frame is controller._active_ocr_frame
    assert rois == debug_snapshot.executed_rois
    assert recognize_rois.call_args.kwargs == {"edge_margin": 13}

    clock[0] = 10.5
    controller._tick()

    assert [track.text for track in controller._tracker.visible_tracks] == [
        "止まれ。",
        "先へ進め。",
    ]
    assert ocr.input_shapes[0] == (900, 1600, 3)
    assert ocr.input_shapes[1][0] < 900
    assert ocr.input_shapes[1][1] < 1600
    assert controller._ocr_scan_count == 2
    assert controller._roi_scan_count == 1
    assert controller._roi_full_fallback_count == 0
    assert controller._roi_scheduler.productive_result_count == 1
    assert controller._roi_scheduler.empty_result_count == 0
    assert controller._roi_scheduler.effective_min_ocr_interval_s == 0.1
    assert controller._roi_scheduler.remaining_cost_sample_counts == (1, 1)
    assert controller._roi_scheduler.predicted_roi_remaining_s == pytest.approx(
        0.1
    )
    assert controller._roi_scheduler.predicted_full_remaining_s == pytest.approx(
        0.05
    )
    latency = controller._latency_stats.latest_ocr_breakdown
    assert latency is not None
    assert latency.scan_kind == "roi"
    assert latency.scan_label == "局部 ROI"
    assert latency.change_activity_seconds == pytest.approx(0.0)
    assert latency.scheduling_seconds == pytest.approx(0.2)
    assert latency.collection_seconds == pytest.approx(0.1)
    assert latency.total_seconds == pytest.approx(0.3)
    assert "执行ROI 1 次" in control.cost_status
    assert "候选 ROI 1 次" in control.cost_status
    assert "整屏的" in control.cost_status
    assert overlay.scenes >= 2
    source = controller._tracker.visible_tracks[0].source(controller._tracker.zone_id)
    monkeypatch.setattr(
        controller,
        "_translate_blocking_timed",
        lambda batch, context: _successful_worker_result(batch),
    )
    controller._submit_translations((source,))
    translation_future = next(iter(controller._translation_futures))
    translation_future.result(timeout=2)
    controller._collect_translations()
    target = f"译文：{source.text}"
    assert controller._tracker.visible_tracks[0].translated_text == target
    captured = capsys.readouterr().out
    assert source.text not in captured
    assert target not in captured
    assert "翻译：" not in captured
    assert "[ROI_PLAN]" not in captured
    controller.close()


def test_dynamic_roi_empty_result_retries_once_with_a_wider_fresh_crop(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    ocr = ScriptedEmptyColorBlockOcr(2)
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
        debug=True,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.05
    controller._tick()

    original = next(
        track for track in controller._tracker.visible_tracks if track.text == "待って。"
    )
    controller._tracker.apply_translations(
        (TranslationResult(original.source(controller._tracker.zone_id), "旧译文"),)
    )
    capture.frame = _dynamic_roi_frame_with_background_change()
    clock[0] = 10.3
    controller._tick()
    assert controller._ocr_future is None
    clock[0] = 10.35
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_job is not None
    assert controller._active_roi_plan is not None
    first_generation = controller._active_roi_job.generation
    first_roi = controller._active_roi_plan.regions[0].roi
    assert not controller._active_roi_empty_retry
    controller._ocr_future.result(timeout=2)

    clock[0] = 10.4
    controller._tick()
    assert controller._ocr_future is None
    assert controller._pending_roi_empty_retry
    waiting = next(
        track for track in controller._tracker.visible_tracks if track.track_id == original.track_id
    )
    outside = next(
        track for track in controller._tracker.visible_tracks if track.text == "先へ進め。"
    )
    assert waiting.missing_since == pytest.approx(10.4)
    assert waiting.display_translation == "旧译文"
    assert outside.missing_since is None
    assert "待って。" in [
        track.text for track in controller._ocr_line_tracker.visible_tracks
    ]

    clock[0] = 10.45
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_job is not None
    assert controller._active_roi_plan is not None
    retry_job = controller._active_roi_job
    retry_plan = controller._active_roi_plan
    assert controller._active_roi_empty_retry
    assert retry_job.generation > first_generation
    assert not retry_plan.fallback_full_frame
    assert retry_plan.regions[0].roi[2] > first_roi[2]
    controller._ocr_future.result(timeout=2)

    clock[0] = 10.5
    controller._tick()

    assert ocr.call_count == 3
    assert ocr.input_shapes[2][1] > ocr.input_shapes[1][1]
    assert ocr.input_shapes[2][1] < capture.output_size[0]
    assert controller._roi_empty_retry_count == 1
    assert controller._roi_empty_retry_recovered_count == 1
    assert controller._roi_full_fallback_count == 0
    assert not controller._pending_roi_empty_retry
    restored = next(
        track for track in controller._tracker.visible_tracks if track.track_id == original.track_id
    )
    assert restored.missing_since is None
    assert restored.translated_text == "旧译文"
    assert "待って。" in [track.text for track in controller._tracker.visible_tracks]
    controller.close()


@pytest.mark.parametrize("retry_recovers", [True, False])
def test_dynamic_roi_baseline_reversion_keeps_one_retry_confirmation(
    monkeypatch,
    retry_recovers: bool,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            clear_after_ms=100,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    overlay = FakeOverlay()
    browser_overlay = FakeBrowserOverlay()

    class BaselineRetryOcr(ColorBlockOcr):
        def __init__(self) -> None:
            super().__init__()
            self.call_count = 0

        def recognize_frame(self, frame):
            self.call_count += 1
            if self.call_count == 2:
                self.input_shapes.append(tuple(frame.shape))
                return ()
            observations = super().recognize_frame(frame)
            if self.call_count == 3 and not retry_recovers:
                return tuple(item for item in observations if item.text != "待って。")
            return observations

    ocr = BaselineRetryOcr()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=FakeControl(),
        app=app,
        browser_overlay=browser_overlay,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    try:
        controller._tick()
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.05
        controller._tick()
        original = next(
            track for track in controller._tracker.visible_tracks if track.text == "待って。"
        )
        controller._tracker.apply_translations(
            (TranslationResult(original.source(controller._tracker.zone_id), "旧译文"),)
        )

        capture.frame = _dynamic_roi_frame_with_background_change()
        clock[0] = 10.3
        controller._tick()
        clock[0] = 10.35
        controller._tick()
        assert controller._ocr_future is not None
        controller._ocr_future.result(timeout=2)

        clock[0] = 10.4
        controller._tick()
        missing = next(
            track for track in controller._tracker.visible_tracks if track.track_id == original.track_id
        )
        assert missing.missing_since == pytest.approx(10.4)
        assert next(
            track for track in controller._tracker.visible_tracks if track.text == "先へ進め。"
        ).missing_since is None

        capture.frame = _dynamic_roi_frame()
        clock[0] = 10.45
        controller._tick()
        assert controller._ocr_future is not None
        assert controller._active_roi_plan is None
        controller._ocr_future.result(timeout=2)

        clock[0] = 10.49
        controller._tick()
        assert ocr.call_count == 3
        assert ocr.input_shapes[2] == (900, 1600, 3)
        target = next(
            track for track in controller._tracker.visible_tracks if track.track_id == original.track_id
        )
        if retry_recovers:
            assert target.missing_since is None
            assert target.translated_text == "旧译文"
        else:
            assert target.missing_since == pytest.approx(10.4)
            assert target.translated_text == "旧译文"

        clock[0] = 10.51
        controller._tick()
        assert ocr.call_count == 3
        if retry_recovers:
            assert any(track.track_id == original.track_id for track in controller._tracker.visible_tracks)
        else:
            assert all(track.track_id != original.track_id for track in controller._tracker.visible_tracks)
            assert all(track.track_id != original.track_id for track in overlay.last_tracks)
            assert all(
                track.track_id != original.track_id
                for track in browser_overlay.published[-1]
            )
        assert any(track.text == "先へ進め。" for track in controller._tracker.visible_tracks)
    finally:
        controller.close()

@pytest.mark.parametrize("retry_recovers", [True, False])
def test_dynamic_roi_baseline_returns_before_empty_roi_completes(
    monkeypatch,
    retry_recovers: bool,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            clear_after_ms=100,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())

    class EmptyRoiReturnsAfterBaselineOcr(ColorBlockOcr):
        def __init__(self) -> None:
            super().__init__()
            self.call_count = 0
            self.empty_roi_started = threading.Event()
            self.release_empty_roi = threading.Event()

        def recognize_frame(self, frame):
            self.call_count += 1
            if self.call_count == 2:
                self.input_shapes.append(tuple(frame.shape))
                self.empty_roi_started.set()
                self.release_empty_roi.wait(timeout=2)
                return ()
            observations = super().recognize_frame(frame)
            if self.call_count == 3 and not retry_recovers:
                return tuple(item for item in observations if item.text != "待って。")
            return observations

    ocr = EmptyRoiReturnsAfterBaselineOcr()
    overlay = FakeOverlay()
    browser_overlay = FakeBrowserOverlay()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=FakeControl(),
        app=app,
        browser_overlay=browser_overlay,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    try:
        controller._tick()
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.05
        controller._tick()
        original = next(
            track
            for track in controller._tracker.visible_tracks
            if track.text == "待って。"
        )
        controller._tracker.apply_translations(
            (TranslationResult(original.source(controller._tracker.zone_id), "旧译文"),)
        )

        capture.frame = _dynamic_roi_frame_with_background_change()
        clock[0] = 10.3
        controller._tick()
        clock[0] = 10.35
        controller._tick()
        assert ocr.empty_roi_started.wait(timeout=2)
        assert controller._active_roi_job is not None
        assert controller._roi_scheduler is not None
        assert controller._roi_scheduler.busy

        # Return to the accepted pixels before the in-flight empty OCR returns.
        capture.frame = _dynamic_roi_frame()
        clock[0] = 10.38
        controller._tick()
        # After the baseline was observed, no fresh capture arrives before the
        # empty OCR result is collected; recovery must use the saved frame.
        capture.frame = None
        capture.latest_frame = lambda: None
        ocr.release_empty_roi.set()
        controller._ocr_future.result(timeout=2)

        clock[0] = 10.4
        controller._tick()
        missing = next(
            track
            for track in controller._tracker.visible_tracks
            if track.track_id == original.track_id
        )
        assert missing.missing_since == pytest.approx(10.4)
        assert missing.display_translation == "旧译文"
        # The empty request survives the baseline reversion until this single
        # full-frame confirmation is actually dispatched.
        assert not controller._pending_roi_empty_retry
        assert controller._ocr_future is not None
        assert controller._active_roi_job is None
        assert not controller._roi_scheduler.busy
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.49
        controller._tick()

        assert ocr.call_count == 3
        assert ocr.input_shapes[2] == (900, 1600, 3)
        target = next(
            track
            for track in controller._tracker.visible_tracks
            if track.track_id == original.track_id
        )
        assert target.display_translation == "旧译文"
        if retry_recovers:
            assert target.missing_since is None
        else:
            assert target.missing_since == pytest.approx(10.4)
            clock[0] = 10.51
            controller._tick()
            assert all(
                track.track_id != original.track_id
                for track in controller._tracker.visible_tracks
            )
            assert all(
                track.track_id != original.track_id
                for track in overlay.last_tracks
            )
            assert all(
                track.track_id != original.track_id
                for track in browser_overlay.published[-1]
            )
        assert any(track.text == "先へ進め。" for track in controller._tracker.visible_tracks)
        assert ocr.call_count == 3
    finally:
        ocr.release_empty_roi.set()
        controller.close()


@pytest.mark.parametrize(
    "completion_mode",
    ("retry_running", "tick_collects", "completion_collects_first"),
)
def test_dynamic_roi_expiry_runs_without_frame_while_retry_ocr_is_running(
    monkeypatch,
    completion_mode: str,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            clear_after_ms=100,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    overlay = FakeOverlay()
    browser_overlay = FakeBrowserOverlay()

    class BlockingRetryOcr(ColorBlockOcr):
        def __init__(self) -> None:
            super().__init__()
            self.call_count = 0
            self.retry_started = threading.Event()
            self.release_retry = threading.Event()

        def recognize_frame(self, frame):
            self.call_count += 1
            if self.call_count == 2:
                self.input_shapes.append(tuple(frame.shape))
                return ()
            if self.call_count == 3:
                self.retry_started.set()
                self.release_retry.wait()
                if completion_mode != "retry_running":
                    return ()
            return super().recognize_frame(frame)

    ocr = BlockingRetryOcr()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=FakeControl(),
        app=app,
        browser_overlay=browser_overlay,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    try:
        controller._tick()
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.05
        controller._tick()
        original = next(
            track for track in controller._tracker.visible_tracks if track.text == "待って。"
        )
        controller._tracker.apply_translations(
            (TranslationResult(original.source(controller._tracker.zone_id), "旧译文"),)
        )

        capture.frame = _dynamic_roi_frame_with_background_change()
        clock[0] = 10.3
        controller._tick()
        clock[0] = 10.35
        controller._tick()
        assert controller._ocr_future is not None
        controller._ocr_future.result(timeout=2)

        clock[0] = 10.4
        controller._tick()
        waiting = next(
            track for track in controller._tracker.visible_tracks if track.track_id == original.track_id
        )
        assert waiting.missing_since == pytest.approx(10.4)
        assert next(
            track for track in controller._tracker.visible_tracks if track.text == "先へ進め。"
        ).missing_since is None

        clock[0] = 10.45
        controller._tick()
        assert ocr.retry_started.wait(timeout=2)
        assert ocr.call_count == 3
        assert controller._ocr_future is not None
        assert not controller._ocr_future.done()

        capture.frame = None
        capture.latest_frame = lambda: None
        clock[0] = 10.51
        if completion_mode == "retry_running":
            controller._tick()
            assert controller._ocr_future is not None
            assert not controller._ocr_future.done()
        else:
            retry_future = controller._ocr_future
            assert retry_future is not None
            ocr.release_retry.set()
            retry_future.result(timeout=2)
            if completion_mode == "completion_collects_first":
                # Exercise the independent completion timer ordering: the OCR
                # result removes the expired track before this no-frame tick.
                controller._collect_completed_work()
                assert all(
                    track.track_id != original.track_id
                    for track in controller._tracker.visible_tracks
                )
                controller._tick()
            else:
                controller._tick()
            assert controller._ocr_future is None

        remaining = controller._tracker.visible_tracks
        assert [track.text for track in remaining] == ["先へ進め。"]
        assert all(track.track_id != original.track_id for track in overlay.last_tracks)
        assert all(
            track.track_id != original.track_id
            for track in browser_overlay.published[-1]
        )
        assert overlay.last_tracks == remaining
        assert browser_overlay.published[-1] == remaining
        assert overlay.last_frame is controller._latest_frame
        assert overlay.last_frame is not None
        assert ocr.call_count == 3

        # A later static no-frame tick continues to publish cached state but
        # does not trigger an OCR rescan.
        clock[0] = 15.0
        controller._tick()
        assert overlay.last_tracks == controller._tracker.visible_tracks
        assert browser_overlay.published[-1] == controller._tracker.visible_tracks
        assert overlay.last_frame is controller._latest_frame
        assert ocr.call_count == 3
    finally:
        ocr.release_retry.set()
        controller.close()

def test_dynamic_roi_empty_retry_stops_after_one_failed_retry(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    ocr = ScriptedEmptyColorBlockOcr(2, 3, 4)
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [20.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 20.05
    controller._tick()
    capture.frame = _dynamic_roi_frame(changed=True)

    clock[0] = 20.3
    controller._tick()
    clock[0] = 20.35
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    clock[0] = 20.4
    controller._tick()
    clock[0] = 20.45
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_empty_retry
    controller._ocr_future.result(timeout=2)
    clock[0] = 20.5
    controller._tick()

    clock[0] = 20.8
    controller._tick()
    clock[0] = 21.1
    controller._tick()

    assert ocr.call_count == 3
    assert controller._roi_empty_retry_count == 1
    assert controller._roi_empty_retry_recovered_count == 0
    assert controller._roi_full_fallback_count == 0
    assert not controller._pending_roi_empty_retry
    assert not controller._active_roi_empty_retry
    assert controller._roi_scheduler is not None
    assert not controller._roi_scheduler.busy
    assert not controller._roi_scheduler.has_pending
    controller.close()


def test_dynamic_roi_debug_reports_full_frame_fallback(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    overlay = FakeOverlay()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ColorBlockOcr(),
        overlay=overlay,
        control=FakeControl(),
        app=app,
        debug=True,
    )
    clock = [20.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 20.05
    controller._tick()

    changed = _dynamic_roi_frame()
    changed[:, :600] = 255
    capture.frame = changed
    clock[0] = 20.2
    controller._tick()
    clock[0] = 20.3
    controller._tick()

    assert controller._ocr_future is not None
    assert controller._active_roi_plan is not None
    assert controller._active_roi_plan.fallback_full_frame
    snapshot = overlay.roi_debug_snapshots[-1]
    assert snapshot.fallback_full_frame
    assert snapshot.reason == "widespread-change"
    assert snapshot.change_rois
    assert snapshot.candidate_rois
    assert snapshot.executed_rois == ((0, 0, 1600, 900),)
    controller._ocr_future.result(timeout=2)
    controller.close()


@pytest.mark.parametrize(
    "active_scan",
    ["independent-full", "scheduled-full-fallback"],
)
def test_widespread_change_hides_only_pixel_confirmed_missing_text_during_full_ocr(
    monkeypatch,
    active_scan: str,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            clear_after_ms=1000,
            dynamic_roi_response_target_ms=100,
        ),
    )

    def scene(
        *,
        first_line: bool,
        lower_colors: tuple[int, int, int],
    ) -> np.ndarray:
        frame = np.full((900, 1600, 3), 47, dtype=np.uint8)
        frame[480:620, :] = lower_colors[0]
        frame[620:760, :] = lower_colors[1]
        frame[760:, :] = lower_colors[2]
        if first_line:
            for x in (46, 58, 70, 82):
                frame[32:52, x : x + 4] = 100
        for x in (396, 408, 420, 432):
            frame[32:52, x : x + 4] = 150
        return frame

    class BlockingOldFrameOcr(ColorBlockOcr):
        def __init__(self) -> None:
            super().__init__()
            self.call_count = 0
            self.block_started = threading.Event()
            self.release_block = threading.Event()

        def recognize_frame(self, frame):
            self.call_count += 1
            if self.call_count == 2:
                self.block_started.set()
                self.release_block.wait(timeout=3)
            return super().recognize_frame(frame)

    capture = MutableCapture(
        scene(first_line=True, lower_colors=(31, 31, 31))
    )
    ocr = BlockingOldFrameOcr()
    overlay = FakeOverlay()
    browser_overlay = FakeBrowserOverlay()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=FakeControl(),
        app=app,
        browser_overlay=browser_overlay,
    )
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    try:
        controller._tick()
        assert controller._ocr_future is not None
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.05
        controller._tick()

        by_text = {track.text: track for track in controller._tracker.visible_tracks}
        first = by_text["待って。"]
        second = by_text["先へ進め。"]
        controller._tracker.apply_translations(
            (
                TranslationResult(first.source(controller._tracker.zone_id), "旧译文一"),
                TranslationResult(second.source(controller._tracker.zone_id), "旧译文二"),
            )
        )
        controller._publish_scene(capture.frame, controller._tracker.visible_tracks)

        if active_scan == "independent-full":
            # Simulate a delayed independent full-frame scan of the old screen
            # while the live capture path continues to receive frames.
            clock[0] = 10.27
            controller._submit_ocr(capture.frame.copy(), triggered_at=clock[0])
            old_ocr = controller._ocr_future
            assert old_ocr is not None
            assert ocr.block_started.wait(timeout=2)

            capture.frame = scene(
                first_line=False,
                lower_colors=(57, 97, 191),
            )
            clock[0] = 10.34
            collect_at = 10.4
        else:
            # Enter the ordinary scheduler path: a large transition dispatches
            # a full-frame ROI fallback, whose OCR is held while a second large
            # transition removes one source line.
            capture.frame = scene(
                first_line=True,
                lower_colors=(57, 97, 191),
            )
            clock[0] = 10.27
            controller._tick()
            assert controller._ocr_future is None

            clock[0] = 10.4
            controller._tick()
            old_ocr = controller._ocr_future
            assert old_ocr is not None
            assert controller._active_roi_job is not None
            assert controller._active_roi_plan is not None
            assert controller._active_roi_plan.fallback_full_frame
            assert ocr.block_started.wait(timeout=2)

            capture.frame = scene(
                first_line=False,
                lower_colors=(77, 117, 211),
            )
            clock[0] = 10.45
            collect_at = 10.51

        controller._tick()

        assert not old_ocr.done()
        assert [track.text for track in overlay.last_tracks] == ["先へ進め。"]
        assert [track.text for track in browser_overlay.published[-1]] == ["先へ進め。"]

        # A late result from the old frame must not paint the vanished source
        # again while the current-frame follow-up is still pending.
        ocr.release_block.set()
        old_ocr.result(timeout=2)
        clock[0] = collect_at
        controller._tick()
        assert [track.text for track in overlay.last_tracks] == ["先へ進め。"]
        assert [track.text for track in browser_overlay.published[-1]] == ["先へ進め。"]
    finally:
        ocr.release_block.set()
        controller.close()


@pytest.mark.parametrize("returned_text", ["待って。", "待って"])
def test_widespread_hidden_source_requires_matching_same_or_newer_frame_ocr(
    monkeypatch, returned_text,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            subtitle_recheck_percent=50,
        ),
    )

    previous = np.full((900, 1600, 3), 47, dtype=np.uint8)
    previous[480:, :] = 31
    for x in (46, 58, 70, 82):
        previous[32:52, x : x + 4] = 100
    current = previous.copy()
    current[32:52, 46:86] = 47
    current[480:620, :] = 57
    current[620:760, :] = 97
    current[760:, :] = 191

    controller = LiveController(
        config,
        capture=MutableCapture(previous),
        ocr=FakeEmptyOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: 1.1)

    try:
        line = controller._ocr_line_tracker.observe(
            (
                OcrText(
                    "待って。",
                    0.99,
                    ((46, 32), (86, 32), (86, 52), (46, 52)),
                ),
            ),
            now=1.0,
        ).visible_tracks[0]
        track = controller._tracker.observe(
            (
                OcrText(
                    "待って。",
                    0.99,
                    ((46, 32), (86, 32), (86, 52), (46, 52)),
                    (line.track_id,),
                ),
            ),
            now=1.0,
        ).visible_tracks[0]
        controller._tracker.apply_translations(
            (TranslationResult(track.source(controller._tracker.zone_id), "旧译文"),)
        )
        assert controller._roi_scheduler is not None
        controller._roi_scheduler.prime(previous, 1.0)
        controller._roi_scheduler.observe(current, 1.1, dispatch=False)
        controller._handle_widespread_change_pixels(previous, current)

        hidden = controller._suppressed_ocr_lines[line.track_id]
        hidden_generation, _, bounds = hidden
        assert hidden_generation == controller._roi_scheduler.widespread_change_generation

        matching = OcrText(
            returned_text,
            0.99,
            ((46, 32), (86, 32), (86, 52), (46, 52)),
            (line.track_id,),
        )
        if returned_text != line.text:
            controller._ocr_line_tracker.observe((matching,), now=1.2)
            controller._tracker.observe((matching,), now=1.2, continuous_matching=True)
            (translated,) = controller._tracker.visible_tracks
            assert translated.text == line.text
            assert translated.missing_since is None
            assert translated.display_translation == "旧译文"
        controller._restore_widespread_hidden_lines((matching,), hidden_generation - 1)
        assert line.track_id in controller._suppressed_ocr_lines

        wrong_region = OcrText(
            returned_text,
            0.99,
            ((200, 32), (240, 32), (240, 52), (200, 52)),
        )
        controller._restore_widespread_hidden_lines((wrong_region,), hidden_generation)
        assert line.track_id in controller._suppressed_ocr_lines

        if returned_text != line.text:
            moved = replace(wrong_region, source_track_ids=(line.track_id,))
            wrong_source = replace(matching, source_track_ids=("another-line",))
            for invalid in (moved, wrong_source):
                controller._restore_widespread_hidden_lines((invalid,), hidden_generation)
                assert line.track_id in controller._suppressed_ocr_lines

        controller._restore_widespread_hidden_lines((matching,), hidden_generation)
        assert line.track_id not in controller._suppressed_ocr_lines

        controller._suppressed_ocr_lines[line.track_id] = (
            hidden_generation,
            line.text,
            bounds,
        )
        controller._reset_capture_geometry()
        assert not controller._suppressed_ocr_lines
    finally:
        controller.close()


@pytest.mark.parametrize("pending_split", [False, True])
def test_widespread_mask_keeps_merge_hidden_until_tolerated_layout_is_stable(monkeypatch, pending_split) -> None:
    app = QApplication.instance() or QApplication([])
    original = np.full((900, 1600, 3), 47, dtype=np.uint8)
    original[480:] = 31
    blank = original.copy()
    blank[480:620] = 57
    blank[620:760] = 97
    blank[760:] = 191
    for x in range(46, 130, 12):
        original[32:52, x : x + 4] = 100

    def subtitle(text, y):
        return OcrText(text, 0.99, ((46, y), (130, y), (130, y + 20), (46, y + 20)))

    first = subtitle("When we open the shop today,", 32)
    second = subtitle("the first shipment will arrive.", 58)
    alias = replace(first, text=("When we open the shop today" if pending_split else "When we open the shoptoday,"))
    shifted = subtitle(second.text, 72)
    ocr = FakeEmptyOcr()
    overlay = FakeOverlay()
    controller = LiveController(
        AppConfig(
            translation=TranslationConfig(base_url="http://server.test/v1", model="test"),
            ocr=OcrConfig(text_merge_enabled=True, text_merge_llm_arbitration_enabled=False, translate_latin=True),
            live=LiveConfig(stable_observations=99, dynamic_roi_enabled=True, subtitle_recheck_percent=50),
        ),
        capture=MutableCapture(original),
        ocr=ocr,
        overlay=overlay,
        control=FakeControl(),
        app=app,
    )
    clock = [1.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    def scan(observations):
        controller._latest_frame = original
        monkeypatch.setattr(ocr, "recognize_frame", lambda _frame: observations)
        controller._submit_ocr(original)
        controller._ocr_future.result(timeout=2)
        controller._collect_ocr(advance_processing=False)
        controller._publish_scene(original, controller._tracker.visible_tracks)

    try:
        scheduler = controller._roi_scheduler
        assert scheduler is not None
        scheduler.prime(original, clock[0])
        scan((first, second))
        (group,) = controller._tracker.visible_tracks
        first_id, _second_id = group.source_track_ids
        source = group.source(controller._tracker.zone_id)
        controller._tracker.apply_translations((TranslationResult(source, "合并译文"),))

        clock[0] = 1.2
        scheduler.observe(blank, clock[0], dispatch=False)
        controller._handle_widespread_change_pixels(original, blank)
        assert first_id in controller._suppressed_ocr_lines

        clock[0] = 1.3
        scan((alias, shifted if pending_split else second))
        assert controller._layout_stabilizer.has_pending is pending_split
        assert controller._tracker.visible_tracks[0].source_track_ids == group.source_track_ids
        if pending_split:
            assert first_id in controller._suppressed_ocr_lines
            assert overlay.last_tracks == ()
        else:
            assert first_id not in controller._suppressed_ocr_lines
            (visible,) = overlay.last_tracks
            assert visible.source(controller._tracker.zone_id) == source
            assert visible.display_translation == "合并译文"
    finally:
        controller.close()


def test_widespread_mask_releases_same_source_id_after_confirmed_revision(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        ocr=OcrConfig(text_merge_enabled=False),
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            clear_after_ms=1000,
            dynamic_roi_response_target_ms=100,
        ),
    )

    def scene(
        *,
        first_value: int | None,
        lower_colors: tuple[int, int, int],
    ) -> np.ndarray:
        frame = np.full((900, 1600, 3), 47, dtype=np.uint8)
        frame[480:620, :] = lower_colors[0]
        frame[620:760, :] = lower_colors[1]
        frame[760:, :] = lower_colors[2]
        if first_value is not None:
            for x in (46, 58, 70, 82):
                frame[32:52, x : x + 4] = first_value
        for x in (396, 408, 420, 432):
            frame[32:52, x : x + 4] = 150
        return frame

    class BlockingBlankFallbackOcr(ColorBlockOcr):
        def __init__(self) -> None:
            super().__init__()
            self.call_count = 0
            self.block_started = threading.Event()
            self.release_block = threading.Event()

        def recognize_frame(self, frame):
            self.call_count += 1
            if self.call_count == 2:
                self.block_started.set()
                self.release_block.wait(timeout=3)
            return super().recognize_frame(frame)

    capture = MutableCapture(
        scene(first_value=100, lower_colors=(31, 31, 31))
    )
    ocr = BlockingBlankFallbackOcr()
    overlay = FakeOverlay()
    browser_overlay = FakeBrowserOverlay()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=overlay,
        control=FakeControl(),
        app=app,
        browser_overlay=browser_overlay,
    )
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    try:
        controller._tick()
        assert controller._ocr_future is not None
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.05
        controller._tick()

        old_translation_track = next(
            track
            for track in controller._tracker.visible_tracks
            if track.text == "待って。"
        )
        old_source_line_id = old_translation_track.source_track_ids[0]
        controller._tracker.apply_translations(
            (
                TranslationResult(
                    old_translation_track.source(controller._tracker.zone_id),
                    "旧译文",
                ),
                TranslationResult(
                    next(
                        track
                        for track in controller._tracker.visible_tracks
                        if track.text == "先へ進め。"
                    ).source(controller._tracker.zone_id),
                    "邻条译文",
                ),
            )
        )

        capture.frame = scene(
            first_value=None,
            lower_colors=(57, 97, 191),
        )
        clock[0] = 10.27
        controller._tick()
        assert old_source_line_id in controller._suppressed_ocr_lines
        assert [track.text for track in overlay.last_tracks] == ["先へ進め。"]

        clock[0] = 10.4
        controller._tick()
        blank_ocr = controller._ocr_future
        assert blank_ocr is not None
        assert controller._active_roi_job is not None
        assert controller._active_roi_plan is not None
        assert controller._active_roi_plan.fallback_full_frame
        assert ocr.block_started.wait(timeout=2)

        capture.frame = scene(
            first_value=220,
            lower_colors=(77, 117, 211),
        )
        clock[0] = 10.45
        controller._tick()
        assert not blank_ocr.done()

        ocr.release_block.set()
        blank_ocr.result(timeout=2)
        for _ in range(16):
            clock[0] += 0.1
            controller._tick()
            future = controller._ocr_future
            if future is not None:
                future.result(timeout=2)
            if any(
                track.text == "止まれ。"
                and track.source_track_ids == (old_source_line_id,)
                and not controller._tracker.has_pending_revisions
                for track in controller._tracker.visible_tracks
            ):
                break

        visible = controller._tracker.visible_tracks
        visible_debug = tuple(
            (
                track.text,
                track.source_track_ids,
                track.revision,
                track.missing_since,
                track.translation_suppressed,
            )
            for track in visible
        )
        line_debug = tuple(
            (line.text, line.track_id, line.source_track_ids, line.missing_since)
            for line in controller._ocr_line_tracker.visible_tracks
        )
        assert any(
            track.source_track_ids == (old_source_line_id,) for track in visible
        ), f"visible={visible_debug}, lines={line_debug}"
        revised = next(
            track
            for track in visible
            if track.source_track_ids == (old_source_line_id,)
        )
        assert revised.text == "止まれ。"
        assert revised.revision > old_translation_track.revision
        assert revised.translated_text is None
        assert revised.retained_translation is None

        controller._tracker.apply_translations(
            (TranslationResult(revised.source(controller._tracker.zone_id), "新译文"),)
        )
        controller._publish_scene(capture.frame, controller._tracker.visible_tracks)

        assert any(track.text == "止まれ。" for track in overlay.last_tracks)
        assert any(track.text == "止まれ。" for track in browser_overlay.published[-1])
    finally:
        ocr.release_block.set()
        controller.close()


def test_new_text_needs_main_track_revision_before_hidden_id_is_released() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=99, dynamic_roi_enabled=True),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeEmptyOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    bounds = (46, 32, 86, 52)
    polygon = ((46, 32), (86, 32), (86, 52), (46, 52))

    try:
        line = controller._ocr_line_tracker.observe(
            (OcrText("待って。", 0.99, polygon),),
            now=1.0,
        ).visible_tracks[0]
        track = controller._tracker.observe(
            (OcrText("待って。", 0.99, polygon, (line.track_id,)),),
            now=1.0,
        ).visible_tracks[0]
        controller._tracker.apply_translations(
            (TranslationResult(track.source(controller._tracker.zone_id), "旧译文"),)
        )
        controller._suppressed_ocr_lines[line.track_id] = (
            2,
            line.text,
            bounds,
        )

        changed = OcrText("止まれ。", 0.99, polygon)
        revised_line = controller._ocr_line_tracker.observe(
            (changed,),
            now=1.1,
        ).visible_tracks[0]
        assert revised_line.track_id == line.track_id
        controller._restore_widespread_hidden_lines((changed,), 2)
        assert line.track_id in controller._suppressed_ocr_lines

        controller._tracker.observe(
            (OcrText("止まれ。", 0.99, polygon, (line.track_id,)),),
            now=1.1,
        )
        staged = controller._tracker.visible_tracks[0]
        assert staged.translation_suppressed
        assert staged.display_translation is None
        controller._restore_widespread_hidden_lines((changed,), 2)
        assert line.track_id not in controller._suppressed_ocr_lines

        controller._tracker.observe(
            (OcrText("止まれ。", 0.99, polygon, (line.track_id,)),),
            now=1.2,
        )
        confirmed = controller._tracker.visible_tracks[0]
        assert confirmed.text == "止まれ。"
        assert confirmed.translated_text is None
        assert confirmed.retained_translation is None
    finally:
        controller.close()


def test_dynamic_roi_full_frame_confirmation_reconciles_latest_saved_frame(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            clear_after_ms=1000,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())

    class BlockingFullConfirmationOcr(ColorBlockOcr):
        def __init__(self) -> None:
            super().__init__()
            self.call_count = 0
            self.confirmation_started = threading.Event()
            self.release_confirmation = threading.Event()

        def recognize_frame(self, frame):
            self.call_count += 1
            if self.call_count == 2:
                self.input_shapes.append(tuple(frame.shape))
                return ()
            if self.call_count == 3:
                self.confirmation_started.set()
                self.release_confirmation.wait(timeout=3)
            return super().recognize_frame(frame)

    ocr = BlockingFullConfirmationOcr()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    try:
        controller._tick()
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.05
        controller._tick()
        original = next(
            track
            for track in controller._tracker.visible_tracks
            if track.text == "待って。"
        )
        controller._tracker.apply_translations(
            (TranslationResult(original.source(controller._tracker.zone_id), "旧译文"),)
        )

        capture.frame = _dynamic_roi_frame_with_background_change()
        clock[0] = 10.3
        controller._tick()
        clock[0] = 10.35
        controller._tick()
        assert controller._ocr_future is not None
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.4
        controller._tick()

        capture.frame = _dynamic_roi_frame()
        clock[0] = 10.45
        controller._tick()
        assert ocr.confirmation_started.wait(timeout=2)
        assert controller._ocr_future is not None
        assert controller._active_roi_job is None
        assert controller._roi_scheduler is not None
        assert not controller._roi_scheduler.busy
        assert ocr.call_count == 3

        first_new = _dynamic_roi_frame()
        first_new[200:260, 200:600] = 220
        capture.frame = first_new
        clock[0] = 10.55
        controller._tick()
        assert controller._ocr_future is not None
        assert controller._active_roi_job is None
        assert not controller._roi_scheduler.busy
        assert ocr.call_count == 3

        latest = first_new.copy()
        latest[200:260, 200:600] = 150
        capture.frame = latest
        clock[0] = 10.65
        controller._tick()
        assert controller._ocr_future is not None
        assert controller._active_roi_job is None
        assert not controller._roi_scheduler.busy
        assert ocr.call_count == 3

        capture.frame = None
        capture.latest_frame = lambda: None
        confirmation_future = controller._ocr_future
        ocr.release_confirmation.set()
        confirmation_future.result(timeout=2)
        clock[0] = 10.7
        controller._tick()
        scheduler = controller._roi_scheduler
        assert scheduler is not None
        assert scheduler.has_pending or controller._ocr_future is not None
        assert not scheduler.busy or controller._active_roi_job is not None

        if controller._ocr_future is None:
            clock[0] = 10.8
            controller._tick()
        assert controller._ocr_future is not None
        assert controller._active_roi_job is not None
        assert not controller._active_roi_plan.fallback_full_frame
        assert controller._ocr_future.result(timeout=2)
        assert ocr.call_count == 4

        clock[0] = 10.9
        controller._tick()
        if controller._ocr_future is not None:
            # The existing semantic confirmation may consume one follow-up
            # scan while the line tracker settles the changed source.
            controller._ocr_future.result(timeout=2)
            clock[0] = 11.0
            controller._tick()
        top_tracks = [
            track
            for track in controller._tracker.visible_tracks
            if track.bounds[1] < 500
        ]
        assert any(track.text == "先へ進め。" for track in top_tracks)
        assert not any(track.text == "止まれ。" for track in top_tracks)
        assert not controller._roi_scheduler.busy

        for now in (11.1, 12.0, 15.0):
            clock[0] = now
            controller._tick()
            assert controller._ocr_future is None
        assert ocr.call_count <= 5
        assert not controller._roi_scheduler.has_pending
    finally:
        ocr.release_confirmation.set()
        controller.close()


def test_dynamic_roi_completion_does_not_dispatch_while_finalizing(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(dynamic_roi_enabled=True, change_poll_fps=10),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    ocr = ColorBlockOcr()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [20.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    try:
        controller._tick()
        controller._ocr_future.result(timeout=2)
        clock[0] = 20.05
        controller._tick()
        scheduler = controller._roi_scheduler
        assert scheduler is not None and scheduler.primed

        controller._latest_frame = _dynamic_roi_frame(changed=True)
        controller._submit_ocr(_dynamic_roi_frame(), triggered_at=20.1)
        controller._finalizing = True
        controller._ocr_future.result(timeout=2)
        clock[0] = 20.2
        controller._collect_completed_work()

        assert controller._ocr_future is None
        assert not scheduler.busy
        assert not scheduler.has_pending
        assert len(ocr.input_shapes) == 2
    finally:
        controller.close()


def test_dynamic_roi_full_frame_confirmation_does_not_replay_static_scene(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=1,
            stable_ms=0,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    ocr = ColorBlockOcr()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [20.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 20.05
    controller._tick()
    old = next(
        track for track in controller._tracker.visible_tracks if track.text == "待って。"
    )
    controller._tracker.apply_translations(
        (TranslationResult(old.source("live-zone-1"), "旧译文"),)
    )

    changed = _dynamic_roi_frame()
    changed[:, :800] = 255
    changed[200:260, 200:600] = 220
    capture.frame = changed
    clock[0] = 20.2
    controller._tick()
    assert controller._ocr_future is None
    clock[0] = 20.3
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_plan is not None
    assert controller._active_roi_plan.fallback_full_frame
    controller._ocr_future.result(timeout=2)

    clock[0] = 20.35
    controller._tick()
    scheduler = controller._roi_scheduler
    assert scheduler is not None
    assert scheduler.has_pending
    assert controller._tracker.has_pending_revisions
    assert len(ocr.input_shapes) == 2

    clock[0] = 20.4
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_job is not None
    assert controller._active_roi_job.is_confirmation
    assert controller._active_roi_plan is not None
    assert controller._active_roi_plan.fallback_full_frame
    controller._ocr_future.result(timeout=2)

    clock[0] = 20.45
    controller._tick()
    assert not controller._tracker.has_pending_revisions
    assert len(ocr.input_shapes) == 3
    assert controller._roi_full_fallback_count == 2

    for now in (20.55, 20.65, 20.75):
        clock[0] = now
        controller._tick()
        assert controller._ocr_future is None
    assert len(ocr.input_shapes) == 3
    controller.close()


def test_dynamic_roi_new_frame_during_confirmation_gets_own_confirmation(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=1,
            stable_ms=0,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            dynamic_roi_response_target_ms=500,
            clear_after_ms=1000,
        ),
    )
    initial = _dynamic_roi_frame()
    capture = MutableCapture(initial)
    ocr = ColorBlockOcr()
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [30.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 30.05
    controller._tick()
    old = next(
        track for track in controller._tracker.visible_tracks if track.text == "待って。"
    )
    controller._tracker.apply_translations(
        (TranslationResult(old.source("live-zone-1"), "旧译文"),)
    )

    first_change = initial.copy()
    first_change[200:260, 200:600] = 220
    capture.frame = first_change
    clock[0] = 30.3
    controller._tick()
    clock[0] = 30.35
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_job is not None
    assert not controller._active_roi_job.is_confirmation
    controller._ocr_future.result(timeout=2)
    clock[0] = 30.4
    controller._tick()
    scheduler = controller._roi_scheduler
    assert scheduler is not None
    assert scheduler.has_pending
    assert controller._tracker.has_pending_revisions

    # A second real frame arrives before B's semantic confirmation dispatches.
    second_change = first_change.copy()
    second_change[200:260, 200:600] = 150
    capture.frame = second_change
    clock[0] = 30.45
    controller._tick()
    clock[0] = 30.5
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_job is not None
    assert not controller._active_roi_job.is_confirmation
    controller._ocr_future.result(timeout=2)
    clock[0] = 30.55
    controller._tick()
    assert scheduler.has_pending
    assert controller._tracker.has_pending_revisions

    # The confirmation now belongs to C, and a static C frame must settle it
    # once without creating another OCR loop.
    clock[0] = 30.6
    controller._tick()
    assert controller._ocr_future is not None
    assert controller._active_roi_job is not None
    assert controller._active_roi_job.is_confirmation
    controller._ocr_future.result(timeout=2)
    clock[0] = 30.65
    controller._tick()
    assert not controller._tracker.has_pending_revisions
    assert len(ocr.input_shapes) == 4

    for now in (30.75, 30.85, 30.95):
        clock[0] = now
        controller._tick()
        assert controller._ocr_future is None
    assert len(ocr.input_shapes) == 4
    controller.close()


def test_dynamic_roi_empty_plan_recovers_with_a_full_scan(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            dynamic_roi_response_target_ms=500,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    control = FakeControl()
    create_scheduler = Mock(wraps=live_runtime._create_roi_scheduler)
    monkeypatch.setattr(live_runtime, "_create_roi_scheduler", create_scheduler)
    controller = LiveController(
        config,
        capture=capture,
        ocr=ColorBlockOcr(),
        overlay=FakeOverlay(),
        control=control,
        app=app,
    )
    create_scheduler.assert_called_once_with(config)
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.05
    controller._tick()
    original_scheduler = controller._roi_scheduler
    original_planner = controller._roi_planner
    assert original_scheduler is not None
    assert original_planner is not None
    monkeypatch.setattr(
        original_planner,
        "plan_proposal",
        lambda *args, **kwargs: live_runtime.ContextualRoiPlan(
            (),
            0.0,
            False,
            "unchanged",
        ),
    )

    capture.frame = _dynamic_roi_frame(changed=True)
    clock[0] = 10.2
    controller._tick()
    assert controller._ocr_future is None
    clock[0] = 10.3
    controller._tick()

    assert controller._ocr_future is None
    assert controller._force_full_scan
    assert create_scheduler.call_count == 2
    create_scheduler.assert_called_with(config)
    assert controller._roi_scheduler is not original_scheduler
    assert controller._roi_scheduler is not None
    assert not controller._roi_scheduler.busy
    assert not controller._roi_scheduler.primed
    assert control.status == "动态 ROI 已自动恢复"
    assert "整帧复查" in control.detail

    clock[0] = 10.4
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.45
    controller._tick()
    assert controller._roi_scheduler.primed
    controller.close()


def test_legacy_runtime_confirms_changed_visible_text_without_idle_timers(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            dynamic_roi_enabled=False,
            stable_observations=1,
            stable_ms=0,
            settle_rescan_ms=0,
            idle_rescan_ms=0,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    controller = LiveController(
        config,
        capture=capture,
        ocr=ColorBlockOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.05
    controller._tick()
    old = next(
        track for track in controller._tracker.visible_tracks if track.text == "待って。"
    )
    controller._tracker.apply_translations(
        (TranslationResult(old.source("live-zone-1"), "旧译文"),)
    )

    capture.frame = _dynamic_roi_frame(changed=True)
    clock[0] = 10.2
    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.25
    controller._tick()

    waiting = next(
        track for track in controller._tracker.visible_tracks if track.track_id == old.track_id
    )
    assert controller._tracker.has_pending_revisions
    assert waiting.text == "待って。"
    assert waiting.missing_since == 10.25
    assert waiting.last_seen == old.last_seen
    assert waiting.display_translation == "旧译文"
    assert not any(entry.track_id == old.track_id for entry in controller._entries_from_tracks((waiting,)))
    assert controller._matching_visible_track(
        old.source("live-zone-1"), old.bounds, controller._tracker.visible_tracks, set()
    ) is None
    assert controller._ocr_future is not None

    controller._ocr_future.result(timeout=2)
    clock[0] = 10.3
    controller._tick()

    confirmed = next(
        track for track in controller._tracker.visible_tracks if track.track_id == old.track_id
    )
    assert not controller._tracker.has_pending_revisions
    assert confirmed.text == "止まれ。"
    assert confirmed.revision == old.revision + 1
    assert confirmed.translated_text is None
    assert not confirmed.translation_suppressed
    assert confirmed.display_translation is None
    controller.close()


def test_live_controller_has_no_pause_surface_and_keeps_ocr_pipeline() -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=1,
            dynamic_roi_enabled=True,
        ),
    )
    capture = FakeCapture()
    overlay = FakeOverlay()
    control = FakeControl()
    controller = LiveController(
        config,
        capture=capture,
        ocr=FakeOcr(),
        overlay=overlay,
        control=control,
        app=app,
    )
    assert not hasattr(controller, "set_paused")
    assert not hasattr(control, "set_paused")
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    controller._tick()
    assert controller._ocr_scan_count == 1
    assert control.coverage_count == 0
    controller.close()


@pytest.mark.parametrize(
    ("original_text", "changed_text", "matches_without_revision"),
    [
        ("待って。", "止まれ。", False),
        ("四・脚・奴。店の扉を閉める時間だ。", "四一脚一奴。店の扉を閉める時間だ。", True),
    ],
)
def test_dynamic_roi_confirms_revisions_only_for_differences_outside_tolerance(
    monkeypatch, original_text, changed_text, matches_without_revision,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=1,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
            clear_after_ms=1000,
        ),
    )
    capture = MutableCapture(_dynamic_roi_frame())
    ocr = ColorBlockOcr()
    ocr._TEXT_BY_VALUE = {100: original_text, 150: "先へ進め。", 220: changed_text}
    controller = LiveController(
        config,
        capture=capture,
        ocr=ocr,
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(controller, "_submit_translations", lambda sources, **_kwargs: None)
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.05
    controller._tick()
    old = next(
        track for track in controller._tracker.visible_tracks if track.text == original_text
    )
    controller._tracker.apply_translations(
        (TranslationResult(old.source("live-zone-1"), "旧译文"),)
    )

    capture.frame = _dynamic_roi_frame(changed=True)
    clock[0] = 10.3
    controller._tick()
    assert controller._ocr_future is None
    clock[0] = 10.35
    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.4
    controller._tick()

    waiting = next(
        track for track in controller._tracker.visible_tracks if track.track_id == old.track_id
    )
    assert waiting.text == original_text
    assert waiting.display_translation == "旧译文"
    assert controller._tracker.has_pending_revisions is not matches_without_revision
    assert controller._ocr_future is None

    if matches_without_revision:
        assert waiting.missing_since is None
        clock[0] = 11.5
        controller._submit_ocr(capture.frame)
        controller._ocr_future.result(timeout=2)
        controller._tick()
    else:
        assert waiting.missing_since == 10.4
        clock[0] = 10.6
        controller._tick()
        assert controller._ocr_future is not None
        controller._ocr_future.result(timeout=2)
        clock[0] = 10.65
        controller._tick()

    confirmed = next(
        track for track in controller._tracker.visible_tracks if track.track_id == old.track_id
    )
    assert not controller._tracker.has_pending_revisions
    if matches_without_revision:
        assert confirmed.source("live-zone-1") == old.source("live-zone-1")
        assert confirmed.display_translation == "旧译文"
    else:
        assert confirmed.text == changed_text
        assert confirmed.revision == old.revision + 1
        assert confirmed.display_translation is None
    controller.close()


def test_dynamic_roi_empty_results_back_off_without_losing_next_text(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            stable_observations=99,
            dynamic_roi_enabled=True,
            change_poll_fps=10,
        ),
    )

    def scene(*, background: int = 0, changed_text: bool = False) -> np.ndarray:
        frame = _dynamic_roi_frame(changed=changed_text)
        if background:
            frame[400:500, 900:1100] = background
        return frame

    capture = MutableCapture(scene())
    controller = LiveController(
        config,
        capture=capture,
        ocr=ColorBlockOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [10.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.05
    controller._tick()
    scheduler = controller._roi_scheduler
    assert scheduler is not None

    capture.frame = scene(background=50)
    clock[0] = 10.3
    controller._tick()
    assert controller._ocr_future is None
    clock[0] = 10.35
    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.4
    controller._tick()
    assert scheduler.empty_result_count == 1
    assert scheduler.effective_min_ocr_interval_s == 0.1

    capture.frame = scene(background=80)
    clock[0] = 10.6
    controller._tick()
    assert controller._ocr_future is None
    clock[0] = 10.65
    controller._tick()
    controller._ocr_future.result(timeout=2)
    clock[0] = 10.7
    controller._tick()
    assert scheduler.empty_result_count == 2
    assert scheduler.effective_min_ocr_interval_s == 0.15

    capture.frame = scene(background=80, changed_text=True)
    clock[0] = 10.9
    controller._tick()
    assert controller._ocr_future is None
    clock[0] = 10.98
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.result(timeout=2)
    clock[0] = 11.03
    controller._tick()

    assert scheduler.productive_result_count == 1
    assert scheduler.empty_result_streak == 0
    assert scheduler.effective_min_ocr_interval_s == 0.1
    assert [track.text for track in controller._tracker.visible_tracks] == [
        "止まれ。",
        "先へ進め。",
    ]
    controller.close()


def test_dynamic_roi_initial_failure_retries_without_legacy_idle_scan(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(
            dynamic_roi_enabled=True,
            idle_rescan_ms=0,
            ocr_cooldown_ms=0,
        ),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeFailingOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [30.0]
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])

    controller._tick()
    controller._ocr_future.exception(timeout=2)
    clock[0] = 30.1
    controller._tick()
    assert controller._ocr_future is None
    assert controller._next_ocr_allowed == 31.1

    clock[0] = 31.09
    controller._tick()
    assert controller._ocr_future is None

    clock[0] = 31.1
    controller._tick()
    assert controller._ocr_future is not None
    controller._ocr_future.exception(timeout=2)
    controller.close()


def test_live_latency_display_covers_ocr_queue_and_cached_translation(
    tmp_path: Path,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://127.0.0.1:1/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0),
    )
    profile = create_game_profile(tmp_path / "config.toml", config, "timing-game")
    profile.cache.set_manual_correction(
        "待って。",
        "固定译文",
        source_language=config.ocr.language,
        target_language=config.translation.target_language,
    )
    control = FakeControl()
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=control,
        app=app,
        profile=profile,
    )

    controller._tick()
    controller._ocr_future.result(timeout=2)
    controller._tick()
    translation_future = next(iter(controller._translation_futures))
    translation_future.result(timeout=2)
    controller._collect_translations()

    assert "OCR" in control.latency
    assert "最近" in control.latency
    assert "峰值" in control.latency
    assert "LLM 缓存" in control.latency
    assert "总延迟" in control.latency
    assert "执行整屏 1 次" in control.cost_status
    assert control.detail.startswith("已覆盖 1 条")
    assert control.coverage_count == 1
    controller.close()


def _successful_worker_result(batch: TranslationBatch):
    results = tuple(
        TranslationResult(source, f"译文：{source.text}") for source in batch.items
    )
    return live_runtime._TranslationWorkerResult(
        CachedTranslationOutcome(
            TranslationOutcome(results, ()),
            tuple("model" for _ in results),
        ),
        started_at=100.0,
        llm_seconds=0.1,
    )


def test_initial_success_publishes_while_failed_item_continues_quality_retries(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0),
    )
    overlay = FakeOverlay()
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=overlay,
        control=FakeControl(),
        app=app,
    )
    update = controller._tracker.observe(
        (
            OcrText(
                "解消すること。",
                0.99,
                ((10, 10), (250, 10), (250, 40), (10, 40)),
            ),
            OcrText(
                "正常です。",
                0.99,
                ((10, 60), (250, 60), (250, 90), (10, 90)),
            ),
        ),
        now=1.0,
    )
    bad_source, good_source = update.stable_sources
    controller._latest_frame = np.zeros((120, 320, 3), dtype=np.uint8)
    semantic_started = threading.Event()
    release_semantic = threading.Event()
    calls: list[tuple[int, tuple[str, ...]]] = []

    def translate(batch, context, quality_retry_count=0):
        del context
        calls.append(
            (
                quality_retry_count,
                tuple(source.text for source in batch.items),
            )
        )
        if quality_retry_count == 1:
            semantic_started.set()
            release_semantic.wait(timeout=5)
        results = tuple(
            TranslationResult(
                source,
                "正常译文" if source.text == good_source.text else "消除すること。",
            )
            for source in batch.items
        )
        suspected = tuple(
            source for source in batch.items if source.text == bad_source.text
        )
        return live_runtime._TranslationWorkerResult(
            CachedTranslationOutcome(
                TranslationOutcome(results, (), suspected),
                tuple("model" for _ in results),
            ),
            started_at=1.0,
            llm_seconds=0.1,
        )

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)

    try:
        controller._submit_translations((bad_source, good_source))
        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()
        assert semantic_started.wait(timeout=2)

        tracks_by_text = {
            track.text: track for track in controller._tracker.visible_tracks
        }
        assert tracks_by_text[bad_source.text].translated_text is None
        assert tracks_by_text[bad_source.text].display_translation is None
        assert tracks_by_text[good_source.text].display_translation == "正常译文"
        assert overlay.scenes == 1
        published_by_text = {track.text: track for track in overlay.last_tracks}
        assert published_by_text[bad_source.text].display_translation is None
        assert published_by_text[good_source.text].display_translation == "正常译文"
        assert [pair.target for pair in controller._context] == ["正常译文"]
        assert controller._early_context == {}
        assert calls == [
            (0, (bad_source.text, good_source.text)),
            (1, (bad_source.text,)),
        ]
        assert (
            bad_source.track_id,
            bad_source.revision,
        ) not in controller._translation_exhausted_keys

        release_semantic.set()
        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()
        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()

        tracks_by_text = {
            track.text: track for track in controller._tracker.visible_tracks
        }
        assert tracks_by_text[bad_source.text].display_translation is None
        assert tracks_by_text[good_source.text].display_translation == "正常译文"
        assert calls == [
            (0, (bad_source.text, good_source.text)),
            (1, (bad_source.text,)),
            (2, (bad_source.text,)),
        ]
        assert (
            bad_source.track_id,
            bad_source.revision,
        ) in controller._translation_exhausted_keys

        controller._queue_untranslated_visible_sources()
        assert controller._translation_futures == {}
        assert controller._pending_translations == []
        assert controller._translated_count == 1
    finally:
        release_semantic.set()
        controller.close()


def test_live_withholds_an_incorrect_stat_until_the_model_keeps_its_value(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0),
    )
    overlay = FakeOverlay()
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=overlay,
        control=FakeControl(),
        app=app,
    )
    prompts: list[str] = []

    class FakeTransport:
        completion_durations = ()

        def __init__(self, _config: TranslationConfig) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_error) -> None:
            pass

        async def complete(self, prompt: str) -> str:
            prompts.append(prompt)
            translation = "对夜行兽的效果 +12%" if len(prompts) == 2 else "对夜行兽的效果 +1%"
            return f'<target><sn id="1">{translation}</sn></target>'

    monkeypatch.setattr(live_runtime, "OpenAICompatibleTransport", FakeTransport)
    update = controller._tracker.observe(
        (
            OcrText(
                "夜行獣への効果 +12%",
                0.99,
                ((10, 10), (250, 10), (250, 40), (10, 40)),
            ),
        ),
        now=1.0,
    )
    controller._latest_frame = np.zeros((120, 320, 3), dtype=np.uint8)

    try:
        controller._submit_translations(update.stable_sources)
        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()
        assert controller._tracker.visible_tracks[0].display_translation is None
        assert overlay.scenes == 0
        assert not controller._context

        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()
        assert overlay.last_tracks[0].display_translation == "对夜行兽的效果 +12%"
        assert [pair.target for pair in controller._context] == ["对夜行兽的效果 +12%"]
        assert len(prompts) == 2
        assert "第1次纠正" in prompts[1]
    finally:
        controller.close()


def test_quality_correction_updates_only_tracks_still_on_the_current_scene(
    monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    original_observations = (
        OcrText(
            "石原つぼみ",
            0.99,
            ((10, 10), (250, 10), (250, 40), (10, 40)),
        ),
        OcrText(
            "水柿ツカサ",
            0.99,
            ((10, 60), (250, 60), (250, 90), (10, 90)),
        ),
        OcrText(
            "正常です。",
            0.99,
            ((10, 110), (250, 110), (250, 140), (10, 140)),
        ),
    )
    sources = controller._tracker.observe(
        original_observations,
        now=1.0,
    ).stable_sources
    semantic_started = threading.Event()
    release_semantic = threading.Event()
    calls: list[tuple[int, tuple[str, ...]]] = []

    def translate(batch, context, quality_retry_count=0):
        del context
        calls.append(
            (
                quality_retry_count,
                tuple(source.text for source in batch.items),
            )
        )
        if quality_retry_count == 1:
            semantic_started.set()
            release_semantic.wait(timeout=5)
        translations = {
            0: {
                "石原つぼみ": "石原",
                "水柿ツカサ": "水柿",
                "正常です。": "正常译文",
            },
            1: {
                "石原つぼみ": "石原次博美",
                "水柿ツカサ": "水柿司",
            },
        }
        results = tuple(
            TranslationResult(source, translations[quality_retry_count][source.text])
            for source in batch.items
        )
        suspected = (
            tuple(source for source in batch.items if source.text != "正常です。")
            if quality_retry_count == 0
            else ()
        )
        return live_runtime._TranslationWorkerResult(
            CachedTranslationOutcome(
                TranslationOutcome(results, (), suspected),
                tuple("model" for _ in results),
            ),
            started_at=1.0,
            llm_seconds=0.1,
        )

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)

    try:
        controller._submit_translations(sources)
        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()
        assert semantic_started.wait(timeout=2)
        assert next(
            track
            for track in controller._tracker.visible_tracks
            if track.text == "正常です。"
        ).display_translation == "正常译文"

        current_observations = (
            original_observations[0],
            OcrText(
                "新场景。",
                0.99,
                ((10, 60), (250, 60), (250, 90), (10, 90)),
            ),
            original_observations[2],
        )
        controller._tracker.observe(current_observations, now=2.0)
        release_semantic.set()
        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()

        tracks_by_text = {
            track.text: track for track in controller._tracker.visible_tracks
        }
        assert tracks_by_text["石原つぼみ"].display_translation == "石原次博美"
        assert tracks_by_text["新场景。"].display_translation is None
        assert tracks_by_text["正常です。"].display_translation == "正常译文"
        assert calls == [
            (0, ("石原つぼみ", "水柿ツカサ", "正常です。")),
            (1, ("石原つぼみ", "水柿ツカサ")),
        ]
        assert controller._stale_result_count == 1
    finally:
        release_semantic.set()
        controller.close()


def _two_visible_sources(controller: LiveController):
    update = controller._tracker.observe(
        (
            OcrText("待って。", 0.99, ((10, 10), (150, 10), (150, 40), (10, 40))),
            OcrText("急げ。", 0.99, ((10, 60), (150, 60), (150, 90), (10, 90))),
        ),
        now=1.0,
    )
    return update.stable_sources


def _many_visible_sources(controller: LiveController, count: int):
    observations = tuple(
        OcrText(
            f"字幕{index}です。",
            0.99,
            ((10, index * 30), (180, index * 30), (180, index * 30 + 20), (10, index * 30 + 20)),
        )
        for index in range(count)
    )
    return controller._tracker.observe(observations, now=1.0).stable_sources


def test_close_drain_drops_prior_retry_barrier_but_publishes_later_completed_batch():
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-7b",
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    first, later = _two_visible_sources(controller)
    pending_submission = live_runtime._TranslationSubmission(
        TranslationBatch((first,)),
        (),
        0,
        (0,),
        0.0,
        0.0,
        0.0,
        (None,),
        controller._session_epoch,
    )
    completed_submission = live_runtime._TranslationSubmission(
        TranslationBatch((later,)),
        (),
        0,
        (1,),
        0.0,
        0.0,
        0.0,
        (None,),
        controller._session_epoch,
    )
    completed = CachedTranslationOutcome(
        TranslationOutcome((TranslationResult(later, "后批译文"),), ()),
        ("model",),
    )
    controller._completed_translations[(0, (1,))] = live_runtime._CompletedTranslation(
        completed_submission,
        completed,
    )
    assert controller._next_publishable_translation_key() == (0, (1,))

    controller._pending_translations.append(pending_submission)
    assert controller._next_publishable_translation_key() is None
    controller._pending_translations.clear()

    controller._translation_retries.append(
        live_runtime._PendingTranslationRetry(
            pending_submission.batch,
            (),
            0,
            (0,),
            0.0,
            0.0,
            0.0,
            pending_submission.source_bounds,
            2,
        )
    )
    assert controller._next_publishable_translation_key() is None
    controller._pending_translations.append(pending_submission)
    controller._save_last_run_snapshot = lambda: None

    controller.close()

    assert controller._pending_translations == []
    assert controller._translation_retries == []
    assert any(
        track.text == later.text and track.translated_text == "后批译文"
        for track in controller._tracker.visible_tracks
    )


def test_translation_scheduler_bounds_pending_work(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
            max_concurrency=2,
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, max_batch_size=1),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    release = threading.Event()

    def translate(batch, context):
        del context
        release.wait(timeout=5)
        return _successful_worker_result(batch)

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    sources = _many_visible_sources(controller, 10)

    try:
        controller._submit_translations(sources)

        assert len(controller._translation_futures) == 2
        assert len(controller._pending_translations) == 4
        assert len(controller._scheduled_translation_keys()) == 6

        controller._queue_untranslated_visible_sources()
        assert len(controller._translation_futures) == 2
        assert len(controller._pending_translations) == 4
    finally:
        release.set()
        controller.close()


def test_pending_translation_is_replaced_by_latest_track_revision(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
            max_concurrency=1,
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, max_batch_size=1),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    release_first = threading.Event()
    calls: list[str] = []

    def translate(batch, context):
        del context
        text = batch.items[0].text
        calls.append(text)
        if text == "先处理。":
            release_first.wait(timeout=5)
        return _successful_worker_result(batch)

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    initial = controller._tracker.observe(
        (
            OcrText("先处理。", 0.99, ((10, 10), (150, 10), (150, 40), (10, 40))),
            OcrText("旧识别。", 0.99, ((10, 60), (150, 60), (150, 90), (10, 90))),
        ),
        now=1.0,
    )

    try:
        controller._submit_translations(initial.stable_sources)
        revised = controller._tracker.observe(
            (
                OcrText("先处理。", 0.99, ((10, 10), (150, 10), (150, 40), (10, 40))),
                OcrText("最新识别。", 0.99, ((10, 60), (150, 60), (150, 90), (10, 90))),
            ),
            now=1.1,
        )
        controller._submit_translations(revised.stable_sources)

        assert [
            submission.batch.items[0].text
            for submission in controller._pending_translations
        ] == ["最新识别。"]
        assert controller._translation_coalesced_count == 1

        release_first.set()
        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()
        next(iter(controller._translation_futures)).result(timeout=2)
        controller._collect_translations()

        assert calls == ["先处理。", "最新识别。"]
        assert [
            track.translated_text for track in controller._tracker.visible_tracks
        ] == ["译文：先处理。", "译文：最新识别。"]
    finally:
        release_first.set()
        controller.close()


def test_deferred_visible_text_returns_when_queue_has_capacity(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
            max_concurrency=1,
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, max_batch_size=1),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    calls: list[str] = []

    def translate(batch, context):
        del context
        calls.extend(source.text for source in batch.items)
        return _successful_worker_result(batch)

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    sources = _many_visible_sources(controller, 7)
    controller._submit_translations(sources)

    for _ in range(20):
        for future in tuple(controller._translation_futures):
            future.result(timeout=2)
        controller._collect_translations()
        controller._queue_untranslated_visible_sources()
        controller._dispatch_translation_work()
        if all(
            track.translated_text is not None
            for track in controller._tracker.visible_tracks
        ):
            break

    assert set(calls) == {source.text for source in sources}
    assert all(
        track.translated_text is not None
        for track in controller._tracker.visible_tracks
    )
    assert controller._pending_translations == []
    controller.close()


@pytest.mark.parametrize("snapshot_mode", [False, True])
def test_completion_timer_refills_shared_queue_without_new_frame(
    monkeypatch, snapshot_mode,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
            max_concurrency=1,
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, max_batch_size=1),
    )
    capture = FakeCapture()
    capture.latest_frame = lambda: pytest.fail("completion must not poll capture")
    controller = LiveController(
        config,
        capture=capture,
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    controller._snapshot_mode = snapshot_mode
    controller._snapshot_running = snapshot_mode
    sources = _many_visible_sources(controller, 9)
    calls: list[str] = []

    def translate(batch, context):
        del context
        calls.extend(source.text for source in batch.items)
        return _successful_worker_result(batch)

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    try:
        controller._submit_translations(sources)
        assert len(controller._pending_translations) > 0

        deadline = live_runtime.time.monotonic() + 3
        while any(
            track.translated_text is None
            for track in controller._tracker.visible_tracks
        ):
            assert live_runtime.time.monotonic() < deadline
            active = tuple(controller._translation_futures)
            assert active, "the shared transaction should admit the next batch"
            active[0].result(timeout=2)
            # Even a completed future is pending until the shared advancement
            # collects it. Reading progress cannot dispatch or publish work.
            before = (tuple(controller._translation_futures), tuple(controller._pending_translations),
                      tuple(track.translated_text for track in controller._tracker.visible_tracks))
            snapshot = controller.processing_session.snapshot()
            assert snapshot.pending and not snapshot.terminal
            assert controller.processing_session.snapshot() == snapshot
            assert before == (tuple(controller._translation_futures), tuple(controller._pending_translations),
                              tuple(track.translated_text for track in controller._tracker.visible_tracks))
            controller._completion_timer.timeout.emit()

        assert calls == [source.text for source in sources]
        assert controller._pending_translations == []
        assert controller._translation_futures == {}
        assert not controller.processing_session.snapshot().pending
        assert controller.processing_session.snapshot().terminal
    finally:
        controller.close()


def test_concurrent_batches_publish_in_top_to_bottom_order(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
            max_concurrency=2,
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, max_batch_size=1),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    update = controller._tracker.observe(
        (
            OcrText("下方。", 0.99, ((10, 60), (150, 60), (150, 90), (10, 90))),
            OcrText("上方。", 0.99, ((10, 10), (150, 10), (150, 40), (10, 40))),
        ),
        now=1.0,
    )
    release_top = threading.Event()
    bottom_completed = threading.Event()

    def translate(batch, context):
        del context
        if batch.items[0].text == "上方。":
            release_top.wait(timeout=5)
        else:
            bottom_completed.set()
        return _successful_worker_result(batch)

    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    # Deliberately pass the sources in reverse to verify the runtime does not
    # depend on PaddleOCR's result order.
    controller._submit_translations(tuple(reversed(update.stable_sources)))
    futures_by_text = {
        submission.batch.items[0].text: future
        for future, submission in controller._translation_futures.items()
    }

    try:
        assert bottom_completed.wait(timeout=2)
        futures_by_text["下方。"].result(timeout=2)
        assert not futures_by_text["上方。"].done()

        controller._collect_translations()
        assert all(
            track.translated_text is None
            for track in controller._tracker.visible_tracks
        )
        assert tuple(controller._context) == ()
        assert [pair.source for pair in controller._context_snapshot()] == ["下方。"]
        assert len(controller._completed_translations) == 1

        follow_up_update = controller._tracker.observe(
            (
                OcrText("上方。", 0.99, ((10, 10), (150, 10), (150, 40), (10, 40))),
                OcrText("下方。", 0.99, ((10, 60), (150, 60), (150, 90), (10, 90))),
                OcrText("后续。", 0.99, ((10, 110), (150, 110), (150, 140), (10, 140))),
            ),
            now=1.1,
        )
        controller._submit_translations(follow_up_update.stable_sources)
        follow_up_future, follow_up = next(
            (future, submission)
            for future, submission in controller._translation_futures.items()
            if submission.batch.items[0].text == "后续。"
        )
        assert [pair.source for pair in follow_up.context] == ["下方。"]

        release_top.set()
        futures_by_text["上方。"].result(timeout=2)
        follow_up_future.result(timeout=2)
        controller._collect_translations()

        assert [
            track.translated_text for track in controller._tracker.visible_tracks
        ] == ["译文：上方。", "译文：下方。", "译文：后续。"]
        assert [pair.source for pair in controller._context] == [
            "上方。",
            "下方。",
            "后续。",
        ]
        assert controller._early_context == {}
        assert controller._completed_translations == {}
    finally:
        release_top.set()
        controller.close()


def test_protocol_failure_splits_batch_and_recovers_every_visible_text(
    monkeypatch,
    capsys,
) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, max_batch_size=8),
    )
    control = FakeControl()
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=control,
        app=app,
    )
    clock = [100.0]
    calls: list[tuple[str, ...]] = []

    def translate(batch, context):
        calls.append(tuple(source.text for source in batch.items))
        if len(batch.items) > 1:
            raise TranslationProtocolError("缺少 id")
        return _successful_worker_result(batch)

    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    controller._submit_translations(_two_visible_sources(controller))
    next(iter(controller._translation_futures)).exception(timeout=2)

    controller._collect_translations()

    # A deterministic protocol split is eligible immediately. The dispatcher
    # still enforces max_concurrency when it starts the child requests.
    assert controller._translation_retries == []
    assert len(controller._translation_futures) == 2
    assert control.status == "翻译格式异常，正在自动恢复"
    assert control.detail == "缺少 id"
    captured = capsys.readouterr()
    assert "翻译协议偏差，正在自动恢复：缺少 id" in captured.err
    assert "翻译错误：" not in captured.err
    for future in tuple(controller._translation_futures):
        future.result(timeout=2)
    controller._collect_translations()

    assert calls[0] == ("待って。", "急げ。")
    assert set(calls[1:]) == {("待って。",), ("急げ。",)}
    assert {track.translated_text for track in controller._tracker.visible_tracks} == {
        "译文：待って。",
        "译文：急げ。",
    }
    assert controller._translation_failure_count == 0
    controller.close()


def test_split_retries_share_the_configured_concurrency_limit(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
            max_concurrency=1,
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, max_batch_size=8),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [300.0]
    calls: list[int] = []

    def translate(batch, context):
        del context
        calls.append(len(batch.items))
        if len(batch.items) > 1:
            raise TranslationProtocolError("缺少 id")
        return _successful_worker_result(batch)

    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    controller._submit_translations(_two_visible_sources(controller))
    next(iter(controller._translation_futures)).exception(timeout=2)
    controller._collect_translations()

    assert len(controller._translation_retries) == 1
    assert len(controller._translation_futures) == 1
    assert controller._translation_retries[0].ready_at == 300.0
    clock[0] = 300.0
    controller._submit_ready_translation_retries()
    assert len(controller._translation_futures) == 1
    assert len(controller._translation_retries) == 1

    next(iter(controller._translation_futures)).result(timeout=2)
    controller._collect_translations()
    assert len(controller._translation_futures) == 1
    assert controller._translation_retries == []

    next(iter(controller._translation_futures)).result(timeout=2)
    controller._collect_translations()

    assert calls == [2, 1, 1]
    assert all(
        track.translated_text is not None
        for track in controller._tracker.visible_tracks
    )
    controller.close()


@pytest.mark.parametrize("max_attempts", [1, 2])
def test_translation_retry_reads_runtime_policy(monkeypatch, max_attempts) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(base_url="http://server.test/v1", model="test"),
        live=LiveConfig(stable_observations=1, stable_ms=0),
    )
    control = FakeControl()
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=control,
        app=app,
    )
    clock = [200.0]
    error = TranslationTransportError("HTTP 503")
    translate = Mock(side_effect=error)
    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(live_runtime, "_MAX_TRANSLATION_ATTEMPTS", max_attempts)
    monkeypatch.setattr(live_runtime, "_TRANSLATION_RETRY_BASE_SECONDS", 2.0)
    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)

    try:
        source, _ = _two_visible_sources(controller)
        controller._submit_translations((source,))
        assert next(iter(controller._translation_futures)).exception(timeout=2) is error
        controller._collect_translations()

        if max_attempts == 2:
            clock[0] = 201.0
            controller._dispatch_translation_work()
            assert not controller._translation_futures
            clock[0] = 202.0
            controller._dispatch_translation_work()
            assert next(iter(controller._translation_futures)).exception(timeout=2) is error
            controller._collect_translations()

        assert translate.call_count == max_attempts
        assert controller._translation_retry_count == max_attempts - 1
        assert controller._translation_failure_count == 1
        assert controller._translation_retries == []
        assert control.status == "翻译服务异常，屏幕保留原文"
    finally:
        controller.close()


def test_http_500_retries_same_batch_once_then_splits(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, max_batch_size=8),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    clock = [200.0]
    calls: list[int] = []

    def translate(batch, context):
        calls.append(len(batch.items))
        if len(calls) <= 2:
            raise TranslationTransportError("HTTP 500")
        return _successful_worker_result(batch)

    monkeypatch.setattr(live_runtime.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(controller, "_translate_blocking_timed", translate)
    controller._submit_translations(_two_visible_sources(controller))
    next(iter(controller._translation_futures)).exception(timeout=2)
    controller._collect_translations()

    assert len(controller._translation_retries) == 1
    assert len(controller._translation_retries[0].batch.items) == 2
    clock[0] = 200.36
    controller._submit_ready_translation_retries()
    next(iter(controller._translation_futures)).exception(timeout=2)
    controller._collect_translations()

    assert len(controller._translation_retries) == 2
    assert [len(item.batch.items) for item in controller._translation_retries] == [1, 1]
    clock[0] = 200.72
    controller._submit_ready_translation_retries()
    for future in tuple(controller._translation_futures):
        future.result(timeout=2)
    controller._collect_translations()

    assert calls == [2, 2, 1, 1]
    assert all(
        track.translated_text is not None
        for track in controller._tracker.visible_tracks
    )
    controller.close()


def test_late_result_reattaches_when_same_text_moves_to_a_new_track(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="hy-mt1.5-1.8b",
        ),
        live=LiveConfig(stable_observations=1, stable_ms=0, clear_after_ms=0),
    )
    controller = LiveController(
        config,
        capture=FakeCapture(),
        ocr=FakeOcr(),
        overlay=FakeOverlay(),
        control=FakeControl(),
        app=app,
    )
    monkeypatch.setattr(
        controller,
        "_translate_blocking_timed",
        lambda batch, context: _successful_worker_result(batch),
    )
    old_update = controller._tracker.observe(
        (OcrText("待って。", 0.99, ((10, 10), (150, 10), (150, 40), (10, 40))),),
        now=1.0,
    )
    old_source = old_update.stable_sources[0]
    controller._submit_translations((old_source,))
    next(iter(controller._translation_futures)).result(timeout=2)

    controller._tracker.observe((), now=2.0)
    new_update = controller._tracker.observe(
        (OcrText("待って。", 0.99, ((500, 200), (650, 200), (650, 230), (500, 230))),),
        now=2.1,
    )
    assert new_update.stable_sources[0].track_id != old_source.track_id

    controller._collect_translations()

    assert controller._tracker.visible_tracks[0].translated_text == "译文：待って。"
    assert controller._reattached_result_count == 1
    assert controller._stale_result_count == 0
    controller.close()
