"""Minimal smoke tests for the RawSift application package."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import __version__  # noqa: E402


class SmokeTests(unittest.TestCase):
    def test_version_defined(self) -> None:
        self.assertIsInstance(__version__, str)
        self.assertTrue(__version__.strip())
        parts = __version__.split(".")
        self.assertGreaterEqual(len(parts), 2)
        self.assertTrue(all(part.isdigit() for part in parts))

    def test_module_imports(self) -> None:
        modules = (
            "app.main_window",
            "app.grid_view",
            "app.compare_view",
            "app.decode_badge",
            "app.hover_selection",
            "app.icons",
            "app.pulse_favorite",
            "app.slide_commit",
            "app.warm_tooltip",
            "app.zoom_control",
            "app.window_shell",
            "core.burst_group",
            "core.exif_reader",
            "core.image_loader",
            "core.raw_decoder",
            "core.sharpness",
            "core.shell_thumbnail",
            "models.image_data",
            "workers.image_load_worker",
        )
        for name in modules:
            with self.subTest(module=name):
                __import__(name)

    def test_main_window_create_and_close(self) -> None:
        from PySide6.QtWidgets import QApplication
        from app.main_window import MainWindow

        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = MainWindow(compact_home=True)
        app.processEvents()
        self.assertIn("RawSift", window.windowTitle())
        self.assertIn(__version__, window.windowTitle())
        window.close()
        app.processEvents()
        window.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
