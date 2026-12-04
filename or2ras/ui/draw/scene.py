"""A drawing as plain data, so the same picture goes to a Tk canvas (the window) and a PIL image (tests, screenshots).

World primitives are in drawing units (inches here, x aft from the nose tip, y up from the centre line). `render`
fits them into a w x h pixel box (uniform scale, y flipped) and returns pixel primitives; a backend only has to draw
those four kinds: Line, Poly, Text, Dot. Nothing here imports tkinter or PIL.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


# ------------------------------------------------------------------ pixel primitives (what a backend draws)


@dataclass
class Line:
    pts: list[tuple[float, float]]
    color: str = "#000000"
    width: int = 1
    # (on, off) pixels, None = solid
    dash: tuple[int, int] | None = None


@dataclass
class Poly:
    pts: list[tuple[float, float]]
    outline: str = "#000000"
    fill: str | None = None
    width: int = 1
    dash: tuple[int, int] | None = None


@dataclass
class Text:
    x: float
    y: float
    text: str
    color: str = "#000000"
    # Tk anchor names: "nw", "n", "ne", "w", "center", "e", "sw", "s", "se"
    anchor: str = "nw"
    bold: bool = False
    size: int = 9


@dataclass
class Dot:
    """A filled or hollow square marker of fixed pixel size (rail guides, CG / CP markers)."""

    x: float
    y: float
    r: float
    outline: str = "#000000"
    fill: str | None = None


# ------------------------------------------------------------------ the scene


@dataclass
class Grid:
    """RAS-style dashed grid with inch labels along the top and the left edge."""

    step: float
    color: str = "#c8c8c8"
    label_color: str = "#000000"
    axis_color: str = "#808080"
    # label unit: suffix and units per inch (or2ras.ui2's unit drop-down; the drawing itself stays in inches)
    unit: str = '"'
    per_in: float = 1.0


@dataclass
class Scene:
    """World-space drawing plus screen-fixed text (title, notes)."""

    # world primitives: Line / Poly use world pts, Text / Dot use world x, y (Dot r stays in pixels)
    items: list = field(default_factory=list)
    # pixel-space text placed relative to the box after fitting: (Text, corner) with corner "nw" / "ne" / "sw" / "n"
    overlay: list[tuple[Text, str]] = field(default_factory=list)
    background: str = "#ffffff"
    grid: Grid | None = None
    # pixels kept free around the drawing (top, right, bottom, left)
    margin: tuple[int, int, int, int] = (30, 20, 30, 20)
    # world box that must be visible even if nothing is drawn there (xmin, ymin, xmax, ymax)
    extent: tuple[float, float, float, float] | None = None
    # world box shown instead of fitting every item (a zoomed cut-out); items outside it are clipped by the canvas
    view: tuple[float, float, float, float] | None = None

    def add(self, item) -> None:
        self.items.append(item)

    def note(self, text: str, corner: str = "nw", **kw) -> None:
        """Screen-fixed text in one corner of the box."""
        self.overlay.append((Text(0, 0, text, **kw), corner))

    # ---------------------------------------------------------- fitting

    def bounds(self) -> tuple[float, float, float, float]:
        """The scene's box (x0, y0, x1, y1): the fixed view if one is set, else everything drawn plus the extent."""
        if self.view:
            return self.view
        xs, ys = [], []
        for it in self.items:
            pts = it.pts if isinstance(it, (Line, Poly)) else [(it.x, it.y)]
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
        if self.extent:
            xs += [self.extent[0], self.extent[2]]
            ys += [self.extent[1], self.extent[3]]
        if not xs:
            return (0.0, -1.0, 1.0, 1.0)
        return (min(xs), min(ys), max(xs), max(ys))

    def transform(self, w: int, h: int):
        """(scale px per unit, world->pixel function, visible world box) for a w x h box."""
        x0, y0, x1, y1 = self.bounds()
        top, right, bottom, left = self.margin
        dx, dy = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
        # at least 1 px free: a canvas no bigger than its margins (a window shrunk to < 61 px) gave s = 1e-9,
        # a 1e11-wide view and a grid loop that never ends
        fw, fh = max(w - left - right, 1), max(h - top - bottom, 1)
        s = max(min(fw / dx, fh / dy), 1e-9)
        # centre the drawing in the free box
        cx = left + (fw - dx * s) / 2 - x0 * s
        cy = top + (fh - dy * s) / 2 + y1 * s

        def px(x: float, y: float) -> tuple[float, float]:
            return (cx + x * s, cy - y * s)

        visible = ((0 - cx) / s, (cy - h) / s, (w - cx) / s, cy / s)
        return s, px, visible

    def render(self, w: int, h: int) -> list:
        """Pixel primitives for a w x h box, back to front."""
        s, px, (vx0, vy0, vx1, vy1) = self.transform(w, h)
        out: list = []
        if self.grid is not None:
            out += _grid(self.grid, px, vx0, vy0, vx1, vy1, w, h)
        for it in self.items:
            if isinstance(it, Line):
                out.append(Line([px(*p) for p in it.pts], it.color, it.width, it.dash))
            elif isinstance(it, Poly):
                out.append(Poly([px(*p) for p in it.pts], it.outline, it.fill, it.width, it.dash))
            elif isinstance(it, Text):
                x, y = px(it.x, it.y)
                out.append(Text(x, y, it.text, it.color, it.anchor, it.bold, it.size))
            elif isinstance(it, Dot):
                x, y = px(it.x, it.y)
                out.append(Dot(x, y, it.r, it.outline, it.fill))
        used: dict[str, int] = {}
        for t, corner in self.overlay:
            x = {"nw": 6, "sw": 6, "n": w / 2, "ne": w - 6, "se": w - 6}[corner]
            top_side = corner in ("nw", "n", "ne")
            # several notes in one corner stack downwards (top) or upwards (bottom)
            n = used.get(corner, 0)
            used[corner] = n + 1
            y = (4 + n * (t.size + 7)) if top_side else (h - 4 - n * (t.size + 7))
            out.append(Text(x, y, t.text, t.color, corner, t.bold, t.size))
        return out


def nice_step(span: float, target: int = 12) -> float:
    """A grid step that splits span into about `target` parts; whole inches like RAS when the rocket is long enough."""
    raw = span / target
    if raw >= 1:
        return float(max(1, round(raw)))
    # short rockets: 0.5, 0.25, 0.1 ... inch steps
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _fmt_in(v: float, g: Grid | None = None) -> str:
    k, u = (g.per_in, g.unit) if g else (1.0, '"')
    return f'{round(v * k, 4):g}{u}'


def _grid(g: Grid, px, vx0, vy0, vx1, vy1, w, h) -> list:
    """Dashed grid lines on multiples of the step, labels along the top and left, a dashed centre line."""
    out: list = []
    st = g.step
    # first labelled column right of the tip (RAS starts its labels at one step)
    k0, k1 = math.ceil(vx0 / st), math.floor(vx1 / st)
    # label every n-th line when one step is narrower than a label ("1000mm" on a small preview); ~7 px a char
    wide = max((len(_fmt_in(k * st, g)) for k in range(k0, k1 + 1)), default=0) * 7 + 8
    every = max(1, math.ceil(wide / max(abs(px(st, 0)[0] - px(0, 0)[0]), 1e-9)))
    for k in range(k0, k1 + 1):
        x, _ = px(k * st, 0)
        out.append(Line([(x, 16), (x, h)], g.color, 1, (3, 3)))
        label = _fmt_in(k * st, g)
        # a label cut in half at the right edge reads as a wrong number ("84" as "8")
        if k > 0 and k % every == 0 and x + len(label) * 3.5 <= w:
            out.append(Text(x, 2, label, g.label_color, "n", True, 8))
    j0, j1 = math.ceil(vy0 / st), math.floor(vy1 / st)
    # and every m-th row when one step is shorter than a label (~14 px high: a small option picture)
    tall = max(1, math.ceil(14 / max(abs(px(0, st)[1] - px(0, 0)[1]), 1e-9)))
    for j in range(j0, j1 + 1):
        _, y = px(0, j * st)
        if y < 16:
            continue
        out.append(Line([(0, y), (w, y)], g.color, 1, (3, 3)))
        # signed like RAS (guide Figs. 20, 110: -5", -10" below the centre line); 0 rather than -0;
        # none cut in half at the bottom edge (~7 px is half a bold 8 label's height)
        if j % tall == 0 and y + 7 <= h:
            out.append(Text(2, y, _fmt_in(j * st + 0.0, g), g.label_color, "w", True, 8))
    # centre line (RAS: dashed, darker)
    _, y = px(0, 0)
    out.append(Line([(0, y), (w, y)], g.axis_color, 1, (6, 4)))
    return out
