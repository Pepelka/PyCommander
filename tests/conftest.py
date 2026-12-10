import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest


@pytest.fixture(scope="session")
def _tk_session():
    """One Tk root for the whole test run (tkinter misbehaves with many roots)."""
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display not available")
    root.withdraw()
    yield root
    try:
        root.destroy()
    except Exception:
        pass


@pytest.fixture()
def tk_root(_tk_session):
    yield _tk_session
    for child in list(_tk_session.winfo_children()):
        try:
            child.destroy()
        except Exception:
            pass


@pytest.fixture()
def ui_host(tk_root):
    """Tk root with UiDispatcher for tool-dialog tests (avoids extra TotalCommanderApp)."""
    from pycommander.file_batch import UiDispatcher

    tk_root.ui_dispatcher = UiDispatcher(tk_root)
    yield tk_root
    tk_root.ui_dispatcher.shutdown()
    del tk_root.ui_dispatcher


class FakeAppConfig:
    """Config stub that never touches the real user settings."""

    def __init__(self, **overrides):
        from pycommander.config import DEFAULTS

        self.data = dict(DEFAULTS)
        self.data.update(overrides)

    def get(self, key, default=None):
        if key in self.data:
            return self.data[key]
        return default

    def set(self, key, value, persist: bool = True):
        self.data[key] = value


class FakeApp:
    """Minimal stand-in for TotalCommanderApp for pane-level tests."""

    def __init__(self, config=None):
        self.app_config = config or FakeAppConfig()
        self.file_clipboard = None
        self.active_pane = None
        self.ui_dispatcher = None

    def set_active_pane(self, pane):
        self.active_pane = pane

    def persist_pane_paths(self):
        pass


@pytest.fixture()
def fake_app():
    return FakeApp()


@pytest.fixture()
def app_instance(tmp_path, monkeypatch):
    """Hidden TotalCommanderApp with config/plugins isolated to tmp_path."""
    tk = pytest.importorskip("tkinter")
    from pycommander import config as cfg_mod
    from pycommander import plugins as plugins_mod

    cfg_dir = tmp_path / "cfg"
    monkeypatch.setattr(cfg_mod, "config_dir", lambda: cfg_dir)
    monkeypatch.setattr(plugins_mod, "config_dir", lambda: cfg_dir)

    from pycommander.app import TotalCommanderApp

    try:
        app = TotalCommanderApp()
    except tk.TclError:
        pytest.skip("Tk display not available")
    app.withdraw()
    app.app_config.set("file_watcher_enabled", False, persist=False)
    app._stop_watchdog_async()
    yield app
    try:
        dispatcher = getattr(app, "ui_dispatcher", None)
        if dispatcher is not None:
            dispatcher.shutdown()
        app.destroy()
    except Exception:
        pass


def pump_ui(app, condition, timeout=5.0):
    """Process Tk events until condition() is true or the timeout elapses."""
    import time

    deadline = time.time() + timeout
    dispatcher = getattr(app, "ui_dispatcher", None)
    tk = getattr(app, "_tk_root", app)
    while time.time() < deadline:
        try:
            tk.update()
        except Exception:
            return False
        if dispatcher is not None:
            dispatcher.drain()
        if condition():
            return True
        time.sleep(0.01)
    return False


class StubResolver:
    """Scripted ConflictResolver stand-in without any Tk UI.

    Mirrors ConflictResolver._apply_result: *_all answers latch and are
    reported with the plain action names the operations code matches on.
    """

    def __init__(self, first, then=None):
        self.answers = [first] + ([then] if then is not None else [])
        self.cancelled = False
        self.overwrite_all = False
        self.skip_all = False
        self.asked = 0

    def report_file(self, path):
        pass

    def resolve(self, src_info, dst_info, dst_path):
        self.asked += 1
        if len(self.answers) > 1:
            res = self.answers.pop(0)
        else:
            res = self.answers[0]
        if res == "overwrite_all":
            self.overwrite_all = True
            return "overwrite"
        if res == "skip_all":
            self.skip_all = True
            return "skip"
        if res == "cancel":
            self.cancelled = True
            return "cancel"
        return res
