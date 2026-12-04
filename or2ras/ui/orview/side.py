"""OpenRocket's side view of a parsed .ork, as a Scene (inches, x aft from the nose tip, y up).

It copies what OpenRocket's "Side view" figure shows: closed outlines (top profile and its mirror), fins turned
about the axis and seen side on (each fin's span shrinks by cos of its angle), launch lugs and rail buttons at
their angle, internal parts, recovery gear and mass objects inside, and pods beside the body. Colours are
OpenRocket's figure colours. Drawn from the parsed OrkRocket only; nothing here converts anything.

Motors are those of OpenRocket's default flight configuration, the one its window opens with.
shortcut: no CG / CP markers, fin cant or parachute / shock-cord icons; add them if the side view is used for
checking those.
"""

from __future__ import annotations

import math

from ...issues import IssueLog
from ... import ork, nose
from ...ork import Comp, OrkRocket
from ..draw.scene import Poly, Scene

IN = 0.0254  # metres per inch

# OpenRocket figure colours (RocketFigure): body, fins, lugs / buttons, internal, mass, recovery
BODY = "#0000f0"
FINS = "#0000c8"
LUG = "#0000b4"
INTERNAL = "#aa0064"
MASS = "#000000"
RECOVERY = "#ff0000"
MOTOR_FILL = "#9b9b9b"  # sampled from OpenRocket 24.12's own side view (its theme's motor colours)
MOTOR_LINE = "#2a2a2a"

FIN_TAGS = ("trapezoidfinset", "ellipticalfinset", "freeformfinset")
INTERNAL_TAGS = ("innertube", "tubecoupler", "centeringring", "bulkhead", "engineblock")
RECOVERY_TAGS = ("parachute", "streamer", "shockcord")
BODY_TAGS = ("nosecone", "transition", "bodytube")


def or_scene(rocket: OrkRocket, highlight: str = "", comps=()) -> Scene:
    """The whole rocket, every stage nose to tail, with pods. Components named `highlight`, and the Comps in
    `comps` (a stage or a base has no single name), get thick lines."""
    sc = Scene(background="#ffffff", margin=(44, 16, 16, 16))
    body = [c for st in rocket.stages for c in st.body]
    _names.clear()  # in case an earlier call stopped half way
    _draw_body(sc, body, 0.0, rocket.default_config_id)
    ids = {id(c) for c in comps}
    if highlight or ids:
        for it, owner in zip(sc.items, _names):
            if (highlight and getattr(owner, "name", owner) == highlight) or id(owner) in ids:
                it.width = 2
    _names.clear()
    length = max((st.aft_x for st in rocket.stages), default=0.0) / IN
    dia = 2 * max((max(c.fore_r, c.aft_r) for c in body), default=0.0) / IN
    sc.note(rocket.name, "nw", bold=True)
    sc.note(f"Length {length:.3g} in, max. diameter {dia:.3g} in", "nw")
    return sc


# ------------------------------------------------------------------ body parts


def radius_at(c: Comp, x: float) -> float:
    """Outer radius [m] of a body component at absolute x [m] (fins and lugs sit on this)."""
    L = c.length
    t = min(max(x - c.x, 0.0), L)
    if c.tag == "nosecone":
        shape, p = _shape(c, "ogive")
        R = max(c.fore_r, c.aft_r)
        # a flipped nose has its base forward
        d = (L - t) if c.fore_r > c.aft_r else t
        return nose.profile(shape, p, L, R, d)
    if c.tag == "transition":
        shape, p = _shape(c, "conical")
        clipped = c.text("shapeclipped", "true").lower() != "false"
        return nose.transition_radii(shape, p, L, c.fore_r, c.aft_r, clipped, [t])[0]
    return c.fore_r


def _shape(c: Comp, default: str) -> tuple[str, float]:
    # OpenRocket's defaults when the parameter is left out: ogive 1, power / parabolic 0.5, else 0
    shape = (c.text("shape") or default).lower()
    p_default = 1.0 if shape == "ogive" else 0.5 if shape in ("power", "parabolic") else 0.0
    return shape, float(c.num("shapeparameter", p_default))


def _outline(c: Comp, dy: float, n: int = 48) -> list[tuple[float, float]]:
    """Closed outline (inches): top edge fore to aft, then the bottom edge back."""
    if c.tag == "bodytube" or c.length <= 0:
        xs = [c.x, c.aft_x]
    else:
        xs = [c.x + c.length * i / n for i in range(n + 1)]
    top = [(x / IN, (dy + radius_at(c, x)) / IN) for x in xs]
    bot = [(x / IN, (dy - radius_at(c, x)) / IN) for x in reversed(xs)]
    return top + bot


# the Comp (or, for a pod, its label) that drew each item so far, in step with Scene.items (for or_scene's
# highlight: by name, or by the Comp itself since names repeat across stages)
_names: list = []


def _tag(sc: Scene, owner) -> None:
    _names.extend([owner] * (len(sc.items) - len(_names)))


def _draw_body(sc: Scene, body: list[Comp], dy: float, cfg: str) -> None:
    """Body outlines, then every child, then pods hanging off any of them. dy = centre-line offset [m];
    cfg = flight configuration whose motors are drawn."""
    for c in body:
        if c.length > 0 and max(c.fore_r, c.aft_r) > 0:
            sc.add(Poly(_outline(c, dy), BODY))
        _shoulders(sc, c, dy)
        _tag(sc, c)
    # motors before the internal parts: OpenRocket's motor fill is see-through, ours is opaque, so the mount
    # and its rings are drawn over it to stay visible
    for c in body:
        for d, ddy in _placed(c, dy):  # a body tube can be a motor mount too
            _motor(sc, d, ddy, cfg)
            _tag(sc, d)
    outer: dict[int, float] = {}  # resolved outer radius [m] of each internal part, by id(Comp), for its children
    for c in body:
        for ch in c.children:
            for d, ddy in _placed(ch, dy):
                _draw_child(sc, d, c, ddy, outer)
                _tag(sc, d)
    for c in body:
        _pods(sc, c, dy, cfg)


# OpenRocket's ClusterConfiguration point tables (x, y) in units of the cluster separation, printed from
# OpenRocket 24.12 itself (ClusterConfiguration.CONFIGURATIONS / getPoints), so they match it exactly
CLUSTERS = {
    "single": ((0.0, 0.0),),
    "double": ((-0.5, 0.0), (0.5, 0.0)),
    "3-row": ((-1.0, 0.0), (0.0, 0.0), (1.0, 0.0)),
    "4-row": ((-1.5, 0.0), (-0.5, 0.0), (0.5, 0.0), (1.5, 0.0)),
    "3-ring": ((-0.5, -0.2886751345948129), (0.5, -0.2886751345948129), (0.0, 0.5773502691896258)),
    "4-ring": ((-0.5, 0.5), (0.5, 0.5), (0.5, -0.5), (-0.5, -0.5)),
    "5-ring": ((0.0, 0.8506508083520399), (0.8090169943749473, 0.2628655560595668),
               (0.5000000000000001, -0.6881909602355867), (-0.4999999999999999, -0.6881909602355868),
               (-0.8090169943749475, 0.26286555605956663)),
    "6-ring": ((0.0, 1.0), (0.8660254037844386, 0.5), (0.8660254037844386, -0.5), (0.0, -1.0),
               (-0.8660254037844386, -0.5), (-0.8660254037844386, 0.5)),
    "3-star": ((0.0, 0.0), (0.0, 1.0), (0.8660254037844386, -0.5), (-0.8660254037844386, -0.5)),
    "4-star": ((0.0, 0.0), (-0.7071067811865475, 0.7071067811865475), (0.7071067811865475, 0.7071067811865475),
               (0.7071067811865475, -0.7071067811865475), (-0.7071067811865475, -0.7071067811865475)),
    "5-star": ((0.0, 0.0), (0.0, 1.0), (0.9510565162951535, 0.30901699437494745),
               (0.5877852522924732, -0.8090169943749473), (-0.587785252292473, -0.8090169943749476),
               (-0.9510565162951536, 0.30901699437494723)),
    "6-star": ((0.0, 0.0), (0.0, 1.0), (0.8660254037844386, 0.5), (0.8660254037844386, -0.5), (0.0, -1.0),
               (-0.8660254037844386, -0.5), (-0.8660254037844386, 0.5)),
    "9-grid": ((-1.4, 1.4), (0.0, 1.4), (1.4, 1.4), (-1.4, 0.0), (0.0, 0.0), (1.4, 0.0), (-1.4, -1.4),
               (0.0, -1.4), (1.4, -1.4)),
    "9-star": ((0.0, 0.0), (1.4, 0.0), (0.9899494936611664, -0.9899494936611664), (0.0, -1.4),
               (-0.9899494936611664, -0.9899494936611664), (-1.4, 0.0), (-0.9899494936611664, 0.9899494936611664),
               (0.0, 1.4), (0.9899494936611664, 0.9899494936611664)),
}


def _cluster_dy(c: Comp) -> list[float]:
    """Side-view centre-line offsets [m] of each copy of c. Only an inner tube is a cluster; OpenRocket's
    InnerTube.getClusterPoints: the table point turned by (cluster rotation - radial direction), times the
    separation 2 * outer radius * cluster scale, plus the tube's own radial position; the side view shows y."""
    if c.tag != "innertube":
        return [0.0]
    pts = CLUSTERS.get((c.el.findtext("clusterconfiguration") or "single").strip(), CLUSTERS["single"])
    sep = 2 * (ork._radius(c.el, "outerradius") or 0.0) * (c.num("clusterscale", 1.0) or 1.0)
    rot = _angle(c, "clusterrotation") - _angle(c, "radialdirection")
    base = (c.num("radialposition", 0.0) or 0.0) * math.cos(_angle(c, "radialdirection"))
    return [base + sep * (x * math.cos(rot) + y * math.sin(rot)) for x, y in pts]


def _placed(c: Comp, dy: float):
    """c and everything under it (depth first, parents first) with each one's centre-line offset: a clustered
    inner tube and its contents (engine block, motor) are drawn once per tube, like OpenRocket."""
    for off in _cluster_dy(c):
        yield c, dy + off
        for ch in c.children:
            yield from _placed(ch, dy + off)


def _shoulders(sc: Scene, c: Comp, dy: float) -> None:
    """Nose / transition shoulders, drawn as plain rectangles in the body colour like OpenRocket."""
    if c.tag not in ("nosecone", "transition"):
        return
    for end in ("fore", "aft"):
        sl = c.num(f"{end}shoulderlength", 0.0) or 0.0
        sr = ork._radius(c.el, f"{end}shoulderradius") or 0.0
        if sl <= 0 or sr <= 0:
            continue
        x0 = c.x - sl if end == "fore" else c.aft_x
        _rect(sc, x0, x0 + sl, dy - sr, dy + sr, BODY)


# ------------------------------------------------------------------ children


def _rect(sc: Scene, x0, x1, y0, y1, color, dash=None) -> None:
    """Rectangle given in metres."""
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    sc.add(Poly([(x / IN, y / IN) for x, y in pts], color, dash=dash))


def _angle(c: Comp, *tags: str) -> float:
    """First angle tag present, degrees -> radians (0 = straight up in the side view)."""
    for t in tags:
        v = c.num(t)
        if v is not None:
            return math.radians(v)
    return 0.0


def _round_rect(sc: Scene, x0, x1, y0, y1, color, dash=None) -> None:
    """OpenRocket's mass-object outline (ParachuteShapes etc.): RoundRectangle2D whose corner arc is
    0.7 * min(length, diameter) wide, i.e. corner radius 0.35 * that. Given in metres; arcs as 6 segments."""
    a = 0.35 * min(x1 - x0, y1 - y0)
    if a <= 0:
        _rect(sc, x0, x1, y0, y1, color, dash)
        return
    pts = []
    # corner centres in drawing order (counter-clockwise from the bottom-right), each sweeping 90 degrees
    for cx, cy, start in ((x1 - a, y0 + a, -90), (x1 - a, y1 - a, 0), (x0 + a, y1 - a, 90), (x0 + a, y0 + a, 180)):
        for i in range(7):
            ang = math.radians(start + 15 * i)
            pts.append((cx + a * math.cos(ang), cy + a * math.sin(ang)))
    sc.add(Poly([(x / IN, y / IN) for x, y in pts], color, dash=dash))


def _thickness(c: Comp) -> float:
    return c.num("thickness", 0.0) or 0.0


def _inner_at(p: Comp | None, x: float, outer: dict[int, float]) -> float | None:
    """OpenRocket's RadialParent.getInnerRadius(x) of parent p [m]; None when p is not a RadialParent
    (only body parts, inner tubes and couplers are)."""
    if p is None:
        return None
    if p.tag in BODY_TAGS:
        if p.text("filled").lower() == "true":
            return 0.0
        return max(radius_at(p, x) - _thickness(p), 0.0)
    if p.tag in ("innertube", "tubecoupler"):
        return max(outer.get(id(p), 0.0) - _thickness(p), 0.0)
    return None


def _max_parent_r(p: Comp | None, outer: dict[int, float]) -> float:
    """OpenRocket's MassObject.getMaxParentRadius: the room an 'auto' parachute / mass fills (0 = no answer)."""
    if p is None:
        return 0.0
    if p.tag in ("nosecone", "transition"):
        return max(p.fore_r, p.aft_r)  # outer radius here, as OpenRocket does
    if p.tag == "bodytube":
        return 0.0 if p.text("filled").lower() == "true" else max(p.fore_r - _thickness(p), 0.0)
    if p.tag in ("innertube", "tubecoupler", "engineblock"):
        return max(outer.get(id(p), 0.0) - _thickness(p), 0.0)
    if p.tag in ("centeringring", "bulkhead"):
        return ork._radius(p.el, "innerradius") or 0.0
    return 0.0


def _draw_child(sc: Scene, c: Comp, host: Comp, dy: float, outer: dict[int, float]) -> None:
    """One child component. host = the body part it hangs off (fins and lugs sit on its surface);
    outer = resolved outer radii of the internal parts drawn so far (parents come before their children)."""
    if c.tag in FIN_TAGS:
        _fins(sc, c, host, dy)
    elif c.tag == "tubefinset":
        _tube_fins(sc, c, host, dy)
    elif c.tag == "launchlug":
        r = radius_at(host, c.x)
        lr = ork._radius(c.el, "radius", "outerradius") or 0.0
        yc = (r + lr) * math.cos(_angle(c, "angleoffset", "radialdirection"))
        _rect(sc, c.x, c.aft_x, dy + yc - lr, dy + yc + lr, LUG)
    elif c.tag == "railbutton":
        # OpenRocket's RailButtonShapes, seen side on: base (outer diameter), neck (inner diameter) and flange
        # (outer diameter) stacked outward, centred on the button's x. shortcut: no screw dome and no
        # foreshortening of buttons turned towards the viewer; add them if the buttons are checked in detail.
        r = radius_at(host, c.x)
        od = c.num("outerdiameter", 0.0) or 0.0
        idia = c.num("innerdiameter", 0.0) or 0.0
        base = c.num("baseheight", 0.0) or 0.0
        flange = c.num("flangeheight", 0.0) or 0.0
        h = c.num("height", 0.0) or 0.0
        neck = max(h - base - flange, 0.0)
        ca = math.cos(_angle(c, "angleoffset", "radialdirection"))
        sep = c.num("instanceseparation", 0.0) or 0.0
        for i in range(int(c.num("instancecount", 1) or 1)):
            x = c.x + i * sep
            y = r
            for w, hh in ((od, base), (idia, neck), (od, flange)):
                if hh > 0 and w > 0:
                    _rect(sc, x - w / 2, x + w / 2, dy + y * ca, dy + (y + hh) * ca, LUG)
                y += hh
    elif c.tag in INTERNAL_TAGS:
        # OpenRocket's Radius/ThicknessRingComponent.getOuterRadius: an 'auto' ring / coupler fills its parent,
        # the smaller of the parent's inner radius at its fore and aft ends; the parent is the direct one (an
        # engine block in an inner tube fits the inner tube, not the body tube). No radial parent: the cached value.
        r = ork._radius(c.el, "outerradius", cached=False)
        if r is None:
            fore, aft = _inner_at(c.parent, c.x, outer), _inner_at(c.parent, c.aft_x, outer)
            r = min(fore, aft) if fore is not None and aft is not None else ork._radius(c.el, "outerradius") or 0.0
        outer[id(c)] = r
        _rect(sc, c.x, c.aft_x, dy - r, dy + r, INTERNAL)
    elif c.tag in RECOVERY_TAGS or c.tag == "masscomponent":
        L = c.num("packedlength", 0.0) or 0.0
        cached = ork._radius(c.el, "packedradius") or 0.0
        r = cached
        x0 = c.x
        if ork._radius(c.el, "packedradius", cached=False) is None:
            # OpenRocket's MassObject auto radius: fill the parent (cached value when that gives 0), keeping the
            # packed volume, so the length is the file's length * (cached r / new r)^2. The file's length already
            # is that unless the cached radius is stale (Dual parachute deployment's main chute).
            room = _max_parent_r(c.parent, outer)
            if room > 0:
                r = room
                if cached > 0:
                    new_L = L * (cached / r) ** 2
                    # the axial position was placed with the file's length; bottom / middle move with the length
                    method = ork._axial(c.el)[0]
                    x0 += {"bottom": L - new_L, "middle": (L - new_L) / 2}.get(method, 0.0)
                    L = new_L
        # radial offset, like OpenRocket's shapes: radialposition * cos(radialdirection)
        yc = (c.num("radialposition", 0.0) or 0.0) * math.cos(_angle(c, "radialdirection"))
        if c.tag == "masscomponent":
            _round_rect(sc, x0, x0 + L, dy + yc - r, dy + yc + r, MASS, dash=(3, 3))
        else:
            _round_rect(sc, x0, x0 + L, dy + yc - r, dy + yc + r, RECOVERY)


def _motor(sc: Scene, mount: Comp, dy: float, cfg: str) -> None:
    """The motor in this mount for flight configuration cfg, like OpenRocket's RocketFigure.drawMotors: a filled
    rectangle, motor diameter, its aft end at the mount's aft end + overhang. A cluster's copies come in through
    dy (_placed)."""
    mm = mount.el.find("motormount")
    if mm is None:
        return
    motor = next((m for m in mm.findall("motor") if m.get("configid") == cfg), None)
    if motor is None:
        return  # no motor in this configuration: OpenRocket draws none either
    L = ork._num(motor.findtext("length"), 0.0) or 0.0
    r = (ork._num(motor.findtext("diameter"), 0.0) or 0.0) / 2
    aft = mount.aft_x + (ork._num(mm.findtext("overhang"), 0.0) or 0.0)
    if L <= 0 or r <= 0:
        return
    pts = [(aft - L, dy - r), (aft, dy - r), (aft, dy + r), (aft - L, dy + r)]
    sc.add(Poly([(x / IN, y / IN) for x, y in pts], MOTOR_LINE, fill=MOTOR_FILL))


def _fins(sc: Scene, c: Comp, host: Comp, dy: float) -> None:
    """Each fin of the set, turned to its angle about the axis and seen side on: y' = (r + y) cos(angle)."""
    pts = ork.fin_points(c)
    if len(pts) < 2:
        return
    n = max(1, int(c.num("fincount", 1) or 1))
    rot = _angle(c, "angleoffset", "rotation")
    r = radius_at(host, c.x)
    for k in range(n):
        ca = math.cos(rot + 2 * math.pi * k / n)
        # a fin pointing straight at the viewer is a line along the root
        poly = [((c.x + px) / IN, (dy + (r + py) * ca) / IN) for px, py in pts]
        sc.add(Poly(poly, FINS))


def _tube_fins(sc: Scene, c: Comp, host: Comp, dy: float) -> None:
    """Tube fins: n tubes touching the body, each drawn as a rectangle at its projected centre."""
    n = max(1, int(c.num("fincount", 1) or 1))
    r = radius_at(host, c.x)
    rt = ork._radius(c.el, "radius", "outerradius")
    if rt is None:
        # OpenRocket's 'auto' radius makes neighbouring tubes touch each other
        s = math.sin(math.pi / n) if n > 1 else 0.5
        rt = r * s / (1 - s)
    rot = _angle(c, "angleoffset", "rotation")
    # back to front so the near tubes are drawn last
    for k in sorted(range(n), key=lambda k: math.sin(rot + 2 * math.pi * k / n)):
        yc = (r + rt) * math.cos(rot + 2 * math.pi * k / n)
        _rect(sc, c.x, c.aft_x, dy + yc - rt, dy + yc + rt, FINS)


# ------------------------------------------------------------------ pods / parallel stages


def _pods(sc: Scene, host: Comp, dy: float, cfg: str) -> None:
    """Pods and parallel boosters under this body part, placed like OpenRocket (relative radius method)."""
    subs = host.el.find("subcomponents")
    for el in list(subs) if subs is not None else []:
        if el.tag not in ("podset", "parallelstage"):
            continue
        st = ork._parse_stage(el, IssueLog(echo=False))
        if not st.body:
            continue
        # axial placement against the host, like a child component
        method, off = ork._axial(el)
        st.x = 0.0
        ork._place_body(st, IssueLog(echo=False))
        plen = st.length
        x0 = {
            "top": host.x + off,
            "bottom": host.aft_x - plen + off,
            "middle": host.x + (host.length - plen) / 2 + off,
            "absolute": off,
        }.get(method, host.x + off)
        st.x = x0
        ork._place_body(st, IssueLog(echo=False))
        ork._resolve_radii(st.body, IssueLog(echo=False))
        pod_r = max((max(c.fore_r, c.aft_r) for c in st.body), default=0.0)
        # 'relative': the offset is the gap between the host's surface and the pod's
        dist = radius_at(host, x0) + pod_r + (ork._num(el.findtext("radiusoffset"), 0.0) or 0.0)
        n = max(1, int(ork._num(el.findtext("instancecount"), 1) or 1))
        a0 = math.radians(ork._num(el.findtext("angleoffset"), 0.0) or 0.0)
        for k in range(n):
            _draw_body(sc, st.body, dy + dist * math.cos(a0 + 2 * math.pi * k / n), cfg)
        _tag(sc, ork._label(el))
