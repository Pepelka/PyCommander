import threading
from types import SimpleNamespace

import pycommander.file_batch as file_batch
from pycommander.file_batch import UiDispatcher, run_batch_task


class FakeDialog:
    """Stands in for OperationProgressDialog so no Tk is needed."""

    def __init__(self, parent, title="Working..."):
        self.cancelled = False
        self.updates = []
        self.closed = False

    def set_on_cancel(self, cb):
        pass

    def update_progress(self, current, total, label=""):
        self.updates.append((current, total, label))

    def set_detail(self, text):
        pass

    def close(self):
        self.closed = True


def _patch_dialog(monkeypatch):
    monkeypatch.setattr(file_batch, "OperationProgressDialog", FakeDialog)


def _plain_parent():
    """Parent without ui_dispatcher -> synchronous fallback path.

    (A MagicMock must not be used: getattr would auto-create ui_dispatcher
    and silently pick the threaded path.)"""
    return SimpleNamespace()


def test_batch_processes_all_items(monkeypatch):
    _patch_dialog(monkeypatch)
    parent = _plain_parent()
    seen = []
    result = {}

    run_batch_task(
        parent, "T", [1, 2, 3],
        lambda item, resolver, errors: seen.append(item),
        lambda errors, cancelled: result.update(errors=errors, cancelled=cancelled),
    )
    assert seen == [1, 2, 3]
    assert result == {"errors": [], "cancelled": False}


def test_batch_cancel_skips_remaining(monkeypatch):
    _patch_dialog(monkeypatch)
    parent = _plain_parent()
    seen = []
    result = {}

    def process(item, resolver, errors):
        seen.append(item)
        if item == 2:
            resolver.cancelled = True

    run_batch_task(parent, "T", [1, 2, 3], process,
                   lambda errors, cancelled: result.update(errors=errors, cancelled=cancelled))
    assert seen == [1, 2]
    assert result["cancelled"] is True


def test_batch_captures_process_errors(monkeypatch):
    _patch_dialog(monkeypatch)
    parent = _plain_parent()
    result = {}

    def process(item, resolver, errors):
        if item == 2:
            raise OSError("locked")

    run_batch_task(parent, "T", [1, 2, 3], process,
                   lambda errors, cancelled: result.update(errors=errors, cancelled=cancelled))
    assert any("2" in e and "locked" in e for e in result["errors"])
    assert result["cancelled"] is False


def test_batch_empty_items(monkeypatch):
    _patch_dialog(monkeypatch)
    result = {}
    run_batch_task(_plain_parent(), "T", [], lambda i, r, e: None,
                   lambda errors, cancelled: result.update(errors=errors, cancelled=cancelled))
    assert result == {"errors": [], "cancelled": False}


def test_ui_dispatcher_runs_on_root_thread():
    tk = __import__("pytest").importorskip("tkinter")
    pytest = __import__("pytest")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display not available")
    root.withdraw()
    try:
        import time

        disp = UiDispatcher(root)
        ran = []
        disp.post(lambda: ran.append(threading.current_thread().name))
        deadline = time.time() + 5
        while not ran and time.time() < deadline:
            root.update()
            time.sleep(0.01)
        assert ran and ran[0] == threading.main_thread().name
    finally:
        root.destroy()


def test_ui_dispatcher_survives_callback_errors():
    tk = __import__("pytest").importorskip("tkinter")
    pytest = __import__("pytest")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display not available")
    root.withdraw()
    try:
        import time

        disp = UiDispatcher(root)
        ran = []

        def bad():
            raise ValueError("boom")

        disp.post(bad)
        disp.post(lambda: ran.append(True))
        deadline = time.time() + 5
        while not ran and time.time() < deadline:
            root.update()
            time.sleep(0.01)
        assert ran, "a failing callback must not kill the poller"
    finally:
        root.destroy()
