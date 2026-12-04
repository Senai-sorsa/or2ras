"""Check or2ras's OpenRocket side view (or2ras.ui.orview.or_scene) against OpenRocket's own RocketFigure.

For each .ork: ORFigure.java draws OpenRocket's side view into a PNG and reports its transform (px per metre and
the nose-tip origin); our scene is then drawn onto the same pixel grid with that transform, so the two can be
compared pixel for pixel without any fitting.

    ours_hit = share of our drawn pixels within TOL px of an OpenRocket pixel (do we draw anything OR does not?)
    or_hit   = share of OpenRocket's drawn pixels within TOL px of ours        (does OR draw anything we do not?)

or_hit is expected below 1: OpenRocket also draws the parachute / shock-cord symbols inside the recovery
outlines and the screw dome of rail buttons; or2ras leaves those out on purpose
(orview/side.py 'shortcut'). ours_hit near 1 means every line we draw is where OpenRocket draws one.

Writes <out>/<name>_or.png and <name>_overlay.png (OpenRocket light grey, ours red, both black where they agree).
Usage: PYTHONPATH=. .venv/Scripts/python tools/orfigure/compare.py OUT_DIR [file.ork ...]   (default: the examples)
Needs OpenRocket 24.12 or 26.11 (paths as tools/verify/oracles.py) and ORFigure.class in its build_dir (javac it).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from or2ras.issues import IssueLog
from or2ras.ork import load
from or2ras.ui.draw.scene import Poly
from or2ras.ui.orview import or_scene
from tools.verify.oracles import JAVA, OR_JAR, build_dir

BUILD = build_dir("orfigure")  # the build for the installed OpenRocket release
IN = 0.0254
TOL = 2  # px; OpenRocket's antialiased strokes and our 1 px lines can sit a pixel apart


def or_figure(ork: Path, png: Path, w: int = 1600, h: int = 500) -> dict:
    cmd = [str(JAVA), "-Xmx512m", "-cp", f"{OR_JAR}{os.pathsep}{BUILD}", "ORFigure", str(ork), str(png), str(w), str(h)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise RuntimeError(f"ORFigure failed on {ork.name}: {r.stderr[-800:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def ours_on(t: dict, ork: Path) -> Image.Image:
    """Our scene's world items drawn with OpenRocket's transform (inches -> metres -> px)."""
    sc = or_scene(load(ork, IssueLog(echo=False)))
    img = Image.new("L", (t["w"], t["h"]), 255)
    d = ImageDraw.Draw(img)
    k = IN * t["scale"]
    for it in sc.items:
        if isinstance(it, Poly):
            pts = [(t["ox"] + x * k, t["oy"] - y * k) for x, y in it.pts]
            if it.fill:  # the motors: OpenRocket fills them too, and its fill counts as ink
                d.polygon(pts, fill=0)
            d.line(pts + pts[:1], fill=0, width=1)
    return img


def compare(ork: Path, out: Path) -> tuple[float, float]:
    """Overlay our drawing on OpenRocket's figure; the share of our ink near OpenRocket's and of theirs near ours."""
    png = out / f"{ork.stem}_or.png"
    t = or_figure(ork, png)
    a = np.asarray(Image.open(png).convert("L")) < 200  # OpenRocket ink (light anti-alias fringes ignored)
    ours_img = ours_on(t, ork)
    b = np.asarray(ours_img) < 128
    grow = ImageFilter.MaxFilter(2 * TOL + 1)
    a_near = np.asarray(Image.fromarray(a.astype(np.uint8) * 255).filter(grow)) > 0
    b_near = np.asarray(Image.fromarray(b.astype(np.uint8) * 255).filter(grow)) > 0
    ours_hit = (b & a_near).sum() / max(b.sum(), 1)
    or_hit = (a & b_near).sum() / max(a.sum(), 1)
    # overlay: OpenRocket light grey, ours red, both black
    rgb = np.full(a.shape + (3,), 255, np.uint8)
    rgb[a] = (190, 190, 190)
    rgb[b] = (230, 0, 0)
    rgb[a & b] = (0, 0, 0)
    Image.fromarray(rgb).save(out / f"{ork.stem}_overlay.png")
    return float(ours_hit), float(or_hit)


def main(argv: list[str]) -> int:
    """Compare the given .ork files (or every example) and write the overlays into the folder argv[0]."""
    out = Path(argv[0])
    out.mkdir(parents=True, exist_ok=True)
    if len(argv) > 1:
        files = [Path(p) for p in argv[1:]]
    else:
        from tests.conftest import EXAMPLES
        files = list(EXAMPLES)
    worst = 1.0
    for f in files:
        try:
            ours_hit, or_hit = compare(f, out)
        except Exception as e:  # one bad file must not hide the rest
            print(f"{f.stem:45s} FAILED {e}")
            worst = 0.0
            continue
        worst = min(worst, ours_hit)
        print(f"{f.stem:45s} ours_hit {ours_hit:6.1%}   or_hit {or_hit:6.1%}")
    print(f"worst ours_hit {worst:.1%}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
