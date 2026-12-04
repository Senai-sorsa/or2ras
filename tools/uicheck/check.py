"""Screenshot and check every page of the window (version 2), off screen: every .ork, every choice, every option.

    .venv/Scripts/python -B -m tools.uicheck.check [rocket.ork ...] [--out logs/ui_checks/DATE]

With no .ork given it takes the test examples, notch.ork and rt_aeropac.ork. Each page is saved as a PNG and its
visible text is checked (findings in report.md next to the PNGs):
    long      a title, option, note or warning longer than one line (LONG characters)
    jargon    words a user without aero background will not know (JARGON)
    key       the custom-value box shows an internal key ("fincan") instead of a number
    same      two option pictures show the same rocket
    boxes     the compare page's warning boxes do not match the conversion's issues
Then look at the PNGs: the checks cannot see a wrong drawing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LONG = 110  # about one line of the panel / box
SMALL_PX = 8  # an outline change narrower than this is not seen
JARGON = ("CNa", "Ackeret", "Busemann", " ks ", "probe", "(#", "(G", "CDX1 unit", "lift slope", "Re_x")


def texts(w) -> list[str]:
    """Every visible text under widget w (labels, radio buttons, frame titles)."""
    out = []
    for c in w.winfo_children():
        try:
            t = c.cget("text")
        except tk.TclError:
            t = ""
        if t and c.winfo_ismapped():
            out.append(str(t))
        out += texts(c)
    return out


def check_texts(page: str, ts: list[str], found: list[tuple[str, str, str]]) -> None:
    for t in ts:
        line = " ".join(t.split())
        if len(line) > LONG:
            found.append((page, "long", f"{len(line)} chars: {line}"))
        for j in JARGON:
            if j in line:
                found.append((page, "jargon", f"'{j.strip()}' in: {line[:120]}"))


def walk(ork: Path, out: Path) -> list[tuple[str, str, str]]:
    """Shoot and check every page of one .ork; returns (page, kind, text) findings."""
    from or2ras.ui.app.shot import grab, offscreen_root
    from or2ras.ui.app.wizard import changed_parts
    from or2ras.ui.rasview import diff_box, ras_scene, zoom
    from or2ras.ui2.app import App2

    out.mkdir(parents=True, exist_ok=True)
    root = offscreen_root()
    app = App2(root, ork)
    root.geometry("1150x900+-20000+-20000")
    found: list[tuple[str, str, str]] = []
    n = [0]

    def shoot(name: str) -> str:
        page = f"{n[0]:02d}_{re.sub(r'[^A-Za-z0-9_.=-]+', '_', name)}"[:90]
        n[0] += 1
        root.update()
        grab(root).save(out / f"{page}.png")
        check_texts(page, texts(app.body), found)
        return page

    try:
        shoot("overview")
        app.on_next()
        seen = 0
        while app.page == "choice" and seen < 40:
            seen += 1
            d = app.pending.decision
            keys = [d.recommended] if d.numeric else [c.key for c in d.choices]
            for k in keys:
                app.choice_var.set(k)
                app.update_preview()
                page = shoot(f"{d.id}={k}")
                cv = getattr(app, "custom_var", None)
                if d.custom and cv is not None and cv.get() and not re.match(r"^-?[\d.]", cv.get()):
                    found.append((page, "key", f"custom box shows '{cv.get()}'"))
                res = [r for r in map(app._preview, keys) if not isinstance(r, str)]
                # the app's own test of what differs (every field, the source label excepted)
                parts = [r.design.parts for r in res]
                same = any(not changed_parts(a, [b]) and not changed_parts(b, [a])
                           for i, a in enumerate(parts) for b in parts[i + 1:])
                if app.options_box.winfo_ismapped() and same:
                    found.append((page, "same", "two options draw the same rocket"))
                # intuitive, not only numbers (user 12-04): is the outline change big enough to see on screen?
                if len(res) > 1 and not same:
                    px = seen_px(app, res, diff_box, ras_scene, zoom)
                    if px is not None and px < SMALL_PX:
                        found.append((page, "tiny", f"what the options change is {px:.0f} px in the preview"))
            app.choice_var.set(d.recommended)
            app.update_preview()
            app.on_next()
        shoot("ready")
        app.on_next()  # ready -> compare
        page = shoot("compare")
        if len(app.issue_boxes) != len(app.final.issues.issues):
            found.append((page, "boxes", f"{len(app.issue_boxes)} boxes for {len(app.final.issues.issues)} issues"))
    finally:
        root.destroy()
    return found


def seen_px(app, res, diff_box, ras_scene, zoom) -> float | None:
    """Pixels across the region where the options' outlines differ, at the main preview's scale and zoom."""
    scenes = [ras_scene(r.design) for r in res]
    box = diff_box(scenes)
    canvases = [w for f in app.preview_box.winfo_children() for w in [f, *f.winfo_children()]
                if w.winfo_class() == "Canvas"]
    if not box or not canvases:
        return None
    sc = scenes[0]
    near = app._close_box(scenes)
    if near:
        zoom(sc, near, pad=0.15)
    cv = canvases[0]
    s = sc.transform(cv.winfo_width(), cv.winfo_height())[0]
    return max(box[2] - box[0], box[3] - box[1]) * s


def default_orks() -> list[Path]:
    ex = sorted((ROOT / "tests" / "fixtures" / "or_examples").glob("*.ork"))
    return ex + [p for p in (ROOT / "notch.ork", ROOT / "rt_aeropac.ork") if p.exists()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tools.uicheck.check", description=__doc__.splitlines()[0])
    ap.add_argument("ork", nargs="*", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "logs" / "ui_checks" / dt.date.today().isoformat())
    a = ap.parse_args(argv)
    lines = ["# Window check", ""]
    total = 0
    for ork in a.ork or default_orks():
        try:
            found = walk(ork, a.out / ork.stem)
        except Exception as e:  # one bad rocket must not stop the rest
            found = [("-", "crash", f"{type(e).__name__}: {e}")]
        total += len(found)
        lines += [f"## {ork.name}: {len(found)} findings", ""] + [f"- `{p}` **{k}** {t}" for p, k, t in found] + [""]
        print(f"{ork.name}: {len(found)} findings", flush=True)
    (a.out).mkdir(parents=True, exist_ok=True)
    (a.out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"{total} findings; report: {a.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
