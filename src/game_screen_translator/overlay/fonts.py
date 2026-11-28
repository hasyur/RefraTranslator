from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QFont


_FALLBACK_FONT_FAMILY = "Microsoft YaHei UI"


@dataclass(frozen=True, slots=True)
class OverlayFontFace:
    family: str
    style_name: str = ""
    weight: int = 400
    style: QFont.Style | None = None


@cache
def _registered_face(path: Path, _file_version: tuple[int, int]) -> OverlayFontFace | None:
    from PySide6.QtGui import QFontDatabase, QRawFont

    # Register the bytes so Qt does not keep the source file locked on Windows.
    data = path.read_bytes()
    font_id = QFontDatabase.addApplicationFontFromData(data)
    if font_id < 0:
        return None
    families = QFontDatabase.applicationFontFamilies(font_id)
    if not families:
        return None
    raw_font = QRawFont(data, 16)
    if not raw_font.isValid():
        return OverlayFontFace(families[0])
    return OverlayFontFace(
        families[0], raw_font.styleName(), raw_font.weight(), raw_font.style()
    )


def overlay_font_file_face(path: str | Path) -> OverlayFontFace | None:
    from PySide6.QtGui import QGuiApplication

    if not path or QGuiApplication.instance() is None:
        return None
    file = Path(path)
    try:
        metadata = file.stat()
        if not stat.S_ISREG(metadata.st_mode):
            return None
        return _registered_face(file, (metadata.st_mtime_ns, metadata.st_size))
    except (OSError, ValueError):
        return None


def default_overlay_font_family() -> str:
    windows_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for filename in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
        path = windows_dir / "Fonts" / filename
        if _is_file(path):
            return _installed_font_family(path)
    return _FALLBACK_FONT_FAMILY


def legacy_overlay_font_family(configured_path: str) -> str:
    path = Path(configured_path)
    if configured_path and _is_file(path):
        return _installed_font_family(path)
    return default_overlay_font_family()


def _installed_font_family(path: Path) -> str:
    face = overlay_font_file_face(path)
    return face.family if face else _FALLBACK_FONT_FAMILY


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


def make_overlay_font(family: str, face: OverlayFontFace | None = None) -> QFont:
    from PySide6.QtGui import QFont

    font = QFont(family)
    if face is None or face.style is None:
        font.setWeight(QFont.Weight.DemiBold)
    else:
        font.setStyleName(face.style_name)
        font.setStyle(face.style)
        font.setWeight(QFont.Weight(max(1, min(1000, face.weight))))
    return font
