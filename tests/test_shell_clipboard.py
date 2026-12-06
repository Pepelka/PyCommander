import sys
from types import SimpleNamespace

import pytest

from pycommander import shell_clipboard as sc


def test_hdrop_blob_roundtrip(tmp_path):
    f1 = tmp_path / "a.txt"
    f2 = tmp_path / "b dir.txt"
    f1.write_text("1", encoding="utf-8")
    f2.write_text("2", encoding="utf-8")
    blob = sc._hdrop_blob([str(f1), str(f2)])
    parsed = sc._parse_hdrop_blob(blob)
    assert [p.name for p in parsed] == ["a.txt", "b dir.txt"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows clipboard path")
def test_get_clipboard_tuple_of_names(monkeypatch, tmp_path):
    f1 = tmp_path / "one.txt"
    f1.write_text("x", encoding="utf-8")
    f2 = tmp_path / "two.txt"
    f2.write_text("y", encoding="utf-8")

    class FakeWin32:
        @staticmethod
        def OpenClipboard():
            pass

        @staticmethod
        def CloseClipboard():
            pass

        @staticmethod
        def IsClipboardFormatAvailable(fmt):
            return True

        @staticmethod
        def GetClipboardData(fmt):
            return (str(f1), str(f2))

    monkeypatch.setattr(sc, "win32clipboard", FakeWin32)
    monkeypatch.setattr(sc, "win32con", SimpleNamespace(CF_HDROP=15))
    assert sc.get_clipboard_file_paths() == [f1, f2]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows clipboard path")
def test_set_clipboard_files_uses_hdrop_and_effect(monkeypatch, tmp_path):
    f1 = tmp_path / "one.txt"
    f1.write_text("x", encoding="utf-8")

    stored = {}

    class FakeWin32:
        @staticmethod
        def OpenClipboard():
            pass

        @staticmethod
        def CloseClipboard():
            pass

        @staticmethod
        def EmptyClipboard():
            pass

        @staticmethod
        def SetClipboardData(fmt, data):
            stored.setdefault(fmt, []).append(data)
            return 0

        @staticmethod
        def RegisterClipboardFormat(name):
            return 49999  # arbitrary id for "Preferred DropEffect"

    monkeypatch.setattr(sc, "win32clipboard", FakeWin32)
    monkeypatch.setattr(sc, "win32con", SimpleNamespace(CF_HDROP=15))
    import struct

    # HDROP blob goes under CF_HDROP; the drop effect under the registered format.
    assert sc.set_clipboard_files([f1], cut=False) is True
    assert set(stored) == {15, 49999}, "both CF_HDROP and Preferred DropEffect must be set"
    blob = stored[15][0]
    effect = struct.unpack("I", stored[49999][0])[0]
    assert effect == sc.DROPEFFECT_COPY
    assert [p.name for p in sc._parse_hdrop_blob(blob)] == ["one.txt"]

    # SetClipboardData receives raw bytes that pywin32 copies into global memory.
    assert isinstance(blob, bytes)

    stored.clear()
    assert sc.set_clipboard_files([f1], cut=True) is True
    assert struct.unpack("I", stored[49999][0])[0] == sc.DROPEFFECT_MOVE
    assert [p.name for p in sc._parse_hdrop_blob(stored[15][0])] == ["one.txt"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows clipboard path")
def test_set_clipboard_fallback_escapes_quotes(monkeypatch, tmp_path):
    f = tmp_path / "it's.txt"
    f.write_text("x", encoding="utf-8")
    monkeypatch.setattr(sc, "win32clipboard", None)
    recorded = {}

    def fake_run(cmd, **kwargs):
        recorded["ps"] = cmd[3]
        return None

    monkeypatch.setattr(sc.subprocess, "run", fake_run)
    assert sc.set_clipboard_files([f]) is True
    assert "it''s.txt" in recorded["ps"], "single quotes must be escaped for PowerShell"
