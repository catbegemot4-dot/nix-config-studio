"""Dialogs built on CustomTkinter.

The standard Tk dialogs ignore the UI scale, so every dialog here is drawn
with CustomTkinter widgets and follows the scale set in the main window.
"""
from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Sequence

import customtkinter as ctk

BG = "#0e1117"
PANEL = "#151923"
CARD = "#1c2330"
CARD_HI = "#252d3d"
ACCENT = "#5b8cff"
ACCENT_HOVER = "#4874e0"
TEXT = "#e6e9f2"
MUTED = "#8a93a6"
DANGER = "#ff6b6b"
DANGER_HOVER = "#e05555"
WARN = "#f5c451"

# (label, "*.nix *.json") pairs
FilterSpec = Sequence[tuple[str, str]]

# Set by the main window whenever the UI scale changes
DIALOG_SCALE = 1.0


def set_dialog_scale(scale: float) -> None:
    global DIALOG_SCALE
    DIALOG_SCALE = scale


def _fit_geometry(master: ctk.CTk, width: int, height: int) -> str:
    """Logical size that stays on screen at the current scale.

    CustomTkinter multiplies the geometry by the scale, so the value is
    divided here. Without this, at 175% and above the buttons leave the screen.
    """
    screen_w = master.winfo_screenwidth()
    screen_h = master.winfo_screenheight()
    w = min(width, int(screen_w * 0.9 / DIALOG_SCALE))
    h = min(height, int(screen_h * 0.85 / DIALOG_SCALE))
    return f"{w}x{h}"


def _matches(name: str, patterns: str) -> bool:
    return any(fnmatch.fnmatch(name.lower(), pat.lower()) for pat in patterns.split())


class _Modal(ctk.CTkToplevel):
    """Base for modal dialogs: a title bar, a body and a row of buttons."""

    def __init__(self, master: ctk.CTk, title: str, width: int, height: int) -> None:
        super().__init__(master)
        self.title(title)
        self.geometry(_fit_geometry(master, width, height))
        self.configure(fg_color=BG)
        self.transient(master)
        self.result: object = None
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        self.after(60, self._focus)

    def _focus(self) -> None:
        try:
            self.focus_force()
            self.grab_set()
        except Exception:
            pass

    def _close(self) -> None:
        self.destroy()


class FileDialog(_Modal):
    def __init__(
        self,
        master: ctk.CTk,
        title: str,
        filters: FilterSpec,
        start_dir: str,
        save_name: str | None = None,
    ) -> None:
        super().__init__(master, title, 900, 600)
        self.result: str | None = None
        self.save_mode = save_name is not None
        self.filters = list(filters) or [("All files", "*")]
        start = Path(start_dir).expanduser()
        self.cwd = start if start.is_dir() else Path.home()
        self.selected: Path | None = None
        self.rows: dict[str, tuple[ctk.CTkButton, Path]] = {}

        self.path_var = ctk.StringVar(value=str(self.cwd))
        self.name_var = ctk.StringVar(value=save_name or "")
        self.filter_var = ctk.StringVar(value=self.filters[0][0])
        self.hidden_var = ctk.BooleanVar(value=False)

        # Pack the fixed bars first: when the window is small, the list shrinks,
        # the buttons stay visible.
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=14, pady=(6, 14))
        self.status = ctk.CTkLabel(self, text="", text_color=MUTED, anchor="w")
        self.status.pack(side="bottom", fill="x", padx=18, pady=(0, 6))

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(side="top", fill="x", padx=14, pady=(14, 6))
        ctk.CTkButton(
            top, text="↑ Up", width=90, height=34,
            fg_color=CARD_HI, hover_color=ACCENT_HOVER, command=self._up,
        ).pack(side="left")
        ctk.CTkButton(
            top, text="Home", width=90, height=34,
            fg_color=CARD_HI, hover_color=ACCENT_HOVER, command=self._home,
        ).pack(side="left", padx=6)
        path_entry = ctk.CTkEntry(top, textvariable=self.path_var, height=34)
        path_entry.pack(side="left", fill="x", expand=True)
        path_entry.bind("<Return>", self._on_path_enter)

        listing = ctk.CTkScrollableFrame(self, fg_color=PANEL, corner_radius=10)
        listing.pack(side="top", fill="both", expand=True, padx=14, pady=6)
        # Rows live in a plain frame inside the scroll frame, so the scroll
        # frame's own canvas is never destroyed when the list is refreshed.
        self.rows_frame = ctk.CTkFrame(listing, fg_color="transparent")
        self.rows_frame.pack(fill="both", expand=True)

        if self.save_mode:
            ctk.CTkEntry(
                bottom, textvariable=self.name_var, placeholder_text="File name", height=36,
            ).pack(side="left", fill="x", expand=True)
        else:
            ctk.CTkOptionMenu(
                bottom,
                values=[label for label, _ in self.filters],
                variable=self.filter_var,
                command=lambda _v: self._refresh(),
                width=280, height=36,
                fg_color=ACCENT, button_color=ACCENT,
                button_hover_color=ACCENT_HOVER, dropdown_fg_color=CARD_HI,
            ).pack(side="left")
        ctk.CTkCheckBox(
            bottom, text="Hidden files", variable=self.hidden_var,
            command=self._refresh, checkbox_width=22, checkbox_height=22,
        ).pack(side="left", padx=12)
        ctk.CTkButton(
            bottom, text="Cancel", width=120, height=36,
            fg_color=CARD_HI, hover_color=ACCENT_HOVER, command=self._cancel,
        ).pack(side="right")
        ctk.CTkButton(
            bottom, text="Save" if self.save_mode else "Open", width=140, height=36,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._confirm,
        ).pack(side="right", padx=8)

        self.bind("<Return>", lambda _e: self._confirm())
        self._refresh()

    def _refresh(self) -> None:
        for widget in self.rows_frame.winfo_children():
            widget.destroy()
        self.rows = {}
        self.path_var.set(str(self.cwd))
        try:
            entries = list(self.cwd.iterdir())
        except OSError as exc:
            self.status.configure(text=f"Cannot open folder: {exc.strerror or exc}", text_color=DANGER)
            return

        show_hidden = self.hidden_var.get()
        patterns = dict(self.filters).get(self.filter_var.get(), "*")
        dirs = sorted(
            (e for e in entries if e.is_dir() and (show_hidden or not e.name.startswith("."))),
            key=lambda e: e.name.lower(),
        )
        files = sorted(
            (e for e in entries if e.is_file()
             and (show_hidden or not e.name.startswith("."))
             and _matches(e.name, patterns)),
            key=lambda e: e.name.lower(),
        )
        for folder in dirs:
            self._row(f"📁 {folder.name}/", folder)
        for file in files:
            self._row(file.name, file)
        if not dirs and not files:
            ctk.CTkLabel(self.rows_frame, text="Empty", text_color=MUTED).pack(pady=12)
        self.status.configure(
            text=f"{len(dirs)} folders, {len(files)} matching files", text_color=MUTED,
        )

    def _row(self, text: str, path: Path) -> None:
        button = ctk.CTkButton(
            self.rows_frame,
            text=text,
            anchor="w", height=34,
            fg_color=ACCENT if self.selected == path else "transparent",
            hover_color=CARD_HI,
            text_color=TEXT,
            command=lambda p=path: self._click(p),
        )
        button.pack(fill="x", pady=1)
        button.bind("<Double-Button-1>", lambda _e, p=path: self._double_click(p))
        self.rows[str(path)] = (button, path)

    def _highlight(self) -> None:
        for button, path in self.rows.values():
            button.configure(fg_color=ACCENT if path == self.selected else "transparent")

    def _click(self, path: Path) -> None:
        if path.is_dir():
            self.cwd = path
            self.selected = None
            self._refresh()
            return
        self.selected = path
        if self.save_mode:
            self.name_var.set(path.name)
        self._highlight()

    def _double_click(self, path: Path) -> None:
        if path.is_dir():
            self.cwd = path
            self.selected = None
            self._refresh()
            return
        self.selected = path
        if self.save_mode:
            self.name_var.set(path.name)
        self._confirm()

    def _up(self) -> None:
        if self.cwd.parent != self.cwd:
            self.cwd = self.cwd.parent
            self.selected = None
            self._refresh()

    def _home(self) -> None:
        self.cwd = Path.home()
        self.selected = None
        self._refresh()

    def _on_path_enter(self, _event: object) -> str:
        typed = Path(self.path_var.get()).expanduser()
        if typed.is_dir():
            self.cwd = typed
            self.selected = None
            self._refresh()
        else:
            self.status.configure(text="That folder does not exist", text_color=DANGER)
        return "break"  # do not also trigger Open/Save

    def _confirm(self) -> None:
        if self.save_mode:
            name = self.name_var.get().strip()
            if not name or "/" in name:
                self.status.configure(text="Enter a valid file name", text_color=DANGER)
                return
            self.result = str(self.cwd / name)
        else:
            if self.selected is None or not self.selected.is_file():
                self.status.configure(text="Select a file first (double-click opens it)", text_color=DANGER)
                return
            self.result = str(self.selected)
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()


class _MessageDialog(_Modal):
    def __init__(self, master: ctk.CTk, title: str, text: str, level: str, yes_no: bool) -> None:
        super().__init__(master, title, 680, 440)
        self._yes_no = yes_no
        color = {"info": ACCENT, "warning": WARN, "error": DANGER}.get(level, ACCENT)

        # Buttons are packed before the text so they stay visible in small windows
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=20, pady=(6, 18))
        if yes_no:
            ctk.CTkButton(
                row, text="Cancel", width=130, height=36,
                fg_color=CARD_HI, hover_color=ACCENT_HOVER, command=self._close,
            ).pack(side="right")
            ctk.CTkButton(
                row, text="Yes", width=130, height=36,
                fg_color=DANGER, hover_color=DANGER_HOVER, command=self._yes,
            ).pack(side="right", padx=8)
        else:
            ctk.CTkButton(
                row, text="OK", width=130, height=36,
                fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._close,
            ).pack(side="right")

        ctk.CTkLabel(
            self, text=title, font=ctk.CTkFont(size=18, weight="bold"),
            text_color=color, anchor="w",
        ).pack(side="top", fill="x", padx=20, pady=(18, 6))
        body = ctk.CTkTextbox(self, wrap="word", fg_color=PANEL, text_color=TEXT, corner_radius=10)
        body.pack(side="top", fill="both", expand=True, padx=20, pady=6)
        body.insert("1.0", text)
        body.configure(state="disabled")

    def _yes(self) -> None:
        self.result = True
        self.destroy()

    def _close(self) -> None:
        if self._yes_no:
            self.result = False
        self.destroy()


class _TextDialog(_Modal):
    def __init__(self, master: ctk.CTk, title: str, prompt: str, initial: str) -> None:
        super().__init__(master, title, 560, 230)
        ctk.CTkLabel(self, text=prompt, anchor="w").pack(fill="x", padx=22, pady=(22, 8))
        self.var = ctk.StringVar(value=initial)
        entry = ctk.CTkEntry(self, textvariable=self.var, height=38)
        entry.pack(fill="x", padx=22)
        entry.bind("<Return>", lambda _e: self._ok())
        entry.focus_set()

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=18)
        ctk.CTkButton(
            row, text="Cancel", width=130, height=36,
            fg_color=CARD_HI, hover_color=ACCENT_HOVER, command=self._close,
        ).pack(side="right")
        ctk.CTkButton(
            row, text="OK", width=130, height=36,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._ok,
        ).pack(side="right", padx=8)

    def _ok(self) -> None:
        text = self.var.get().strip()
        if text:
            self.result = text
            self.destroy()


def ask_open_file(master: ctk.CTk, title: str, filters: FilterSpec, start_dir: str = "~") -> str | None:
    dialog = FileDialog(master, title, filters, start_dir)
    dialog.wait_window()
    return dialog.result


def ask_save_file(
    master: ctk.CTk,
    title: str,
    filters: FilterSpec,
    start_dir: str = "~",
    default_name: str = "file",
) -> str | None:
    dialog = FileDialog(master, title, filters, start_dir, save_name=default_name)
    dialog.wait_window()
    return dialog.result


def show_message(master: ctk.CTk, title: str, text: str, level: str = "info") -> None:
    dialog = _MessageDialog(master, title, text, level, yes_no=False)
    dialog.wait_window()


def ask_yes_no(master: ctk.CTk, title: str, text: str) -> bool:
    dialog = _MessageDialog(master, title, text, "warning", yes_no=True)
    dialog.wait_window()
    return bool(dialog.result)


def ask_text(master: ctk.CTk, title: str, prompt: str, initial: str = "") -> str | None:
    dialog = _TextDialog(master, title, prompt, initial)
    dialog.wait_window()
    return dialog.result if isinstance(dialog.result, str) else None
