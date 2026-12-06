import os
import time

from pycommander.compare_logic import diff_trees


def test_newer_left(tmp_path):
    left = tmp_path / "L"
    right = tmp_path / "R"
    left.mkdir()
    right.mkdir()
    lf = left / "f.txt"
    rf = right / "f.txt"
    lf.write_text("old", encoding="utf-8")
    rf.write_text("new", encoding="utf-8")
    # Deterministic timestamps instead of relying on write ordering.
    old = time.time() - 100_000
    os.utime(rf, (old, old))
    new = time.time()
    os.utime(lf, (new, new))
    d = diff_trees(left, right)
    assert "f.txt" in d["newer_left"]
    assert "f.txt" not in d["same"]


def test_same_size_and_mtime(tmp_path):
    left = tmp_path / "L"
    right = tmp_path / "R"
    left.mkdir()
    right.mkdir()
    lf = left / "f.txt"
    rf = right / "f.txt"
    lf.write_text("same", encoding="utf-8")
    rf.write_text("same", encoding="utf-8")
    ts = time.time()
    os.utime(lf, (ts, ts))
    os.utime(rf, (ts, ts))
    d = diff_trees(left, right)
    assert "f.txt" in d["same"]
