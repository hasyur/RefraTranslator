from __future__ import annotations

import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtWidgets import QApplication

from game_screen_translator.branding import PRODUCT_NAME
from game_screen_translator.config import TranslationConfig, load_config
from game_screen_translator.gui import device_probe, live_process, workbench_controller
from game_screen_translator.gui.backend_tasks import ApiModelDiscovery, LocalModelTasks
from game_screen_translator.gui.last_run import (
    canvas_size,
    peak_text,
    snapshot_cache_hits,
    snapshot_entries,
    snapshot_status,
)
from game_screen_translator.gui.profile_drafts import (
    ProfileDrafts,
    draft_rows_from_variant,
    pairs_from_variant,
)
from game_screen_translator.gui.workbench_controller import WorkbenchController
from game_screen_translator.live.snapshot import (
    CacheHit,
    LastRunSnapshot,
    SnapshotEntry,
)
from game_screen_translator.profiles import create_game_profile
from game_screen_translator.translation.local_backend import (
    BUILTIN_MODELS,
    LocalBackendDownloadCancelled,
)


@pytest.fixture
def owner():
    app = QApplication.instance() or QApplication([])
    parent = QObject()
    yield parent
    app.processEvents()


@pytest.fixture
def controller(tmp_path, owner):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '[translation]\nbase_url = "https://api.example.test/v1"\nmodel = "original"\n',
        encoding="utf-8",
    )
    create_game_profile(config_path, load_config(config_path), "game")
    workbench = WorkbenchController(config_path, probe_ocr_devices=False)
    yield workbench
    workbench.shutdown()


def test_field_properties_keep_decorated_qt_metadata():
    meta = WorkbenchController.staticMetaObject

    for name, type_name, notify in (
        ("currentPage", "QString", b"stateChanged()"),
        ("currentProfileIndex", "int", b"profilesChanged()"),
        ("downloadProgress", "int", b"stateChanged()"),
    ):
        prop = meta.property(meta.indexOfProperty(name))
        assert prop.isReadable() and prop.isWritable()
        assert not prop.isConstant()
        assert prop.typeName() == type_name
        assert bytes(prop.notifySignal().methodSignature()) == notify

    assert meta.property(meta.indexOfProperty("telemetryAvailable")).isConstant()
    slot = meta.method(meta.indexOfSlot("setCaptureRegion(int,int,int,int)"))
    assert slot.typeName() == "bool"


@pytest.mark.parametrize("first_attempt", ["success", "probe-error", "save-false"])
def test_start_live_blocks_queued_reentry_and_allows_retry(
    controller, monkeypatch, first_attempt
):
    probes = []
    launches = []
    child = SimpleNamespace(pid=1234, poll=lambda: None)
    controller.setBackend("external")

    def validate(device):
        probes.append(device)
        if len(probes) == 1 and first_attempt == "probe-error":
            raise RuntimeError("OCR device check failed")
        return "OCR ready"

    monkeypatch.setattr(workbench_controller, "_validate_ocr_device_isolated", validate)
    monkeypatch.setattr(
        workbench_controller.subprocess,
        "Popen",
        lambda *args, **kwargs: launches.append(args) or child,
    )
    monkeypatch.setattr(
        controller, "saveAll", lambda: len(probes) != 1 or first_attempt != "save-false"
    )

    QTimer.singleShot(0, controller.toggleLive)
    controller.startLive()

    assert len(probes) == 1
    if first_attempt != "success":
        assert not launches
        assert controller._live_process is None
        controller.startLive()
        assert len(probes) == 2
    assert len(launches) == 1
    assert controller._live_process is child


@pytest.mark.parametrize(
    "change",
    ["switch", "switch-back", "delete-fallback", "delete-last", "create-refresh-fails"],
)
def test_start_live_cancels_after_queued_profile_change(controller, monkeypatch, change):
    original_id = controller.currentProfileId
    if change in {"switch", "switch-back", "delete-fallback"}:
        controller.createProfile("other")
        other_id = controller.currentProfileId
        controller.selectProfile(controller.profileIds.index(original_id))
    controller.setBackend("external")
    controller._ocr_device = "gpu:0"
    probes = []
    saves = []
    launches = []
    notices = []
    child = SimpleNamespace(pid=1234, poll=lambda: None)
    save_all = controller.saveAll
    controller.noticeRaised.connect(notices.append)

    def save():
        saves.append(controller.currentProfileId)
        return save_all()

    def validate(device):
        probes.append(device)
        if device == "gpu:0":
            raise RuntimeError("original OCR device is unavailable")
        return "OCR ready"

    def change_profile():
        if change.startswith("delete"):
            controller.deleteProfile(original_id)
        elif change == "create-refresh-fails":
            with monkeypatch.context() as patch:
                patch.setattr(controller._drafts, "refresh", lambda *_: False)
                controller.createProfile("unloaded")
        else:
            controller.selectProfile(controller.profileIds.index(other_id))
            if change == "switch-back":
                controller.selectProfile(controller.profileIds.index(original_id))
        if controller.currentProfileId:
            controller.setBackend("external")
            controller.setModel("unsaved-after-profile-change")
            controller._ocr_device = "gpu:1"

    monkeypatch.setattr(controller, "saveAll", save)
    monkeypatch.setattr(
        workbench_controller,
        "_validate_ocr_device_isolated",
        validate,
    )
    monkeypatch.setattr(
        workbench_controller.subprocess,
        "Popen",
        lambda arguments, **kwargs: launches.append(arguments) or child,
    )

    QTimer.singleShot(0, change_profile)
    controller.startLive()

    if change in {"delete-last", "create-refresh-fails"}:
        expected_id = ""
    elif change == "switch-back":
        expected_id = original_id
    else:
        expected_id = other_id
    assert controller.currentProfileId == expected_id
    assert not probes
    assert not (saves or launches), {"saves": saves, "launches": launches}
    assert controller._live_process is None
    assert "Profile" in notices[-1] and "重新点击开始" in notices[-1]
    if expected_id:
        assert controller.model == "unsaved-after-profile-change"
        assert controller.settingsDirty
        assert controller._drafts.config.translation.model != controller.model
    else:
        controller.createProfile("replacement")
        controller.setBackend("external")
        controller._ocr_device = "gpu:1"

    # The cancelled attempt must release the guard for a fresh explicit start.
    controller.startLive()

    assert probes == ["gpu:1"]
    assert saves == [controller.currentProfileId]
    assert len(launches) == 1
    assert launches[0][launches[0].index("--profile") + 1] == controller.currentProfileId
    assert controller._live_process is child


@pytest.mark.parametrize("action", ["refresh", "save-glossary", "save-corrections"])
def test_start_live_allows_queued_update_of_same_profile(controller, monkeypatch, action):
    controller.setBackend("external")
    assert controller.saveAll()
    original_id = controller.currentProfileId
    probes = []
    launches = []
    errors = []
    notices = []
    child = SimpleNamespace(pid=1234, poll=lambda: None)
    controller.errorRaised.connect(lambda *error: errors.append(error))
    controller.noticeRaised.connect(notices.append)

    def update_profile():
        if action == "refresh":
            controller.refreshProfiles()
        elif action == "save-glossary":
            controller.saveGlossary([{"source": "name", "target": "名字"}])
        else:
            controller.saveCorrections([{"source": "name", "target": "名字"}])

    monkeypatch.setattr(
        workbench_controller,
        "_validate_ocr_device_isolated",
        lambda device: probes.append(device) or "OCR ready",
    )
    monkeypatch.setattr(
        workbench_controller.subprocess,
        "Popen",
        lambda arguments, **kwargs: launches.append(arguments) or child,
    )

    QTimer.singleShot(0, update_profile)
    controller.startLive()

    assert controller.currentProfileId == original_id
    assert len(probes) == 1
    assert len(launches) == 1
    assert launches[0][launches[0].index("--profile") + 1] == original_id
    assert controller._live_process is child
    assert not errors
    assert not any("启动已取消" in notice for notice in notices)


def test_live_process_reads_ready_log_then_preserves_snapshot_on_force_stop(
    tmp_path,
    owner,
    monkeypatch,
):
    events = []
    clock = SimpleNamespace(now=1.0)
    monkeypatch.setattr(
        live_process, "time", SimpleNamespace(monotonic=lambda: clock.now)
    )
    live = live_process.LiveProcess(
        owner,
        tmp_path / "config.toml",
        emit_state=lambda: events.append("state"),
        set_status=lambda text, tone: events.append((text, tone)),
        show_error=lambda *_: pytest.fail("unexpected live error"),
        read_log=live_process._log_tail,
        refresh_cache_stats=lambda: events.append("stats"),
        ready=lambda: events.append("ready"),
        finished=lambda reload_snapshot: events.append(("finished", reload_snapshot)),
        failed=lambda: pytest.fail("expected a force stop"),
    )
    child = SimpleNamespace(exit_code=None)
    child.poll = lambda: child.exit_code
    child.terminate = lambda: setattr(child, "exit_code", 1)
    live.process = child
    live.waiting_for_ready = True
    live.log_path.parent.mkdir()
    live.log_path.write_text(
        f"previous lines\n[{PRODUCT_NAME} Live] ready\n", encoding="utf-8"
    )

    live.poll()
    assert live.run_phase == "running"
    assert events[-1] == "ready"
    assert live.stop(lambda process: process is child)
    assert live.run_phase == "stopping"
    assert not live.stop(lambda _: pytest.fail("shutdown already requested"))
    clock.now += 5.0
    live.poll()
    assert live.start_button_text == "强制停止"
    assert live.stop(lambda _: pytest.fail("force stop should terminate the child"))
    live.poll()

    assert live.process is None
    assert live.run_phase == "stopped"
    assert events.index("stats") < events.index(("finished", False))


def test_late_ready_does_not_interrupt_stopping(controller, monkeypatch):
    ready = []
    controller.liveReady.connect(lambda: ready.append(True))
    clock = SimpleNamespace(now=1.0)
    monkeypatch.setattr(live_process, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(workbench_controller, "_request_live_graceful_shutdown", lambda _: True)
    child = SimpleNamespace(exit_code=None)
    child.poll = lambda: child.exit_code
    child.terminate = lambda: setattr(child, "exit_code", 1)
    controller._live_process = child
    controller._live_waiting_for_ready = True
    log = controller._live_log_path
    log.parent.mkdir()

    assert controller.stopLive()
    log.write_text(f"[{PRODUCT_NAME} Live] ready\n", encoding="utf-8")
    controller._check_live_process()

    assert controller.runPhase == "stopping"
    assert controller.startButtonText == "正在保存并停止…"
    assert not ready
    clock.now += 5.0
    controller._check_live_process()
    assert controller.startButtonText == "强制停止"
    assert controller.stopLive()
    controller._check_live_process()
    assert controller.runState == "已强制停止"
    assert not ready


@pytest.mark.parametrize(
    ("code", "forced", "run_state", "expected_events"),
    [
        (0, False, "已停止", ["stats", "snapshot", "finished"]),
        (7, True, "已强制停止", ["stats", "finished"]),
        (7, False, "异常退出", ["stats", "failed", "error"]),
    ],
)
def test_stop_reaps_child_that_exited_before_poll(
    controller, monkeypatch, code, forced, run_state, expected_events
):
    events = []
    errors = []
    monkeypatch.setattr(controller._live, "_refresh_cache_stats_silently", lambda: events.append("stats"))
    monkeypatch.setattr(controller, "_reload_last_run_snapshot", lambda: events.append("snapshot"))
    monkeypatch.setattr(
        workbench_controller, "_request_live_graceful_shutdown",
        lambda _: pytest.fail("child already exited"),
    )
    controller.liveFinished.connect(lambda: events.append("finished"))
    controller.liveFailed.connect(lambda: events.append("failed"))
    controller.errorRaised.connect(lambda title, detail: errors.append((title, detail)))
    controller.errorRaised.connect(lambda *_: events.append("error"))
    controller._live_process = SimpleNamespace(poll=lambda: code)
    controller._live_force_stop_requested = forced
    controller._live_monitor.start()

    assert not controller.stopLive()
    controller._check_live_process()

    assert controller._live_process is None
    assert not controller._live_monitor.isActive()
    assert controller.runState == run_state
    assert events == expected_events
    if code and not forced:
        assert errors[0][0] == "实时翻译进程异常退出"
        assert f"退出码：{code}" in errors[0][1]


def test_device_probe_rejects_duplicate_starts_and_times_out(
    tmp_path, owner, monkeypatch
):
    reports = []
    launches = []
    terminated = []
    process = SimpleNamespace(
        poll=lambda: None, terminate=lambda: terminated.append(True)
    )
    clock = SimpleNamespace(now=1.0)
    monkeypatch.setattr(
        device_probe, "time", SimpleNamespace(monotonic=lambda: clock.now)
    )
    monkeypatch.setattr(
        device_probe.subprocess,
        "Popen",
        lambda *args, **options: launches.append((args, options)) or process,
    )
    probe = device_probe.OcrDeviceProbe(
        owner,
        tmp_path / "config.toml",
        completed=lambda devices, error: reports.append((devices, error)),
        set_status=lambda *_: None,
        parse_output=device_probe._parse_ocr_device_probe_output,
    )

    probe.start()
    probe.start()
    assert len(launches) == 1
    assert launches[0][1]["cwd"] == tmp_path
    probe.poll()
    assert not reports
    clock.now += 20
    probe.poll()
    probe.shutdown()

    assert terminated == [True]
    assert reports == [((), "硬件检测超过 20 秒，已停止")]


def test_api_model_discovery_uses_latest_draft_when_reply_arrives(owner):
    model = [""]
    requests = []
    callbacks = []
    notices = []
    discovery = ApiModelDiscovery(
        owner,
        "",
        get_model=lambda: model[0],
        select_model=lambda value: model.__setitem__(0, value),
        emit_state=lambda: None,
        notice=lambda text, tone: notices.append((text, tone)),
        show_error=lambda *_: pytest.fail("unexpected API error"),
    )
    deleted = []
    reply = SimpleNamespace(
        finished=SimpleNamespace(connect=callbacks.append),
        error=lambda: QNetworkReply.NetworkError.NoError,
        readAll=lambda: b'{"data":[{"id":"first"},{"id":"second"}]}',
        deleteLater=lambda: deleted.append(True),
    )
    discovery._network_manager = SimpleNamespace(
        get=lambda request: requests.append(request) or reply
    )
    translation = TranslationConfig(
        base_url="https://api.example.test/v1", model="fallback"
    )

    discovery.start(lambda: translation)
    discovery.start(lambda: pytest.fail("existing request still in flight"))
    assert len(requests) == 1
    assert requests[0].url().toString() == "https://api.example.test/v1/models"
    model[0] = "edited while connecting"
    callbacks[0]()

    assert discovery.model_ids == ["edited while connecting", "first", "second"]
    assert discovery.reply is None
    assert deleted == [True]
    assert notices == [
        ("已从 https://api.example.test/v1/models 读取 2 个模型", "success")
    ]


class _ModelReply:
    def __init__(self, model_id):
        self.callback = None
        self.finished = SimpleNamespace(connect=self._connect)
        self.payload = f'{{"data":[{{"id":"{model_id}"}}]}}'.encode()
        self.deleted = False

    def _connect(self, callback):
        self.callback = callback

    def error(self):
        return QNetworkReply.NetworkError.NoError

    def readAll(self):
        return self.payload

    def deleteLater(self):
        self.deleted = True


@pytest.mark.parametrize("changed", ["url", "key", "profile", "key-round-trip"])
def test_stale_api_reply_cannot_pollute_current_model_draft(controller, changed):
    stale = _ModelReply("stale-model")
    controller._api_models._network_manager = SimpleNamespace(get=lambda _: stale)
    if changed == "profile":
        config_path = controller._config_path
        create_game_profile(config_path, load_config(config_path), "other")
        controller.refreshProfiles()
    controller.setModel("")
    controller.testConnection()

    if changed == "url":
        controller.setBaseUrl("https://another.example.test/v1")
    elif changed == "profile":
        controller.selectProfile(controller.profileIds.index("other"))
        controller.setModel("")
    else:
        controller.setApiKey("test-key")
        if changed == "key-round-trip":
            controller.clearApiKey()
    names = controller.modelNames
    status = controller.statusText
    stale.callback()

    assert stale.deleted
    assert controller._model_reply is None
    assert controller.modelNames == names
    assert controller.model == ""
    assert controller.statusText == status
    assert controller.connectionState == "未测试"


def test_api_reply_from_previous_request_leaves_new_request_intact(controller):
    stale = _ModelReply("stale-model")
    current = _ModelReply("current-model")
    replies = iter((stale, current))
    controller._api_models._network_manager = SimpleNamespace(get=lambda _: next(replies))
    controller.setModel("")
    controller.testConnection()
    controller.setBaseUrl("https://another.example.test/v1")
    controller.testConnection()
    connecting = controller.connectionState

    stale.callback()

    assert stale.deleted
    assert controller._model_reply is current
    assert controller.connectionState == connecting
    assert controller.model == ""
    current.callback()
    assert current.deleted
    assert controller.modelNames == ["current-model"]
    assert controller.model == "current-model"


def test_local_model_task_reports_progress_then_cancellation(tmp_path, owner):
    started = threading.Event()
    notices = []
    model_id = BUILTIN_MODELS[0].model_id

    def install(root: Path, selected_model: str, *, progress, cancel) -> None:
        assert selected_model == model_id
        progress("download", "model.gguf", 1, 4)
        started.set()
        if not cancel.wait(timeout=3):
            raise AssertionError("download cancellation was never signalled")
        raise LocalBackendDownloadCancelled()

    tasks = LocalModelTasks(
        owner,
        tmp_path / "config.toml",
        emit_state=lambda: None,
        notice=lambda text, tone: notices.append((text, tone)),
        show_error=lambda *_: pytest.fail("unexpected model download error"),
        install=install,
    )
    tasks.download(model_id, lambda: False)
    thread = tasks.install_thread
    try:
        assert thread is not None and started.wait(timeout=2)
        tasks.check_install_events()
        assert tasks.progress == 25
        assert tasks.downloading
        tasks.download(
            model_id, lambda: pytest.fail("second click cancels the download")
        )
        thread.join(timeout=2)
        assert not thread.is_alive()
        tasks.check_install_events()
        assert tasks.install_thread is None
        assert notices == [
            ("正在取消下载……", "warning"),
            ("已取消下载，已保留可续传文件。", "warning"),
        ]
    finally:
        tasks.shutdown()
        if thread is not None:
            thread.join(timeout=2)


def test_delete_model_discards_finished_download_events(tmp_path, owner):
    notices = []
    removed = []
    model_id = BUILTIN_MODELS[0].model_id
    tasks = LocalModelTasks(
        owner,
        tmp_path / "config.toml",
        emit_state=lambda: None,
        notice=lambda text, tone: notices.append((text, tone)),
        show_error=lambda *_: pytest.fail("unexpected local model error"),
        install=lambda *_args, **_kwargs: None,
        remove=lambda _root, selected: removed.append(selected) or 1024,
    )
    tasks.download(model_id, lambda: False)
    thread = tasks.install_thread
    assert thread is not None
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert not tasks.install_events.empty()

    tasks.delete(model_id, True, lambda: True)
    tasks.check_install_events()

    assert removed == [model_id]
    assert tasks.install_thread is None
    assert tasks.progress == 0
    assert len(notices) == 1
    assert notices[0][0].startswith("已删除 ")


def test_profile_refresh_preserves_drafts_and_save_reloads_runtime_config(tmp_path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '[translation]\nbase_url = "https://api.example.test/v1"\nmodel = "original"\n',
        encoding="utf-8",
    )
    machine_config = load_config(config_path)
    profile = create_game_profile(
        config_path, machine_config, "game", display_name="Game"
    )
    synchronized_models = []
    drafts = ProfileDrafts(
        config_path,
        machine_config,
        emit_state=lambda: None,
        profiles_changed=lambda: None,
        set_status=lambda *_: None,
        show_error=lambda title, error: pytest.fail(f"{title} {error}"),
        notice=lambda *_: None,
        get_last_profile_id=lambda: profile.profile_id,
        remember_profile=lambda _: None,
        monitor_values=lambda: [0],
        display_long_side=lambda: 1920,
        runtime_loaded=synchronized_models.append,
    )
    assert drafts.refresh()
    drafts.set_runtime_value("model", "draft-model")
    drafts.set_glossary_draft([{"sourceText": "example", "translatedText": ""}])
    revision = drafts.profile_revision

    assert drafts.refresh()
    assert drafts.profile_revision == revision
    assert drafts.glossary_dirty and drafts.settings_dirty
    assert drafts.config.translation.model == "original"
    assert drafts.save_runtime_settings(announce=False)
    assert drafts.config.translation.model == "draft-model"
    assert drafts.glossary_dirty and not drafts.settings_dirty
    assert synchronized_models == ["original", "draft-model"]


def test_profile_refresh_load_failure_keeps_list_and_selection(controller, monkeypatch):
    config_path = controller._config_path
    other = create_game_profile(config_path, load_config(config_path), "other")
    other.manifest_path.write_text('id = "wrong"\n', encoding="utf-8")
    monkeypatch.setattr(workbench_controller, "list_game_profiles", lambda *_: (other,))
    notifications = []
    controller.profilesChanged.connect(lambda: notifications.append(controller.profileIds))

    assert not controller._refresh_profiles()

    assert controller.currentProfileId == "game"
    assert controller.profileIds[controller.currentProfileIndex] == "game"
    assert not notifications
    assert "加载配置失败" in controller.statusText


def test_deleting_noncurrent_profile_preserves_current_selection_and_drafts(controller):
    config_path = controller._config_path
    current_id = controller.currentProfileId
    other = create_game_profile(
        config_path, load_config(config_path), "other", display_name="其他配置"
    )
    controller.refreshProfiles()
    controller.setModel("unsaved-model")
    controller.setGlossaryDraft([{"source": "term", "target": "译词"}])
    selection_revision = controller._drafts.selection_revision
    current_directory = controller._drafts.profile.directory

    controller.deleteProfileById(other.profile_id)

    assert controller.currentProfileId == current_id
    assert controller.profileIds == [current_id], (
        controller.statusText,
        other.profile_id,
        controller._drafts.profile.profile_id,
        [profile.profile_id for profile in controller._drafts.profiles],
        other.directory.exists(),
    )
    assert controller.currentProfileIndex == 0
    assert controller.model == "unsaved-model"
    assert controller.settingsDirty
    assert controller.glossaryDirty
    assert controller._drafts.selection_revision == selection_revision
    assert controller._drafts.profile.directory == current_directory
    assert current_directory.is_dir()
    assert not other.directory.exists()


@pytest.mark.parametrize(
    ("getter", "setter", "dirty"),
    [
        ("glossaryEntries", "setGlossaryDraft", "glossaryDirty"),
        ("correctionEntries", "setCorrectionsDraft", "correctionsDirty"),
    ],
)
def test_pair_draft_getters_copy_rows(controller, getter, setter, dirty):
    rows = [{"source": "source", "target": "target"}]
    getattr(controller, setter)(rows)

    returned = getattr(controller, getter)
    returned[0]["target"] = "changed"
    returned.clear()

    assert getattr(controller, getter) == rows
    assert getattr(controller, dirty)


def test_pair_drafts_keep_partial_rows_but_persist_only_complete_pairs():
    rows = [{"sourceText": " source ", "translatedText": "target"}, {"source": "  "}]
    assert draft_rows_from_variant(rows) == [
        {"source": " source ", "target": "target"},
        {"source": "  ", "target": ""},
    ]
    assert pairs_from_variant(rows) == ((" source ", "target"),)
    with pytest.raises(ValueError, match="人工修订的原文和译文必须同时填写"):
        pairs_from_variant([{"target": "target"}], correction=True)


def test_last_run_projection_formats_entries_counts_and_missing_values():
    snapshot = LastRunSnapshot(
        entries=(SnapshotEntry("track", 2, "source", "target", 0.9, (1, 2, 11, 12)),),
        cache_hits=(CacheHit("source", 3),),
        ocr_peak_seconds=0.125,
        llm_peak_seconds=1.5,
        canvas_size=(800, 600),
        created_at="legacy timestamp",
    )
    assert snapshot_entries(snapshot) == [
        {
            "trackId": "track",
            "revision": 2,
            "sourceText": "source",
            "translatedText": "target",
            "confidence": 0.9,
            "left": 1,
            "top": 2,
            "right": 11,
            "bottom": 12,
        }
    ]
    assert snapshot_cache_hits(snapshot) == [{"sourceText": "source", "hits": 3}]
    assert snapshot_status(snapshot, has_profile=True) == "上次运行：legacy timestamp"
    assert snapshot_status(None, has_profile=False) == "请先选择一个 Profile"
    assert canvas_size(snapshot) == (800, 600)
    assert canvas_size(None) == (0, 0)
    assert peak_text(snapshot.ocr_peak_seconds) == "125 ms"
    assert peak_text(snapshot.llm_peak_seconds) == "1.50 s"
    assert peak_text(None) == "未产生"
