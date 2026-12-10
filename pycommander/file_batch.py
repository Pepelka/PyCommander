"""Background batch operations with progress, cancel and marshalled UI dialogs.

File work (copy/move/delete) runs in a worker thread; every touch of Tk —
progress updates, overwrite prompts, completion callbacks — is marshalled back
to the Tk main thread through :class:`UiDispatcher`.
"""
from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from typing import Any

from pycommander.conflict import ConflictResolver
from pycommander.dialogs import OperationProgressDialog

LOG = logging.getLogger("pycommander.file_batch")


class UiDispatcher:
    """Run callbacks on the Tk main thread (safe to post() from worker threads).

    A single poller drains the queue from a ``root.after`` loop. Tkinter calls
    are never made from foreign threads.
    """

    def __init__(self, root, poll_ms: int = 15):
        self.root = root
        self._poll_ms = poll_ms
        self._q: queue.Queue[Callable[[], None]] = queue.Queue()
        self._stopped = False
        try:
            root.after(self._poll_ms, self._poll)
        except Exception:  # pragma: no cover - dead root
            pass

    def shutdown(self) -> None:
        """Stop scheduling polls (call before destroying the Tk root)."""
        self._stopped = True
        self.drain()

    def post(self, fn: Callable[[], None]) -> None:
        self._q.put(fn)

    def drain(self) -> None:
        """Run pending callbacks on the current (main) thread."""
        while True:
            try:
                fn = self._q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:  # keep the poller alive no matter what a callback did
                LOG.exception("UI dispatcher callback failed")

    def _poll(self) -> None:
        if self._stopped:
            return
        self.drain()
        try:
            self.root.after(self._poll_ms, self._poll)
        except Exception:  # root destroyed
            pass


def run_batch_task(
    parent,
    title: str,
    items: list[Any],
    process_item: Callable[[Any, ConflictResolver, list[str]], None],
    on_complete: Callable[[list[str], bool], None],
    *,
    item_label: Callable[[Any], str] | None = None,
) -> None:
    """
    Process items in a background thread with progress + cancel.

    process_item(item, resolver, errors) runs in the worker thread. Conflict
    dialogs and progress updates are marshalled to the UI thread, so the window
    stays responsive (Cancel can be clicked mid-copy) and overwrite prompts stay
    usable.

    on_complete(errors, was_cancelled) runs on the UI thread.
    """
    if not items:
        on_complete([], False)
        return

    dlg = OperationProgressDialog(parent, title)
    resolver = ConflictResolver(dlg)
    resolver.progress_dialog = dlg
    dispatcher = getattr(parent, "ui_dispatcher", None)
    resolver.ui = dispatcher
    errors: list[str] = []
    total = len(items)

    def label_for(item: Any) -> str:
        if item_label:
            return item_label(item)
        return getattr(item, "name", str(item))

    def finish() -> None:
        cancelled = resolver.cancelled
        try:
            dlg.close()
        except Exception:
            pass
        on_complete(errors, cancelled)

    def worker() -> None:
        for idx, item in enumerate(items):
            if resolver.cancelled:
                break
            name = label_for(item)
            if dispatcher is not None:
                dispatcher.post(lambda i=idx + 1, n=name: dlg.update_progress(i, total, n))
            else:  # synchronous fallback (tests / no dispatcher)
                dlg.update_progress(idx + 1, total, name)
            try:
                process_item(item, resolver, errors)
            except Exception as e:
                errors.append(f"{name}: {e}")
        if dispatcher is not None:
            dispatcher.post(finish)
        else:
            finish()

    if dispatcher is not None:
        threading.Thread(target=worker, daemon=True).start()
    else:
        worker()
