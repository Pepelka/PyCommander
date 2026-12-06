"""File copy/move with conflict handling."""
import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path

from pycommander.delete_ops import remove_tree
from pycommander.paths import get_path_info
from pycommander.conflict import ConflictResolver

_COPY_CHUNK = 1024 * 1024


def _append(errors: list[str] | None, message: str) -> None:
    if errors is not None:
        errors.append(message)


def _copy_stream(src: Path, dst: Path, resolver: ConflictResolver, chunk: int = _COPY_CHUNK) -> bool:
    """Chunked copy so Cancel is honoured even for one huge file.

    Returns True on success, False when cancelled (partial output removed).
    Raises OSError on failure.
    """
    cancelled = False
    with open(src, "rb") as fsrc, open(dst, "wb") as fdst:
        while True:
            if resolver.cancelled:
                cancelled = True
                break
            buf = fsrc.read(chunk)
            if not buf:
                break
            fdst.write(buf)
    if cancelled:
        try:
            dst.unlink()
        except OSError:
            pass
        return False
    try:
        shutil.copystat(src, dst)
    except OSError:
        pass
    return True


def copy_file_with_conflict(
    src: Path, dst: Path, resolver: ConflictResolver, errors: list[str] | None = None
) -> str:
    """
    Copy a single file from src to dst respecting conflict resolution.
    Returns: 'copied', 'skipped', 'cancelled', or 'error' (message in errors).
    """
    if resolver.cancelled:
        return "cancelled"

    resolver.report_file(src)
    try:
        dst_is_dir = dst.is_dir()
    except OSError:
        dst_is_dir = False
    target_file = dst / src.name if dst_is_dir else dst

    try:
        if src.resolve() == target_file.resolve():
            return "skipped"
    except Exception:
        pass

    if target_file.exists():
        src_info = get_path_info(src)
        dst_info = get_path_info(target_file)
        action = resolver.resolve(src_info, dst_info, target_file)
        if action == "cancel":
            return "cancelled"
        elif action == "skip":
            return "skipped"

        # Overwrite
        try:
            os.chmod(target_file, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        try:
            ok = _copy_stream(src, target_file, resolver)
        except OSError as e:
            _append(errors, f"{src.name}: {e}")
            return "error"
        if not ok:
            return "cancelled"
        return "copied"
    else:
        try:
            target_file.parent.mkdir(parents=True, exist_ok=True)
            ok = _copy_stream(src, target_file, resolver)
        except OSError as e:
            _append(errors, f"{src.name}: {e}")
            return "error"
        if not ok:
            return "cancelled"
        return "copied"


def copy_dir_with_conflict(
    src_dir: Path, dst_dir: Path, resolver: ConflictResolver, errors: list[str] | None = None
) -> str:
    """
    Recursively copy directory contents respecting conflict resolution.
    One unreadable/failed entry does not abort the rest; its message goes to
    `errors` and the result is 'skipped'.
    Returns: 'copied', 'skipped', 'cancelled', or 'error'.
    """
    if resolver.cancelled:
        return "cancelled"

    try:
        dst_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        _append(errors, f"{src_dir.name}: {e}")
        return "error"
    try:
        entries = list(src_dir.iterdir())
    except OSError as e:
        _append(errors, f"{src_dir.name}: {e}")
        return "error"

    incomplete = False
    for entry in entries:
        if resolver.cancelled:
            return "cancelled"
        resolver.report_file(entry)
        target = dst_dir / entry.name
        try:
            is_dir = entry.is_dir()
        except OSError as e:
            _append(errors, f"{entry.name}: {e}")
            incomplete = True
            continue
        if is_dir:
            res = copy_dir_with_conflict(entry, target, resolver, errors)
            if res == "cancelled":
                return "cancelled"
            if res in ("error", "skipped"):
                incomplete = True
        else:
            res = copy_file_with_conflict(entry, target, resolver, errors)
            if res == "cancelled":
                return "cancelled"
            if res in ("error", "skipped"):
                incomplete = True
    return "skipped" if incomplete else "copied"


def move_with_conflict(
    src: Path, dst: Path, resolver: ConflictResolver, errors: list[str] | None = None
) -> str:
    """
    Move src to dst respecting conflict resolution.
    When a folder merge skips or fails on any file, the source folder is kept
    (its un-copied files still exist there); only a complete merge deletes it.
    Returns: 'moved', 'skipped', 'cancelled', or 'error'.
    """
    if resolver.cancelled:
        return "cancelled"

    resolver.report_file(src)
    try:
        dst_is_dir = dst.is_dir()
    except OSError:
        dst_is_dir = False
    try:
        src_is_dir = src.is_dir()
    except OSError:
        src_is_dir = False

    if dst_is_dir and not (dst.exists() and src_is_dir and dst.name == src.name):
        target = dst / src.name
    else:
        target = dst

    try:
        if src.resolve() == target.resolve():
            return "skipped"
    except Exception:
        pass

    if target.exists():
        src_info = get_path_info(src)
        dst_info = get_path_info(target)
        action = resolver.resolve(src_info, dst_info, target)
        if action == "cancel":
            return "cancelled"
        elif action == "skip":
            return "skipped"

        # Overwrite
        if target.is_dir() and src_is_dir:
            merge_errors: list[str] = []
            res = copy_dir_with_conflict(src, target, resolver, merge_errors)
            if res == "cancelled":
                return "cancelled"
            if merge_errors or res == "skipped":
                # Not everything made it across (skipped or failed files):
                # keep the source folder instead of destroying it.
                if errors is not None:
                    errors.extend(merge_errors)
                return "moved"
            try:
                remove_tree(src)
            except OSError as e:
                _append(errors, f"{src.name}: merged, but source could not be removed: {e}")
                return "moved"
            return "moved"
        else:
            try:
                os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
                if target.is_file():
                    target.unlink()
                elif target.is_dir():
                    remove_tree(target)
            except OSError:
                # best effort; shutil.move reports its own error if this matters
                pass
            try:
                shutil.move(str(src), str(target))
            except (OSError, shutil.Error) as e:
                _append(errors, f"{src.name}: {e}")
                return "error"
            return "moved"
    else:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(target))
        except (OSError, shutil.Error) as e:
            _append(errors, f"{src.name}: {e}")
            return "error"
        return "moved"
