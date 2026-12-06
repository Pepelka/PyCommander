import os
import stat
from pathlib import Path
from unittest.mock import patch

from pycommander import delete_ops
from pycommander.delete_ops import delete_paths, delete_one_path


def test_permanent_delete(tmp_path):
    f = tmp_path / "gone.txt"
    f.write_text("x", encoding="utf-8")
    errs = delete_paths([f], permanent=True)
    assert not errs
    assert not f.exists()


@patch("pycommander.delete_ops.send2trash")
def test_recycle_delete(mock_st, tmp_path):
    f = tmp_path / "rb.txt"
    f.write_text("x", encoding="utf-8")
    delete_paths([f], permanent=False)
    mock_st.send2trash.assert_called_once()


def test_recycle_delete_refused_without_send2trash(tmp_path, monkeypatch):
    """Without send2trash a 'Recycle Bin' delete must not become permanent."""
    f = tmp_path / "precious.txt"
    f.write_text("keep me", encoding="utf-8")
    monkeypatch.setattr(delete_ops, "send2trash", None)
    err = delete_one_path(f, permanent=False)
    assert err is not None, "an error must be reported instead of deleting"
    assert f.exists()


def test_delete_stops_on_cancel(tmp_path):
    keep = tmp_path / "keep.txt"
    drop = tmp_path / "drop.txt"
    keep.write_text("1", encoding="utf-8")
    drop.write_text("2", encoding="utf-8")
    n = {"i": 0}

    def cancel():
        n["i"] += 1
        return n["i"] > 1

    errs = delete_paths([keep, drop], permanent=True, should_cancel=cancel)
    assert not keep.exists()
    assert drop.exists()
    assert not errs


def test_delete_one_path(tmp_path):
    f = tmp_path / "x.txt"
    f.write_text("a", encoding="utf-8")
    assert delete_one_path(f, permanent=True) is None
    assert not f.exists()


def test_permanent_delete_readonly_tree(tmp_path):
    """A read-only file (e.g. inside .git) must not break Shift+Del."""
    repo = tmp_path / "repo"
    objdir = repo / ".git" / "objects"
    objdir.mkdir(parents=True)
    ro = objdir / "ab12cd"
    ro.write_bytes(b"obj")
    os.chmod(ro, stat.S_IREAD)
    (repo / "keep.txt").write_text("x", encoding="utf-8")

    errs = delete_paths([repo], permanent=True)
    assert errs == []
    assert not repo.exists()


def test_remove_tree_readonly(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    ro = d / "ro.txt"
    ro.write_text("x", encoding="utf-8")
    os.chmod(ro, stat.S_IREAD)
    delete_ops.remove_tree(d)
    assert not d.exists()
