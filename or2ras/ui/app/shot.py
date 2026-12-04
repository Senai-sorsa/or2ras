"""Screenshots of every page of the window, taken off screen (nothing appears on the desktop).

    python -m or2ras.ui.app.shot rocket.ork OUT_DIR [--all-options]

Walks the wizard taking the recommended answer at each choice (with --all-options it also shoots every option of
every choice) and saves NN_page.png files. For checking the layout without a person at the screen. Windows only:
it uses PrintWindow through pywin32, and PIL for the PNG; both are dev tools, not runtime dependencies.
"""

from __future__ import annotations

import argparse
import ctypes
import re
import sys
import tkinter as tk
from pathlib import Path

from .wizard import App


def grab(root: tk.Tk):
    """The whole window as a PIL image, drawn by the window itself (works off screen and at alpha 0)."""
    import win32gui
    import win32ui
    from PIL import Image

    root.update()
    hwnd = int(root.wm_frame(), 16)
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    w, h = right - left, bottom - top
    hdc = win32gui.GetWindowDC(hwnd)
    mfc = win32ui.CreateDCFromHandle(hdc)
    sdc = mfc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(mfc, w, h)
        sdc.SelectObject(bmp)
        # 2 = PW_RENDERFULLCONTENT, needed for the Tk client area
        ctypes.windll.user32.PrintWindow(hwnd, sdc.GetSafeHdc(), 2)
        info = bmp.GetInfo()
        return Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bmp.GetBitmapBits(True),
                                "raw", "BGRX", 0, 1)
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        sdc.DeleteDC()
        mfc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hdc)


def offscreen_root() -> tk.Tk:
    root = tk.Tk()
    root.attributes("-alpha", 0.0)
    return root


def walk(ork: Path, out: Path, all_options: bool = False) -> list[Path]:
    """Shoot every page for one .ork; returns the files written."""
    out.mkdir(parents=True, exist_ok=True)
    root = offscreen_root()
    app = App(root, ork)
    root.geometry("1150x900+-20000+-20000")
    saved: list[Path] = []

    def shoot(name: str) -> None:
        p = out / f"{len(saved):02d}_{re.sub(r'[^A-Za-z0-9_.-]+', '_', name)}.png"
        grab(root).save(p)
        saved.append(p)

    try:
        shoot("overview")
        app.on_next()
        while app.page == "choice":
            d = app.pending.decision
            if all_options and not d.numeric:
                for c in d.choices:
                    app.choice_var.set(c.key)
                    app.update_preview()
                    shoot(f"{d.id}={c.key}")
            app.choice_var.set(d.recommended)
            app.update_preview()
            shoot(d.id)
            app.on_next()
        shoot("ready")
        app.show_compare()
        shoot("compare")
    finally:
        root.destroy()
    return saved


def main(argv: list[str] | None = None) -> int:
    """Command line: screenshot every wizard page of one .ork into the out folder."""
    ap = argparse.ArgumentParser(prog="or2ras.ui.app.shot", description=__doc__.splitlines()[0])
    ap.add_argument("ork")
    ap.add_argument("out")
    ap.add_argument("--all-options", action="store_true")
    a = ap.parse_args(argv)
    for p in walk(Path(a.ork), Path(a.out), a.all_options):
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
