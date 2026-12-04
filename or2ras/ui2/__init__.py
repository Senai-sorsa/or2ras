"""or2ras window, version 2: the same wizard (or2ras.ui) plus optional extras, kept apart so each can be taken or
left. Run:  python -m or2ras [rocket.ork]  (or python -m or2ras.ui2)      (version 1: python -m or2ras.ui)

Nothing here changes the conversion: the .CDX1 and .log are written by the same cli.write_outputs, in inches, and
every choice is still asked. The extras (each one method or a few lines in app.py, see docs/UI2_PLAN.md):

    1. Units drop-down     in / ft / mm / cm / m for drawing labels, part fields and the typed nozzle diameter
    2. Progress            "Choice 3 of about 7" (the count if the rest are answered as recommended)
    3. Keyboard            Alt+Right next, Alt+Left back, Ctrl+O open, Ctrl+S save (on the compare page)
    4. Dimension table     OpenRocket vs RASAero II length, diameter, fin sets, stages on the compare page
    5. Save picture        both side views stacked into one PNG (for a report)
    6. Open folder         after saving, open the folder with the .CDX1 and .log
"""

from __future__ import annotations


def run(path: str | None = None) -> int:
    """Open the version 2 window; returns the exit code once it is closed."""
    import tkinter as tk

    from .app import App2

    try:
        root = tk.Tk()
    except tk.TclError as e:  # no display
        import sys

        print(f"or2ras: cannot open the window ({e}); use: python -m or2ras.type rocket.ork", file=sys.stderr)
        return 2
    App2(root, path)
    root.mainloop()
    return 0
