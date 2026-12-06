"""Windows shell clipboard file list (CF_HDROP) when pywin32 is available."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
from pathlib import Path

_WIN = sys.platform == "win32"

try:
    if _WIN:
        import win32clipboard  # type: ignore
        import win32con  # type: ignore
    else:
        win32clipboard = None  # type: ignore
        win32con = None  # type: ignore
except ImportError:
    win32clipboard = None  # type: ignore
    win32con = None  # type: ignore

DROPEFFECT_COPY = 1
DROPEFFECT_MOVE = 2


def clipboard_has_files() -> bool:
    if not _WIN or win32clipboard is None:
        return False
    try:
        win32clipboard.OpenClipboard()
        try:
            return win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP)
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        return False


def _parse_hdrop_blob(data: bytes) -> list[Path]:
    """Parse a raw DROPFILES blob (fallback for pywin32 versions returning bytes)."""
    try:
        p_files, _x, _y, _fnc, f_wide = struct.unpack_from("IIIII", data, 0)
        raw = data[p_files:]
        if f_wide:
            text = raw.decode("utf-16-le", errors="replace")
        elif _WIN:
            text = raw.decode("mbcs", errors="replace")
        else:
            text = raw.decode(errors="replace")
        parts = [p for p in text.split("\0") if p]
        return [Path(p) for p in parts if os.path.exists(p)]
    except Exception:
        return []


def get_clipboard_file_paths() -> list[Path]:
    if not _WIN or win32clipboard is None:
        return []
    try:
        win32clipboard.OpenClipboard()
        try:
            if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP):
                return []
            data = win32clipboard.GetClipboardData(win32con.CF_HDROP)
        finally:
            win32clipboard.CloseClipboard()
        # pywin32 returns a tuple of Unicode filenames for CF_HDROP
        if isinstance(data, tuple):
            return [Path(p) for p in data if p]
        if isinstance(data, (bytes, bytearray)):
            return _parse_hdrop_blob(bytes(data))
        return []
    except Exception:
        return []


def _hdrop_blob(paths: list[str]) -> bytes:
    """Build a DROPFILES blob: 20-byte header + NUL-terminated UTF-16 names."""
    text = "\0".join(paths) + "\0\0"
    header = struct.pack("IIIII", 20, 0, 0, 0, 1)  # pFiles=20, fWide=1
    return header + text.encode("utf-16-le")


def set_clipboard_files(paths: list[Path], *, cut: bool = False) -> bool:
    """Place files on the clipboard for Explorer paste (CF_HDROP + Preferred DropEffect)."""
    if not _WIN or not paths:
        return False
    names = [str(p) for p in paths]
    if win32clipboard is not None:
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32con.CF_HDROP, _hdrop_blob(names))
                fmt = win32clipboard.RegisterClipboardFormat("Preferred DropEffect")
                effect = DROPEFFECT_MOVE if cut else DROPEFFECT_COPY
                win32clipboard.SetClipboardData(fmt, struct.pack("I", effect))
            finally:
                win32clipboard.CloseClipboard()
            return True
        except Exception:
            pass
    # Fallback without pywin32: PowerShell can copy (but not cut) file lists
    try:
        plist = ", ".join("'" + p.replace("'", "''") + "'" for p in names)
        ps = f"$paths = @({plist}); Set-Clipboard -Path $paths"
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )
        return True
    except Exception:
        return False
