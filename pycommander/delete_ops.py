"""Delete to recycle bin or permanent removal."""
from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path

try:
    import send2trash
except ImportError:  # pragma: no cover
    send2trash = None


def _force_remove(func, path, _exc_info):
    """rmtree error handler: clear the read-only bit and retry once."""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass
    func(path)  # a second failure propagates to the caller


def remove_tree(path: Path) -> None:
    """shutil.rmtree that unsets read-only bits (Windows) instead of failing."""
    shutil.rmtree(path, onerror=_force_remove)


def delete_one_path(path: Path, *, permanent: bool = False) -> str | None:
    """Delete a single path. Returns an error message or None on success."""
    try:
        if permanent:
            if path.is_dir() and not path.is_symlink():
                remove_tree(path)
            else:
                try:
                    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
                path.unlink(missing_ok=True)
        elif send2trash is None:
            # Never fall back to a silent permanent delete when the user
            # asked for the Recycle Bin.
            return f"{path.name}: cannot move to Recycle Bin (send2trash is not installed)"
        else:
            send2trash.send2trash(str(path))
    except Exception as e:
        return f"{path.name}: {e}"
    return None


def delete_paths(
    paths: list[Path],
    *,
    permanent: bool = False,
    should_cancel: Callable[[], bool] | None = None,
) -> list[str]:
    """
    Delete files/folders. Returns list of error messages.

    permanent=True uses unlink/rmtree; otherwise send2trash when available.
    """
    errors: list[str] = []
    for p in paths:
        if should_cancel and should_cancel():
            break
        err = delete_one_path(p, permanent=permanent)
        if err:
            errors.append(err)
    return errors
