import pytest

from pycommander.pane import FilePane


@pytest.mark.timeout(60)
def test_pane_refresh_lists_2000_entries(tk_root, fake_app, tmp_path):
    """The pane must list large folders completely (the old test only timed
    os.scandir, which said nothing about the app)."""
    for i in range(2000):
        (tmp_path / f"f_{i:04d}.txt").write_text("x", encoding="utf-8")
    pane = FilePane(tk_root, fake_app, tmp_path)
    pane.refresh()
    rows = [c for c in pane.tree.get_children() if c != ".."]
    assert len(rows) == 2000
    assert not pane._entries_truncated
