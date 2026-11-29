"""Read an OpenRocket design (.ork) into a resolved component tree.

An .ork is a zip holding ``rocket.ork`` (or gzip / plain XML of the same). All lengths are SI metres.
This module only reads and resolves what OpenRocket means (absolute positions, automatic radii,
roughness). It knows nothing about RASAero; see ``convert.py`` for the mapping.
"""

from __future__ import annotations

import gzip
import io
import math
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .issues import IssueLog

# OpenRocket ExternalComponent.Finish roughness [m]; read from OpenRocket 24.12 itself (tools/orprobe).
OR_FINISH_ROUGHNESS_M = {
    "rough": 500e-6,
    "roughunfinished": 250e-6,
    "unfinished": 150e-6,
    "normal": 60e-6,
    "smooth": 20e-6,
    "optimum": 5e-6,
    "polished": 2e-6,
    "finishpolished": 0.5e-6,
    "mirror": 0.0,
}
OR_DEFAULT_FINISH = "normal"

BODY_TAGS = ("nosecone", "bodytube", "transition")
FIN_TAGS = ("trapezoidfinset", "ellipticalfinset", "freeformfinset", "tubefinset")
GUIDE_TAGS = ("launchlug", "railbutton")
INNER_TAGS = ("tubecoupler", "innertube", "centeringring", "bulkhead", "engineblock", "masscomponent",
              "parachute", "shockcord", "streamer")
STAGE_TAGS = ("stage", "parallelstage", "podset")


class OrkError(ValueError):
    pass


@dataclass
class Comp:
    tag: str
    name: str
    el: ET.Element = field(repr=False)
    parent: Comp | None = field(default=None, repr=False)
    children: list[Comp] = field(default_factory=list, repr=False)
    x: float = 0.0  # absolute fore end from nose tip [m]
    length: float = 0.0
    fore_r: float = 0.0  # body components only
    aft_r: float = 0.0

    @property
    def aft_x(self) -> float:
        return self.x + self.length

    def num(self, tag: str, default: float | None = None) -> float | None:
        return _num(self.el.findtext(tag), default)

    def text(self, tag: str, default: str = "") -> str:
        v = self.el.findtext(tag)
        return default if v is None else v.strip()

    @property
    def finish(self) -> str:
        return (self.text("finish", OR_DEFAULT_FINISH) or OR_DEFAULT_FINISH).lower()

    @property
    def roughness(self) -> float:
        return OR_FINISH_ROUGHNESS_M.get(self.finish, OR_FINISH_ROUGHNESS_M[OR_DEFAULT_FINISH])

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class Stage:
    tag: str
    name: str
    el: ET.Element = field(repr=False)
    body: list[Comp] = field(default_factory=list)  # external body components, fore to aft
    x: float = 0.0

    @property
    def length(self) -> float:
        return sum(c.length for c in self.body)

    @property
    def aft_x(self) -> float:
        return self.x + self.length

    def all(self):
        for b in self.body:
            yield from b.walk()


@dataclass
class OrkRocket:
    name: str
    stages: list[Stage]
    parallel: list[Stage]  # pods / side boosters (RASAero cannot model these)
    reference_type: str
    custom_reference_length: float | None
    or_version: str
    creator: str
    sim_conditions: dict[str, float]
    config_id: str = ""  # flight configuration the first simulation flies (recovery events can differ per config)

    @property
    def sustainer(self) -> Stage:
        return self.stages[0]


# ----------------------------------------------------------------- loading


def read_xml_bytes(path: str | Path) -> bytes:
    data = Path(path).read_bytes()
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            pick = next((n for n in names if n.lower().endswith(".ork")), None) or next(
                (n for n in names if n.lower().endswith(".xml")), None)
            if pick is None:
                raise OrkError(f"{path}: zip has no rocket.ork inside (found {names[:5]})")
            return z.read(pick)
    if data[:2] == b"\x1f\x8b":
        return gzip.decompress(data)
    return data


def load(path: str | Path, log: IssueLog) -> OrkRocket:
    try:
        root = ET.fromstring(read_xml_bytes(path))
    except ET.ParseError as e:
        raise OrkError(f"{path}: not valid OpenRocket XML ({e})") from e
    return parse(root, log)


def parse(root: ET.Element, log: IssueLog) -> OrkRocket:
    if root.tag != "openrocket":
        raise OrkError(f"root element is <{root.tag}>, expected <openrocket> (is this an OpenRocket file?)")
    version = root.get("version", "?")
    if version not in ("1.7", "1.8", "1.9", "1.10", "1.11"):
        log.add("warn", "file", f"OpenRocket file format {version} not tested (tested 1.7-1.11)",
                fix="Re-save the design in OpenRocket 23.09 or newer and convert again.")
    rk = root.find("rocket")
    if rk is None:
        raise OrkError("no <rocket> element")
    stages: list[Stage] = []
    parallel: list[Stage] = []
    subs = rk.find("subcomponents")
    for sel in (list(subs) if subs is not None else []):
        if sel.tag in STAGE_TAGS:
            stages.append(_parse_stage(sel, log))
    if not stages:
        raise OrkError("design has no stages")
    # Stages stack fore to aft in file order; pods/parallel stages nested inside them are pulled out here.
    x = 0.0
    for st in stages:
        st.x = x
        _place_body(st, log)
        x = st.aft_x
    for st in stages:
        parallel.extend(_collect_parallel(st))
    ref_len = _num(rk.findtext("customreference"), None)
    return OrkRocket(
        name=_label(rk, "Rocket"),
        stages=stages,
        parallel=parallel,
        reference_type=(rk.findtext("referencetype") or "maximum").strip().lower(),
        custom_reference_length=ref_len,
        or_version=version,
        creator=root.get("creator", ""),
        sim_conditions=_sim_conditions(root),
        config_id=_config_id(root, rk),
    )


def _parse_stage(sel: ET.Element, log: IssueLog) -> Stage:
    st = Stage(sel.tag, _label(sel), sel)
    subs = sel.find("subcomponents")
    for el in (list(subs) if subs is not None else []):
        if el.tag in BODY_TAGS:
            st.body.append(_parse_comp(el, None, log))
        elif el.tag in STAGE_TAGS:
            continue  # handled by _collect_parallel
        else:
            log.add("warn", _label(el), f"<{el.tag}> directly in a stage is not a body component; ignored")
    return st


def _parse_comp(el: ET.Element, parent: Comp | None, log: IssueLog) -> Comp:
    c = Comp(el.tag, _label(el), el, parent)
    subs = el.find("subcomponents")
    for ch in (list(subs) if subs is not None else []):
        if ch.tag in STAGE_TAGS:
            continue  # pods / parallel boosters
        c.children.append(_parse_comp(ch, c, log))
    return c


def _collect_parallel(st: Stage) -> list[Stage]:
    out = []
    for el in st.el.iter():
        if el is not st.el and el.tag in ("parallelstage", "podset"):
            out.append(Stage(el.tag, _label(el), el))
    return out


# ----------------------------------------------------------------- geometry resolution


def _place_body(st: Stage, log: IssueLog) -> None:
    """Body components sit end to end; resolve 'auto' radii from neighbours, then place children."""
    body = st.body
    x = st.x
    for c in body:
        c.x = x
        c.length = max(0.0, c.num("length", 0.0) or 0.0)
        x += c.length
    # explicit radii first (None = automatic and no cached value)
    raw: list[tuple[float | None, float | None]] = []
    for c in body:
        if c.tag == "nosecone":
            aft = _radius(c.el, "aftradius", "radius")
            raw.append((0.0, aft))
        elif c.tag == "bodytube":
            r = _radius(c.el, "radius", "outerradius")
            raw.append((r, r))
        else:
            raw.append((_radius(c.el, "foreradius"), _radius(c.el, "aftradius")))
    fore = [r[0] for r in raw]
    aft = [r[1] for r in raw]
    for _ in range(len(body) + 1):  # propagate automatic radii through chains of auto components
        for i, c in enumerate(body):
            if c.tag == "bodytube" and fore[i] is None:
                v = aft[i - 1] if i > 0 and aft[i - 1] is not None else (fore[i + 1] if i + 1 < len(body) else None)
                fore[i] = aft[i] = v
            if c.tag != "bodytube":
                if fore[i] is None and i > 0:
                    fore[i] = aft[i - 1]
                if aft[i] is None and i + 1 < len(body):
                    aft[i] = fore[i + 1]
    for i, c in enumerate(body):
        if fore[i] is None or aft[i] is None:
            log.add("warn", c.name, "automatic radius could not be resolved from neighbours; using 0",
                    impact="drag+stability", fix="Set the radius explicitly in OpenRocket.")
        c.fore_r = fore[i] or 0.0
        c.aft_r = aft[i] or 0.0
        if c.tag == "nosecone" and _is_true(c.el.findtext("isflipped")):
            c.fore_r, c.aft_r = c.aft_r, 0.0
    for c in body:
        for ch in c.children:
            _place_child(ch, c, log)


def _place_child(c: Comp, parent: Comp, log: IssueLog) -> None:
    c.length = _child_length(c)
    method, off = _axial(c.el)
    plen = parent.length
    if method == "top":
        c.x = parent.x + off
    elif method == "bottom":
        c.x = parent.x + plen - c.length + off
    elif method == "middle":
        c.x = parent.x + (plen - c.length) / 2.0 + off
    elif method == "absolute":
        c.x = off
    elif method == "after":
        c.x = parent.aft_x + off  # rare for children; treat as after the parent
    else:
        log.add("warn", c.name, f"unknown axial method '{method}', assuming 'top'")
        c.x = parent.x + off
    for ch in c.children:
        _place_child(ch, c, log)


def _child_length(c: Comp) -> float:
    if c.tag in ("trapezoidfinset", "ellipticalfinset"):
        return max(0.0, c.num("rootchord", 0.0) or 0.0)
    if c.tag == "freeformfinset":
        pts = fin_points(c)  # OpenRocket's fin length is the root chord (first -> last point), not the x extent
        return max(0.0, pts[-1][0] - pts[0][0]) if len(pts) >= 2 else 0.0
    if c.tag == "railbutton":
        return max(0.0, c.num("outerdiameter", 0.0) or 0.0)
    if c.tag in ("centeringring", "bulkhead", "engineblock"):
        return max(0.0, c.num("length", 0.0) or 0.0)
    return max(0.0, c.num("length", 0.0) or 0.0)


# OpenRocket's own default when a child has no position element (probed with ORProbe, 24.12)
_DEFAULT_AXIAL = {"trapezoidfinset": "bottom", "ellipticalfinset": "bottom", "freeformfinset": "bottom",
                  "tubefinset": "bottom", "innertube": "bottom", "launchlug": "middle", "railbutton": "middle"}


def _axial(el: ET.Element) -> tuple[str, float]:
    ao = el.find("axialoffset")
    if ao is not None:
        return ao.get("method", "top").lower(), _num(ao.text, 0.0)
    pos = el.find("position")  # format <= 1.8
    if pos is not None:
        return pos.get("type", "top").lower(), _num(pos.text, 0.0)
    return _DEFAULT_AXIAL.get(el.tag, "top"), 0.0


def _radius(el: ET.Element, *tags: str) -> float | None:
    for t in tags:
        v = el.findtext(t)
        if v is None:
            continue
        v = v.strip()
        if v.lower().startswith("auto"):
            rest = v[4:].strip()
            return _num(rest, None) if rest else None  # OpenRocket caches the resolved value after 'auto'
        return _num(v, None)
    return None


def fin_points(c: Comp) -> list[tuple[float, float]]:
    """Fin outline in fin coordinates (x from root LE, y outward), as OpenRocket defines it."""
    if c.tag == "freeformfinset":
        fp = c.el.find("finpoints")
        pts = [] if fp is None else [(_num(p.get("x"), 0.0), _num(p.get("y"), 0.0)) for p in fp.findall("point")]
        return pts
    cr = c.num("rootchord", 0.0) or 0.0
    s = c.num("height", 0.0) or 0.0
    if c.tag == "trapezoidfinset":
        ct = c.num("tipchord", 0.0) or 0.0
        sw = c.num("sweeplength", 0.0) or 0.0
        return [(0.0, 0.0), (sw, s), (sw + ct, s), (cr, 0.0)]
    if c.tag == "ellipticalfinset":
        n = 64
        return [(cr / 2 - cr / 2 * math.cos(math.pi * i / n), s * math.sin(math.pi * i / n)) for i in range(n + 1)]
    return []


def _config_id(root: ET.Element, rk: ET.Element) -> str:
    """The first simulation's flight configuration (as _sim_conditions), else OpenRocket's default one."""
    cid = (root.findtext("simulations/simulation/conditions/configid") or "").strip()
    if cid:
        return cid
    cfgs = rk.findall("motorconfiguration")
    for m in cfgs:
        if m.get("default") == "true":
            return m.get("configid", "")
    return cfgs[0].get("configid", "") if cfgs else ""


def _sim_conditions(root: ET.Element) -> dict[str, float]:
    """Launch conditions of the first simulation (OpenRocket units: m, rad, K, m/s)."""
    out = {}
    machs = [_num(fd.get("maxmach"), None) for fd in root.iterfind("simulations/simulation/flightdata")]
    machs = [m for m in machs if m is not None]
    if machs:
        out["max_mach"] = max(machs)  # highest Mach any saved OpenRocket simulation reached
    # launch mass / CG as OpenRocket computed them: first data point of the first simulation's main branch
    sim = root.find("simulations/simulation")
    db = sim.find("flightdata/databranch") if sim is not None else None
    dp = db.find("datapoint") if db is not None else None
    if dp is not None and dp.text:
        out.update(_phase_masses(db))
        out["sim_outdated"] = 0.0 if sim.get("status", "uptodate") == "uptodate" else 1.0
    cond = root.find("simulations/simulation/conditions")
    if cond is None:
        return out
    for tag in ("launchrodlength", "launchrodangle", "launchaltitude", "windaverage"):
        v = _num(cond.findtext(tag), None)
        if v is not None:
            out[tag] = v
    # OpenRocketSaver writes <atmosphere model="isa"/> or <atmosphere model="extendedisa"> holding the launch-site
    # <basetemperature> (K) and <basepressure> (Pa)
    atm = cond.find("atmosphere")
    model = (atm.get("model", "") if atm is not None else "").strip().lower()
    if model == "extendedisa":
        for src, key in (("basetemperature", "launchtemperature"), ("basepressure", "launchpressure")):
            v = _num(atm.findtext(src), None)
            if v is not None:
                out[key] = v
    else:
        out["isa"] = 1.0  # "isa", or no atmosphere element (OpenRocket's default)
    return out


def _phase_masses(db: ET.Element) -> dict[str, float]:
    """Mass (kg) / CG (m from the nose tip) of what still flies: at launch (launch_*, = phase0_*) and right after each
    stage separation of the main branch (phase1_*, phase2_*...). OpenRocket's main branch drops the lower stage at the
    separation time itself (Two stage example: 2.574 kg -> 1.435 kg at t = 1.535 s)."""
    types = db.get("types", "").split(",")
    if "Mass" not in types or "CG location" not in types:
        return {}
    im, ic, it = types.index("Mass"), types.index("CG location"), types.index("Time") if "Time" in types else 0
    rows = []
    for d in db.iterfind("datapoint"):
        v = [_num(x, None) for x in (d.text or "").split(",")]
        if len(v) > max(im, ic, it) and all(x is not None and math.isfinite(x) for x in (v[im], v[ic], v[it])):
            rows.append((v[it], v[im], v[ic]))
    if not rows:
        return {}
    out = {"launch_mass": rows[0][1], "launch_cg": rows[0][2], "phase0_mass": rows[0][1], "phase0_cg": rows[0][2]}
    seps = sorted(t for t in (_num(e.get("time"), None) for e in db.iterfind("event")
                              if e.get("type") == "stageseparation") if t is not None)
    for k, t in enumerate(seps, 1):
        before = [r for r in rows if r[0] < t]
        after = [r for r in rows if r[0] >= t]
        # a data point at the separation time that still carries the lower stage: the stage leaves in one step, so
        # take the point after the larger mass drop
        if before and len(after) > 1 and after[0][1] - after[1][1] > before[-1][1] - after[0][1]:
            after = after[1:]
        if after:
            out[f"phase{k}_mass"], out[f"phase{k}_cg"] = after[0][1], after[0][2]
    return out


def _num(v: str | None, default):
    if v is None:
        return default
    v = v.strip()
    if not v:
        return default
    try:
        f = float(v)
    except ValueError:
        return default
    return f if math.isfinite(f) else default


def _is_true(v: str | None) -> bool:
    return v is not None and v.strip().lower() == "true"


def _label(el: ET.Element, default: str | None = None) -> str:
    # names are free text: fold newlines/tabs so decision ids stay typeable as --choice ID=KEY
    return " ".join((el.findtext("name") or "").split()) or default or el.tag
