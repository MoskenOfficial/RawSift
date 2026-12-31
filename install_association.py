"""Register RawSift under Explorer's Open With list and add a shortcut."""

import argparse
from pathlib import Path

APP_NAME = "RawSift"
APP_USER_MODEL_ID = "RawSift.Desktop"
PROG_ID = "RawSift.RAF"
SUPPORTED_EXTENSIONS = (
    ".raf", ".cr2", ".cr3", ".nef", ".arw", ".rw2",
    ".jpg", ".jpeg", ".png", ".tif", ".tiff",
)
CAPABILITIES_KEY = r"Software\RawSift\Capabilities"


def _set_value(root, key_path: str, name: str | None, value: str) -> None:
    import winreg

    with winreg.CreateKeyEx(root, key_path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def install_association(exe_path: Path) -> None:
    """Register Open With entries for supported RAF files for this user."""
    import winreg

    exe_path = exe_path.resolve(strict=True)
    exe_name = exe_path.name
    open_command = f'"{exe_path}" "%1"'
    icon_value = f'"{exe_path}",0'

    _set_value(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}", None, "RAW and image file")
    _set_value(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}\DefaultIcon", None, icon_value)
    _set_value(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}\shell\open\command", None, open_command)

    application_key = rf"Software\Classes\Applications\{exe_name}"
    _set_value(winreg.HKEY_CURRENT_USER, application_key, "FriendlyAppName", APP_NAME)
    _set_value(winreg.HKEY_CURRENT_USER, application_key + r"\DefaultIcon", None, icon_value)
    _set_value(winreg.HKEY_CURRENT_USER, application_key + r"\shell\open\command", None, open_command)
    for extension in SUPPORTED_EXTENSIONS:
        _set_value(winreg.HKEY_CURRENT_USER, application_key + rf"\SupportedTypes\{extension}", None, "")
        _set_value(
            winreg.HKEY_CURRENT_USER,
            rf"Software\Classes\{extension}\OpenWithProgids",
            PROG_ID,
            "",
        )

    _set_value(winreg.HKEY_CURRENT_USER, CAPABILITIES_KEY, "ApplicationName", APP_NAME)
    _set_value(winreg.HKEY_CURRENT_USER, CAPABILITIES_KEY, "ApplicationDescription", "RAW and common image viewer")
    for extension in SUPPORTED_EXTENSIONS:
        _set_value(
            winreg.HKEY_CURRENT_USER,
            CAPABILITIES_KEY + r"\FileAssociations",
            extension,
            PROG_ID,
        )
    _set_value(
        winreg.HKEY_CURRENT_USER,
        r"Software\RegisteredApplications",
        APP_NAME,
        CAPABILITIES_KEY,
    )
    _notify_shell()
    print(f"Registered Open With for {', '.join(SUPPORTED_EXTENSIONS)}: {exe_path}")
    print(f"AppUserModelID used by the executable: {APP_USER_MODEL_ID}")


def set_default_associations() -> None:
    """Best-effort fallback default for extensions with no explicit choice.

    Windows 10/11 store the user's explicit choice for each extension in
    hash-protected ``UserChoice``/``UserChoiceLatest`` keys, and apps cannot
    rewrite those. Setting the per-user Classes default only covers
    extensions that have never been assigned. For extensions with an existing
    choice (often Microsoft Photos for JPEG/PNG), pick RawSift in Settings or
    via Open With -> Always use this app.
    """
    import winreg

    for extension in SUPPORTED_EXTENSIONS:
        _set_value(
            winreg.HKEY_CURRENT_USER,
            rf"Software\Classes\{extension}",
            None,
            PROG_ID,
        )
    _notify_shell()
    print(f"Set RawSift as the current user's fallback for {', '.join(SUPPORTED_EXTENSIONS)}")
    print(
        "Extensions that were already opened by another app keep that choice; "
        "use Settings > Default apps (or Open With > Always) to pick RawSift."
    )


def open_defaults_page() -> None:
    """Open the Windows Settings page for RawSift's default file types."""
    import os

    os.startfile("ms-settings:defaultapps?registeredAppUser=RawSift")


def uninstall_association(exe_name: str = "RawSift.exe") -> None:
    import winreg

    paths = [
        rf"Software\Classes\{PROG_ID}",
        rf"Software\Classes\Applications\{exe_name}",
        CAPABILITIES_KEY,
    ]
    for path in paths:
        try:
            _delete_registry_tree(winreg.HKEY_CURRENT_USER, path)
        except FileNotFoundError:
            pass
    for extension in SUPPORTED_EXTENSIONS:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                rf"Software\Classes\{extension}\OpenWithProgids",
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.DeleteValue(key, PROG_ID)
        except FileNotFoundError:
            pass
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\RegisteredApplications",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.DeleteValue(key, APP_NAME)
    except FileNotFoundError:
        pass
    _notify_shell()
    print("RawSift Open With registration removed.")


def _delete_registry_tree(root, key_path: str) -> None:
    """Delete a registry key and its children, if present."""
    import winreg

    try:
        with winreg.OpenKey(root, key_path, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_registry_tree(root, key_path + "\\" + child)
        winreg.DeleteKeyEx(root, key_path)
    except FileNotFoundError:
        pass


def create_desktop_shortcut(exe_path: Path) -> Path:
    """Create a per-user desktop shortcut (requires optional pywin32)."""
    import win32com.client

    exe_path = exe_path.resolve(strict=True)
    shell = win32com.client.Dispatch("WScript.Shell")
    desktop = Path(shell.SpecialFolders("Desktop"))
    shortcut_path = desktop / "RawSift.lnk"
    shortcut = shell.CreateShortcut(str(shortcut_path))
    shortcut.TargetPath = str(exe_path)
    shortcut.WorkingDirectory = str(exe_path.parent)
    shortcut.Description = APP_NAME
    shortcut.IconLocation = f"{exe_path},0"
    shortcut.Save()
    return shortcut_path


def _notify_shell() -> None:
    import ctypes

    # Refresh Explorer's icon/association cache; no elevation is required.
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, help="path to the packaged RawSift.exe")
    parser.add_argument("--shortcut", action="store_true", help="also create a desktop shortcut")
    parser.add_argument(
        "--make-default",
        action="store_true",
        help="set the per-user fallback default for supported image extensions",
    )
    parser.add_argument(
        "--open-defaults",
        action="store_true",
        help="open Windows Settings so RawSift can be chosen as the default app",
    )
    parser.add_argument("--uninstall", action="store_true", help="remove this user's Open With registration")
    args = parser.parse_args()

    if args.uninstall:
        uninstall_association()
        return 0
    if not args.exe:
        parser.error("--exe is required unless --uninstall is used")
    install_association(args.exe)
    if args.make_default:
        set_default_associations()
    if args.open_defaults:
        open_defaults_page()
    if args.shortcut:
        print(f"Created shortcut: {create_desktop_shortcut(args.exe)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
