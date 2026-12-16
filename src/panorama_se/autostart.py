"""Optional, per-user login integration for an installed package."""
import os
import subprocess
import sys
from pathlib import Path

from .session import state_dir


def desktop_entry(interpreter: str) -> str:
    if any(ord(char) < 32 for char in interpreter):
        raise ValueError("Invalid interpreter path")
    # Escape Exec quoting first, then the desktop entry string itself.
    special = {'"', '$', chr(96), '\\'}
    quote = "".join("\\" + c if c in special else c for c in interpreter)
    escaped = quote.replace("\\", "\\\\").replace("%", "%%")
    return (
        "[Desktop Entry]\nType=Application\nName=Panorama SE\n"
        f'Exec="{escaped}" -P -m panorama_se serve\nTerminal=false\n'
    )


def configure(enabled: bool) -> None:
    if sys.platform == "win32":
        import winreg

        interpreter = Path(sys.executable).with_name("pythonw.exe")
        if enabled and not interpreter.is_file():
            raise FileNotFoundError(interpreter)
        command = subprocess.list2cmdline([str(interpreter), "-P", "-m", "panorama_se", "serve"])
        if enabled and len(command) > 260:
            raise ValueError("Interpreter path too long for Windows login")
        key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0,
                                winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as run:
            try:
                previous, _ = winreg.QueryValueEx(run, "PanoramaSE")
            except FileNotFoundError:
                previous = None
            if previous is not None and previous != command:
                raise ValueError("PanoramaSE login entry belongs to another installation")
            if enabled:
                winreg.SetValueEx(run, "PanoramaSE", 0, winreg.REG_SZ, command)
            elif previous is not None:
                winreg.DeleteValue(run, "PanoramaSE")
    elif sys.platform.startswith("linux"):
        config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
        if not config.is_absolute():
            config = Path.home() / ".config"
        entry = config / "autostart/panorama-se.desktop"
        text = desktop_entry(sys.executable)
        if entry.exists() and entry.read_text(encoding="utf-8") != text:
            raise ValueError("Existing desktop entry belongs to another installation")
        if enabled:
            entry.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
            if not entry.exists():
                with entry.open("x", encoding="utf-8") as file:
                    file.write(text)
        else:
            entry.unlink(missing_ok=True)
    else:
        raise OSError("Unsupported login platform")
    if not enabled:
        (state_dir() / "stop").touch()
