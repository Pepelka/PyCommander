"""Compare by content window."""
import os
import threading
import difflib
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path


from pycommander.utils import format_size, get_file_text
from pycommander.compare_logic import split_matching_affixes, iter_simple_word_diff_chunks

class FileCompareWindow(tk.Toplevel):
    """Side-by-side line-by-line text file comparison tool (Compare by Content)."""

    def __init__(self, parent, file1: Path | None = None, file2: Path | None = None):
        super().__init__(parent)
        self.parent_app = parent
        self.file1_path = file1
        self.file2_path = file2

        cfg = getattr(parent, "app_config", None)
        self._ws_default = bool(cfg.get("compare_ignore_ws")) if cfg else False
        self._case_default = bool(cfg.get("compare_ignore_case")) if cfg else False

        self.diff_blocks: list[tuple[int, int]] = []
        self.current_diff_idx: int = -1
        self.total_rows: int = 0
        self._rows_meta: list[tuple] = []
        self._gutter_width: int = 7
        self._path1: Path | None = file1
        self._path2: Path | None = file2
        self.advanced_word_diff_var = tk.BooleanVar(value=False)

        self.title("Compare by Content - PyCommander")
        self.geometry("1100x680")
        self.minsize(800, 480)

        self._build_ui()
        if self.file1_path and self.file2_path:
            self.compare_files()

    def _build_ui(self):
        # Top Path Selection and Options frame
        top_frame = ttk.Frame(self, padding=6)
        top_frame.pack(fill=tk.X)

        # File 1 row
        f1_row = ttk.Frame(top_frame)
        f1_row.pack(fill=tk.X, pady=1)
        ttk.Label(f1_row, text="File 1:", width=8, anchor=tk.W).pack(side=tk.LEFT)
        self.f1_var = tk.StringVar(value=str(self.file1_path) if self.file1_path else "")
        self.f1_entry = ttk.Entry(f1_row, textvariable=self.f1_var)
        self.f1_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self.f1_entry.bind("<Return>", lambda e: self.compare_files())
        ttk.Button(f1_row, text="Browse...", width=9, command=lambda: self._browse_file(1)).pack(side=tk.LEFT)

        # File 2 row
        f2_row = ttk.Frame(top_frame)
        f2_row.pack(fill=tk.X, pady=1)
        ttk.Label(f2_row, text="File 2:", width=8, anchor=tk.W).pack(side=tk.LEFT)
        self.f2_var = tk.StringVar(value=str(self.file2_path) if self.file2_path else "")
        self.f2_entry = ttk.Entry(f2_row, textvariable=self.f2_var)
        self.f2_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self.f2_entry.bind("<Return>", lambda e: self.compare_files())
        ttk.Button(f2_row, text="Browse...", width=9, command=lambda: self._browse_file(2)).pack(side=tk.LEFT)

        # Toolbar row
        tb_row = ttk.Frame(top_frame)
        tb_row.pack(fill=tk.X, pady=(4, 0))

        ttk.Button(tb_row, text="↓ Next Diff (F7)", command=self.next_diff).pack(side=tk.LEFT, padx=(0, 3))
        ttk.Button(tb_row, text="↑ Prev Diff (Shift+F7)", command=self.prev_diff).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(tb_row, text="⟳ Re-compare", command=self.compare_files).pack(side=tk.LEFT, padx=(0, 10))

        self.ignore_ws_var = tk.BooleanVar(value=self._ws_default)
        ttk.Checkbutton(
            tb_row, text="Ignore Whitespace", variable=self.ignore_ws_var, command=self._on_option_toggled
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.ignore_case_var = tk.BooleanVar(value=self._case_default)
        ttk.Checkbutton(
            tb_row, text="Ignore Case", variable=self.ignore_case_var, command=self._on_option_toggled
        ).pack(side=tk.LEFT, padx=(0, 12))

        ttk.Separator(tb_row, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)
        ttk.Checkbutton(
            tb_row,
            text="Advanced word diff (red/green); off = yellow, word 1↔1",
            variable=self.advanced_word_diff_var,
            command=self.compare_files,
        ).pack(side=tk.LEFT, padx=(0, 12))

        self.status_lbl = ttk.Label(tb_row, text="", font=("Segoe UI", 9, "bold"))
        self.status_lbl.pack(side=tk.LEFT)

        bottom_frame = ttk.Frame(self, padding=(6, 4))
        bottom_frame.pack(side=tk.BOTTOM, fill=tk.X)
        self._pos_var = tk.StringVar(
            value="Drag to select text (Ctrl+C) — source line, column, and view row shown here"
        )
        ttk.Label(bottom_frame, textvariable=self._pos_var, font=("Consolas", 9), anchor=tk.W).pack(
            fill=tk.X, expand=True
        )

        # Paned Window for side-by-side text views
        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 6))

        # Left side
        left_frame = ttk.Frame(paned)
        paned.add(left_frame, weight=1)
        self.left_hdr = ttk.Label(left_frame, text="File 1", font=("Segoe UI", 9, "bold"), relief=tk.RIDGE, padding=2)
        self.left_hdr.pack(fill=tk.X)
        l_text_frame = ttk.Frame(left_frame)
        l_text_frame.pack(fill=tk.BOTH, expand=True)
        self.text1 = tk.Text(l_text_frame, wrap=tk.NONE, font=("Consolas", 10), bd=1, relief=tk.SOLID)
        self.text1.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        hsb1 = ttk.Scrollbar(left_frame, orient=tk.HORIZONTAL, command=self.text1.xview)
        hsb1.pack(fill=tk.X)
        self.text1.configure(xscrollcommand=hsb1.set)

        # Right side
        right_frame = ttk.Frame(paned)
        paned.add(right_frame, weight=1)
        self.right_hdr = ttk.Label(right_frame, text="File 2", font=("Segoe UI", 9, "bold"), relief=tk.RIDGE, padding=2)
        self.right_hdr.pack(fill=tk.X)
        r_text_frame = ttk.Frame(right_frame)
        r_text_frame.pack(fill=tk.BOTH, expand=True)
        self.text2 = tk.Text(r_text_frame, wrap=tk.NONE, font=("Consolas", 10), bd=1, relief=tk.SOLID)
        self.text2.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        hsb2 = ttk.Scrollbar(right_frame, orient=tk.HORIZONTAL, command=self.text2.xview)
        hsb2.pack(fill=tk.X)
        self.text2.configure(xscrollcommand=hsb2.set)

        # Shared vertical scrollbar
        self.vsb = ttk.Scrollbar(r_text_frame, orient=tk.VERTICAL, command=self._sync_yview)
        self.vsb.pack(side=tk.RIGHT, fill=tk.Y)

        # Configure Text tags
        for t in (self.text1, self.text2):
            t.configure(
                selectbackground="#2a6ebb",
                selectforeground="#ffffff",
                inactiveselectbackground="#5a8ec9",
                exportselection=True,
                insertwidth=2,
            )
            t.tag_configure("line_num", foreground="#777777", background="#f0f0f0")
            # Line-level context (pale); inline_* tags mark the exact changed spans
            t.tag_configure("diff_replace", background="#ffe8e8", foreground="#333333")
            t.tag_configure("diff_delete", background="#fff0e0", foreground="#804000")
            t.tag_configure("diff_insert", background="#e8f8ee", foreground="#006622")
            t.tag_configure("diff_blank", background="#f3f3f3", foreground="#aaaaaa")
            t.tag_configure("inline_simple", background="#f1c40f", foreground="#1a1a1a", font=("Consolas", 10, "bold"))
            t.tag_configure("inline_del", background="#ff6b6b", foreground="#ffffff", font=("Consolas", 10, "bold"))
            t.tag_configure("inline_ins", background="#2ecc71", foreground="#ffffff", font=("Consolas", 10, "bold"))
            t.tag_configure("inline_chg", background="#f1c40f", foreground="#1a1a1a", font=("Consolas", 10, "bold"))
            t.tag_configure("diff_focus", background="#fff3cd")
            t.tag_raise("sel")
            t.bind("<MouseWheel>", self._on_mousewheel)
            t.bind("<Button-4>", self._on_mousewheel)
            t.bind("<Button-5>", self._on_mousewheel)
            t.bind("<Button-1>", lambda e, tw=t: tw.focus_set(), add="+")
            t.bind("<B1-Motion>", lambda e, tw=t: self.after_idle(lambda: self._update_position_status(tw)), add="+")
            t.bind(
                "<ButtonRelease-1>",
                lambda e, tw=t: (self._raise_selection(tw), self._update_position_status(tw)),
                add="+",
            )
            t.bind("<KeyRelease>", lambda e, tw=t: self._update_position_status(tw), add="+")
            t.bind(
                "<<Selection>>",
                lambda e, tw=t: (self._raise_selection(tw), self._update_position_status(tw)),
                add="+",
            )
            t.bind("<Control-c>", self._copy_from_text)
            t.bind("<Control-C>", self._copy_from_text)

        self.text1.configure(yscrollcommand=self._on_t1_scroll)
        self.text2.configure(yscrollcommand=self._on_t2_scroll)

        # Keyboard shortcuts (arrows stay in text for caret/selection)
        self.bind("<F7>", lambda e: self.next_diff())
        self.bind("<Shift-F7>", lambda e: self.prev_diff())
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Control-c>", self._copy_from_text)
        self.bind("<Control-C>", self._copy_from_text)
        self._apply_compare_readonly()

    def _sync_yview(self, *args):
        self.text1.yview(*args)
        self.text2.yview(*args)

    def _on_t1_scroll(self, *args):
        self.vsb.set(*args)
        self.text2.yview_moveto(args[0])

    def _on_t2_scroll(self, *args):
        self.vsb.set(*args)
        self.text1.yview_moveto(args[0])

    def _on_mousewheel(self, event):
        delta = int(-1 * (event.delta / 120)) if os.name == "nt" else (1 if event.num == 5 else -1)
        self.text1.yview_scroll(delta, "units")
        self.text2.yview_scroll(delta, "units")
        return "break"

    def _on_option_toggled(self):
        cfg = getattr(self.parent_app, "app_config", None)
        if cfg is not None:
            cfg.set("compare_ignore_ws", self.ignore_ws_var.get())
            cfg.set("compare_ignore_case", self.ignore_case_var.get())
        self.compare_files()

    def _browse_file(self, target_idx: int):
        init_dir = str(self.parent_app.active_pane.current_path)
        path = filedialog.askopenfilename(parent=self, initialdir=init_dir, title=f"Select File {target_idx}")
        if path:
            if target_idx == 1:
                self.f1_var.set(path)
            else:
                self.f2_var.set(path)
            self.compare_files()

    def compare_files(self):
        f1_str = self.f1_var.get().strip()
        f2_str = self.f2_var.get().strip()
        if not f1_str or not f2_str:
            return

        p1 = Path(f1_str)
        p2 = Path(f2_str)
        self._path1 = p1
        self._path2 = p2
        self.status_lbl.configure(text="Reading files…", foreground="#555555")

        # Read on a worker thread so large files do not freeze the UI.
        dispatcher = getattr(self.parent_app, "ui_dispatcher", None)

        def post(fn):
            if dispatcher is not None:
                dispatcher.post(fn)
            else:
                self.after(0, fn)

        def worker():
            try:
                content1 = get_file_text(p1)
            except Exception as e:
                post(lambda err=e: self._read_error(p1, err))
                return
            try:
                content2 = get_file_text(p2)
            except Exception as e:
                post(lambda err=e: self._read_error(p2, err))
                return
            post(lambda: self._render_compare(p1, p2, content1, content2))

        threading.Thread(target=worker, daemon=True).start()

    def _read_error(self, path: Path, error: Exception):
        self.status_lbl.configure(text="", foreground="#555555")
        messagebox.showerror("Error Reading File", f"Cannot read '{path}':\n{error}", parent=self)

    def _render_compare(self, p1: Path, p2: Path, content1: str, content2: str):
        self.left_hdr.configure(text=f"File 1: {p1.name} ({format_size(len(content1.encode('utf-8')))})")
        self.right_hdr.configure(text=f"File 2: {p2.name} ({format_size(len(content2.encode('utf-8')))})")

        lines1 = content1.splitlines()
        lines2 = content2.splitlines()

        ignore_ws = self.ignore_ws_var.get()
        ignore_case = self.ignore_case_var.get()

        def norm(l: str) -> str:
            if ignore_ws:
                l = l.strip()
            if ignore_case:
                l = l.lower()
            return l

        t1_norm = [norm(l) for l in lines1]
        t2_norm = [norm(l) for l in lines2]

        matcher = difflib.SequenceMatcher(None, t1_norm, t2_norm)
        rows = []
        self.diff_blocks = []

        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            start_row = len(rows)
            if tag == "equal":
                for k in range(i2 - i1):
                    rows.append((i1 + k + 1, lines1[i1 + k], j1 + k + 1, lines2[j1 + k], "equal"))
            elif tag == "replace":
                c1, c2 = i2 - i1, j2 - j1
                max_c = max(c1, c2)
                block_start = None
                for k in range(max_c):
                    n1 = i1 + k + 1 if k < c1 else ""
                    l1 = lines1[i1 + k] if k < c1 else ""
                    n2 = j1 + k + 1 if k < c2 else ""
                    l2 = lines2[j1 + k] if k < c2 else ""
                    paired = n1 != "" and n2 != ""
                    if paired and norm(l1) == norm(l2):
                        if block_start is not None:
                            self.diff_blocks.append((block_start, len(rows) - 1))
                            block_start = None
                        rows.append((n1, l1, n2, l2, "equal"))
                    else:
                        if block_start is None:
                            block_start = len(rows)
                        rows.append((n1, l1, n2, l2, "replace"))
                if block_start is not None:
                    self.diff_blocks.append((block_start, len(rows) - 1))
            elif tag == "delete":
                for k in range(i2 - i1):
                    rows.append((i1 + k + 1, lines1[i1 + k], "", "", "delete"))
                self.diff_blocks.append((start_row, len(rows) - 1))
            elif tag == "insert":
                for k in range(j2 - j1):
                    rows.append(("", "", j1 + k + 1, lines2[j1 + k], "insert"))
                self.diff_blocks.append((start_row, len(rows) - 1))

        self.total_rows = len(rows)
        self.current_diff_idx = -1
        self._rows_meta = rows

        num_width = max(4, len(str(self.total_rows)))
        self._gutter_width = num_width + 3

        # Populate text widgets
        self.text1.configure(state=tk.NORMAL)
        self.text2.configure(state=tk.NORMAL)
        self.text1.delete("1.0", tk.END)
        self.text2.delete("1.0", tk.END)

        for r_idx, (n1, l1, n2, l2, tag) in enumerate(rows):
            n1_str = f"{n1:>{num_width}} | " if n1 != "" else f"{'':>{num_width}} | "
            n2_str = f"{n2:>{num_width}} | " if n2 != "" else f"{'':>{num_width}} | "

            self.text1.insert(tk.END, n1_str, ("line_num",))
            self.text2.insert(tk.END, n2_str, ("line_num",))

            row_tag = f"row_{r_idx}"
            if tag == "equal":
                self.text1.insert(tk.END, l1 + "\n")
                self.text2.insert(tk.END, l2 + "\n")
            elif tag == "replace":
                if n1 != "" and n2 != "":
                    if l1 == l2:
                        self.text1.insert(tk.END, l1 + "\n")
                        self.text2.insert(tk.END, l2 + "\n")
                    else:
                        self._insert_inline_diff(l1, l2, row_tag)
                else:
                    tag1 = "diff_replace" if n1 != "" else "diff_blank"
                    tag2 = "diff_replace" if n2 != "" else "diff_blank"
                    val1 = l1 if n1 != "" else "~~~"
                    val2 = l2 if n2 != "" else "~~~"
                    self.text1.insert(tk.END, val1 + "\n", (tag1, row_tag))
                    self.text2.insert(tk.END, val2 + "\n", (tag2, row_tag))
            elif tag == "delete":
                self.text1.insert(tk.END, l1 + "\n", ("diff_delete", row_tag))
                self.text2.insert(tk.END, "~~~\n", ("diff_blank", row_tag))
            elif tag == "insert":
                self.text1.insert(tk.END, "~~~\n", ("diff_blank", row_tag))
                self.text2.insert(tk.END, l2 + "\n", ("diff_insert", row_tag))

        self._raise_selection(self.text1)
        self._raise_selection(self.text2)
        self._update_position_status()

        # Update status
        if not self.diff_blocks:
            self.status_lbl.configure(text="✓ Files are identical!", foreground="#007700")
        else:
            diff_lines = sum(end - start + 1 for start, end in self.diff_blocks)
            self.status_lbl.configure(
                text=f"⚠ {len(self.diff_blocks)} difference block(s) ({diff_lines} lines)",
                foreground="#b71c1c",
            )
            self.next_diff()
        self.after_idle(lambda: self.text1.focus_set())

    def _raise_selection(self, widget: tk.Text):
        """Keep text selection visible above diff highlight tags."""
        try:
            widget.tag_raise("sel")
        except tk.TclError:
            pass

    def _is_advanced_word_diff(self) -> bool:
        return bool(self.advanced_word_diff_var.get())

    def _inline_highlight_tag(self, role: str) -> str:
        """role: del | ins | chg"""
        if self._is_advanced_word_diff():
            return {"del": "inline_del", "ins": "inline_ins", "chg": "inline_chg"}[role]
        return "inline_simple"

    def _copy_from_text(self, event=None):
        w = getattr(event, "widget", None)
        if w not in (self.text1, self.text2):
            w = self.focus_get()
        if w not in (self.text1, self.text2):
            return "break"
        if not self._copy_selection(w):
            return "break"
        return "break"

    def _copy_selection(self, widget: tk.Text | None = None) -> bool:
        w = widget or self.focus_get()
        if w not in (self.text1, self.text2):
            return False
        try:
            if not w.tag_ranges(tk.SEL):
                return False
            data = w.get(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            return False
        self.clipboard_clear()
        self.clipboard_append(data)
        self.update_idletasks()
        base = self._format_position(w, w.index(tk.SEL_FIRST), end_index=w.index(tk.SEL_LAST))
        self._pos_var.set(f"{base}  |  copied to clipboard")
        return True

    def _apply_compare_readonly(self):
        """Allow selection/copy; block edits (DISABLED prevents selection on Windows)."""
        _allowed = frozenset(
            {
                "Left",
                "Right",
                "Up",
                "Down",
                "Home",
                "End",
                "Prior",
                "Next",
                "Shift_L",
                "Shift_R",
                "Control_L",
                "Control_R",
                "Tab",
                "Escape",
            }
        )

        def on_key(event, widget: tk.Text):
            if event.state & 0x4:  # Ctrl
                if event.keysym.lower() in ("c", "a", "x", "v", "f"):
                    return None
            if event.keysym in _allowed:
                return None
            if event.char and event.char.isprintable():
                return "break"
            if event.keysym in ("BackSpace", "Delete", "Return", "space"):
                return "break"
            return None

        for t in (self.text1, self.text2):
            t.configure(state=tk.NORMAL, exportselection=True)
            t.bind("<KeyPress>", lambda e, w=t: on_key(e, w), add="+")

    def _source_line_for(self, widget: tk.Text, display_line: int) -> int | None:
        if display_line < 1 or display_line > len(self._rows_meta):
            return None
        n1, _l1, n2, _l2, _tag = self._rows_meta[display_line - 1]
        if widget is self.text1:
            return int(n1) if n1 != "" else None
        return int(n2) if n2 != "" else None

    def _content_column(self, widget: tk.Text, index: str) -> int:
        col = int(index.split(".")[1])
        if col < self._gutter_width:
            return 0
        return col - self._gutter_width + 1

    def _selection_char_count(self, widget: tk.Text) -> int:
        try:
            if not widget.tag_ranges(tk.SEL):
                return 0
            return int(widget.count(tk.SEL_FIRST, tk.SEL_LAST, "chars", update=False)[0])
        except (tk.TclError, IndexError, TypeError):
            return 0

    def _format_position(self, widget: tk.Text, index: str, *, end_index: str | None = None) -> str:
        line = int(index.split(".")[0])
        src = self._source_line_for(widget, line)
        col = self._content_column(widget, index)
        side = 1 if widget is self.text1 else 2
        path = self._path1 if side == 1 else self._path2
        fname = path.name if path else f"File {side}"

        src_part = f"source line {src}" if src is not None else "no source line"
        view_part = f"view row {line}/{self.total_rows}"
        col_part = f"col {col}" if col > 0 else "in margin"

        if end_index and widget.tag_ranges(tk.SEL):
            end_line = int(end_index.split(".")[0])
            src_end = self._source_line_for(widget, end_line)
            end_col = self._content_column(widget, end_index)
            n_chars = self._selection_char_count(widget)
            if line == end_line and src == src_end:
                return (
                    f"{fname}: {src_part}, {col_part}–{end_col}  |  {view_part}  |  "
                    f"selected {n_chars} char(s)"
                )
            sr = f"{src}–{src_end}" if src and src_end else src_part
            return (
                f"{fname}: lines {sr}, cols {col}–{end_col}  |  view {line}–{end_line}  |  "
                f"selected {n_chars} char(s)"
            )

        return f"{fname}: {src_part}, {col_part}  |  {view_part}"

    def _update_position_status(self, widget: tk.Text | None = None):
        w = widget or self.focus_get()
        if w not in (self.text1, self.text2):
            w = self.text1
        try:
            if w.tag_ranges(tk.SEL):
                text = self._format_position(w, w.index(tk.SEL_FIRST), end_index=w.index(tk.SEL_LAST))
            else:
                text = self._format_position(w, w.index(tk.INSERT))
        except tk.TclError:
            text = ""
        if text:
            self._pos_var.set(text)

    def _insert_inline_diff(self, l1: str, l2: str, row_tag: str):
        """Highlight only the middle span; identical prefix/suffix stay unmarked."""
        line_ctx = ("diff_replace", row_tag)
        plen, slen = split_matching_affixes(l1, l2)
        end1 = len(l1) - slen if slen else len(l1)
        end2 = len(l2) - slen if slen else len(l2)
        mid1, mid2 = l1[plen:end1], l2[plen:end2]

        if plen:
            self.text1.insert(tk.END, l1[:plen], line_ctx)
            self.text2.insert(tk.END, l2[:plen], line_ctx)
        if mid1 or mid2:
            if self._is_advanced_word_diff():
                self._insert_char_spans(mid1, mid2, row_tag)
            else:
                self._insert_simple_word_diff(mid1, mid2, row_tag)
        if slen:
            self.text1.insert(tk.END, l1[-slen:], line_ctx)
            self.text2.insert(tk.END, l2[-slen:], line_ctx)

        self.text1.insert(tk.END, "\n", line_ctx)
        self.text2.insert(tk.END, "\n", line_ctx)

    def _insert_simple_word_diff(self, mid1: str, mid2: str, row_tag: str):
        """Pair words by position; yellow when words differ (no word insert/delete)."""
        line_ctx = ("diff_replace", row_tag)
        word_hi = ("diff_replace", "inline_simple", row_tag)
        for left, right, highlight in iter_simple_word_diff_chunks(mid1, mid2):
            if not left and not right:
                continue
            if highlight:
                if left:
                    self.text1.insert(tk.END, left, word_hi)
                if right:
                    self.text2.insert(tk.END, right, word_hi)
            else:
                if left:
                    self.text1.insert(tk.END, left, line_ctx)
                if right:
                    self.text2.insert(tk.END, right, line_ctx)

    def _insert_char_spans(self, s1: str, s2: str, row_tag: str):
        """Character-level highlight inside a replaced word/phrase."""
        matcher = difflib.SequenceMatcher(None, s1, s2)
        for op, i1, i2, j1, j2 in matcher.get_opcodes():
            left, right = s1[i1:i2], s2[j1:j2]
            if op == "equal":
                if left:
                    self.text1.insert(tk.END, left, ("diff_replace", row_tag))
                if right:
                    self.text2.insert(tk.END, right, ("diff_replace", row_tag))
            elif op == "replace":
                if left:
                    ht = self._inline_highlight_tag("chg")
                    self.text1.insert(tk.END, left, ("diff_replace", ht, row_tag))
                if right:
                    ht = self._inline_highlight_tag("chg")
                    self.text2.insert(tk.END, right, ("diff_replace", ht, row_tag))
            elif op == "delete":
                if left:
                    ht = self._inline_highlight_tag("del")
                    self.text1.insert(tk.END, left, ("diff_replace", ht, row_tag))
            elif op == "insert":
                if right:
                    ht = self._inline_highlight_tag("ins")
                    self.text2.insert(tk.END, right, ("diff_replace", ht, row_tag))

    def next_diff(self):
        if not self.diff_blocks:
            return
        self.current_diff_idx = (self.current_diff_idx + 1) % len(self.diff_blocks)
        self._highlight_diff_block()

    def prev_diff(self):
        if not self.diff_blocks:
            return
        self.current_diff_idx = (self.current_diff_idx - 1) % len(self.diff_blocks)
        self._highlight_diff_block()

    def _highlight_diff_block(self):
        start_row, end_row = self.diff_blocks[self.current_diff_idx]
        self.status_lbl.configure(
            text=f"Difference {self.current_diff_idx + 1} of {len(self.diff_blocks)} (Line {start_row + 1})",
            foreground="#b71c1c",
        )
        pos = max(0.0, (start_row - 2) / max(1, self.total_rows))
        self.text1.yview_moveto(pos)
        self.text2.yview_moveto(pos)

        self.text1.tag_remove("diff_focus", "1.0", tk.END)
        self.text2.tag_remove("diff_focus", "1.0", tk.END)
        for r in range(start_row, end_row + 1):
            self.text1.tag_add("diff_focus", f"{r + 1}.0", f"{r + 1}.end")
            self.text2.tag_add("diff_focus", f"{r + 1}.0", f"{r + 1}.end")
        self._raise_selection(self.text1)
        self._raise_selection(self.text2)

