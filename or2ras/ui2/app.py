"""App2 = the version 1 wizard (or2ras.ui.app.wizard.App) plus the extras listed in or2ras/ui2/__init__.py.

Each extra is a small override or a few lines below, marked "# extra N", so taking one out is deleting that block.
Version 1 only grew pass-through hooks for this (App.drawing / App.field_rows / App.unit, Grid.unit / Grid.per_in);
with them left at their defaults it draws and converts exactly as before.
"""

from __future__ import annotations

import dataclasses
import math
import os
import re
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from ..cdx1 import fmt
from ..ui.app.wizard import App, drawing, field_rows
from ..ui.draw.backends import to_image
from ..ui.orview import or_scene
from ..ui.orview.side import FIN_TAGS
from ..ui.rasview import ras_scene
from ..ui.rasview.rocket import _booster_cyl_end

M_TO_IN = 1 / 0.0254  # OpenRocket lengths are in metres, RASAero II's in inches

# extra 1: display units, units per inch (exact: 1 in = 25.4 mm)
UNITS = {"in": 1.0, "ft": 1 / 12, "mm": 25.4, "cm": 2.54, "m": 0.0254}


def num(x: float, sig: int) -> str:
    """x to sig significant figures as people read lengths: '2050', not '2.05e+03' (a 2 m rocket in mm)."""
    s = f"{x:.{sig}g}"
    return fmt(float(s)) if "e" in s else s  # the rounded value, written without the exponent


def round_up(x: float) -> float:
    """Smallest 1, 2, 2.5 or 5 x 10^n that is >= x (grid steps like 50 mm or 0.25 m, never 177.8 mm)."""
    mag = 10 ** math.floor(math.log10(x))
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if x <= m * mag * (1 + 1e-9))


_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:e-?\d+)?")


def convert_rows(rows: list[tuple[str, str]], unit: str, k: float) -> list[tuple[str, str]]:
    """Field rows in another unit: '(in)' fields, the rail guide / lug sizes and the shoe area (k squared).
    Rows without a length (counts, names, On/Off) are left alone. k = 1 returns the rows unchanged."""
    if k == 1.0:
        return rows

    def scale(text: str, kk: float) -> str:
        return _NUM.sub(lambda m: num(float(m.group()) * kk, 4), text)

    out = []
    for key, val in rows:
        if "(in)" in key:
            key, val = key.replace("(in)", f"({unit})"), scale(val, k)
        elif key in ("Rail Guide", "Launch Lug"):
            key, val = f"{key} ({unit})", scale(val, k)
        elif val.endswith("sq in"):
            val = scale(val.removesuffix("sq in"), k * k) + f"sq {unit}"
        out.append((key, val))
    return out


def rocket_dims(rocket, design) -> list[tuple[str, str, str]]:
    """(what, OpenRocket, RASAero II) in inches for the compare page; numbers, so the unit is applied later."""
    body = [c for st in rocket.stages for c in st.body]
    fins = sum(1 for st in rocket.stages for c in st.body for ch in c.children if ch.tag in FIN_TAGS)
    parts = design.parts
    d_up, ras_len = 0.0, 0.0
    for p in parts:  # aft end as ras_scene draws it (a booster adds its shoulder and boattail)
        aft = (_booster_cyl_end(p, d_up) + p.boattail_length) if p.kind == "Booster" else p.location + p.length
        ras_len = max(ras_len, aft)
        if p.kind != "FinCan":
            d_up = p.aft_diameter
    return [
        ("Length", max((c.aft_x for c in body), default=0.0) * M_TO_IN, ras_len),
        ("Max body diameter", max((2 * max(c.fore_r, c.aft_r) for c in body), default=0.0) * M_TO_IN,
         max((p.diameter for p in parts), default=0.0)),
        ("Fin sets", fins, sum(1 for p in parts if p.fin is not None)),
        ("Stages", len(rocket.stages), 1 + sum(1 for p in parts if p.kind == "Booster")),
    ]


class App2(App):
    def __init__(self, root: tk.Tk, path: str | Path | None = None):
        self.unit = ("in", 1.0)  # per window, not the class default
        self.saved_path: Path | None = None
        super().__init__(root, path)
        root.title(root.title() + "  (v2)")
        # extra 1: the units drop-down, top right
        top = root.winfo_children()[0]  # the Open .ork row
        self.unit_var = tk.StringVar(value="in")
        box = ttk.Combobox(top, textvariable=self.unit_var, values=list(UNITS), width=5, state="readonly")
        box.pack(side="right")
        ttk.Label(top, text="Units:").pack(side="right", padx=(0, 4))
        box.bind("<<ComboboxSelected>>", lambda _e: self.set_unit(self.unit_var.get()))
        # extra 3: keyboard shortcuts (Alt+arrows: Enter is taken by the number box)
        root.bind("<Alt-Right>", lambda _e: self.next_btn.instate(["!disabled"]) and self.on_next())
        root.bind("<Alt-Left>", lambda _e: self.back_btn.instate(["!disabled"]) and self.on_back())
        root.bind("<Control-o>", lambda _e: self.open_dialog())
        root.bind("<Control-s>", lambda _e: self.page == "compare" and self.save())

    # ------------------------------------------------------------------ extra 1: units

    def set_unit(self, name: str) -> None:
        """Switch the display unit and redraw the page (the answer being picked is kept)."""
        if self.page == "choice":
            key = self._chosen_key()  # read in the old unit, before it changes
            if key is not None:
                self.prefill[self.pending.decision.id] = key
        self.unit = (name, UNITS[name])
        self.unit_var.set(name)
        page = self.page
        if page == "overview":
            self.show_overview()
        elif page == "choice":
            self.show_choice(self.pending)
        elif page == "ready":
            self.show_ready()
        elif page == "compare":
            self.show_compare()

    def drawing(self, parent, scene_fn, height: int, width: int = 0) -> tk.Canvas:
        return drawing(parent, lambda: self._unit_scene(scene_fn()), height, width)

    def _unit_scene(self, sc):
        """Grid labels in the display unit, on round steps of that unit (the drawing itself stays in inches)."""
        u, k = self.unit
        if k == 1.0:
            return sc
        # notes such as OpenRocket's "Length 80.8 in, max. diameter 4 in"
        sc.overlay = [(dataclasses.replace(t, text=re.sub(r"(-?\d+(?:\.\d+)?) in\b",
                                                          lambda m: f"{num(float(m.group(1)) * k, 3)} {u}", t.text)), c)
                      for t, c in sc.overlay]
        if sc.grid is None:
            return sc
        step = round_up(sc.grid.step * k) / k  # the next round number of the new unit
        sc.grid = dataclasses.replace(sc.grid, step=step, unit=u, per_in=k)
        return sc

    def field_rows(self, parent, rows, changed=frozenset()):
        u, k = self.unit
        conv = convert_rows(rows, u, k)
        # the '*' marks follow the renamed keys
        names = {a: b for (a, _), (b, _) in zip(rows, conv)}
        return field_rows(parent, conv, {names.get(c, c) for c in changed})

    # ------------------------------------------------------------------ extra 2: progress

    def update_preview(self) -> None:
        """Version 1's preview, plus "Choice n of about m" in the status line."""
        super().update_preview()
        d = self.pending.decision
        rec = self.previews.get(d.recommended)
        if rec is None or isinstance(rec, str) or not self.status.get().startswith("Choice"):
            return
        # questions the conversion asks if the rest are answered as recommended (later answers can change it)
        total = sum(1 for x in rec.decisions if x.asked or x.numeric)
        n = self.session.asked() + 1
        self.status.set(f"Choice {n} of about {max(total, n)}")

    # ------------------------------------------------------------------ extras 4-6: compare page

    def show_compare(self) -> None:
        """Version 1's compare page, plus a table of sizes (OpenRocket vs RASAero II) above the save row."""
        super().show_compare()
        u, k = self.unit
        row = self.body.winfo_children()[-1]  # v1's saved-message row: the sizes go above it
        box = ttk.LabelFrame(self.body, text=f"Sizes ({u})", padding=4)
        box.pack(fill="x", pady=(6, 0), before=row)
        rows = rocket_dims(self.session.rocket, self.final.design)
        # one column per size, so the page still fits a 900 px window
        for r, head in enumerate(("", "OpenRocket", "RASAero II")):
            ttk.Label(box, text=head).grid(row=r, column=0, sticky="w", padx=(0, 16))
        for c, (what, a, b) in enumerate(rows, start=1):
            fmt = (lambda v: f"{v * k:.4g}") if isinstance(a, float) else str
            for r, v in enumerate((what, fmt(a), fmt(b))):
                ttk.Label(box, text=v).grid(row=r, column=c, sticky="w", padx=(0, 24))
        saved = row.winfo_children()[-1]  # the "wrote ..." message stays last in the row
        ttk.Button(row, text="Save picture...", command=self.save_picture).pack(side="left", padx=(4, 0), before=saved)
        self.folder_btn = ttk.Button(row, text="Open folder", command=self.open_folder)
        self.folder_btn.pack(side="left", padx=4, before=saved)
        self.folder_btn.state(["!disabled"] if self.saved_path else ["disabled"])

    def save(self, out: str | Path | None = None) -> None:
        super().save(out)
        if self.saved_var.get().startswith("wrote"):
            # the path save() wrote, not one parsed back out of the message (a folder may contain " and " or " (")
            self.saved_path = self.saved_out
            self.folder_btn.state(["!disabled"])

    def picture(self, w: int = 1400):
        """OpenRocket view above the RASAero II view, one PIL image."""
        from PIL import Image

        a = to_image(self._unit_scene(or_scene(self.session.rocket)), w, 300)
        b = to_image(self._unit_scene(ras_scene(self.final.design)), w, 300)
        img = Image.new("RGB", (w, 600), "white")
        img.paste(a, (0, 0))
        img.paste(b, (0, 300))
        return img

    def save_picture(self, out: str | Path | None = None) -> None:
        """Save the compare drawings as a PNG (asks for the name when none is given)."""
        src = self.session.path
        if out is None:
            out = filedialog.asksaveasfilename(
                title="Save picture", defaultextension=".png", initialdir=str(src.parent),
                initialfile=src.stem + "_compare.png", filetypes=[("PNG image", "*.png")])
            if not out:
                return
        try:
            self.picture().save(out)
        except (OSError, ValueError) as e:  # ValueError: a name PIL has no format for (x.foo, or no extension)
            self.saved_var.set(f"Could not write the picture: {e}")
            return
        self.saved_var.set(f"picture saved: {out}")

    def open_folder(self) -> None:
        if not self.saved_path:
            return
        folder = str(Path(self.saved_path).resolve().parent)
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606  (opens Explorer on the folder the user just saved to)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder])
