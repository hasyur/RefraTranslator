from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
)
from PySide6.QtWidgets import QApplication

from game_screen_translator.gui.workbench_controller import WorkbenchController


@pytest.fixture(autouse=True)
def _capture_device_size():
    # Keep capture scenarios independent of Qt's 800x800 offscreen screen.
    with pytest.MonkeyPatch.context() as capture_size_override:
        capture_size_override.setattr(
            WorkbenchController,
            "_selected_display_size",
            lambda self: (1920, 1080),
        )
        yield capture_size_override


@pytest.fixture(autouse=True)
def _drain_deferred_qt_deletes() -> None:
    app = QApplication.instance()
    if app is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
