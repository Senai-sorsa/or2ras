"""The plain Tk window: open an .ork, answer the choices with previews, compare, convert.

    ui/draw     Scene (drawing as data) + Tk canvas and PIL image backends
    ui/orview   OpenRocket side view of the parsed .ork
    ui/rasview  RASAero II main-screen drawing and part dialogs of the converted design
    ui/app      Session (step-by-step converter), the wizard window, off-screen screenshots
"""

from __future__ import annotations


def run(path: str | None = None) -> int:
    """Open the window (optionally with an .ork loaded); returns the exit code once it is closed."""
    import tkinter as tk

    from .app.wizard import App

    try:
        root = tk.Tk()
    except tk.TclError as e:  # no display
        import sys

        print(f"or2ras: cannot open the window ({e}); use: python -m or2ras.type rocket.ork", file=sys.stderr)
        return 2
    App(root, path)
    root.mainloop()
    return 0
