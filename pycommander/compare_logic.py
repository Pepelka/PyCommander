"""File/folder compare helpers (non-GUI)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path


def file_hash(path: Path, chunk: int = 65536) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            h.update(data)
    return h.hexdigest()


def files_equal(path_a: Path, path_b: Path) -> bool:
    try:
        if path_a.stat().st_size != path_b.stat().st_size:
            return False
    except OSError:
        return False
    return file_hash(path_a) == file_hash(path_b)


def walk_rel_map(root: Path) -> dict[str, tuple[int, float]]:
    """Map relative path -> (size, mtime) for files under root."""
    out: dict[str, tuple[int, float]] = {}
    root = root.resolve()
    if not root.is_dir():
        return out
    for p in root.rglob("*"):
        if p.is_file():
            rel = str(p.relative_to(root)).replace("\\", "/")
            try:
                st = p.stat()
                out[rel] = (st.st_size, st.st_mtime)
            except OSError:
                pass
    return out


def iter_simple_word_diff_chunks(s1: str, s2: str):
    """
    Yield (left, right, highlight) for simple compare mode.

    Words are paired by index (1st with 1st, …); no insert/delete alignment.
    Whitespace segments are not highlighted.
    """
    tok1 = re.split(r"(\S+)", s1)
    tok2 = re.split(r"(\S+)", s2)
    words1 = tok1[1::2]
    words2 = tok2[1::2]
    n = max(len(words1), len(words2))
    words1.extend([""] * (n - len(words1)))
    words2.extend([""] * (n - len(words2)))

    yield tok1[0] if tok1 else "", tok2[0] if tok2 else "", False
    for i in range(n):
        yield words1[i], words2[i], words1[i] != words2[i]
        sep_i = 2 + 2 * i
        sep1 = tok1[sep_i] if sep_i < len(tok1) else ""
        sep2 = tok2[sep_i] if sep_i < len(tok2) else ""
        yield sep1, sep2, False


def split_matching_affixes(s1: str, s2: str) -> tuple[int, int]:
    """
    Longest common prefix and suffix (non-overlapping) between two strings.
    Used so inline compare does not highlight identical tails after an edit.
    """
    plen = 0
    while plen < len(s1) and plen < len(s2) and s1[plen] == s2[plen]:
        plen += 1
    max_suffix = min(len(s1) - plen, len(s2) - plen)
    slen = 0
    while slen < max_suffix and s1[len(s1) - 1 - slen] == s2[len(s2) - 1 - slen]:
        slen += 1
    return plen, slen


def diff_trees(left: Path, right: Path) -> dict[str, list[str]]:
    """Classify relative paths: only_left, only_right, newer_left, newer_right, same."""
    lm = walk_rel_map(left)
    rm = walk_rel_map(right)
    keys = set(lm) | set(rm)
    result = {
        "only_left": [],
        "only_right": [],
        "newer_left": [],
        "newer_right": [],
        "same": [],
    }
    for k in sorted(keys):
        if k not in rm:
            result["only_left"].append(k)
        elif k not in lm:
            result["only_right"].append(k)
        elif lm[k][1] > rm[k][1] + 1:
            result["newer_left"].append(k)
        elif rm[k][1] > lm[k][1] + 1:
            result["newer_right"].append(k)
        elif lm[k][0] == rm[k][0]:
            result["same"].append(k)
        else:
            result["newer_left"].append(k)
    return result