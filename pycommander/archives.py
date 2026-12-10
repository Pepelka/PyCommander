"""Archive virtual filesystem helpers."""
import os
import stat
import datetime
import shutil
import tempfile
import zipfile
import tarfile
from pathlib import Path

from pycommander.paths import get_path_info

ARCHIVE_EXTENSIONS = (
    ".zip", ".jar", ".war", ".whl",
    ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz",
    ".7z",
)

_COPY_CHUNK = 1024 * 1024

try:
    import py7zr
except ImportError:  # pragma: no cover
    py7zr = None  # type: ignore


def _member_rel_name(name: str) -> str:
    """Normalise an archive member name to a slash-separated relative path.

    Only a real './' prefix is removed (tar members are often stored as
    './x'); leading dotfiles such as '.gitignore' are kept intact.
    """
    name = name.replace("\\", "/").strip("/")
    while name.startswith("./"):
        name = name[2:]
    return name


def _safe_dest_path(dest_dir: Path, rel: str) -> Path | None:
    """Join dest_dir with a member path, rejecting traversal outside it.

    Returns None for absolute names, drive paths (any ':' component — a bare
    'C:' would reset the join to a drive-relative path), '..' components or
    NUL bytes — those members are skipped instead of written.
    """
    if not rel or "\0" in rel:
        return None
    rel = rel.replace("\\", "/")
    if rel.startswith("/") or (len(rel) > 1 and rel[1] == ":"):
        return None
    parts = rel.split("/")
    if any(p in ("", "..") for p in parts):
        return None
    if any(":" in p for p in parts):
        return None
    return dest_dir.joinpath(*parts)


def _make_writable(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def _zip_mtime(info: zipfile.ZipInfo) -> float:
    try:
        return datetime.datetime(*info.date_time).timestamp()
    except Exception:
        return 0


def _resolve_overwrite(
    resolver,
    archive_path: Path,
    member: str,
    target: Path,
    size: int,
    mtime: float,
) -> str:
    """Ask the resolver when target exists. Returns 'proceed' | 'skip' | 'cancel'."""
    if not target.exists() or resolver is None:
        return "proceed"
    src_info = {
        "name": target.name,
        "path": f"{archive_path.name}/{member}",
        "size": size,
        "mtime": mtime,
        "is_dir": False,
    }
    act = resolver.resolve(src_info, get_path_info(target), target)
    if act == "cancel":
        return "cancel"
    if act == "skip":
        return "skip"
    _make_writable(target)
    return "proceed"


def _is_7z(archive_path: Path) -> bool:
    return py7zr is not None and archive_path.name.lower().endswith(".7z")


def is_archive_file(path: Path) -> bool:
    """Check if the given path is a supported archive file."""
    try:
        if not path.is_file():
            return False
        name = path.name.lower()
        if any(name.endswith(ext) for ext in ARCHIVE_EXTENSIONS):
            if zipfile.is_zipfile(str(path)) or tarfile.is_tarfile(str(path)):
                return True
            if name.endswith(".7z") and py7zr is not None:
                try:
                    with py7zr.SevenZipFile(path, mode="r"):
                        return True
                except Exception:
                    return False
        return False
    except OSError:
        return False


def find_archive_root(path: Path) -> tuple[Path, str] | None:
    """
    Check if `path` is an archive file or points inside an archive.
    Returns (archive_file_path, internal_relpath) or None.
    """
    cur = path
    sub_parts = []
    while True:
        try:
            if cur.is_file() and is_archive_file(cur):
                rel = "/".join(reversed(sub_parts))
                return (cur.resolve(), rel)
        except OSError:
            pass
        if cur.parent == cur:
            break
        sub_parts.append(cur.name)
        cur = cur.parent
    return None


def find_archive_extract_target(path: Path) -> tuple[Path, str] | None:
    """
    Path inside an archive that should be extracted (not the .zip/.tar file on disk).
    Returns (archive_path, internal_relpath) or None for normal file/directory copy.
    """
    info = find_archive_root(path)
    if info is None:
        return None
    arch, rel = info
    if not rel:
        try:
            if path.resolve() == arch.resolve():
                return None
        except OSError:
            if path == arch:
                return None
    return info


def list_archive_entries(archive_path: Path, relpath: str = "") -> list[dict]:
    """List direct children inside an archive at `relpath`."""
    relpath = _member_rel_name(relpath)
    entries: dict[str, dict] = {}

    if zipfile.is_zipfile(str(archive_path)):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                fn = _member_rel_name(info.filename)
                if not fn:
                    continue
                sub = _relative_under(fn, relpath)
                if sub is None:
                    continue
                parts = sub.split("/")
                item_name = parts[0]
                is_dir = len(parts) > 1 or info.is_dir()
                if item_name not in entries or (is_dir and not entries[item_name]["is_dir"]):
                    entries[item_name] = {
                        "name": item_name,
                        "is_dir": is_dir,
                        "size": 0 if is_dir else info.file_size,
                        "mtime": _zip_mtime(info),
                        "is_archive": False,
                    }
    elif tarfile.is_tarfile(str(archive_path)):
        with tarfile.open(archive_path, "r:*") as tf:
            for m in tf.getmembers():
                fn = _member_rel_name(m.name)
                if not fn:
                    continue
                sub = _relative_under(fn, relpath)
                if sub is None:
                    continue
                parts = sub.split("/")
                item_name = parts[0]
                is_dir = len(parts) > 1 or m.isdir()
                if item_name not in entries or (is_dir and not entries[item_name]["is_dir"]):
                    entries[item_name] = {
                        "name": item_name,
                        "is_dir": is_dir,
                        "size": 0 if is_dir else m.size,
                        "mtime": m.mtime,
                        "is_archive": False,
                    }
    elif _is_7z(archive_path):
        return list_7z_entries(archive_path, relpath)
    return list(entries.values())


def _relative_under(fn: str, relpath: str) -> str | None:
    """Return fn's path below relpath, or None when fn is elsewhere/equal."""
    if not relpath:
        return fn
    if fn == relpath:
        return None
    if not fn.startswith(relpath + "/"):
        return None
    return fn[len(relpath) + 1:]


def read_archive_file(archive_path: Path, relpath: str) -> bytes:
    """Read full raw bytes of an entry inside an archive."""
    relpath = _member_rel_name(relpath)
    if zipfile.is_zipfile(str(archive_path)):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                if _member_rel_name(info.filename) == relpath and not info.is_dir():
                    with zf.open(info) as f:
                        return f.read()
            raise FileNotFoundError(f"Not found in archive: {relpath}")
    elif tarfile.is_tarfile(str(archive_path)):
        with tarfile.open(archive_path, "r:*") as tf:
            for m in tf.getmembers():
                if _member_rel_name(m.name) == relpath and m.isfile():
                    f = tf.extractfile(m)
                    if f is None:
                        break
                    return f.read()
            raise FileNotFoundError(f"Not a regular file in archive: {relpath}")
    elif _is_7z(archive_path):
        return _read_7z_file(archive_path, relpath)
    raise ValueError(f"Unsupported archive format: {archive_path}")


def extract_archive_item(
    archive_path: Path, relpath: str, dest_dir: Path, resolver=None
) -> bool:
    """Extract an archive file or directory into `dest_dir` with conflict resolution."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    relpath = _member_rel_name(relpath)
    if zipfile.is_zipfile(str(archive_path)):
        return _extract_zip(archive_path, relpath, dest_dir, resolver)
    if tarfile.is_tarfile(str(archive_path)):
        return _extract_tar(archive_path, relpath, dest_dir, resolver)
    if _is_7z(archive_path):
        return _extract_7z(archive_path, relpath, dest_dir, resolver)
    return False


def _extract_zip(archive_path: Path, relpath: str, dest_dir: Path, resolver) -> bool:
    with zipfile.ZipFile(archive_path, "r") as zf:
        infos = zf.infolist()
        base_folder = ""
        prefix = ""
        if relpath:
            exact = [i for i in infos if _member_rel_name(i.filename) == relpath]
            if exact and not exact[0].is_dir():
                return _extract_zip_member(archive_path, zf, exact[0], relpath, dest_dir, resolver)
            prefix = relpath + "/"
            base_folder = Path(relpath).name

        for info in infos:
            if resolver is not None and resolver.cancelled:
                return False
            fn = _member_rel_name(info.filename)
            if info.is_dir() or not fn:
                continue
            if prefix and not fn.startswith(prefix):
                continue
            sub_rel = fn[len(prefix):] if prefix else fn
            if not sub_rel:
                continue
            joined = f"{base_folder}/{sub_rel}" if base_folder else sub_rel
            target_path = _safe_dest_path(dest_dir, joined)
            if target_path is None:
                continue  # refuse members that would escape dest_dir
            target_path.parent.mkdir(parents=True, exist_ok=True)
            act = _resolve_overwrite(resolver, archive_path, info.filename, target_path, info.file_size, _zip_mtime(info))
            if act == "cancel":
                return False
            if act == "skip":
                continue
            with zf.open(info) as src, open(target_path, "wb") as dst:
                shutil.copyfileobj(src, dst, _COPY_CHUNK)
        return True


def _extract_zip_member(archive_path: Path, zf, info, relpath: str, dest_dir: Path, resolver) -> bool:
    out_path = _safe_dest_path(dest_dir, Path(relpath).name)
    if out_path is None:
        return False
    act = _resolve_overwrite(resolver, archive_path, relpath, out_path, info.file_size, _zip_mtime(info))
    if act == "cancel":
        return False
    if act == "skip":
        return True
    with zf.open(info) as src, open(out_path, "wb") as dst:
        shutil.copyfileobj(src, dst, _COPY_CHUNK)
    return True


def _extract_tar(archive_path: Path, relpath: str, dest_dir: Path, resolver) -> bool:
    with tarfile.open(archive_path, "r:*") as tf:
        members = tf.getmembers()
        base_folder = ""
        prefix = ""
        if relpath:
            exact = [m for m in members if _member_rel_name(m.name) == relpath]
            if exact and not exact[0].isdir():
                return _extract_tar_member(archive_path, tf, exact[0], relpath, dest_dir, resolver)
            prefix = relpath + "/"
            base_folder = Path(relpath).name

        for m in members:
            if resolver is not None and resolver.cancelled:
                return False
            fn = _member_rel_name(m.name)
            if m.isdir() or not fn:
                continue
            if prefix and not fn.startswith(prefix):
                continue
            sub_rel = fn[len(prefix):] if prefix else fn
            if not sub_rel:
                continue
            joined = f"{base_folder}/{sub_rel}" if base_folder else sub_rel
            target_path = _safe_dest_path(dest_dir, joined)
            if target_path is None:
                continue
            target_path.parent.mkdir(parents=True, exist_ok=True)
            act = _resolve_overwrite(resolver, archive_path, m.name, target_path, m.size, m.mtime)
            if act == "cancel":
                return False
            if act == "skip":
                continue
            f = tf.extractfile(m)
            if f is None:
                continue
            with open(target_path, "wb") as dst:
                shutil.copyfileobj(f, dst, _COPY_CHUNK)
        return True


def _extract_tar_member(archive_path: Path, tf, m, relpath: str, dest_dir: Path, resolver) -> bool:
    out_path = _safe_dest_path(dest_dir, Path(relpath).name)
    if out_path is None:
        return False
    act = _resolve_overwrite(resolver, archive_path, relpath, out_path, m.size, m.mtime)
    if act == "cancel":
        return False
    if act == "skip":
        return True
    f = tf.extractfile(m)
    if f is None:
        return False
    with open(out_path, "wb") as dst:
        shutil.copyfileobj(f, dst, _COPY_CHUNK)
    return True


def _read_7z_members(z, stored_names: list[str]) -> dict[str, bytes]:
    """Read 7z members into memory (py7zr has extract(), not read())."""
    if not stored_names:
        return {}
    out: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        z.extract(path=root, targets=stored_names)
        for stored in stored_names:
            path = root / stored.replace("\\", "/")
            if not path.is_file():
                path = root / Path(stored.replace("\\", "/")).name
            if not path.is_file():
                continue
            payload = path.read_bytes()
            rel = _member_rel_name(stored)
            out[rel] = payload
            out[stored] = payload
    return out


def _extract_7z(archive_path: Path, relpath: str, dest_dir: Path, resolver) -> bool:
    if py7zr is None:
        return False
    with py7zr.SevenZipFile(archive_path, mode="r") as z:
        infos = z.list()
        base_folder = ""
        prefix = ""
        if relpath:
            exact = [f for f in infos if _member_rel_name(f.filename) == relpath]
            if exact and not exact[0].is_directory:
                return _extract_7z_member(archive_path, z, exact[0], relpath, dest_dir, resolver)
            prefix = relpath + "/"
            base_folder = Path(relpath).name

        targets = [
            f for f in infos
            if not f.is_directory and (not prefix or _member_rel_name(f.filename).startswith(prefix))
        ]
        if not targets:
            return True
        if resolver is not None and resolver.cancelled:
            return False
        data = _read_7z_members(z, [f.filename for f in targets])
        for f in targets:
            if resolver is not None and resolver.cancelled:
                return False
            fn = _member_rel_name(f.filename)
            sub_rel = fn[len(prefix):] if prefix else fn
            if not sub_rel:
                continue
            joined = f"{base_folder}/{sub_rel}" if base_folder else sub_rel
            target_path = _safe_dest_path(dest_dir, joined)
            if target_path is None:
                continue
            target_path.parent.mkdir(parents=True, exist_ok=True)
            act = _resolve_overwrite(resolver, archive_path, f.filename, target_path, f.uncompressed or 0, _7z_mtime(f))
            if act == "cancel":
                return False
            if act == "skip":
                continue
            payload = data.get(f.filename)
            if payload is None:
                continue
            target_path.write_bytes(payload)
        return True


def _extract_7z_member(archive_path: Path, z, f, relpath: str, dest_dir: Path, resolver) -> bool:
    out_path = _safe_dest_path(dest_dir, Path(relpath).name)
    if out_path is None:
        return False
    act = _resolve_overwrite(resolver, archive_path, relpath, out_path, f.uncompressed or 0, _7z_mtime(f))
    if act == "cancel":
        return False
    if act == "skip":
        return True
    payload = _read_7z_members(z, [f.filename]).get(f.filename)
    if payload is None:
        return False
    out_path.write_bytes(payload)
    return True


def _7z_mtime(f) -> float:
    try:
        return f.creationtime.timestamp() if f.creationtime else 0
    except Exception:
        return 0


def _read_7z_file(archive_path: Path, relpath: str) -> bytes:
    with py7zr.SevenZipFile(archive_path, mode="r") as z:
        stored = {_member_rel_name(f.filename): f.filename for f in z.list()}
        if relpath not in stored:
            raise FileNotFoundError(f"Not a regular file in archive: {relpath}")
        data = _read_7z_members(z, [stored[relpath]])
    payload = data.get(relpath, data.get(stored[relpath]))
    if payload is None:
        raise FileNotFoundError(f"Not a regular file in archive: {relpath}")
    return payload


def list_7z_entries(archive_path: Path, relpath: str = "") -> list[dict]:
    if py7zr is None:
        return []
    relpath = _member_rel_name(relpath)
    entries: dict[str, dict] = {}
    with py7zr.SevenZipFile(archive_path, mode="r") as z:
        for f in z.list():
            fn = _member_rel_name(f.filename)
            if not fn:
                continue
            sub = _relative_under(fn, relpath)
            if sub is None:
                continue
            parts = sub.split("/")
            item = parts[0]
            is_dir = len(parts) > 1 or f.is_directory
            if item not in entries or (is_dir and not entries[item]["is_dir"]):
                entries[item] = {
                    "name": item,
                    "is_dir": is_dir,
                    "size": 0 if is_dir else (f.uncompressed or 0),
                    "mtime": _7z_mtime(f),
                    "is_archive": False,
                }
    return list(entries.values())


def add_paths_to_zip(zip_path: Path, sources: list[Path], arc_prefix: str = "") -> None:
    """Append files/folders to a zip (create if missing)."""
    arc_prefix = arc_prefix.strip("/").replace("\\", "/")
    mode = "a" if zip_path.exists() else "w"
    with zipfile.ZipFile(zip_path, mode, compression=zipfile.ZIP_DEFLATED) as zf:
        for src in sources:
            if src.is_dir():
                for p in src.rglob("*"):
                    if p.is_file():
                        rel = p.relative_to(src)
                        arcname = f"{arc_prefix}/{rel}".strip("/") if arc_prefix else str(rel)
                        zf.write(p, arcname.replace("\\", "/"))
            elif src.is_file():
                arcname = f"{arc_prefix}/{src.name}".strip("/") if arc_prefix else src.name
                zf.write(src, arcname.replace("\\", "/"))


def create_zip_from_selection(dest_zip: Path, sources: list[Path]) -> None:
    add_paths_to_zip(dest_zip, sources)
