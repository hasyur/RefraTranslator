from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import game_screen_translator.live.snapshot as snapshot_module
from game_screen_translator.live.snapshot import (
    CacheHit,
    LastRunSnapshot,
    SnapshotCaptureGeometry,
    SnapshotEntry,
    load_snapshot,
    new_snapshot,
    save_snapshot,
    snapshot_path,
)
from game_screen_translator.config import AppConfig, TranslationConfig
from game_screen_translator.domain import TranslationResult
from game_screen_translator.live.runtime import LiveController
from game_screen_translator.ocr.types import OcrText
from game_screen_translator.profiles import create_game_profile


class _Capture:
    region = (0, 0, 320, 120)
    active_backend = "fake"

    def close(self) -> None:
        pass


class _Ocr:
    def recognize_frame(self, _frame):
        return ()


class _Overlay:
    def set_scene(self, _frame, _tracks) -> None:
        self.last_tracks = _tracks


class _Control:
    def set_status(self, *_args) -> None:
        pass

    def set_latency(self, *_args) -> None:
        pass


def _controller_with_profile(tmp_path):
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    config = AppConfig(
        translation=TranslationConfig(
            base_url="http://server.test/v1",
            model="test-model",
        )
    )
    profile = create_game_profile(tmp_path / "config.toml", config, "demo")
    return LiveController(
        config,
        capture=_Capture(),
        ocr=_Ocr(),
        overlay=_Overlay(),
        control=_Control(),
        app=app,
        profile=profile,
    )


def _snapshot(source: str = "原文") -> LastRunSnapshot:
    return new_snapshot(
        (
            SnapshotEntry(
                track_id="track-1",
                revision=2,
                source_text=source,
                translated_text="译文",
                confidence=0.98,
                bounds=(10, 20, 110, 60),
            ),
        ),
        (CacheHit("命中原文", 3),),
        ocr_peak_seconds=0.125,
        llm_peak_seconds=1.75,
    )


def test_snapshot_round_trips_one_bounded_run(tmp_path) -> None:
    written = save_snapshot(tmp_path, _snapshot())

    assert written == snapshot_path(tmp_path)
    restored = load_snapshot(tmp_path)
    assert restored is not None
    assert restored.entries[0].source_text == "原文"
    assert restored.entries[0].bounds == (10, 20, 110, 60)
    assert restored.cache_hits == (CacheHit("命中原文", 3),)
    assert restored.ocr_peak_seconds == 0.125
    assert restored.llm_peak_seconds == 1.75
    assert restored.capture_geometry is None
    assert "capture_geometry" not in restored.to_dict()


def test_new_snapshot_atomically_replaces_previous_content(tmp_path) -> None:
    save_snapshot(tmp_path, _snapshot("旧原文"))
    save_snapshot(tmp_path, _snapshot("新原文"))

    restored = load_snapshot(tmp_path)
    assert restored is not None
    assert [entry.source_text for entry in restored.entries] == ["新原文"]
    assert not list(tmp_path.glob(".last_run_snapshot.json.*.tmp"))


def test_snapshot_writes_same_directory_temp_before_atomic_replace(
    tmp_path, monkeypatch
) -> None:
    real_replace = snapshot_module.os.replace
    observed: dict[str, Path] = {}

    def record_replace(temporary_name, target_name) -> None:
        temporary_path = Path(temporary_name)
        target_path = Path(target_name)
        observed["temporary"] = temporary_path
        observed["target"] = target_path
        assert temporary_path.parent == tmp_path
        assert temporary_path.is_file()
        real_replace(temporary_path, target_path)

    monkeypatch.setattr(snapshot_module.os, "replace", record_replace)

    save_snapshot(tmp_path, _snapshot())

    assert observed["target"] == snapshot_path(tmp_path)
    assert not observed["temporary"].exists()


def test_snapshot_cleans_temp_after_atomic_replace_failure(tmp_path, monkeypatch) -> None:
    save_snapshot(tmp_path, _snapshot("旧原文"))
    path = snapshot_path(tmp_path)
    previous_content = path.read_text(encoding="utf-8")
    temporary_path: Path | None = None

    def fail_replace(temporary_name, _target_name) -> None:
        nonlocal temporary_path
        temporary_path = Path(temporary_name)
        assert temporary_path.is_file()
        raise OSError("模拟原子替换失败")

    monkeypatch.setattr(snapshot_module.os, "replace", fail_replace)

    with pytest.raises(OSError, match="模拟原子替换失败"):
        save_snapshot(tmp_path, _snapshot("新原文"))

    assert temporary_path is not None
    assert not temporary_path.exists()
    assert path.read_text(encoding="utf-8") == previous_content
    assert not list(tmp_path.glob(".last_run_snapshot.json.*.tmp"))


def test_malformed_snapshot_is_unavailable(tmp_path) -> None:
    path = snapshot_path(tmp_path)
    path.write_text(json.dumps({"version": 999}), encoding="utf-8")

    assert load_snapshot(tmp_path) is None


@pytest.mark.parametrize(
    ("field", "value"),
    (("track_id", 7), ("revision", "new"), ("confidence", "high"), ("bounds", 4)),
)
def test_malformed_snapshot_values_fail_closed(tmp_path, field, value) -> None:
    payload = _snapshot().to_dict()
    payload["entries"][0][field] = value
    snapshot_path(tmp_path).write_text(json.dumps(payload), encoding="utf-8")

    assert load_snapshot(tmp_path) is None


@pytest.mark.parametrize("region", [(100, 200, 500, 1100), (100, 200, 500, 500)])
def test_snapshot_rejects_out_of_screen_or_inconsistent_capture_geometry(tmp_path, region) -> None:
    payload = _snapshot().to_dict()
    payload["canvas_size"] = [800, 300]
    payload["capture_geometry"] = {"screen_size": [1920, 1080], "region": list(region)}
    snapshot_path(tmp_path).write_text(json.dumps(payload), encoding="utf-8")

    assert load_snapshot(tmp_path) is None


def test_snapshot_rejects_unbounded_entries() -> None:
    entries = tuple(
        SnapshotEntry(
            track_id=f"track-{index}",
            revision=0,
            source_text="原文",
            translated_text="译文",
            confidence=1.0,
            bounds=(0, 0, 1, 1),
        )
        for index in range(129)
    )

    try:
        new_snapshot(entries, (), ocr_peak_seconds=None, llm_peak_seconds=None)
    except ValueError as exc:
        assert "数量" in str(exc)
    else:  # pragma: no cover - assertion keeps the boundary explicit
        raise AssertionError("unbounded snapshot unexpectedly accepted")


def test_runtime_snapshot_uses_published_tracks_and_latency_peaks(tmp_path) -> None:
    controller = _controller_with_profile(tmp_path)
    update = controller._tracker.observe(
        (OcrText("原文", 0.9, ((10, 20), (110, 20), (110, 60), (10, 60))),),
        1.0,
    )
    source = update.stable_sources[0]
    controller._tracker.apply_translations((TranslationResult(source, "译文"),))
    controller._latency_stats.record_ocr(0.25)
    controller._latency_stats.record_translation(
        stability_seconds=0.1,
        queue_seconds=0.2,
        llm_seconds=0.75,
        total_seconds=1.1,
        batch_size=1,
    )
    controller._cache_hit_ranking["原文"] = 4

    controller._save_last_run_snapshot()
    restored = load_snapshot(controller._profile.directory)
    controller.close()

    assert restored is not None
    assert restored.entries[0].translated_text == "译文"
    assert restored.ocr_peak_seconds == 0.25
    assert restored.llm_peak_seconds == 0.75
    assert restored.cache_hits == (CacheHit("原文", 4),)


def _publish_translated_scene(controller: LiveController, frame_width: int = 800) -> None:
    controller._capture.region = (100, 200, 900, 500)
    controller._capture.output_size = (1920, 1080)
    controller._observe_capture_geometry()
    update = controller._tracker.observe(
        (OcrText("局部原文", 0.9, ((10, 20), (110, 20), (110, 60), (10, 60))),),
        1.0,
    )
    controller._tracker.apply_translations(
        (TranslationResult(update.stable_sources[0], "局部译文"),)
    )
    controller._publish_scene(
        np.zeros((300, frame_width, 3), dtype=np.uint8), controller._tracker.visible_tracks
    )


@pytest.mark.parametrize("frame_width", [800, 799])
@pytest.mark.parametrize("detect_change_before_close", [False, True])
def test_normal_close_keeps_last_published_geometry_after_capture_moves(
    tmp_path, frame_width, detect_change_before_close,
) -> None:
    controller = _controller_with_profile(tmp_path)
    _publish_translated_scene(controller, frame_width)
    assert controller._overlay.last_tracks

    # The new capture region has the same dimensions but a different origin.
    controller._capture.output_size = (2560, 1440)
    controller._capture.region = (300, 450, 1100, 750)
    if detect_change_before_close:
        controller._collect_completed_work(advance_processing=False)
        assert controller._overlay.last_tracks == ()
    controller.close()

    restored = load_snapshot(controller._profile.directory)
    assert controller._tracker.visible_tracks == ()
    assert controller._overlay.last_tracks == ()
    assert restored is not None
    assert restored.entries[0].source_text == "局部原文"
    assert restored.canvas_size == (frame_width, 300)
    assert restored.capture_geometry == (
        SnapshotCaptureGeometry((1920, 1080), (100, 200, 900, 500))
        if frame_width == 800 else None
    )


@pytest.mark.parametrize("end_attempt", ["reset", "invalidate", "fatal"])
def test_abandoned_or_fatal_attempt_does_not_replace_the_previous_snapshot(
    tmp_path, end_attempt,
) -> None:
    controller = _controller_with_profile(tmp_path)
    previous = _snapshot("上次完整运行")
    save_snapshot(controller._profile.directory, previous)
    _publish_translated_scene(controller)

    if end_attempt == "reset":
        controller._reset_processing_attempt()
    elif end_attempt == "invalidate":
        controller._invalidate_mouse_dwell_request()
    else:
        controller._fatal("模拟采集异常")
    controller.close()

    assert load_snapshot(controller._profile.directory) == previous


def test_runtime_snapshot_cache_top5_has_stable_tie_order(tmp_path) -> None:
    controller = _controller_with_profile(tmp_path)
    update = controller._tracker.observe(
        (OcrText("原文", 0.9, ((10, 20), (110, 20), (110, 60), (10, 60))),),
        1.0,
    )
    source = update.stable_sources[0]
    controller._tracker.apply_translations((TranslationResult(source, "译文"),))
    # This counter is populated only for automatic origins by the runtime;
    # ties must still be deterministic and manual/inflight results never enter it.
    controller._cache_hit_ranking.update(
        {
            "zeta": 2,
            "alpha": 2,
            "middle": 2,
            "one": 1,
            "two": 1,
            "three": 1,
            "manual-only": 99,
        }
    )
    controller._cache_hit_ranking.pop("manual-only")
    controller._save_last_run_snapshot()

    restored = load_snapshot(controller._profile.directory)
    controller.close()

    assert restored is not None
    assert restored.cache_hits == (
        CacheHit("alpha", 2),
        CacheHit("middle", 2),
        CacheHit("zeta", 2),
        CacheHit("one", 1),
        CacheHit("three", 1),
    )
