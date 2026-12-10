import shutil

from pycommander.pane import FilePane


def _make_pane(tk_root, fake_app, path):
    return FilePane(tk_root, fake_app, path)


def test_pane_refresh_survives_deleted_folder(tk_root, fake_app, tmp_path):
    """A pane left inside a folder that gets deleted must not raise; it falls
    back to the nearest existing ancestor (previously refresh_both crashed)."""
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    gone = parent_dir / "gone"
    gone.mkdir()
    (gone / "f.txt").write_text("x", encoding="utf-8")
    (parent_dir / "sib.txt").write_text("y", encoding="utf-8")

    pane = _make_pane(tk_root, fake_app, gone)
    assert pane.current_path == gone
    shutil.rmtree(gone)

    pane.refresh()  # must not raise
    assert pane.current_path == parent_dir
    assert "sib.txt" in pane.tree.get_children()


def test_pane_refresh_empty_when_drive_missing(tk_root, fake_app, tmp_path):
    pane = _make_pane(tk_root, fake_app, tmp_path)
    # Simulate a totally unavailable path with no existing ancestors.
    gone = tmp_path / "a" / "b" / "c"
    pane.current_path = gone
    pane.refresh()  # must not raise
    assert pane.current_path == tmp_path or not pane.tree.get_children()


def test_select_all_uses_cached_metadata(tk_root, fake_app, tmp_path, monkeypatch):
    """Ctrl+A on hundreds of rows must not touch the filesystem per row."""
    for i in range(200):
        (tmp_path / f"f{i:03d}.txt").write_text("x", encoding="utf-8")
    pane = _make_pane(tk_root, fake_app, tmp_path)
    pane.refresh()

    def boom(path):
        raise AssertionError("filesystem touched during mark operations")

    monkeypatch.setattr(pane, "is_dir", boom)
    import pycommander.pane as pane_mod

    monkeypatch.setattr(pane_mod, "is_archive_file", boom)

    pane.mark_all()
    assert len(pane.marked_items) == 200

    pane.invert_marks()
    assert pane.marked_items == set()

    pane.unmark_all()
    assert pane.marked_items == set()


def test_mark_updates_use_archive_flag_from_cache(tk_root, fake_app, tmp_path):
    import zipfile

    z = tmp_path / "arc.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("x.txt", "x")
    (tmp_path / "d").mkdir()
    pane = _make_pane(tk_root, fake_app, tmp_path)
    pane.refresh()

    pane.toggle_mark("arc.zip")
    pane.toggle_mark("d")
    tags = {iid: pane.tree.item(iid, "tags") for iid in ("arc.zip", "d")}
    assert "marked_archive" in tags["arc.zip"]
    assert "marked_dir" in tags["d"]


def test_ctrl_click_keeps_native_selection(tk_root, fake_app, tmp_path):
    pane = _make_pane(tk_root, fake_app, tmp_path)
    # The old override hijacked Ctrl+Click for the context menu.
    assert pane.tree.bind("<Control-Button-1>") == ""
