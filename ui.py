"""NixConfig Studio GUI built with CustomTkinter.

Left panel: "Sections" / "Notes" switch.
  Notes = config library: create, open a file, rename, duplicate, delete.
  Changes are saved automatically.
Center: form for the selected section.
Right panel: live preview in the chosen format, copy, export, syntax check.
View > Scale changes the UI size and is remembered between runs.
"""
from __future__ import annotations

import copy
import json
import os
import queue
import re
import threading
import tkinter as tk
import tkinter.font as tkfont
from typing import Any, Callable

import customtkinter as ctk

from catalog import load_catalog, scan_nixpkgs, search
from dialogs import ask_open_file, ask_save_file, ask_text, ask_yes_no, set_dialog_scale, show_message
from library import Library, Note, default_root
from nix_generator import check_syntax, fix_syntax
from rebuild import EXIT_MESSAGES, TARGET, run_rebuild
from schema import SECTIONS, Option, Section, all_options, default_values, section_of
from serializers import FORMATS, coerce_flat, dump_text, load_file, save_with_backup

BG = "#0e1117"
PANEL = "#151923"
CARD = "#1c2330"
CARD_HI = "#252d3d"
ACCENT = "#5b8cff"
ACCENT_HOVER = "#4874e0"
DANGER = "#ff6b6b"
DANGER_HOVER = "#e05555"
TEXT = "#e6e9f2"
MUTED = "#8a93a6"
SUCCESS = "#3ddc97"
WARN = "#f5c451"

MONO_FONTS = ("JetBrains Mono", "Fira Code", "DejaVu Sans Mono", "Liberation Mono")
AUTOSAVE_MS = 700
BASE_WIDTH, BASE_HEIGHT = 1280, 800
SCALE_MIN, SCALE_MAX, SCALE_STEP = 1.0, 5.0, 0.25
UI_SCALE = 1.0  # current UI scale, used by px() for spacing and wrap widths


def px(value):
    """Scales a spacing or width value (int or tuple) by the current UI scale."""
    if isinstance(value, tuple):
        return tuple(px(v) for v in value)
    return round(value * UI_SCALE)
FORMAT_LABELS = {"nix": "Nix", "toml": "TOML", "yaml": "YAML", "json": "JSON", "original": "Original"}
SCALE_PRESETS = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 5.0)
DEFAULT_SCALE = 1.75
LEFT_MIN, RIGHT_MIN = 240, 380  # logical widths of the side panels


def settings_path():
    return default_root().parent / "settings.json"


def snap_scale(value: float) -> float:
    """Clamps to the allowed range and rounds to the 25% step."""
    return min(SCALE_MAX, max(SCALE_MIN, round(value / SCALE_STEP) * SCALE_STEP))


def load_scale() -> float:
    try:
        value = float(json.loads(settings_path().read_text(encoding="utf-8")).get("scale", DEFAULT_SCALE))
    except (OSError, ValueError, TypeError, AttributeError):
        return DEFAULT_SCALE
    return snap_scale(value)


def save_scale(scale: float) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"scale": scale}, indent=2), encoding="utf-8")


def _clamp(opt: Option, value: int) -> int:
    if opt.min is not None:
        value = max(opt.min, value)
    if opt.max is not None:
        value = min(opt.max, value)
    return value


def _in_range(opt: Option, value: int) -> bool:
    return (opt.min is None or value >= opt.min) and (opt.max is None or value <= opt.max)


class ListEditor(ctk.CTkFrame):
    """List editor: add, remove and reorder items."""

    HINTS = {
        "int": "Number, e.g. 443",
        "pkg": "nixpkgs package, e.g. htop",
        "str": "Value",
    }

    def __init__(
        self,
        master: Any,
        items: list[Any],
        kind: str,
        on_change: Callable[[list[Any]], None],
        notify: Callable[[str, str], None],
        browse: Callable[[Callable[[str], None]], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.items = list(items)
        self.kind = kind
        self._on_change = on_change
        self._notify = notify
        self._browse = browse

        self.rows = ctk.CTkFrame(self, fg_color="transparent")
        self.rows.pack(fill="x")

        add_row = ctk.CTkFrame(self, fg_color="transparent")
        add_row.pack(fill="x", pady=px((8, 0)))
        self.entry = ctk.CTkEntry(add_row, placeholder_text=self.HINTS.get(kind, "Value"), height=34)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda _e: self._add())
        ctk.CTkButton(
            add_row, text="Add", width=110, height=34,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._add,
        ).pack(side="left", padx=px((8, 0)))
        if self._browse is not None:
            ctk.CTkButton(
                self, text="Browse nixpkgs catalog...", height=30,
                fg_color=CARD_HI, hover_color=ACCENT_HOVER,
                command=lambda: self._browse(self._add_from_catalog),
            ).pack(fill="x", pady=px((6, 0)))

        self._redraw()

    def _display(self, item: Any) -> str:
        return f"pkgs.{item}" if self.kind == "pkg" else str(item)

    def _redraw(self) -> None:
        for widget in self.rows.winfo_children():
            widget.destroy()
        if not self.items:
            ctk.CTkLabel(self.rows, text="List is empty", text_color=MUTED, anchor="w").pack(fill="x", pady=px(4))
        for idx, item in enumerate(self.items):
            line = ctk.CTkFrame(self.rows, fg_color=CARD_HI, corner_radius=8)
            line.pack(fill="x", pady=px(2))
            ctk.CTkLabel(line, text=self._display(item), anchor="w").pack(
                side="left", fill="x", expand=True, padx=px(10), pady=px(4)
            )
            ctk.CTkButton(
                line, text="↑", width=30, height=26, fg_color="transparent",
                hover_color=ACCENT_HOVER, command=lambda i=idx: self._move(i, -1),
            ).pack(side="left", padx=px(2))
            ctk.CTkButton(
                line, text="↓", width=30, height=26, fg_color="transparent",
                hover_color=ACCENT_HOVER, command=lambda i=idx: self._move(i, 1),
            ).pack(side="left", padx=px(2))
            ctk.CTkButton(
                line, text="✕", width=30, height=26, fg_color="transparent",
                hover_color=DANGER_HOVER, command=lambda i=idx: self._remove(i),
            ).pack(side="left", padx=px((2, 6)))

    def _add_from_catalog(self, name: str) -> None:
        if name in self.items:
            self._notify(f"'{name}' is already in the list", WARN)
            return
        self.items.append(name)
        self._commit()
        self._notify(f"Added '{name}'", SUCCESS)

    def _commit(self) -> None:
        self._redraw()
        self._on_change(list(self.items))

    def _add(self) -> None:
        raw = self.entry.get().strip()
        if not raw:
            return
        if self.kind == "int":
            if not re.fullmatch(r"\d+", raw):
                self._notify("For a number list, enter a non-negative integer", WARN)
                return
            value: Any = int(raw)
        elif self.kind == "pkg":
            value = raw[len("pkgs."):] if raw.startswith("pkgs.") else raw
            if not re.fullmatch(r"[A-Za-z0-9_+\-.]+", value):
                self._notify("Package name contains invalid characters", WARN)
                return
        else:
            value = raw
        if value in self.items:
            self._notify("This item is already in the list", WARN)
            return
        self.items.append(value)
        self.entry.delete(0, "end")
        self._commit()

    def _move(self, index: int, delta: int) -> None:
        target = index + delta
        if 0 <= target < len(self.items):
            self.items[index], self.items[target] = self.items[target], self.items[index]
            self._commit()

    def _remove(self, index: int) -> None:
        del self.items[index]
        self._commit()


class CatalogWindow(ctk.CTkToplevel):
    """Searchable nixpkgs catalog. Click a package to add it to the current list."""

    def __init__(self, master: Any, on_pick: Callable[[str], None]) -> None:
        super().__init__(master)
        self.title("nixpkgs catalog")
        self.geometry("760x540")
        self.configure(fg_color=BG)
        self.on_pick = on_pick
        self.packages = load_catalog()
        self.events: queue.Queue = queue.Queue()
        self.scanning = False
        self.search_var = tk.StringVar(value="")
        self.search_var.trace_add("write", lambda *_: self._render())

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=px(16), pady=px((16, 6)))
        ctk.CTkEntry(
            top, textvariable=self.search_var, placeholder_text="Search packages...", height=36,
        ).pack(side="left", fill="x", expand=True)
        self.scan_button = ctk.CTkButton(
            top, text="Scan nixpkgs", width=140, height=36,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._scan,
        )
        self.scan_button.pack(side="left", padx=px((8, 0)))

        self.status = ctk.CTkLabel(self, text="", text_color=MUTED, anchor="w")
        self.status.pack(fill="x", padx=px(18), pady=px((0, 6)))

        self.results = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.results.pack(fill="both", expand=True, padx=px(12), pady=px((0, 12)))
        self.result_rows = ctk.CTkFrame(self.results, fg_color="transparent")
        self.result_rows.pack(fill="both", expand=True)

        self._update_status()
        self._render()

    def _update_status(self) -> None:
        if self.packages:
            self.status.configure(text=f"{len(self.packages)} packages in catalog", text_color=MUTED)
        else:
            self.status.configure(
                text="Catalog is empty. Click 'Scan nixpkgs' to build it from your nixpkgs.",
                text_color=WARN,
            )

    def _render(self) -> None:
        for widget in self.result_rows.winfo_children():
            widget.destroy()
        hits = search(self.packages, self.search_var.get())
        if not hits:
            ctk.CTkLabel(
                self.result_rows,
                text="No matches" if self.packages else "",
                text_color=MUTED,
            ).pack(pady=px(12))
        for pkg in hits:
            detail = f"  {pkg['version']}" if pkg["version"] else ""
            desc = pkg["description"][:110]
            ctk.CTkButton(
                self.result_rows,
                text=f"{pkg['name']}{detail}\n{desc}",
                anchor="w", height=50,
                fg_color=CARD, hover_color=CARD_HI, text_color=TEXT,
                command=lambda n=pkg["name"]: self._pick(n),
            ).pack(fill="x", padx=px(4), pady=px(3))

    def _pick(self, name: str) -> None:
        self.on_pick(name)

    def _scan(self) -> None:
        if self.scanning:
            return
        self.scanning = True
        self.scan_button.configure(state="disabled", text="Scanning...")
        threading.Thread(target=self._worker, daemon=True).start()
        self.after(150, self._poll)

    def _worker(self) -> None:
        try:
            packages = scan_nixpkgs(progress=lambda msg: self.events.put(("progress", msg)))
            self.events.put(("done", packages))
        except Exception as exc:
            self.events.put(("error", str(exc)))

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "progress":
                    self.status.configure(text=payload, text_color=MUTED)
                elif kind == "done":
                    self.packages = payload
                    self._finish_scan()
                    self._update_status()
                    self._render()
                elif kind == "error":
                    self._finish_scan()
                    self.status.configure(text=payload, text_color=DANGER)
        except queue.Empty:
            pass
        if self.scanning:
            self.after(150, self._poll)

    def _finish_scan(self) -> None:
        self.scanning = False
        self.scan_button.configure(state="normal", text="Scan nixpkgs")


class RebuildWindow(ctk.CTkToplevel):
    """Runs the rebuild in a worker thread and shows its output as it arrives."""

    def __init__(self, master: Any, text: str) -> None:
        super().__init__(master)
        self.title("nixos-rebuild switch")
        self.geometry("880x520")
        self.configure(fg_color=BG)
        self.transient(master)
        self.events: queue.Queue = queue.Queue()
        self.running = True

        self.status_label = ctk.CTkLabel(self, text="Writing configuration and rebuilding...", text_color=MUTED, anchor="w")
        self.status_label.pack(side="top", fill="x", padx=16, pady=(14, 6))
        self.close_button = ctk.CTkButton(
            self, text="Close", state="disabled", width=120, height=36,
            fg_color=CARD_HI, hover_color=ACCENT_HOVER, command=self.destroy,
        )
        self.close_button.pack(side="bottom", pady=12)
        self.log = ctk.CTkTextbox(self, wrap="none", fg_color="#0a0c10", text_color="#d6deeb", corner_radius=10)
        self.log.pack(side="top", fill="both", expand=True, padx=16, pady=(0, 8))

        self.text = text
        threading.Thread(target=self._worker, daemon=True).start()
        self.after(100, self._poll)

    def _worker(self) -> None:
        try:
            code = run_rebuild(self.text, lambda line: self.events.put(("line", line)))
            self.events.put(("done", code))
        except Exception as exc:
            self.events.put(("error", str(exc)))

    def _finish(self) -> None:
        self.running = False
        self.close_button.configure(state="normal")

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "line":
                    self.log.insert("end", payload + "\n")
                    self.log.see("end")
                elif kind == "done":
                    self._finish()
                    if payload == 0:
                        self.status_label.configure(text="Done: the new system is active.", text_color=SUCCESS)
                    else:
                        reason = EXIT_MESSAGES.get(payload, f"nixos-rebuild exited with code {payload}.")
                        if "conflicting definition values" in self.log.get("1.0", "end"):
                            reason += (" Two modules set the same option. Disable one of them, "
                                       "or set it with lib.mkForce in the configuration.")
                        self.status_label.configure(text=f"Failed: {reason}", text_color=DANGER)
                elif kind == "error":
                    self._finish()
                    self.status_label.configure(text=f"Failed: {payload}", text_color=DANGER)
        except queue.Empty:
            pass
        if self.running:
            self.after(100, self._poll)


class ConfigStudio(ctk.CTk):
    """Main window: notes library, section form and live preview."""

    def __init__(self) -> None:
        super().__init__()
        global UI_SCALE
        self.scale = load_scale()
        UI_SCALE = self.scale
        set_dialog_scale(self.scale)
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        ctk.set_widget_scaling(self.scale)
        ctk.set_window_scaling(self.scale)
        self._base_tk_scaling = float(self.tk.call("tk", "scaling"))
        self._apply_tk_scaling()
        self.configure(fg_color=BG)
        self.title("NixConfig Studio")

        families = set(tkfont.families(self))
        mono_family = next((f for f in MONO_FONTS if f in families), "Monospace")
        self.mono = ctk.CTkFont(family=mono_family, size=13)
        self.mono_small = ctk.CTkFont(family=mono_family, size=11)

        self.library = Library()
        self.note: Note | None = None
        self.values: dict[str, Any] = default_values()
        self.extras: dict[str, Any] = {}
        self._pad_base: dict[str, tuple[Any, Any]] = {}
        self.fmt = "nix"
        self.section_id = SECTIONS[0].id
        self.nav_mode = "sections"
        self.dirty = False
        self._autosave_job: str | None = None
        self.scale_var = tk.DoubleVar(value=self.scale)
        self.search_var = tk.StringVar(value="")
        self.search_var.trace_add("write", lambda *_: self._refresh_nav())

        self._build_menu()
        self._build_layout()
        self._apply_layout()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Control-n>", lambda _e: self._new_note())
        self.bind("<Control-o>", lambda _e: self._open_file())
        self.bind("<Control-s>", lambda _e: self._save_now())
        self.bind("<Control-e>", lambda _e: self._export())

        notes = self.library.list()
        if notes:
            self._open_note(notes[0].id)
        else:
            self._new_note()

    # ------------------------------------------------------------------
    # Menu and layout
    # ------------------------------------------------------------------

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="New configuration", accelerator="Ctrl+N", command=self._new_note)
        file_menu.add_command(label="Open file...", accelerator="Ctrl+O", command=self._open_file)
        file_menu.add_separator()
        file_menu.add_command(label="Save to library", accelerator="Ctrl+S", command=self._save_now)
        file_menu.add_command(label="Export to file...", accelerator="Ctrl+E", command=self._export)
        file_menu.add_separator()
        file_menu.add_command(label="Rename...", command=self._rename_note)
        file_menu.add_command(label="Duplicate", command=self._duplicate_note)
        file_menu.add_command(label="Delete", command=self._delete_note)
        file_menu.add_separator()
        file_menu.add_command(label="Quit", command=self._on_close)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="Copy config", command=self._copy)
        edit_menu.add_command(label="Check syntax", command=self._check_syntax)
        edit_menu.add_separator()
        edit_menu.add_command(label="Reset section", command=self._reset_section)
        edit_menu.add_command(label="Reset everything", command=self._reset_all)
        menubar.add_cascade(label="Edit", menu=edit_menu)

        view_menu = tk.Menu(menubar, tearoff=0)
        scale_menu = tk.Menu(view_menu, tearoff=0)
        for value in SCALE_PRESETS:
            scale_menu.add_radiobutton(
                label=f"{int(value * 100)}%", value=value, variable=self.scale_var,
                command=lambda v=value: self._set_scale(v),
            )
        view_menu.add_cascade(label="Scale", menu=scale_menu)
        menubar.add_cascade(label="View", menu=view_menu)

        self.config(menu=menubar)

    def _apply_tk_scaling(self) -> None:
        """Scales Tk's own widgets: the file dialogs and the menu bar."""
        self.tk.call("tk", "scaling", self._base_tk_scaling * self.scale)

    def _apply_layout(self) -> None:
        """Fit the window to the screen at the current scale.

        CustomTkinter multiplies geometry and minsize by the window scale, so
        they are passed in logical units. Grid minsizes are raw pixels and are
        scaled here.
        """
        s = self.scale
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        width = int(screen_w * 0.94)
        height = int(screen_h * 0.90)
        self.minsize(int(900 / s), int(560 / s))
        self.geometry(f"{int(width / s)}x{int(height / s)}")

    def _open_catalog(self, on_pick: Callable[[str], None]) -> None:
        CatalogWindow(self, on_pick)

    def _set_scale(self, value: float) -> None:
        global UI_SCALE
        value = snap_scale(value)
        old_scale = UI_SCALE
        self.scale = value
        UI_SCALE = value
        set_dialog_scale(value)
        ctk.set_widget_scaling(value)
        ctk.set_window_scaling(value)
        self._apply_tk_scaling()
        self._apply_layout()
        save_scale(value)
        if hasattr(self, "scale_slider"):
            self.scale_slider.set(value * 100)
            self.scale_label.configure(text=f"{round(value * 100)}%")
        self._rescale_spacing(old_scale, value)
        self._status(f"UI scale set to {round(value * 100)}%", SUCCESS)

    def _rescale_spacing(self, old: float, new: float) -> None:
        """Updates padding of existing widgets for a new scale, without recreating them.

        The value at 100% is stored once per widget, so repeated scale changes
        do not accumulate rounding errors.
        """
        def to_base(value: Any, factor: float) -> Any:
            if isinstance(value, (tuple, list)):
                return tuple(float(v) / factor for v in value)
            return float(value) / factor

        def to_scale(base: Any, factor: float) -> Any:
            if isinstance(base, tuple):
                return tuple(round(v * factor) for v in base)
            return round(base * factor)

        stack: list[Any] = [self]
        while stack:
            widget = stack.pop()
            stack.extend(widget.winfo_children())
            try:
                manager = widget.winfo_manager()
            except Exception:
                continue
            if manager not in ("pack", "grid"):
                continue
            try:
                info = widget.pack_info() if manager == "pack" else widget.grid_info()
            except Exception:
                continue
            key = str(widget)
            if key not in self._pad_base:
                self._pad_base[key] = (to_base(info["padx"], old), to_base(info["pady"], old))
            base_x, base_y = self._pad_base[key]
            padding = {"padx": to_scale(base_x, new), "pady": to_scale(base_y, new)}
            try:
                if manager == "pack":
                    widget.pack_configure(**padding)
                else:
                    widget.grid_configure(**padding)
            except Exception:
                pass

    def _on_slider_move(self, percent: float) -> None:
        self.scale_label.configure(text=f"{round(snap_scale(percent / 100) * 100)}%")

    def _on_slider_release(self) -> None:
        self._set_scale(self.scale_slider.get() / 100)

    def _nudge_scale(self, delta: float) -> None:
        self._set_scale(self.scale + delta)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=2)
        self.grid_columnconfigure(1, weight=5)
        self.grid_columnconfigure(2, weight=3)
        self.grid_rowconfigure(1, weight=1)

        toolbar = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0)
        toolbar.grid(row=0, column=0, columnspan=3, sticky="ew")
        ctk.CTkLabel(toolbar, text="UI scale", text_color=MUTED).pack(side="left", padx=px((16, 10)), pady=px(8))
        ctk.CTkButton(
            toolbar, text="−", width=34, height=30,
            fg_color=CARD_HI, hover_color=ACCENT_HOVER,
            command=lambda: self._nudge_scale(-SCALE_STEP),
        ).pack(side="left", pady=px(8))
        self.scale_slider = ctk.CTkSlider(
            toolbar, from_=SCALE_MIN * 100, to=SCALE_MAX * 100,
            number_of_steps=round((SCALE_MAX - SCALE_MIN) / SCALE_STEP),
            width=240, progress_color=ACCENT, button_color=ACCENT,
            button_hover_color=ACCENT_HOVER, command=self._on_slider_move,
        )
        self.scale_slider.set(self.scale * 100)
        self.scale_slider.pack(side="left", padx=px(8), pady=px(8))
        self.scale_slider.bind("<ButtonRelease-1>", lambda _e: self._on_slider_release())
        ctk.CTkButton(
            toolbar, text="+", width=34, height=30,
            fg_color=CARD_HI, hover_color=ACCENT_HOVER,
            command=lambda: self._nudge_scale(SCALE_STEP),
        ).pack(side="left", pady=px(8))
        self.scale_label = ctk.CTkLabel(
            toolbar, text=f"{round(self.scale * 100)}%", width=70,
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.scale_label.pack(side="left", padx=px(10))

        left = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0)
        left.grid(row=1, column=0, sticky="nsew")
        left.grid_rowconfigure(4, weight=1)
        left.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            left, text="NixConfig Studio", font=ctk.CTkFont(size=18, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=px(16), pady=px((18, 2)))
        ctk.CTkLabel(left, text="Configuration generator", text_color=MUTED).grid(
            row=1, column=0, sticky="w", padx=px(16),
        )
        ctk.CTkEntry(
            left, textvariable=self.search_var, placeholder_text="Search options...", height=34,
        ).grid(row=2, column=0, sticky="ew", padx=px(12), pady=px((12, 8)))
        self.mode_switch = ctk.CTkSegmentedButton(
            left, values=["Sections", "Notes"], command=self._on_mode,
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
        )
        self.mode_switch.grid(row=3, column=0, sticky="ew", padx=px(12), pady=px((0, 8)))
        self.mode_switch.set("Sections")
        self.nav_scroll = ctk.CTkScrollableFrame(left, fg_color="transparent")
        self.nav_scroll.grid(row=4, column=0, sticky="nsew", padx=px(6), pady=px((0, 12)))
        self.nav_inner = ctk.CTkFrame(self.nav_scroll, fg_color="transparent")
        self.nav_inner.pack(fill="both", expand=True)

        center = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        center.grid(row=1, column=1, sticky="nsew")
        center.grid_rowconfigure(2, weight=1)
        center.grid_columnconfigure(0, weight=1)
        self.section_title = ctk.CTkLabel(
            center, text="", font=ctk.CTkFont(size=22, weight="bold"), anchor="w",
        )
        self.section_title.grid(row=0, column=0, sticky="ew", padx=px(24), pady=px((20, 0)))
        self.section_desc = ctk.CTkLabel(center, text="", text_color=MUTED, anchor="w", justify="left")
        self.section_desc.grid(row=1, column=0, sticky="ew", padx=px(24), pady=px((2, 8)))
        self.form_scroll = ctk.CTkScrollableFrame(center, fg_color="transparent")
        self.form_scroll.grid(row=2, column=0, sticky="nsew", padx=px(12), pady=px((0, 12)))
        self.form_inner = ctk.CTkFrame(self.form_scroll, fg_color="transparent")
        self.form_inner.pack(fill="both", expand=True)

        right = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0)
        right.grid(row=1, column=2, sticky="nsew")
        right.grid_rowconfigure(3, weight=1)
        right.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(right, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=px(16), pady=px((18, 4)))
        ctk.CTkLabel(head, text="Preview", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left")
        self.format_switch = ctk.CTkSegmentedButton(
            head,
            values=["Nix", "TOML", "YAML", "JSON", "Original"],
            command=self._on_format,
            selected_color=ACCENT,
            selected_hover_color=ACCENT_HOVER,
        )
        self.format_switch.pack(side="right")
        self.format_switch.set("Nix")

        actions = ctk.CTkFrame(right, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", padx=px(12), pady=px(6))
        for col in range(3):
            actions.grid_columnconfigure(col, weight=1)
        buttons = [
            ("Copy", self._copy, CARD_HI, ACCENT_HOVER),
            ("Export to file...", self._export, CARD_HI, ACCENT_HOVER),
            ("Save", self._save_now, ACCENT, ACCENT_HOVER),
            ("Check syntax", self._check_syntax, CARD_HI, ACCENT_HOVER),
            ("Fix syntax", self._fix_syntax, ACCENT, ACCENT_HOVER),
            ("Rebuild system", self._rebuild, ACCENT, ACCENT_HOVER),
            ("Reset section", self._reset_section, CARD_HI, ACCENT_HOVER),
            ("Reset all", self._reset_all, DANGER, DANGER_HOVER),
        ]
        for idx, (text, command, color, hover) in enumerate(buttons):
            ctk.CTkButton(
                actions, text=text, command=command, height=34,
                fg_color=color, hover_color=hover,
            ).grid(row=idx // 3, column=idx % 3, sticky="ew", padx=px(4), pady=px(4))

        self.syntax_label = ctk.CTkLabel(right, text="Syntax: not checked", text_color=MUTED, anchor="w")
        self.syntax_label.grid(row=2, column=0, sticky="ew", padx=px(18), pady=px((4, 2)))

        self.preview = ctk.CTkTextbox(
            right, font=self.mono, wrap="none",
            fg_color="#0a0c10", text_color="#d6deeb", corner_radius=10,
        )
        self.preview.grid(row=3, column=0, sticky="nsew", padx=px(12), pady=px((4, 12)))

        self.status = ctk.CTkLabel(self, text="Ready", anchor="w", text_color=MUTED, fg_color=PANEL, height=30)
        self.status.grid(row=2, column=0, columnspan=3, sticky="ew")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _section(self) -> Section:
        return next(s for s in SECTIONS if s.id == self.section_id)

    def _status(self, message: str, color: str = MUTED) -> None:
        self.status.configure(text=f"  {message}", text_color=color)

    def _set_syntax(self, message: str, color: str) -> None:
        self.syntax_label.configure(text=message, text_color=color)

    def _export_fmt(self) -> str:
        """Format used for export, copy and syntax check. Original is preview-only."""
        return "nix" if self.fmt == "original" else self.fmt

    def _export_text(self) -> str:
        return dump_text(self.values, self._export_fmt(), self.extras)

    def _preview_text(self) -> str:
        if self.fmt == "original":
            if self.note is not None and self.note.source_text:
                return self.note.source_text
            return "# This configuration was not opened from a file.\n"
        return self._export_text()

    def _leave_original(self) -> None:
        """Editing switches the preview back to the generated config so changes are visible."""
        if self.fmt == "original":
            self.fmt = "nix"
            self.format_switch.set("Nix")

    def _set(self, key: str, value: Any) -> None:
        self._leave_original()
        self.values[key] = value
        self.extras.pop(key, None)
        self._refresh_preview()
        self._mark_dirty()

    def _refresh_preview(self) -> None:
        try:
            text = self._preview_text()
        except Exception as exc:
            text = f"# Generation error: {exc}"
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")
        self._set_syntax("Syntax: not checked", MUTED)

    # ------------------------------------------------------------------
    # Library: open, save, autosave
    # ------------------------------------------------------------------

    def _mark_dirty(self) -> None:
        self.dirty = True
        if self._autosave_job is not None:
            self.after_cancel(self._autosave_job)
        self._autosave_job = self.after(AUTOSAVE_MS, self._autosave)

    def _autosave(self) -> None:
        self._autosave_job = None
        self._persist()
        self._status("Saved automatically", SUCCESS)

    def _cancel_autosave(self) -> None:
        if self._autosave_job is not None:
            self.after_cancel(self._autosave_job)
            self._autosave_job = None

    def _persist(self) -> None:
        """Write the current form values into the open note."""
        if self.note is None:
            return
        self.note.values = copy.deepcopy(self.values)
        self.note.extras = copy.deepcopy(self.extras)
        self.library.save(self.note)
        self.dirty = False

    def _flush(self) -> None:
        """Save pending changes before switching notes."""
        self._cancel_autosave()
        if self.dirty:
            self._persist()

    def _load_note(self, note: Note) -> None:
        self.note = note
        self.values = copy.deepcopy(note.values)
        self.extras = copy.deepcopy(note.extras)
        self.dirty = False
        if note.source_text:
            self.fmt = "original"
            self.format_switch.set("Original")
        elif self.fmt == "original":
            self.fmt = "nix"
            self.format_switch.set("Nix")
        self.title(f"NixConfig Studio — {note.title}")
        self._render_form()
        self._refresh_preview()
        self._refresh_nav()

    def _open_note(self, note_id: str) -> None:
        self._flush()
        note = self.library.get(note_id)
        if note is None:
            show_message(self, "Note not found", "The note file is corrupted or was deleted.", level="error")
            self._refresh_nav()
            return
        self._load_note(note)

    def _new_note(self) -> None:
        self._flush()
        count = len(self.library.list())
        note = self.library.create(f"Configuration {count + 1}", default_values())
        self._load_note(note)
        self._status("New configuration created", SUCCESS)

    def _open_file(self) -> None:
        self._flush()
        path = ask_open_file(
            self, "Open configuration",
            [("Configurations", "*.nix *.json *.toml *.yaml *.yml"), ("All files", "*")],
            "~",
        )
        if not path:
            return
        try:
            raw = load_file(path)
            values, unknown, errors = coerce_flat(raw)
        except Exception as exc:
            show_message(self, "Could not open file", str(exc), level="error")
            return

        # Settings the form cannot represent are kept verbatim, not dropped
        kept: dict[str, Any] = {key: raw[key] for key in unknown}
        for error in errors:
            key = error.partition(":")[0]
            kept[key] = raw[key]

        title = os.path.splitext(os.path.basename(path))[0] or "Imported"
        merged = default_values()
        merged.update(values)
        with open(path, encoding="utf-8", errors="replace") as handle:
            original = handle.read()
        note = self.library.create(title, merged, source=path, extras=kept, source_text=original)
        self._load_note(note)

        name = os.path.basename(path)
        if kept:
            lines = [
                f"{len(values)} settings loaded into the form.",
                "",
                f"{len(kept)} settings are kept as-is in the 'Other settings' block at the "
                "end of the generated file. They are not editable in the form. Changing a "
                "matching form option replaces its kept value.",
                "",
                *[f"  {key}" for key in kept],
            ]
            if errors:
                lines += ["", "Could not convert to form values (kept as-is):", *[f"  {e}" for e in errors]]
            show_message(self, "Opened with extra settings", "\n".join(lines), level="warning")
            self._status(f"Opened '{name}': {len(kept)} settings kept as-is", WARN)
        else:
            self._status(f"Opened '{name}': {len(values)} settings loaded", SUCCESS)

    def _save_now(self) -> None:
        if self.note is None:
            return
        self._cancel_autosave()
        self._persist()
        self._status(f"Saved to library: '{self.note.title}'", SUCCESS)

    def _rename_note(self) -> None:
        if self.note is None:
            return
        new_title = ask_text(self, "Rename", "Configuration name:", self.note.title)
        if not new_title or not new_title.strip():
            return
        self.note.title = new_title.strip()
        self._persist()
        self.title(f"NixConfig Studio — {self.note.title}")
        self._refresh_nav()
        self._status("Configuration renamed", SUCCESS)

    def _duplicate_note(self) -> None:
        if self.note is None:
            return
        self._flush()
        copy_note = self.library.duplicate(self.note)
        self._load_note(copy_note)
        self._status("Configuration duplicated", SUCCESS)

    def _delete_note(self) -> None:
        if self.note is None:
            return
        if not ask_yes_no(
            self,
            "Delete configuration",
            f"Delete '{self.note.title}' from the library? This cannot be undone.",
        ):
            return
        self._cancel_autosave()
        self.dirty = False
        self.library.delete(self.note.id)
        self.note = None
        notes = self.library.list()
        if notes:
            self._open_note(notes[0].id)
        else:
            self._new_note()
        self._status("Configuration deleted", WARN)

    def _on_close(self) -> None:
        self._flush()
        self.destroy()

    # ------------------------------------------------------------------
    # Navigation: sections and notes list
    # ------------------------------------------------------------------

    def _on_mode(self, label: str) -> None:
        self.nav_mode = "sections" if label == "Sections" else "notes"
        self._refresh_nav()

    def _refresh_nav(self) -> None:
        for widget in self.nav_inner.winfo_children():
            widget.destroy()

        query = self.search_var.get().strip().lower()
        if query:
            hits = [
                opt for opt in all_options()
                if query in f"{opt.label} {opt.key} {opt.description}".lower()
            ]
            if not hits:
                ctk.CTkLabel(self.nav_inner, text="No matches", text_color=MUTED).pack(pady=px(12))
            for opt in hits:
                section = section_of(opt.key)
                ctk.CTkButton(
                    self.nav_inner,
                    text=f"{opt.label} — {section.title}",
                    anchor="w", height=40,
                    fg_color=CARD, hover_color=CARD_HI, text_color=TEXT,
                    command=lambda s=section.id: self._select_section(s),
                ).pack(fill="x", padx=px(4), pady=px(3))
            return

        if self.nav_mode == "notes":
            self._render_notes_nav()
            return

        for section in SECTIONS:
            active = section.id == self.section_id
            ctk.CTkButton(
                self.nav_inner,
                text=f"{section.icon}  {section.title}",
                anchor="w", height=40,
                fg_color=ACCENT if active else "transparent",
                hover_color=ACCENT_HOVER if active else CARD_HI,
                text_color=TEXT,
                command=lambda s=section.id: self._select_section(s),
            ).pack(fill="x", padx=px(4), pady=px(2))

    def _render_notes_nav(self) -> None:
        top = ctk.CTkFrame(self.nav_inner, fg_color="transparent")
        top.pack(fill="x", padx=px(4), pady=px((0, 8)))
        top.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(
            top, text="＋ New", height=34, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=self._new_note,
        ).grid(row=0, column=0, sticky="ew", padx=px((0, 3)))
        ctk.CTkButton(
            top, text="Open...", height=34, fg_color=CARD_HI, hover_color=ACCENT_HOVER,
            command=self._open_file,
        ).grid(row=0, column=1, sticky="ew", padx=px((3, 0)))

        for note in self.library.list():
            active = self.note is not None and note.id == self.note.id
            ctk.CTkButton(
                self.nav_inner,
                text=note.title,
                anchor="w", height=40,
                fg_color=ACCENT if active else CARD,
                hover_color=ACCENT_HOVER if active else CARD_HI,
                text_color=TEXT,
                command=lambda n=note.id: self._open_note(n),
            ).pack(fill="x", padx=px(4), pady=px(3))

        if self.note is not None:
            tools = ctk.CTkFrame(self.nav_inner, fg_color="transparent")
            tools.pack(fill="x", padx=px(4), pady=px((12, 0)))
            tools.grid_columnconfigure((0, 1), weight=1)
            ctk.CTkButton(
                tools, text="Rename", height=30, fg_color=CARD_HI,
                hover_color=ACCENT_HOVER, command=self._rename_note,
            ).grid(row=0, column=0, sticky="ew", padx=px((0, 3)), pady=px(2))
            ctk.CTkButton(
                tools, text="Duplicate", height=30, fg_color=CARD_HI,
                hover_color=ACCENT_HOVER, command=self._duplicate_note,
            ).grid(row=0, column=1, sticky="ew", padx=px((3, 0)), pady=px(2))
            ctk.CTkButton(
                tools, text="Delete", height=30, fg_color=DANGER,
                hover_color=DANGER_HOVER, command=self._delete_note,
            ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=px(2))

    def _select_section(self, section_id: str) -> None:
        self.section_id = section_id
        self.nav_mode = "sections"
        self.mode_switch.set("Sections")
        self.search_var.set("")
        self._refresh_nav()
        self._render_form()

    # ------------------------------------------------------------------
    # Section form
    # ------------------------------------------------------------------

    def _render_form(self) -> None:
        for widget in self.form_inner.winfo_children():
            widget.destroy()
        section = self._section()
        self.section_title.configure(text=f"{section.icon}  {section.title}")
        self.section_desc.configure(text=section.desc)
        for opt in section.options:
            self._render_row(opt)

    def _render_row(self, opt: Option) -> None:
        card = ctk.CTkFrame(self.form_inner, fg_color=CARD, corner_radius=12)
        card.pack(fill="x", padx=px(8), pady=px(6))

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=px(16), pady=px((12, 0)))
        ctk.CTkLabel(
            head, text=opt.label, font=ctk.CTkFont(size=14, weight="bold"), anchor="w",
        ).pack(side="left")
        ctk.CTkLabel(head, text=opt.key, font=self.mono_small, text_color=MUTED, anchor="e").pack(side="right")

        control_row = ctk.CTkFrame(card, fg_color="transparent")
        control_row.pack(fill="x", padx=px(16), pady=px((8, 4)))
        self._build_control(control_row, opt, self.values[opt.key])

        if opt.description:
            ctk.CTkLabel(
                card, text=opt.description, text_color=MUTED,
                anchor="w", justify="left", wraplength=px(560),
            ).pack(fill="x", padx=px(16), pady=px((4, 14)))
        else:
            ctk.CTkFrame(card, fg_color="transparent", height=8).pack()

    def _build_control(self, parent: Any, opt: Option, value: Any) -> None:
        builders = {
            "bool": self._ctl_bool,
            "str": self._ctl_text,
            "int": self._ctl_int,
            "choice": self._ctl_choice,
            "list": self._ctl_list,
            "path": self._ctl_path,
        }
        builders[opt.type](parent, opt, value)

    def _ctl_bool(self, parent: Any, opt: Option, value: Any) -> None:
        var = tk.BooleanVar(value=bool(value))
        switch = ctk.CTkSwitch(
            parent,
            text="On" if value else "Off",
            variable=var, onvalue=True, offvalue=False,
            progress_color=ACCENT,
        )
        switch.pack(side="left")

        def on_change(*_: Any) -> None:
            new_value = bool(var.get())
            switch.configure(text="On" if new_value else "Off")
            self._set(opt.key, new_value)

        var.trace_add("write", on_change)

    def _ctl_text(self, parent: Any, opt: Option, value: Any) -> None:
        var = tk.StringVar(value=str(value or ""))
        var.trace_add("write", lambda *_: self._set(opt.key, var.get()))
        ctk.CTkEntry(
            parent, textvariable=var, placeholder_text=opt.placeholder or opt.label, height=34,
        ).pack(fill="x")

    def _ctl_int(self, parent: Any, opt: Option, value: Any) -> None:
        var = tk.StringVar(value=str(value))
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(side="left")

        def step(delta: int) -> None:
            current = int(self.values[opt.key])
            var.set(str(_clamp(opt, current + delta)))

        def on_edit(*_: Any) -> None:
            try:
                number = int(var.get())
            except ValueError:
                return
            if not _in_range(opt, number):
                self._status(f"{opt.label}: allowed range is {opt.min} to {opt.max}", WARN)
                return
            self._set(opt.key, number)

        ctk.CTkButton(
            box, text="−", width=40, height=34, fg_color=CARD_HI,
            hover_color=ACCENT_HOVER, command=lambda: step(-1),
        ).pack(side="left")
        ctk.CTkEntry(box, textvariable=var, width=110, height=34).pack(side="left", padx=px(8))
        ctk.CTkButton(
            box, text="+", width=40, height=34, fg_color=CARD_HI,
            hover_color=ACCENT_HOVER, command=lambda: step(1),
        ).pack(side="left")
        var.trace_add("write", on_edit)

    def _ctl_choice(self, parent: Any, opt: Option, value: Any) -> None:
        values = list(opt.choices)
        if value not in values:
            values.append(str(value))
        menu = ctk.CTkOptionMenu(
            parent,
            values=values,
            command=lambda chosen: self._set(opt.key, chosen),
            fg_color=ACCENT,
            button_color=ACCENT,
            button_hover_color=ACCENT_HOVER,
            dropdown_fg_color=CARD_HI,
        )
        menu.set(str(value))
        menu.pack(side="left")

    def _ctl_list(self, parent: Any, opt: Option, value: Any) -> None:
        editor = ListEditor(
            parent,
            list(value),
            opt.item,
            on_change=lambda items: self._set(opt.key, items),
            notify=self._status,
            browse=self._open_catalog if opt.item == "pkg" else None,
        )
        editor.pack(fill="x")

    def _ctl_path(self, parent: Any, opt: Option, value: Any) -> None:
        var = tk.StringVar(value=str(value or ""))
        var.trace_add("write", lambda *_: self._set(opt.key, var.get()))
        ctk.CTkEntry(
            parent, textvariable=var, placeholder_text=opt.placeholder or "File path", height=34,
        ).pack(side="left", fill="x", expand=True)

        def browse() -> None:
            chosen = ask_open_file(self, f"{opt.label}: choose a file", [("All files", "*")], "~")
            if chosen:
                var.set(chosen)

        ctk.CTkButton(
            parent, text="Browse...", width=100, height=34,
            fg_color=CARD_HI, hover_color=ACCENT_HOVER, command=browse,
        ).pack(side="left", padx=px((8, 0)))
        ctk.CTkButton(
            parent, text="✕", width=40, height=34,
            fg_color=CARD_HI, hover_color=DANGER_HOVER, command=lambda: var.set(""),
        ).pack(side="left", padx=px((6, 0)))

    # ------------------------------------------------------------------
    # Preview panel actions
    # ------------------------------------------------------------------

    def _on_format(self, label: str) -> None:
        self.fmt = label.lower()
        self._refresh_preview()

    def _copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self._export_text())
        self.update()
        self._status("Configuration copied to clipboard", SUCCESS)

    def _export(self) -> None:
        ext = FORMATS.get(self._export_fmt(), ".nix")
        path = ask_save_file(
            self, "Export configuration",
            [(f"{self._export_fmt().upper()} file", f"*{ext}"), ("All files", "*")],
            "~", f"configuration{ext}",
        )
        if not path:
            return
        try:
            backup = save_with_backup(path, self._export_text())
        except OSError as exc:
            show_message(self, "Write error", str(exc), level="error")
            return
        message = f"Exported: {path}"
        if backup:
            message += f"  ·  backup: {os.path.basename(backup)}"
        self._status(message, SUCCESS)

    def _check_syntax(self) -> None:
        if self._export_fmt() != "nix":
            self._set_syntax("Syntax check is available for the Nix format", WARN)
            return
        ok, message = check_syntax(self._export_text())
        if ok is True:
            self._set_syntax("✔ Syntax is valid", SUCCESS)
            self._status(message, SUCCESS)
        elif ok is False:
            self._set_syntax("✖ Syntax error (details in the dialog)", DANGER)
            show_message(self, "nix-instantiate --parse", message, level="error")
        else:
            self._set_syntax("Check unavailable: nix-instantiate not found", WARN)
            self._status(message, WARN)

    def _rebuild(self) -> None:
        text = self._export_text()
        ok, message = check_syntax(text)
        if ok is False:
            show_message(
                self, "Fix the syntax first",
                "The configuration does not parse, so it was not written.\n\n" + message
                + "\n\nUse 'Fix syntax' and try again.",
                level="error",
            )
            return
        if not ask_yes_no(
            self,
            "Rebuild system",
            f"This writes the configuration to {TARGET} (the old file is kept as "
            f"{TARGET}.bak) and runs nixos-rebuild switch.\n\nYou will be asked for your password.\n\nContinue?",
        ):
            return
        RebuildWindow(self, text)

    def _fix_syntax(self) -> None:
        result = fix_syntax(self.values, self.extras)
        self._leave_original()
        if result.disabled:
            self.extras = result.extras
            self._mark_dirty()
        self._refresh_preview()
        if result.valid is True:
            self._set_syntax("✔ " + result.message, SUCCESS)
            self._status(result.message, SUCCESS)
        else:
            self._set_syntax("✖ " + result.message, DANGER)
        if result.disabled:
            lines = [
                result.message,
                "",
                "Removed from the configuration because they could not be parsed:",
                "",
            ]
            for key, error in result.disabled:
                lines.append(f"  {key}")
                lines.append(f"      {error}")
            lines += [
                "",
                "The original text is still in the 'Original' preview of this configuration.",
            ]
            show_message(self, "Syntax fixed", "\n".join(lines), level="warning")
        elif result.valid is False:
            show_message(self, "Still invalid", result.message, level="error")

    def _reset_section(self) -> None:
        self._leave_original()
        section = self._section()
        for opt in section.options:
            self.extras.pop(opt.key, None)
            self.values[opt.key] = copy.deepcopy(opt.default)
        self._render_form()
        self._refresh_preview()
        self._mark_dirty()
        self._status(f"Section '{section.title}' reset to defaults", SUCCESS)

    def _reset_all(self) -> None:
        if not ask_yes_no(
            self,
            "Reset configuration",
            "Reset all options to their default values?",
        ):
            return
        self._leave_original()
        self.values = default_values()
        self.extras = {}
        self._render_form()
        self._refresh_preview()
        self._mark_dirty()
        self._status("Configuration reset to defaults", SUCCESS)
