import threading

import pytest

tk = pytest.importorskip("tkinter")
from tkinter import ttk

import pycommander.dialogs as pycommander_dialogs
from pycommander.dialogs import show_duplicates_dialog, show_search_dialog

from conftest import pump_ui


def _widgets(win, cls):
    out = []

    def walk(w):
        for c in w.winfo_children():
            if isinstance(c, cls):
                out.append(c)
            walk(c)

    walk(win)
    return out


def _status(win):
    var_name = _widgets(win, ttk.Label)[-1].cget("textvariable")
    return win.getvar(var_name)


def test_search_dialog_runs_in_background(app_instance, tmp_path):
    (tmp_path / "needle.txt").write_text("x", encoding="utf-8")
    (tmp_path / "other.txt").write_text("y", encoding="utf-8")

    threads_seen = []
    real_search = pycommander_dialogs.search_files

    def spy(*a, **k):
        threads_seen.append(threading.current_thread().name)
        return real_search(*a, **k)

    monkey = pytest.MonkeyPatch()
    monkey.setattr(pycommander_dialogs, "search_files", spy)
    try:
        win = show_search_dialog(app_instance, tmp_path, lambda p: None)
        lb = _widgets(win, tk.Listbox)[0]
        name_entry = _widgets(win, ttk.Entry)[0]
        name_entry.insert(0, "needle")
        search_btn = [b for b in _widgets(win, ttk.Button) if b.cget("text") == "Search"][0]
        search_btn.invoke()
        assert pump_ui(app_instance, lambda: lb.size() == 1 and "match" in _status(win))
        assert "needle.txt" in lb.get(0)
        # the scan itself ran off the UI thread
        assert threads_seen and threads_seen[0] != threading.main_thread().name
    finally:
        monkey.undo()
        win.destroy()


def test_duplicates_dialog_runs_in_background(app_instance, tmp_path):
    data = b"same bytes"
    (tmp_path / "a.bin").write_bytes(data)
    (tmp_path / "b.bin").write_bytes(data)

    threads_seen = []
    real_scan = pycommander_dialogs.find_duplicates

    def spy(*a, **k):
        threads_seen.append(threading.current_thread().name)
        return real_scan(*a, **k)

    monkey = pytest.MonkeyPatch()
    monkey.setattr(pycommander_dialogs, "find_duplicates", spy)
    try:
        win = show_duplicates_dialog(app_instance, tmp_path)
        lb = _widgets(win, tk.Listbox)[0]
        search_btn = [b for b in _widgets(win, ttk.Button) if b.cget("text") == "Search"][0]
        search_btn.invoke()
        assert pump_ui(app_instance, lambda: lb.size() == 1 and "group" in _status(win))
        assert "2 files" in lb.get(0)
        assert threads_seen and threads_seen[0] != threading.main_thread().name
    finally:
        monkey.undo()
        win.destroy()
