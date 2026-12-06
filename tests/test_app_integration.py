import threading

import pytest

tk = pytest.importorskip("tkinter")

import pycommander.app as app_mod
from pycommander.conflict import ConflictResolver
from pycommander.operations import copy_file_with_conflict
from pycommander.file_batch import run_batch_task

from conftest import pump_ui


def test_ui_dispatcher_marshals_to_main_thread(app_instance):
    ran = []
    app_instance.ui_dispatcher.post(lambda: ran.append(threading.current_thread().name))
    assert pump_ui(app_instance, lambda: bool(ran))
    assert ran[0] == threading.main_thread().name


def test_run_batch_task_copies_in_background(app_instance, tmp_path):
    """File work runs off the UI thread; results come back through the dispatcher."""
    src = tmp_path / "src"
    src.mkdir()
    for i in range(3):
        (src / f"f{i}.txt").write_text(str(i), encoding="utf-8")
    dest = tmp_path / "dest"
    dest.mkdir()

    done = threading.Event()
    result = {}
    sources = [src / f"f{i}.txt" for i in range(3)]

    run_batch_task(
        app_instance, "Copy", sources,
        lambda item, resolver, errors: copy_file_with_conflict(item, dest, resolver),
        lambda errors, cancelled: (result.update(errors=errors, cancelled=cancelled), done.set()),
    )
    assert pump_ui(app_instance, done.is_set)
    assert result["cancelled"] is False
    assert result["errors"] == []
    assert sorted(p.name for p in dest.iterdir()) == ["f0.txt", "f1.txt", "f2.txt"]


def test_conflict_dialog_marshalled_to_ui_thread(app_instance, tmp_path, monkeypatch):
    """resolve() from a worker thread must show the prompt on the Tk thread."""
    import pycommander.conflict as conflict_mod

    created_in = []

    class FakeDialog:
        def __init__(self, parent, src_info, dst_info, dst_path):
            created_in.append(threading.current_thread().name)
            self.result = "overwrite"

        def wait_window(self):
            pass

    monkeypatch.setattr(conflict_mod, "OverwriteConfirmDialog", FakeDialog)

    resolver = ConflictResolver(app_instance)
    resolver.ui = app_instance.ui_dispatcher

    result = {}
    worker = threading.Thread(
        target=lambda: result.update(value=resolver.resolve({}, {}, tmp_path / "x")),
        daemon=True,
    )
    worker.start()
    pump_ui(app_instance, lambda: "value" in result)
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert result["value"] == "overwrite"
    assert created_in and created_in[0] == threading.main_thread().name


def test_watchdog_handler_marshals_via_dispatcher(app_instance, monkeypatch):
    """The watchdog thread must never call Tk directly."""
    posted = []
    monkeypatch.setattr(app_instance.ui_dispatcher, "post", lambda fn: posted.append(fn))
    handler = app_mod._WatchHandler(app_instance, app_instance.left_pane)
    handler.on_any_event(object())
    assert len(posted) == 1

    # Without a dispatcher the handler must still not raise (and not touch Tk)
    monkeypatch.setattr(app_instance, "ui_dispatcher", None)
    handler.on_any_event(object())


def test_multirename_errors_reported(app_instance, tmp_path, monkeypatch):
    pane = app_instance.active_pane
    pane.navigate_to(tmp_path)
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    pane.refresh(select_name="a.txt")

    def boom(self, target):
        raise OSError("boom")

    monkeypatch.setattr(__import__("pathlib").Path, "rename", boom)
    errors = []
    monkeypatch.setattr(
        app_mod.messagebox, "showerror", lambda title, msg, **k: errors.append((title, msg))
    )

    # Capture the apply callback the dialog would invoke on "Apply".
    captured = {}
    monkeypatch.setattr(
        app_mod,
        "show_multirename_dialog",
        lambda parent, names, on_apply: captured.update(on_apply=on_apply, names=names),
    )
    app_instance.action_multirename()
    assert captured["names"] == ["a.txt"]

    captured["on_apply"]("{n}_renamed")

    assert errors, "a failed rename must surface an error dialog"
    assert "boom" in errors[0][1]
    assert f.exists(), "the failed rename must leave the file in place"


def test_global_shortcuts_guarded_in_text_fields(app_instance, monkeypatch):
    """Typing in the command bar must not trigger Delete / Ctrl+A / '=' actions."""
    assert app_instance._focus_is_text_input(app_instance.cmd_entry)
    assert app_instance._focus_is_text_input(app_instance.left_pane.path_entry)
    assert not app_instance._focus_is_text_input(app_instance.left_pane.tree)

    for seq in ("<Delete>", "<Control-a>", "<equal>", "<Control-r>", "<asterisk>", "<Shift-Delete>"):
        assert app_instance.bind(seq), f"{seq} must be bound"

    marker = []
    handler = app_instance._guarded(lambda: marker.append(1))
    monkeypatch.setattr(app_instance, "_focus_is_text_input", lambda widget=None: True)
    assert handler() is None
    assert marker == []
    monkeypatch.setattr(app_instance, "_focus_is_text_input", lambda widget=None: False)
    handler()
    assert marker == [1]


def test_compare_window_reads_in_background(app_instance, tmp_path):
    from pycommander.compare_win import FileCompareWindow

    a = tmp_path / "a.txt"
    a.write_text("alpha\nbeta\n", encoding="utf-8")
    b = tmp_path / "b.txt"
    b.write_text("alpha\ngamma\n", encoding="utf-8")

    win = FileCompareWindow(app_instance, a, b)
    try:
        assert pump_ui(app_instance, lambda: win.total_rows > 0)
        status = str(win.status_lbl.cget("text")).lower()
        assert "difference" in status or "identical" in status
    finally:
        win.destroy()


def test_compare_window_config_defaults(app_instance):
    """compare_ignore_ws / compare_ignore_case are wired into the window."""
    from pycommander.compare_win import FileCompareWindow

    app_instance.app_config.set("compare_ignore_ws", True, persist=False)
    app_instance.app_config.set("compare_ignore_case", True, persist=False)
    win = FileCompareWindow(app_instance, None, None)
    try:
        assert win.ignore_ws_var.get() is True
        assert win.ignore_case_var.get() is True
    finally:
        win.destroy()


def test_drag_and_drop_root_loaded(app_instance):
    pytest.importorskip("tkinterdnd2")
    try:
        version = app_instance.tk.call("package", "present", "tkdnd")
    except tk.TclError:
        pytest.skip("tkdnd not loadable in this environment")
    assert version
