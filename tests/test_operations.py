from pathlib import Path
from unittest.mock import MagicMock

import pycommander.operations as operations
from pycommander.conflict import ConflictResolver
from pycommander.operations import (
    copy_dir_with_conflict,
    copy_file_with_conflict,
    move_with_conflict,
)

from conftest import StubResolver


def _make_resolver(**flags):
    resolver = ConflictResolver(MagicMock())
    for k, v in flags.items():
        setattr(resolver, k, v)
    return resolver


def test_copy_file_new(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")
    dst_dir = tmp_path / "dest"
    dst_dir.mkdir()
    resolver = _make_resolver(overwrite_all=True)
    assert copy_file_with_conflict(src, dst_dir, resolver) == "copied"
    assert (dst_dir / "a.txt").read_text(encoding="utf-8") == "hello"


def test_move_file(tmp_path):
    src = tmp_path / "b.txt"
    src.write_text("x", encoding="utf-8")
    dst = tmp_path / "moved"
    dst.mkdir()
    resolver = _make_resolver(overwrite_all=True)
    assert move_with_conflict(src, dst, resolver) == "moved"
    assert (dst / "b.txt").is_file()


def test_move_merge_skip_keeps_source(tmp_path):
    """F6 folder onto an existing folder, Skip on a conflicting file:
    the skipped source file must survive (previously the source was deleted)."""
    src = tmp_path / "s" / "proj"
    dst = tmp_path / "d" / "proj"
    src.mkdir(parents=True)
    dst.mkdir(parents=True)
    (src / "a.txt").write_text("SOURCE a", encoding="utf-8")
    (src / "new.txt").write_text("SOURCE new", encoding="utf-8")
    (dst / "a.txt").write_text("DEST a", encoding="utf-8")

    resolver = StubResolver("overwrite", "skip")
    result = move_with_conflict(src, dst, resolver)

    assert result == "moved"
    assert resolver.asked == 2
    assert src.exists(), "source folder must be kept when a file was skipped"
    assert (src / "a.txt").read_text(encoding="utf-8") == "SOURCE a"
    assert (dst / "a.txt").read_text(encoding="utf-8") == "DEST a", "skipped file must stay untouched"
    assert (dst / "new.txt").read_text(encoding="utf-8") == "SOURCE new", "other files still merge"


def test_move_merge_skip_all_keeps_source(tmp_path):
    src = tmp_path / "s" / "proj"
    dst = tmp_path / "d" / "proj"
    src.mkdir(parents=True)
    dst.mkdir(parents=True)
    (src / "a.txt").write_text("SOURCE a", encoding="utf-8")
    (dst / "a.txt").write_text("DEST a", encoding="utf-8")

    resolver = StubResolver("overwrite", "skip_all")
    move_with_conflict(src, dst, resolver)
    assert (src / "a.txt").read_text(encoding="utf-8") == "SOURCE a"


def test_move_merge_cancel_keeps_source(tmp_path):
    src = tmp_path / "s" / "proj"
    dst = tmp_path / "d" / "proj"
    src.mkdir(parents=True)
    dst.mkdir(parents=True)
    (src / "a.txt").write_text("SOURCE a", encoding="utf-8")
    (dst / "a.txt").write_text("DEST a", encoding="utf-8")

    resolver = StubResolver("overwrite", "cancel")
    result = move_with_conflict(src, dst, resolver)
    assert result == "cancelled"
    assert (src / "a.txt").read_text(encoding="utf-8") == "SOURCE a"


def test_move_merge_complete_removes_source(tmp_path):
    src = tmp_path / "s" / "proj"
    dst = tmp_path / "d" / "proj"
    src.mkdir(parents=True)
    dst.mkdir(parents=True)
    (src / "a.txt").write_text("SOURCE a", encoding="utf-8")
    (dst / "a.txt").write_text("DEST a", encoding="utf-8")

    resolver = StubResolver("overwrite", "overwrite")
    result = move_with_conflict(src, dst, resolver)
    assert result == "moved"
    assert not src.exists()
    assert (dst / "a.txt").read_text(encoding="utf-8") == "SOURCE a"


def test_copy_dir_continues_past_error(tmp_path, monkeypatch):
    """One unreadable file must not abort the rest of the folder copy."""
    src = tmp_path / "src"
    src.mkdir()
    for i in range(5):
        (src / f"f{i}.txt").write_text(str(i), encoding="utf-8")
    dst = tmp_path / "dst"

    real_stream = operations._copy_stream

    def flaky(s, d, resolver, chunk=None):
        if Path(s).name == "f1.txt":
            raise OSError("locked")
        return real_stream(s, d, resolver)

    monkeypatch.setattr(operations, "_copy_stream", flaky)
    errors: list[str] = []
    resolver = StubResolver("overwrite", "overwrite")
    res = copy_dir_with_conflict(src, dst, resolver, errors)

    assert res == "skipped"
    assert any("f1.txt" in e for e in errors)
    assert {p.name for p in dst.iterdir()} == {"f0.txt", "f2.txt", "f3.txt", "f4.txt"}


def test_copy_file_error_returned(tmp_path, monkeypatch):
    src = tmp_path / "a.txt"
    src.write_text("x", encoding="utf-8")
    dst = tmp_path / "dest"
    dst.mkdir()

    def boom(s, d, resolver, chunk=None):
        raise OSError("locked")

    monkeypatch.setattr(operations, "_copy_stream", boom)
    errors: list[str] = []
    resolver = StubResolver("overwrite", "overwrite")
    assert copy_file_with_conflict(src, dst, resolver, errors) == "error"
    assert any("locked" in e for e in errors)


def test_copy_file_cancel_mid_stream(tmp_path):
    """Cancel must interrupt a single large file and remove the partial output."""
    import builtins

    src = tmp_path / "big.bin"
    src.write_bytes(b"x" * (2 * 1024 * 1024 + 500_000))  # > 2 chunks
    dst = tmp_path / "out.bin"
    resolver = ConflictResolver(MagicMock())
    states = {"reads": 0}

    orig_open = builtins.open

    def guarded_open(file, mode="r", *a, **k):
        fh = orig_open(file, mode, *a, **k)
        if Path(file) == src and "rb" in mode:
            orig_read = fh.read

            def counting_read(n=-1):
                states["reads"] += 1
                if states["reads"] > 1:
                    resolver.cancelled = True
                return orig_read(n)

            fh.read = counting_read
        return fh

    builtins.open = guarded_open
    try:
        result = copy_file_with_conflict(src, dst, resolver)
    finally:
        builtins.open = orig_open
    assert result == "cancelled"
    assert not dst.exists(), "partial output must be removed on cancel"
