from pycommander.compare_logic import (
    files_equal,
    split_matching_affixes,
    iter_simple_word_diff_chunks,
    file_hash,
    diff_trees,
)


def test_files_equal(tmp_path):
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    a.write_bytes(b"same")
    b.write_bytes(b"same")
    assert files_equal(a, b)
    assert file_hash(a) == file_hash(b)


def test_diff_trees(tmp_path):
    left = tmp_path / "L"
    right = tmp_path / "R"
    left.mkdir()
    right.mkdir()
    (left / "only_l.txt").write_text("1", encoding="utf-8")
    (right / "only_r.txt").write_text("2", encoding="utf-8")
    d = diff_trees(left, right)
    assert "only_l.txt" in d["only_left"]
    assert "only_r.txt" in d["only_right"]


def test_split_matching_affixes_resync_tail():
    l1 = "REC : 88.1  90.5  90.5  92.9  92.9  95.2  95.2  95.2  95.2  95.2"
    l2 = "REC : 57.1  66.7  73.8  90.5  92.9  92.9  95.2  95.2  95.2  95.2"
    p, s = split_matching_affixes(l1, l2)
    assert l1[:p] == l2[:p] == "REC : "
    assert l1[-s:] == l2[-s:]
    assert s >= len("  95.2  95.2  95.2  95.2")
    assert l1[p : len(l1) - s] != l2[p : len(l2) - s]


def test_simple_word_diff_pairs_by_index():
    mid1 = "88.1  90.5  92.9"
    mid2 = "57.1  66.7  92.9"
    chunks = list(iter_simple_word_diff_chunks(mid1, mid2))
    highlighted = [(a, b) for a, b, h in chunks if h]
    assert highlighted == [("88.1", "57.1"), ("90.5", "66.7")]
    assert not any(h for a, b, h in chunks if a == "92.9" and b == "92.9")