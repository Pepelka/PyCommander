import pytest

from pycommander.text_viewer import detect_text_content, format_hex_dump
from pycommander.utils import get_file_bytes


def test_find_case_insensitive_simulation():
    body = "Foo bar foo"
    assert body.lower().find("foo".lower()) == 0


def test_detect_utf8():
    text, enc = detect_text_content(b"hello", "auto")
    assert text == "hello"
    assert enc == "utf-8"


def test_hex_dump():
    out = format_hex_dump(bytes(range(32)))
    assert "00000000" in out
    assert len(out.splitlines()) >= 2


def test_get_file_bytes_limit(tmp_path):
    f = tmp_path / "data.bin"
    f.write_bytes(bytes(range(100)))
    assert get_file_bytes(f, 10) == bytes(range(10))
    assert get_file_bytes(f) == bytes(range(100))


def test_truncated_editor_blocks_save(tk_root, tmp_path, monkeypatch):
    """Answering 'No' to the large-file prompt must open a read-only, capped
    buffer — saving it used to destroy the file's tail."""
    import pycommander.text_viewer as tv

    monkeypatch.setattr(tv.messagebox, "askyesno", lambda *a, **k: False)
    errors = []
    monkeypatch.setattr(
        tv.messagebox, "showerror", lambda *a, **k: errors.append(k.get("message", a))
    )
    big = tmp_path / "big.log"
    big.write_bytes(b"A" * (5 * 1024 * 1024) + b"TAIL")
    ed = tv.TextWorkbench(tk_root, big, editable=True)
    try:
        assert ed._truncated is True
        assert len(ed.text.get("1.0", "end-1c")) == tv.MAX_VIEW_BYTES
        assert ed._save() is False, "saving a truncated buffer must be refused"
        assert errors, "the refusal must be reported to the user"
        assert big.stat().st_size == 5 * 1024 * 1024 + 4, "file on disk must be untouched"
    finally:
        ed.destroy()


def test_large_editor_full_open_when_accepted(tk_root, tmp_path, monkeypatch):
    import pycommander.text_viewer as tv

    monkeypatch.setattr(tv.messagebox, "askyesno", lambda *a, **k: True)
    payload = b"B" * (tv.MAX_VIEW_BYTES + 100) + b"TAIL"
    big = tmp_path / "big2.log"
    big.write_bytes(payload)
    ed = tv.TextWorkbench(tk_root, big, editable=True)
    try:
        assert ed._truncated is False
        assert ed._save() is True
        assert big.stat().st_size == len(payload)
    finally:
        ed.destroy()


def test_viewer_blocks_paste_and_typing_keeps_copy(tk_root, tmp_path):
    import pycommander.text_viewer as tv

    f = tmp_path / "v.txt"
    f.write_text("hello", encoding="utf-8")
    ed = tv.TextWorkbench(tk_root, f, editable=False)
    try:
        event = lambda state, keysym, char: type("E", (), {"state": state, "keysym": keysym, "char": char})()
        assert ed._viewer_key_filter(event(0x4, "v", "\x16")) == "break"  # Ctrl+V paste
        assert ed._viewer_key_filter(event(0x4, "x", "\x18")) == "break"  # Ctrl+X cut
        assert ed._viewer_key_filter(event(0x4, "c", "\x03")) is None     # Ctrl+C copy stays allowed
        assert ed._viewer_key_filter(event(0, "Left", "")) is None        # navigation stays allowed
        assert ed._viewer_key_filter(event(0, "a", "a")) == "break"       # typing blocked
    finally:
        ed.destroy()
