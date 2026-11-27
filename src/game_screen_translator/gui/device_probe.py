from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

from game_screen_translator.config import BUILTIN_CUDA_DEVICE_FOLLOW_OCR

_OCR_DEVICE_PROBE_MARKER = "REFRA_OCR_DEVICES="
_OCR_DEVICE_PROBE_TIMEOUT_SECONDS = 20.0


def _validate_ocr_device_isolated(device: str) -> str:
    probe = (
        "import sys; "
        "from game_screen_translator.ocr.paddle import validate_ocr_device; "
        "print(validate_ocr_device(sys.argv[1]))"
    )
    try:
        completed = subprocess.run(
            (sys.executable, "-c", probe, device),
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"无法检查 OCR 设备 {device}：{exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        if len(detail) > 1200:
            detail = detail[-1200:]
        raise RuntimeError(detail or f"OCR 设备检查退出码 {completed.returncode}")
    lines = tuple(
        line.strip() for line in completed.stdout.splitlines() if line.strip()
    )
    if not lines:
        raise RuntimeError("OCR 设备检查没有返回结果")
    return lines[-1]


def _parse_ocr_device_probe_output(output: str) -> tuple[tuple[str, str], ...]:
    payload = None
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if stripped.startswith(_OCR_DEVICE_PROBE_MARKER):
            payload = json.loads(stripped[len(_OCR_DEVICE_PROBE_MARKER) :])
            break
    if not isinstance(payload, list):
        raise RuntimeError("OCR 硬件检测没有返回设备列表")

    devices: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in payload:
        if not isinstance(item, list) or len(item) != 2:
            raise RuntimeError("OCR 硬件检测返回了无效设备")
        device, label = item
        if not isinstance(device, str) or not isinstance(label, str):
            raise RuntimeError("OCR 硬件检测返回了无效设备")
        if not (device.startswith("gpu:") and device[4:].isdigit()):
            raise RuntimeError(f"OCR 硬件检测返回了未知设备：{device}")
        if label.strip() and device not in seen:
            devices.append((device, label.strip()))
            seen.add(device)
    return tuple(devices)


@dataclass
class DeviceChoices:
    values: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    available: set[str] = field(default_factory=set)

    @classmethod
    def for_selection(
        cls,
        devices: tuple[tuple[str, str], ...],
        selected: str,
    ) -> DeviceChoices:
        values = [device for device, _ in devices]
        names = [label for _, label in devices]
        available = set(values)
        if selected not in available:
            values.append(selected)
            names.append(f"{selected}（当前不可用）")
        return cls(values, names, available)


FOLLOW_OCR = (BUILTIN_CUDA_DEVICE_FOLLOW_OCR, "跟随 OCR 设备（推荐）")


class OcrDeviceProbe:
    """Run OCR hardware discovery outside the Qt process."""

    def __init__(
        self,
        owner: QObject,
        config_path: Path,
        *,
        completed: Callable[[tuple[tuple[str, str], ...], str | None], None],
        set_status: Callable[[str, str], None],
        parse_output: Callable[[str], tuple[tuple[str, str], ...]],
    ) -> None:
        self._config_path = config_path
        self._completed = completed
        self._set_status = set_status
        self._parse_output = parse_output
        self._process: subprocess.Popen | None = None
        self._started_at: float | None = None
        self._monitor = QTimer(owner)
        self._monitor.setInterval(100)
        self._monitor.timeout.connect(self.poll)

    def start(self) -> None:
        process = self._process
        if process is not None and process.poll() is None:
            return
        probe = (
            "import json; "
            "from game_screen_translator.ocr.paddle import available_ocr_devices; "
            f"print({_OCR_DEVICE_PROBE_MARKER!r} + "
            "json.dumps(available_ocr_devices(), ensure_ascii=False))"
        )
        environment = os.environ.copy()
        environment["PYTHONIOENCODING"] = "utf-8"
        environment["PYTHONUTF8"] = "1"
        try:
            self._process = subprocess.Popen(
                (sys.executable, "-P", "-c", probe),
                cwd=self._config_path.parent,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            self._completed((), str(exc))
            return
        self._started_at = time.monotonic()
        self._monitor.start()
        self._set_status("正在检测 NVIDIA OCR 设备……", "neutral")

    def poll(self) -> None:
        process = self._process
        if process is None:
            self._monitor.stop()
            return
        started_at = self._started_at
        if process.poll() is None:
            if (
                started_at is None
                or time.monotonic() - started_at < _OCR_DEVICE_PROBE_TIMEOUT_SECONDS
            ):
                return
            process.terminate()
            self._process = None
            self._monitor.stop()
            self._completed((), "硬件检测超过 20 秒，已停止")
            return
        output, _stderr = process.communicate()
        self._process = None
        self._monitor.stop()
        try:
            if process.returncode:
                raise RuntimeError(
                    output.strip()[-1200:] or f"硬件检测退出码 {process.returncode}"
                )
            devices = self._parse_output(output)
        except (json.JSONDecodeError, RuntimeError, ValueError) as exc:
            self._completed((), str(exc))
            return
        self._completed(devices, None)

    def shutdown(self) -> None:
        self._monitor.stop()
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
