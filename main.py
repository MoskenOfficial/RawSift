"""RawSift entry point, including Explorer's Open With file argument."""

import argparse
import ctypes
import os
from pathlib import Path
import sys
import traceback

from app import __version__ as APP_VERSION

APP_USER_MODEL_ID = "RawSift.Desktop"
APP_NAME = "RawSift"


def set_app_user_model_id() -> None:
    """Give this process a stable taskbar identity on Windows."""
    if sys.platform == "win32":
        result = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID
        )
        if result != 0:
            raise OSError(f"Could not set AppUserModelID (HRESULT {result:#x})")


def _show_startup_error(exc: BaseException) -> None:
    """Show a visible error and save diagnostics when running windowed."""
    details = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    log_path: Path | None = None
    try:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        log_dir = base / "RawSift" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "startup.log"
        with log_path.open("a", encoding="utf-8") as log_file:
            log_file.write("\n--- RawSift startup error ---\n")
            log_file.write(details)
    except OSError:
        pass

    message = f"{exc}"
    if log_path is not None:
        message += f"\n\n诊断日志：{log_path}"
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance() or QApplication([sys.argv[0]])
        QMessageBox.critical(None, f"{APP_NAME} 启动失败", message)
        del app
    except Exception:
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(None, message, f"{APP_NAME} 启动失败", 0x10)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="RawSift", add_help=False)
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {APP_VERSION}",
    )
    # A RAW and its same-stem JPEG open side by side in the viewer.
    parser.add_argument(
        "image_path", nargs="*", help="RAW or image file(s) to open"
    )
    args, _unknown = parser.parse_known_args(sys.argv[1:] if argv is None else argv)

    set_app_user_model_id()

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from app.main_window import MainWindow

    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("RawSift")
    icon_path = resource_path("app_icon.ico")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow(compact_home=not bool(args.image_path))
    if icon_path.is_file():
        window.setWindowIcon(QIcon(str(icon_path)))
    window.show()

    if args.image_path:
        from core.image_loader import is_supported_image

        def open_startup_image() -> None:
            paths = [
                Path(candidate).expanduser()
                for candidate in args.image_path
                if is_supported_image(Path(candidate).expanduser())
            ]
            if not paths:
                from PySide6.QtWidgets import QMessageBox

                QMessageBox.warning(
                    window,
                    APP_NAME,
                    "支持 RAF、DNG、CR2、CR3、NEF、ARW、RW2、HEIC/HEIF、JPEG、PNG、TIFF、BMP、WebP 和 GIF。",
                )
                return
            if len(paths) > 1:
                window.open_paths([str(path) for path in paths])
            else:
                window.load_file(str(paths[0]))

        # Let Qt paint the app window before folder scanning and image loading
        # begin, so Open With launches feel immediate even for large folders.
        QTimer.singleShot(0, open_startup_image)

    return app.exec()


def resource_path(relative_path: str) -> Path:
    """Resolve a resource from source or a PyInstaller onedir bundle."""
    bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    if not getattr(sys, "frozen", False):
        bundle_dir = Path(__file__).resolve().parent
    return bundle_dir / relative_path


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as error:
        _show_startup_error(error)
        raise SystemExit(1) from error
