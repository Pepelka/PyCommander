from pycommander.duplicates import find_duplicates
from pycommander.search import search_files


def test_search_files_cancel(tmp_path):
    for i in range(50):
        (tmp_path / f"f{i:02d}.txt").write_text("x", encoding="utf-8")
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 5

    hits = search_files(tmp_path, should_cancel=cancel)
    assert calls["n"] > 5, "cancellation hook must be consulted"
    assert len(hits) <= 5


def test_search_files_no_cancel_hook(tmp_path):
    for i in range(10):
        (tmp_path / f"f{i:02d}.txt").write_text("x", encoding="utf-8")
    assert len(search_files(tmp_path)) == 10


def test_find_duplicates_cancel(tmp_path):
    data = b"same content"
    for i in range(10):
        (tmp_path / f"f{i:02d}.bin").write_bytes(data)
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 3

    groups = find_duplicates(tmp_path, should_cancel=cancel)
    assert calls["n"] > 3
    assert sum(len(v) for v in groups.values()) < 10


def test_find_duplicates_groups(tmp_path):
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_bytes(b"duplicate content")
    b.write_bytes(b"duplicate content")
    groups = find_duplicates(tmp_path)
    assert len(groups) == 1
    assert len(next(iter(groups.values()))) == 2
