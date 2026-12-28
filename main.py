"""Точка входа NixConfig Studio."""
import sys
import tkinter as tk


def main() -> int:
    try:
        from ui import ConfigStudio
    except ImportError as exc:
        print(f"Failed to load dependencies: {exc}", file=sys.stderr)
        print("Run the app with nix-shell from the project directory.", file=sys.stderr)
        return 1

    try:
        app = ConfigStudio()
    except tk.TclError as exc:
        print(f"Could not open a window (no graphical session?): {exc}", file=sys.stderr)
        return 1

    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
