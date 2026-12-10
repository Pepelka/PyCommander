import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from pycommander.archives import (
    _member_rel_name,
    _safe_dest_path,
    find_archive_root,
    find_archive_extract_target,
    list_archive_entries,
    read_archive_file,
    extract_archive_item,
    add_paths_to_zip,
)

try:
    import py7zr
except ImportError:
    py7zr = None


def test_archive_file_copy_not_full_extract(tmp_path):
    zpath = tmp_path / "t.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("inside.txt", "secret")
    assert find_archive_extract_target(zpath) is None
    member = tmp_path / "t.zip" / "inside.txt"
    assert find_archive_extract_target(member) == (zpath.resolve(), "inside.txt")


def test_zip_list_and_extract(tmp_path):
    zpath = tmp_path / "t.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("folder/hi.txt", "data")
    inner = tmp_path / "t.zip" / "folder"
    assert find_archive_root(inner) is not None
    arch, rel = find_archive_root(inner)
    assert arch == zpath.resolve()
    entries = list_archive_entries(arch, rel)
    assert any(e["name"] == "hi.txt" for e in entries)
    out = tmp_path / "out"
    extract_archive_item(arch, f"{rel}/hi.txt".strip("/"), out, None)
    assert (out / "hi.txt").read_text(encoding="utf-8") == "data"


def test_add_paths_to_zip(tmp_path):
    f = tmp_path / "one.txt"
    f.write_text("1", encoding="utf-8")
    z = tmp_path / "out.zip"
    add_paths_to_zip(z, [f])
    with zipfile.ZipFile(z) as zf:
        assert "one.txt" in zf.namelist()


def test_extract_rejects_path_traversal(tmp_path):
    """Members with '..' or absolute paths must never escape the destination."""
    z = tmp_path / "evil.zip"
    abs_name = str(tmp_path / "abs_escaped.txt").replace("\\", "/")
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("pkg/ok.txt", "fine")
        zf.writestr("pkg/../../escaped.txt", "pwned")
        zf.writestr(f"pkg/{abs_name}", "pwned-abs")
    dest = tmp_path / "out"
    dest.mkdir()

    assert extract_archive_item(z, "pkg", dest, None) is True
    extracted = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    assert extracted == ["pkg/ok.txt"]
    assert not (tmp_path / "escaped.txt").exists()
    assert not (tmp_path / "abs_escaped.txt").exists()


def test_extract_tar_rejects_path_traversal(tmp_path):
    t = tmp_path / "evil.tar"
    with tarfile.open(t, "w") as tf:
        for name in ("pkg/ok.txt", "pkg/../../escaped_tar.txt"):
            ti = tarfile.TarInfo(name)
            ti.size = 5
            tf.addfile(ti, io.BytesIO(b"pwned"))
    dest = tmp_path / "out"
    dest.mkdir()
    extract_archive_item(t, "pkg", dest, None)
    assert (dest / "pkg" / "ok.txt").is_file()
    assert not (tmp_path / "escaped_tar.txt").exists()


def test_extract_zip_nested_dirs(tmp_path):
    z = tmp_path / "n.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("pkg/sub/deep.txt", "deep")
        zf.writestr("pkg/top.txt", "top")
    out = tmp_path / "out"
    out.mkdir()
    assert extract_archive_item(z, "pkg", out, None) is True
    assert (out / "pkg" / "sub" / "deep.txt").read_text(encoding="utf-8") == "deep"
    assert (out / "pkg" / "top.txt").read_text(encoding="utf-8") == "top"


def test_tar_member_names_preserve_dotfiles(tmp_path):
    """tar stores members as './x'; './' must be dropped but dots must survive."""
    t = tmp_path / "demo.tar"
    with tarfile.open(t, "w") as tf:
        for name, payload in (
            ("./readme.txt", b"hello"),
            (".gitignore", b"dot"),
            (".github/workflows/ci.yml", b"ci"),
            ("./src/main.py", b"main"),
        ):
            ti = tarfile.TarInfo(name)
            ti.size = len(payload)
            tf.addfile(ti, io.BytesIO(payload))

    with tarfile.open(t) as tf:
        assert "./readme.txt" in tf.getnames()

    names = {e["name"] for e in list_archive_entries(t, "")}
    assert names == {"readme.txt", ".gitignore", ".github", "src"}

    # F3 view of a './'-prefixed member used to raise KeyError
    arch, rel = find_archive_root(t / "readme.txt")
    assert read_archive_file(arch, rel) == b"hello"
    arch2, rel2 = find_archive_root(t / ".gitignore")
    assert read_archive_file(arch2, rel2) == b"dot"

    out = tmp_path / "out"
    out.mkdir()
    assert extract_archive_item(t, ".github", out, None) is True
    assert (out / ".github" / "workflows" / "ci.yml").read_bytes() == b"ci", \
        "root-level dot directories must keep their dot"


def test_member_name_helpers():
    assert _member_rel_name("./readme.txt") == "readme.txt"
    assert _member_rel_name(".gitignore") == ".gitignore"
    assert _member_rel_name("a\\b\\c.txt") == "a/b/c.txt"
    assert _member_rel_name("/abs/x") == "abs/x"
    assert _safe_dest_path(Path("d"), "a/b.txt") == Path("d") / "a" / "b.txt"
    assert _safe_dest_path(Path("d"), "../escape") is None
    assert _safe_dest_path(Path("d"), "C:/windows/x") is None
    assert _safe_dest_path(Path("d"), "/abs") is None
    assert _safe_dest_path(Path("d"), "a//b") is None


def test_read_archive_file_missing_raises(tmp_path):
    z = tmp_path / "t.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.txt", "x")
    with pytest.raises(FileNotFoundError):
        read_archive_file(z, "nope.txt")


@pytest.mark.skipif(py7zr is None, reason="py7zr not installed")
def test_7z_list_read_extract(tmp_path):
    z = tmp_path / "s.7z"
    with py7zr.SevenZipFile(z, "w") as sz:
        sz.writestr(b"seven", "data.txt")
        sz.writestr(b"nested", "dir/inner.txt")
    assert find_archive_root(z) is not None
    entries = list_archive_entries(z, "")
    names = {e["name"] for e in entries}
    assert {"data.txt", "dir"} <= names
    sizes = {e["name"]: e["size"] for e in entries}
    assert sizes["data.txt"] == 5, "uncompressed sizes must be reported, not 0"

    arch, rel = find_archive_root(z / "data.txt")
    assert read_archive_file(arch, rel) == b"seven"

    out = tmp_path / "out"
    out.mkdir()
    assert extract_archive_item(z, "", out, None) is True
    assert (out / "data.txt").read_bytes() == b"seven"
    assert (out / "dir" / "inner.txt").read_bytes() == b"nested"
