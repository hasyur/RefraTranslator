from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

from game_screen_translator.branding import PRODUCT_NAME

_LIVE_STOP_GRACE_SECONDS = 5.0
_WM_CLOSE = 0x0010
_TH32CS_SNAPPROCESS = 0x00000002
_ERROR_NO_MORE_FILES = 18


def _process_tree_pids(root_pid: int) -> set[int] | None:
    """Return a verified Toolhelp process subtree, or ``None`` on failure."""

    if root_pid <= 0:
        return None
    try:
        from ctypes import wintypes

        class ProcessEntry32W(ctypes.Structure):
            _fields_ = (
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            )

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_snapshot = kernel32.CreateToolhelp32Snapshot
        create_snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
        create_snapshot.restype = wintypes.HANDLE
        process_first = kernel32.Process32FirstW
        process_first.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry32W))
        process_first.restype = wintypes.BOOL
        process_next = kernel32.Process32NextW
        process_next.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry32W))
        process_next.restype = wintypes.BOOL
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = (wintypes.HANDLE,)
        close_handle.restype = wintypes.BOOL

        snapshot = create_snapshot(_TH32CS_SNAPPROCESS, 0)
        invalid_handle = ctypes.c_void_p(-1).value
        if snapshot in (None, invalid_handle):
            return None
        try:
            entry = ProcessEntry32W()
            entry.dwSize = ctypes.sizeof(entry)
            if not process_first(snapshot, ctypes.byref(entry)):
                return None
            parents: dict[int, int] = {}
            while True:
                pid = int(entry.th32ProcessID)
                if pid > 0:
                    parents[pid] = int(entry.th32ParentProcessID)
                if process_next(snapshot, ctypes.byref(entry)):
                    continue
                if ctypes.get_last_error() != _ERROR_NO_MORE_FILES:
                    return None
                break
        finally:
            close_handle(snapshot)

        if root_pid not in parents:
            return None
        children: dict[int, list[int]] = {}
        for pid, parent_pid in parents.items():
            children.setdefault(parent_pid, []).append(pid)
        subtree = {root_pid}
        pending = [root_pid]
        while pending:
            parent_pid = pending.pop()
            for child_pid in children.get(parent_pid, ()):
                if child_pid in subtree:
                    continue
                subtree.add(child_pid)
                pending.append(child_pid)
        return subtree
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def _request_live_graceful_shutdown(
    process: subprocess.Popen,
    *,
    process_tree: Callable[[int], set[int] | None] = _process_tree_pids,
) -> bool:
    """Ask the native live control window to close, without an IPC channel."""

    if os.name != "nt":
        return False
    try:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        enum_windows = user32.EnumWindows
        enum_windows.argtypes = (
            ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM),
            wintypes.LPARAM,
        )
        enum_windows.restype = wintypes.BOOL
        get_window_pid = user32.GetWindowThreadProcessId
        get_window_pid.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        get_window_pid.restype = wintypes.DWORD
        get_window_text_length = user32.GetWindowTextLengthW
        get_window_text_length.argtypes = (wintypes.HWND,)
        get_window_text_length.restype = ctypes.c_int
        get_window_text = user32.GetWindowTextW
        get_window_text.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        get_window_text.restype = ctypes.c_int
        post_message = user32.PostMessageW
        post_message.argtypes = (
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        )
        post_message.restype = wintypes.BOOL
        target_pids = process_tree(int(process.pid))
        if target_pids is None:
            return False
        target_windows: list[int] = []
        query_failed = False

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _lparam):
            nonlocal query_failed
            owner_pid = wintypes.DWORD()
            if not get_window_pid(hwnd, ctypes.byref(owner_pid)):
                query_failed = True
                return True
            if int(owner_pid.value) not in target_pids:
                return True
            ctypes.set_last_error(0)
            title_length = get_window_text_length(hwnd)
            if title_length == 0:
                if ctypes.get_last_error() != 0:
                    query_failed = True
                return True
            if title_length < 0:
                query_failed = True
                return True
            title_buffer = ctypes.create_unicode_buffer(title_length + 1)
            if not get_window_text(hwnd, title_buffer, title_length + 1):
                query_failed = True
                return True
            # The live process can own overlay/test-source windows as well.
            # Only the exact native control-window title is a valid target.
            if title_buffer.value != PRODUCT_NAME:
                return True
            target_windows.append(int(hwnd))
            return True

        if not enum_windows(visit, 0) or query_failed or len(target_windows) != 1:
            return False
        return bool(post_message(target_windows[0], _WM_CLOSE, 0, 0))
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _log_tail(path: Path, *, max_characters: int = 4000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError as exc:
        return f"无法读取日志：{exc}"
    return text[-max_characters:] if text else "日志尚无输出。"


class LiveProcess:
    """Own the live child and its polling timer on the workbench thread."""

    def __init__(
        self,
        owner: QObject,
        config_path: Path,
        *,
        emit_state: Callable[[], None],
        set_status: Callable[[str, str], None],
        show_error: Callable[[str, Exception | str], None],
        read_log: Callable[[Path], str],
        refresh_cache_stats: Callable[[], None],
        ready: Callable[[], None],
        finished: Callable[[bool], None],
        failed: Callable[[], None],
    ) -> None:
        self._config_path = config_path
        self._emit_state = emit_state
        self._set_status = set_status
        self._show_error = show_error
        self._read_log = read_log
        self._refresh_cache_stats_silently = refresh_cache_stats
        self._ready = ready
        self._finished = finished
        self._failed = failed
        self.process: subprocess.Popen | None = None
        self.waiting_for_ready = False
        self.stop_requested = False
        self.stop_started_at: float | None = None
        self.force_stop_available = False
        self.force_stop_requested = False
        self.log_path = config_path.parent / "output" / "live.log"
        self.run_state = "待启动"
        self.run_tone = "neutral"
        self.monitor = QTimer(owner)
        self.monitor.setInterval(500)
        self.monitor.timeout.connect(self.poll)

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    @property
    def start_button_text(self) -> str:
        if self.stop_requested:
            if self.force_stop_requested:
                return "正在强制停止…"
            if self.force_stop_available:
                return "强制停止"
            return "正在保存并停止…"
        return "停止翻译" if self.running else "开始翻译"

    @property
    def run_phase(self) -> str:
        if self.stop_requested:
            return "stopping"
        if self.running:
            return "starting" if self.waiting_for_ready else "running"
        if self.run_tone == "error":
            return "failed"
        return "stopped"

    def set_run_state(self, text: str, tone: str) -> None:
        self.run_state = text
        self.run_tone = tone
        self.stop_requested = text in {"正在停止", "正在保存并停止", "正在强制停止"}
        self._emit_state()

    def stop(self, request_shutdown: Callable[[subprocess.Popen], bool]) -> bool:
        process = self.process
        if process is None:
            self.set_run_state("已停止", "neutral")
            return False
        exit_code = process.poll()
        if exit_code is not None:
            self._finish(exit_code)
            return False
        if self.stop_requested:
            if not self.force_stop_available or self.force_stop_requested:
                return False
            try:
                process.terminate()
            except OSError as exc:
                self._show_error("强制停止实时翻译失败", exc)
                return False
            self.force_stop_requested = True
            self.set_run_state("正在强制停止", "warning")
            self._set_status(
                "正在强制停止实时翻译；未完成的新快照不会覆盖旧快照。", "warning"
            )
            return True
        if not request_shutdown(process):
            self._set_status(
                "无法请求实时翻译正常关闭；实时进程仍在运行，可再次尝试。",
                "error",
            )
            return False
        self.stop_requested = True
        self.stop_started_at = time.monotonic()
        self.force_stop_available = False
        self.force_stop_requested = False
        self.set_run_state("正在保存并停止", "warning")
        self._set_status("正在保存并停止", "warning")
        return True

    def start(
        self,
        profile_id: str,
        *,
        debug_border: bool,
        wait_for_ready: bool,
        runtime_description: str,
    ) -> None:
        arguments = [
            "-m",
            "game_screen_translator",
            "--config",
            str(self._config_path),
            "live",
            "--profile",
            profile_id,
        ]
        if debug_border:
            arguments.append("--debug-border")
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            environment = os.environ.copy()
            environment.update(
                PYTHONFAULTHANDLER="1", PYTHONUNBUFFERED="1", PYTHONUTF8="1"
            )
            creation_flags = getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            ) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            with self.log_path.open("w", encoding="utf-8") as log_file:
                log_file.write(f"{PRODUCT_NAME} live diagnostics\n")
                log_file.flush()
                process = subprocess.Popen(
                    [sys.executable, *arguments],
                    cwd=self._config_path.parent,
                    stdin=subprocess.DEVNULL,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    env=environment,
                    creationflags=creation_flags,
                    close_fds=True,
                )
        except OSError as exc:
            self._show_error("启动失败", exc)
            return
        self.process = process
        self.waiting_for_ready = wait_for_ready
        self.stop_requested = False
        self.stop_started_at = None
        self.force_stop_available = False
        self.force_stop_requested = False
        self.monitor.start()
        self.set_run_state(
            "正在启动" if self.waiting_for_ready else "正在翻译",
            "warning" if self.waiting_for_ready else "success",
        )
        self._set_status(
            f"实时翻译正在启动（进程 {process.pid}，{runtime_description}）", "neutral"
        )
        if not self.waiting_for_ready:
            self._ready()

    def poll(self) -> None:
        process = self.process
        if process is None:
            self.monitor.stop()
            return
        exit_code = process.poll()
        if exit_code is None:
            if (
                self.stop_requested
                and not self.force_stop_requested
                and not self.force_stop_available
                and self.stop_started_at is not None
                and time.monotonic() - self.stop_started_at >= _LIVE_STOP_GRACE_SECONDS
            ):
                self.force_stop_available = True
                self._emit_state()
            if self.waiting_for_ready and not self.stop_requested:
                log = self._read_log(self.log_path)
                if f"[{PRODUCT_NAME} Live] ready" in log:
                    self.waiting_for_ready = False
                    self.set_run_state("正在翻译", "success")
                    self._ready()
            return
        self._finish(exit_code)

    def _finish(self, exit_code: int) -> None:
        self.monitor.stop()
        self.process = None
        was_force_stop_requested = self.force_stop_requested
        self.waiting_for_ready = False
        self.stop_requested = False
        self.stop_started_at = None
        self.force_stop_available = False
        self.force_stop_requested = False
        self._refresh_cache_stats_silently()
        if exit_code == 0:
            self.set_run_state("已停止", "neutral")
            self._set_status("实时翻译已关闭", "neutral")
            self._finished(True)
        elif was_force_stop_requested:
            self.set_run_state("已强制停止", "warning")
            self._set_status("已强制停止，保留上次快照。", "warning")
            # Restore an interactive workbench, without claiming a normal
            # saved finish or reloading an incomplete snapshot.
            self._finished(False)
        else:
            self.set_run_state("异常退出", "error")
            self._failed()
            self._show_error(
                "实时翻译进程异常退出",
                f"退出码：{exit_code}\n日志：{self.log_path}\n\n"
                f"{self._read_log(self.log_path)}",
            )

    def shutdown(self) -> None:
        self.monitor.stop()
