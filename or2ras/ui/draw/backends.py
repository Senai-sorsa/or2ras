"""Draw a Scene's pixel primitives on a Tk canvas (the window) or a PIL image (tests and screenshots).

Tk is imported by the caller (the canvas is passed in); PIL is imported only inside to_image, so the converter and
the window never need Pillow.
"""

from __future__ import annotations

from .scene import Dot, Line, Poly, Scene, Text


def to_canvas(scene: Scene, canvas) -> None:
    """Clear canvas and draw scene to fit its current size."""
    canvas.delete("all")
    w, h = max(canvas.winfo_width(), 50), max(canvas.winfo_height(), 50)
    canvas.configure(background=scene.background)
    for p in scene.render(w, h):
        if isinstance(p, Line):
            canvas.create_line(*_flat(p.pts), fill=p.color, width=p.width, dash=p.dash or "")
        elif isinstance(p, Poly):
            canvas.create_polygon(*_flat(p.pts), outline=p.outline, fill=p.fill or "", width=p.width, dash=p.dash or "")
        elif isinstance(p, Text):
            font = ("TkDefaultFont", p.size, "bold") if p.bold else ("TkDefaultFont", p.size)
            canvas.create_text(p.x, p.y, text=p.text, fill=p.color, anchor=p.anchor, font=font)
        elif isinstance(p, Dot):
            canvas.create_rectangle(p.x - p.r, p.y - p.r, p.x + p.r, p.y + p.r, outline=p.outline, fill=p.fill or "")


def to_image(scene: Scene, w: int = 900, h: int = 300):
    """The scene as a PIL RGB image of w x h pixels."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (w, h), scene.background)
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default()
    for p in scene.render(w, h):
        if isinstance(p, Line):
            _line(d, p.pts, p.color, p.width, p.dash)
        elif isinstance(p, Poly):
            if p.fill:
                d.polygon(p.pts, fill=p.fill)
            _line(d, p.pts + p.pts[:1], p.outline, p.width, p.dash)
        elif isinstance(p, Text):
            x0, y0, x1, y1 = d.textbbox((0, 0), p.text, font=font)
            tw, th = x1 - x0, y1 - y0
            # Tk anchors -> top-left corner
            x = p.x - (tw / 2 if p.anchor in ("n", "s", "center") else tw if "e" in p.anchor else 0)
            y = p.y - (th / 2 if p.anchor in ("w", "e", "center") else th if "s" in p.anchor else 0)
            d.text((x, y), p.text, fill=p.color, font=font)
        elif isinstance(p, Dot):
            d.rectangle((p.x - p.r, p.y - p.r, p.x + p.r, p.y + p.r), outline=p.outline, fill=p.fill)
    return img


def _flat(pts):
    return [c for p in pts for c in p]


def _line(d, pts, color, width, dash) -> None:
    """PIL has no dashed lines: cut each segment into on / off pieces."""
    if dash is None:
        d.line(pts, fill=color, width=width)
        return
    on, off = dash
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        t = 0.0
        while t < length:
            t1 = min(t + on, length)
            a, b = t / length, t1 / length
            d.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a), (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)],
                   fill=color, width=width)
            t = t1 + off
