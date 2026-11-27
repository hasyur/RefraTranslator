from __future__ import annotations

import json
import queue
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from game_screen_translator.config import ConfigError, TranslationConfig
from game_screen_translator.translation.local_backend import (
    LLAMA_CPP_STABLE_VERSION,
    LLAMA_CPP_VERSION,
    BuiltinModel,
    LocalBackendDownloadCancelled,
    LocalBackendError,
    ProgressCallback,
    get_builtin_model,
    install_local_backend,
    local_backend_root,
    model_is_ready,
    model_path,
    remove_builtin_model,
    runtime_is_ready,
)
from game_screen_translator.translation.transport import (
    TranslationTransportError,
    parse_model_ids,
)


class ApiModelDiscovery:
    """Own the in-flight model discovery request and available model IDs."""

    def __init__(
        self,
        owner: QObject,
        initial_model: str,
        *,
        get_model: Callable[[], str],
        select_model: Callable[[str], None],
        emit_state: Callable[[], None],
        notice: Callable[[str, str], None],
        show_error: Callable[[str, Exception | str], None],
        get_context: Callable[[], tuple[str, str, str]] = lambda: ("", "", ""),
    ) -> None:
        self._network_manager = QNetworkAccessManager(owner)
        self._get_model = get_model
        self._get_context = get_context
        self._select_model = select_model
        self._emit_state = emit_state
        self._notice = notice
        self._show_error = show_error
        self.reply: QNetworkReply | None = None
        self._reply_context: tuple[str, str, str] | None = None
        self.model_ids = [initial_model]
        self.connection_state = "未测试"

    def keep_current_model(self, model: str) -> None:
        self.model_ids = [model, *[item for item in self.model_ids if item != model]]

    def invalidate_stale_reply(self) -> bool:
        if self._reply_context is None or self._reply_context == self._get_context():
            return False
        self.reply = None
        self._reply_context = None
        self.connection_state = "未测试"
        return True

    def start(self, translation_candidate: Callable[[], TranslationConfig]) -> None:
        self.invalidate_stale_reply()
        if self.reply is not None:
            return
        context = self._get_context()
        try:
            translation = translation_candidate()
            url = QUrl(translation.normalized_base_url + "models")
            if not url.isValid() or not url.host():
                raise ValueError("API 服务器地址无效")
        except (ConfigError, ValueError) as exc:
            self._show_error("无法读取模型列表", exc)
            return
        request = QNetworkRequest(url)
        request.setRawHeader(b"Accept", b"application/json")
        request.setTransferTimeout(max(1000, round(translation.timeout_seconds * 1000)))
        if translation.resolved_api_key:
            request.setRawHeader(
                b"Authorization",
                f"Bearer {translation.resolved_api_key}".encode("utf-8"),
            )
        reply = self._network_manager.get(request)
        self.reply = reply
        self._reply_context = context
        self.connection_state = f"正在连接 {url.toString()}……"
        reply.finished.connect(
            lambda current=reply, requested=url.toString(): self.models_loaded(
                current, requested
            )
        )
        self._emit_state()

    def models_loaded(self, reply: QNetworkReply, requested_url: str) -> None:
        if reply is not self.reply:
            reply.deleteLater()
            return
        if self.invalidate_stale_reply():
            reply.deleteLater()
            self._emit_state()
            return
        self.reply = None
        self._reply_context = None
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                status = reply.attribute(
                    QNetworkRequest.Attribute.HttpStatusCodeAttribute
                )
                prefix = f"HTTP {status}：" if status is not None else ""
                raise TranslationTransportError(prefix + reply.errorString())
            raw = bytes(reply.readAll())
            payload = json.loads(raw.decode("utf-8-sig"))
            models = parse_model_ids(payload)
        except (
            TranslationTransportError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ) as exc:
            self.connection_state = f"读取失败：{exc}"
            self._show_error("读取模型列表失败", exc)
        else:
            current = self._get_model().strip()
            available = list(dict.fromkeys(models))
            if current:
                self.model_ids = [
                    current,
                    *[model for model in available if model != current],
                ]
            else:
                self.model_ids = available
                if available:
                    self._select_model(available[0])
            self.connection_state = f"已从 {requested_url} 读取 {len(models)} 个模型"
            self._notice(self.connection_state, "success")
        finally:
            reply.deleteLater()
            self._emit_state()


class _InstallBackend(Protocol):
    def __call__(
        self,
        root: Path,
        model_id: str,
        *,
        progress: ProgressCallback,
        cancel: threading.Event,
    ) -> None: ...


class LocalModelTasks:
    """Check installed artifacts and run a cancellable model download."""

    def __init__(
        self,
        owner: QObject,
        config_path: Path,
        *,
        emit_state: Callable[[], None],
        notice: Callable[[str, str], None],
        show_error: Callable[[str, Exception | str], None],
        path_for_model: Callable[[Path, BuiltinModel], Path] = model_path,
        is_model_ready: Callable[[Path, BuiltinModel], bool] = model_is_ready,
        is_runtime_ready: Callable[[Path], bool] = runtime_is_ready,
        install: _InstallBackend = install_local_backend,
        remove: Callable[[Path, str], int] = remove_builtin_model,
    ) -> None:
        self._config_path = config_path
        self._emit_state = emit_state
        self._notice = notice
        self._show_error = show_error
        self._model_path = path_for_model
        self._model_is_ready = is_model_ready
        self._runtime_is_ready = is_runtime_ready
        self._install_local_backend = install
        self._remove_builtin_model = remove
        self.install_thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self.install_events: queue.SimpleQueue[tuple[Any, ...]] = queue.SimpleQueue()
        self.progress = 0
        self._label = ""
        self._monitor = QTimer(owner)
        self._monitor.setInterval(100)
        self._monitor.timeout.connect(self.check_install_events)

    @property
    def downloading(self) -> bool:
        return self.install_thread is not None and self.install_thread.is_alive()

    def status(self, model_id: str) -> str:
        try:
            model = get_builtin_model(model_id)
        except LocalBackendError as exc:
            return str(exc)
        root = local_backend_root(self._config_path)
        if self.install_thread is not None and self.install_thread.is_alive():
            return self._label or f"正在准备 {model.display_name}……"
        if self._model_is_ready(root, model) and self._runtime_is_ready(root):
            return f"已校验并可用；llama.cpp {LLAMA_CPP_VERSION}（{LLAMA_CPP_STABLE_VERSION}）CUDA 12.4。"
        if self._model_is_ready(root, model):
            return "模型已校验；仍需下载并安装 CUDA 本地运行时。"
        model_file = self._model_path(root, model)
        try:
            has_complete_model_file = (
                model_file.is_file()
                and model_file.stat().st_size == model.artifact.size_bytes
            )
        except OSError:
            has_complete_model_file = False
        if has_complete_model_file:
            return (
                "已找到完整模型文件；点击下载时会先校验 SHA-256，有效文件会直接复用。"
            )
        if self._runtime_is_ready(root):
            return f"需下载 {model.size_gib:.2f} GiB 模型；支持断点续传。"
        return f"需下载 {model.size_gib:.2f} GiB 模型及 CUDA 本地运行时；支持断点续传。"

    def capabilities(self, model_id: str) -> tuple[bool, bool]:
        try:
            model = get_builtin_model(model_id)
        except LocalBackendError:
            return False, False
        root = local_backend_root(self._config_path)
        ready = self._model_is_ready(root, model) and self._runtime_is_ready(root)
        path = self._model_path(root, model)
        files_exist = path.is_file() or path.with_name(f"{path.name}.part").is_file()
        return ready, files_exist

    def download(self, model_id: str, is_ready: Callable[[], bool]) -> None:
        thread = self.install_thread
        if thread is not None and thread.is_alive():
            self._cancel.set()
            self._notice("正在取消下载……", "warning")
            return
        try:
            model = get_builtin_model(model_id)
            if is_ready():
                self._notice(
                    f"{model.display_name} 已经下载并校验完成",
                    "neutral",
                )
                return
        except (ConfigError, LocalBackendError) as exc:
            self._show_error("无法下载内置模型", exc)
            return
        self._cancel = threading.Event()
        self.install_events = queue.SimpleQueue()
        root = local_backend_root(self._config_path)
        cancel = self._cancel
        events = self.install_events

        def progress(phase: str, label: str, completed: int, total: int) -> None:
            events.put(("progress", phase, label, completed, total))

        def install() -> None:
            try:
                self._install_local_backend(
                    root, model.model_id, progress=progress, cancel=cancel
                )
            except LocalBackendDownloadCancelled:
                events.put(("cancelled",))
            except Exception as exc:  # pragma: no cover - defensive worker boundary
                events.put(("error", str(exc)))
            else:
                events.put(("done",))

        self.install_thread = threading.Thread(
            target=install, name="local-llm-installer", daemon=True
        )
        self.install_thread.start()
        self.progress = 0
        self._label = f"正在准备 {model.display_name}；可随时取消并保留断点。"
        self._monitor.start()
        self._emit_state()

    def delete(
        self, model_id: str, confirmed: bool, files_exist: Callable[[], bool]
    ) -> None:
        if not confirmed:
            self._show_error("删除内置模型失败", "未确认删除操作")
            return
        thread = self.install_thread
        if thread is not None and thread.is_alive():
            self._show_error("删除内置模型失败", "模型正在下载，请先取消并等待任务停止")
            return
        if not files_exist():
            self._show_error(
                "删除内置模型失败",
                "当前模型没有可删除的本地文件",
            )
            return
        try:
            model = get_builtin_model(model_id)
            root = local_backend_root(self._config_path)
            if thread is not None:
                # The completed worker's queued result must not outlive deletion.
                self._monitor.stop()
                self.install_thread = None
                self.install_events = queue.SimpleQueue()
                self.progress = 0
            released = self._remove_builtin_model(root, model.model_id)
        except (OSError, LocalBackendError) as exc:
            self._show_error("删除内置模型失败", exc)
            return
        self._notice(
            f"已删除 {model.display_name}，释放 {released / (1024**3):.2f} GiB",
            "neutral",
        )

    def check_install_events(self) -> None:
        terminal = False
        while True:
            try:
                event = self.install_events.get_nowait()
            except queue.Empty:
                break
            if event[0] == "progress":
                _kind, phase, label, completed, total = event
                self.progress = (
                    0
                    if total <= 0
                    else max(0, min(100, round(completed / total * 100)))
                )
                self._label = f"{label} · {phase}"
            elif event[0] == "cancelled":
                self._notice("已取消下载，已保留可续传文件。", "warning")
                terminal = True
            elif event[0] == "error":
                self._show_error("内置模型下载失败", str(event[1]))
                terminal = True
            elif event[0] == "done":
                self.progress = 100
                self._notice("内置模型已下载并校验完成。", "success")
                terminal = True
        if terminal:
            self._monitor.stop()
            self.install_thread = None
        self._emit_state()

    def shutdown(self) -> None:
        self._cancel.set()
        self._monitor.stop()
