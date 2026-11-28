from __future__ import annotations

import os
import stat
from functools import cache
from pathlib import Path


@cache
def _registered_family(path: Path, _file_version: tuple[int, int]) -> str:
    from PySide6.QtGui import QFontDatabase

    # Register the bytes so Qt does not keep the source file locked on Windows.
    font_id = QFontDatabase.addApplicationFontFromData(path.read_bytes())
    if font_id < 0:
        return ""
    families = QFontDatabase.applicationFontFamilies(font_id)
    return families[0] if families else ""


def overlay_font_file_family(path: str | Path) -> str:
    from PySide6.QtGui import QGuiApplication

    if not path or QGuiApplication.instance() is None:
        return ""
    file = Path(path)
    try:
        metadata = file.stat()
        if not stat.S_ISREG(metadata.st_mode):
            return ""
        return _registered_family(file, (metadata.st_mtime_ns, metadata.st_size))
    except (OSError, ValueError):
        return ""


def default_overlay_font_family() -> str:
    windows_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for filename in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
        family = overlay_font_file_family(windows_dir / "Fonts" / filename)
        if family:
            return family
    return "Microsoft YaHei UI"
