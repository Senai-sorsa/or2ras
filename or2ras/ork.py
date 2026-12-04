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
import zlib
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

# The outer body: these sit end to end along the axis
BODY_TAGS = ("nosecone", "bodytube", "transition")
FIN_TAGS = ("trapezoidfinset", "ellipticalfinset", "freeformfinset", "tubefinset")
GUIDE_TAGS = ("launchlug", "railbutton")
# Parts inside the body; they change mass but not the aerodynamics
INNER_TAGS = (
    "tubecoupler", "innertube", "centeringring", "bulkhead", "engineblock",
    "masscomponent", "parachute", "shockcord", "streamer",
)
# Containers that hold body parts: a normal stage, or a pod / side booster (RAS cannot model the last two)
STAGE_TAGS = ("stage", "parallelstage", "podset")


# Real designs use 1-8 fins or instances; up to this many still convert (with the fin-count choice)
MAX_COUNT = 1000


class OrkError(ValueError):
    """The file cannot be read as an OpenRocket design (damaged, not OpenRocket XML, no stages)."""


@dataclass
class Comp:
    """One OpenRocket component, with its position and radii resolved (metres)."""

    tag: str
    name: str
    el: ET.Element = field(repr=False)
    parent: Comp | None = field(default=None, repr=False)
    children: list[Comp] = field(default_factory=list, repr=False)
    # absolute fore end from nose tip [m]
    x: float = 0.0
    length: float = 0.0
    # body components only
    fore_r: float = 0.0
    aft_r: float = 0.0

    @property
    def aft_x(self) -> float:
        """Absolute aft end from the nose tip [m]."""
        return self.x + self.length

    def num(self, tag: str, default: float | None = None) -> float | None:
        """The number in the child element tag, or default."""
        return _num(self.el.findtext(tag), default)

    def text(self, tag: str, default: str = "") -> str:
        """The stripped text of the child element tag, or default."""
        v = self.el.findtext(tag)
        return default if v is None else v.strip()

    @property
    def finish(self) -> str:
        """OpenRocket's finish name, lower case ("normal" when not set)."""
        return (self.text("finish", OR_DEFAULT_FINISH) or OR_DEFAULT_FINISH).lower()

    @property
    def roughness(self) -> float:
        """The finish's sand-grain roughness in metres."""
        # An unknown finish name (a newer OpenRocket, or a hand-edited file) falls back to OpenRocket's default
        return OR_FINISH_ROUGHNESS_M.get(self.finish, OR_FINISH_ROUGHNESS_M[OR_DEFAULT_FINISH])

    def walk(self):
        """This component and everything under it, depth first."""
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class Stage:
    """One OpenRocket stage (or a pod / parallel stage), fore end at x [m]."""

    tag: str
    name: str
    el: ET.Element = field(repr=False)
    # external body components, fore to aft
    body: list[Comp] = field(default_factory=list)
    x: float = 0.0

    @property
    def length(self) -> float:
        """The stage's length [m]: its body parts sit end to end, so their lengths add up."""
        return sum(c.length for c in self.body)

    @property
    def aft_x(self) -> float:
        """Absolute aft end from the nose tip [m]; the next stage starts here."""
        return self.x + self.length

    def all(self):
        """Every component in the stage, body parts and their children."""
        for b in self.body:
            yield from b.walk()


@dataclass
class OrkRocket:
    """The parsed design: stages nose first, plus what OpenRocket simulated."""

    name: str
    stages: list[Stage]
    # pods / side boosters (RASAero cannot model these)
    parallel: list[Stage]
    reference_type: str
    custom_reference_length: float | None
    or_version: str
    creator: str
    sim_conditions: dict[str, float]
    # flight configuration the first simulation flies (recovery events can differ per config)
    config_id: str = ""
    # every saved simulation as (name, conditions, config id); the converter swaps the one picked into the two above
    sims: list = field(default_factory=list)
    # flight configuration OpenRocket selects on opening the file (its side view draws this one's motors);
    # "" when none is marked default: OpenRocket then keeps its empty config and draws no motor
    default_config_id: str = ""

    @property
    def sustainer(self) -> Stage:
        """The top stage."""
        return self.stages[0]


# ----------------------------------------------------------------- loading


def read_xml_bytes(path: str | Path) -> bytes:
    """The design XML inside an .ork file, whichever of OpenRocket's three containers it uses.

    The first bytes decide: "PK" is a zip (OpenRocket's normal save), 1f 8b is gzip (older versions), anything
    else is taken as plain XML and left for the XML parser to judge.

    Raises:
        OrkError: A damaged zip or gzip, or a zip with no design inside.
    """
    data = Path(path).read_bytes()
    try:
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                # OpenRocket names the design rocket.ork; any other .ork / .xml inside is the fallback
                exact = next((n for n in names if n.lower().rsplit("/", 1)[-1] == "rocket.ork"), None)
                pick = exact or next((n for n in names if n.lower().endswith((".ork", ".xml"))), None)
                if pick is None:
                    raise OrkError(f"{path}: zip has no rocket.ork inside (found {names[:5]})")
                return z.read(pick)
        if data[:2] == b"\x1f\x8b":
            return gzip.decompress(data)
    # gzip.BadGzipFile is an OSError
    except (zipfile.BadZipFile, EOFError, OSError, zlib.error) as e:
        raise OrkError(f"{path}: damaged .ork archive ({e})") from e
    return data


def load(path: str | Path, log: IssueLog) -> OrkRocket:
    """Read and parse an .ork file.

    Raises:
        OrkError: The file is damaged, is not XML, or is not an OpenRocket design.
    """
    try:
        root = ET.fromstring(read_xml_bytes(path))
    except ET.ParseError as e:
        raise OrkError(f"{path}: not valid OpenRocket XML ({e})") from e
    return parse(root, log)


def parse(root: ET.Element, log: IssueLog) -> OrkRocket:
    """Turn the <openrocket> XML root into an OrkRocket with every position resolved.

    Raises:
        OrkError: Not an OpenRocket file, no <rocket>, or no stages.
    """
    if root.tag != "openrocket":
        raise OrkError(f"root element is <{root.tag}>, expected <openrocket> (is this an OpenRocket file?)")
    # An untested format version is only a warning: the file is still read, and the log says to re-save it
    version = root.get("version", "?")
    if version not in ("1.7", "1.8", "1.9", "1.10", "1.11"):
        log.add("warn", "file", f"OpenRocket file format {version} not tested (tested 1.7-1.11)",
                fix="Re-save the design in OpenRocket 23.09 or newer and convert again.")
    rk = root.find("rocket")
    if rk is None:
        raise OrkError("no <rocket> element")
    # fuzz: a fin count of 1e9 hung the converter and the OpenRocket preview, which loop once per fin or instance
    for el in rk.iter():
        for tag in ("fincount", "instancecount"):
            n = _num(el.findtext(tag), 0.0)
            if n > MAX_COUNT:
                raise OrkError(f"{_label(el)}: {tag} {n:g} is not a plausible count (over {MAX_COUNT})")
    stages: list[Stage] = []
    parallel: list[Stage] = []
    subs = rk.find("subcomponents")
    for sel in list(subs) if subs is not None else []:
        if sel.tag == "stage":
            stages.append(_parse_stage(sel, log))
        # OpenRocket only nests pods / parallel stages under a body component
        elif sel.tag in STAGE_TAGS:
            log.add("warn", _label(sel), f"<{sel.tag}> directly under the rocket is not stacked; ignored")
    if not stages:
        raise OrkError("design has no stages")
    # Stages stack fore to aft in file order; pods/parallel stages nested inside them are pulled out here.
    x = 0.0
    for st in stages:
        st.x = x
        _place_body(st, log)
        x = st.aft_x
    # One pass over the whole stack, so a booster's 'auto' tube can take the
    # radius of the sustainer's last part, as OpenRocket does (audit C8)
    _resolve_radii([c for st in stages for c in st.body], log)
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
        sims=_sims(root, rk),
        default_config_id=_default_config_id(rk, first=False),
    )


def _parse_stage(sel: ET.Element, log: IssueLog) -> Stage:
    """A stage's body components, each with its children."""
    st = Stage(sel.tag, _label(sel), sel)
    subs = sel.find("subcomponents")
    for el in list(subs) if subs is not None else []:
        if el.tag in BODY_TAGS:
            st.body.append(_parse_comp(el, None, log))
        elif el.tag in STAGE_TAGS:
            continue  # handled by _collect_parallel
        else:
            log.add("warn", _label(el), f"<{el.tag}> directly in a stage is not a body component; ignored")
    return st


def _parse_comp(el: ET.Element, parent: Comp | None, log: IssueLog) -> Comp:
    """A component and, recursively, its children (pods skipped)."""
    c = Comp(el.tag, _label(el), el, parent)
    subs = el.find("subcomponents")
    for ch in list(subs) if subs is not None else []:
        if ch.tag in STAGE_TAGS:
            continue  # pods / parallel boosters
        c.children.append(_parse_comp(ch, c, log))
    return c


def _collect_parallel(st: Stage) -> list[Stage]:
    """Every pod / parallel stage nested anywhere in st, for the 'dropped' note."""
    out = []
    for el in st.el.iter():
        if el is not st.el and el.tag in ("parallelstage", "podset"):
            out.append(Stage(el.tag, _label(el), el))
    return out


# ----------------------------------------------------------------- geometry resolution


def _place_body(st: Stage, log: IssueLog) -> None:
    """Body components sit end to end from the stage's fore end; then place their children."""
    x = st.x
    for c in st.body:
        c.x = x
        c.length = max(0.0, c.num("length", 0.0) or 0.0)
        x += c.length
    for c in st.body:
        for ch in c.children:
            _place_child(ch, c, log)


def _resolve_radii(body: list[Comp], log: IssueLog) -> None:
    """Set fore_r / aft_r of every body part, nose to tail across all stages.

    An 'auto' radius takes its neighbour's, as in OpenRocket, which recomputes it every time. The number cached after
    'auto' in the file is used only when no neighbour gives one: it can be stale (OpenRocket's example "Dual parachute
    deployment" caches 'auto 0.025' on a tube OpenRocket itself draws and computes at the nose's 0.028321).
    """
    # explicit radii first (None = automatic); cache = the value after 'auto', the last resort
    raw: list[tuple[float | None, float | None]] = []
    cache: list[tuple[float | None, float | None]] = []
    for c in body:
        if c.tag == "nosecone":
            base, cbase = _radius(c.el, "aftradius", "radius", cached=False), _radius(c.el, "aftradius", "radius")
            # A flipped nose cone is a tail cone: its base faces forward, so
            # flip it before an 'auto' base looks for its neighbour (audit C8)
            flipped = _is_true(c.el.findtext("isflipped"))
            raw.append((base, 0.0) if flipped else (0.0, base))
            cache.append((cbase, 0.0) if flipped else (0.0, cbase))
        elif c.tag == "bodytube":
            r = _radius(c.el, "radius", "outerradius", cached=False)
            cr = _radius(c.el, "radius", "outerradius")
            raw.append((r, r))
            cache.append((cr, cr))
        else:
            raw.append((_radius(c.el, "foreradius", cached=False), _radius(c.el, "aftradius", cached=False)))
            cache.append((_radius(c.el, "foreradius"), _radius(c.el, "aftradius")))
    fore = [r[0] for r in raw]
    aft = [r[1] for r in raw]
    # propagate automatic radii through chains of auto components; each
    # pass moves a known radius one part further, so len + 1 passes reach all
    for _ in range(len(body) + 1):
        for i, c in enumerate(body):
            # An auto tube takes the radius of the part ahead, else the one behind
            if c.tag == "bodytube" and fore[i] is None:
                behind = fore[i + 1] if i + 1 < len(body) else None
                fore[i] = aft[i] = aft[i - 1] if i > 0 and aft[i - 1] is not None else behind
            # An auto nose / transition end matches the neighbour it touches
            if c.tag != "bodytube":
                if fore[i] is None and i > 0:
                    fore[i] = aft[i - 1]
                if aft[i] is None and i + 1 < len(body):
                    aft[i] = fore[i + 1]
    for i, c in enumerate(body):
        # still unresolved after propagation: the cached value, if the file has one
        if fore[i] is None:
            fore[i] = cache[i][0]
        if aft[i] is None:
            aft[i] = cache[i][1]
        # Still nothing: 0 is written and logged; convert.py's size check then refuses a zero-radius tube
        if fore[i] is None or aft[i] is None:
            log.add("warn", c.name, "automatic radius could not be resolved from neighbours; using 0",
                    impact="drag+stability", fix="Set the radius explicitly in OpenRocket.")
        c.fore_r = fore[i] or 0.0
        c.aft_r = aft[i] or 0.0


def _place_child(c: Comp, parent: Comp, log: IssueLog) -> None:
    """Set a child's absolute x from OpenRocket's axial method and offset."""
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
        # rare for children; treat as after the parent
        c.x = parent.aft_x + off
    else:
        log.add("warn", c.name, f"unknown axial method '{method}', assuming 'top'")
        c.x = parent.x + off
    for ch in c.children:
        _place_child(ch, c, log)


def _child_length(c: Comp) -> float:
    """A child's axial length, as OpenRocket measures it for positioning."""
    if c.tag in ("trapezoidfinset", "ellipticalfinset"):
        return max(0.0, c.num("rootchord", 0.0) or 0.0)
    if c.tag == "freeformfinset":
        # OpenRocket's fin length is the root chord (first -> last point), not the x extent
        pts = fin_points(c)
        return max(0.0, pts[-1][0] - pts[0][0]) if len(pts) >= 2 else 0.0
    # A rail button has no length in OpenRocket (RailButton does not override getLength): it is placed by its
    # centre line, so 'bottom' puts the centre on the parent's aft end (ORProbe, Chute release: 0.6604 m)
    if c.tag == "railbutton":
        return 0.0
    if c.tag in ("centeringring", "bulkhead", "engineblock"):
        return max(0.0, c.num("length", 0.0) or 0.0)
    # parachutes, streamers, shock cords and masses store their length as 'packedlength'; without it a
    # bottom-placed one sat a whole length too far aft (Simulation extensions' "Nose cone payload": 0.64 m, OR 0.14).
    # shortcut: the file's length; OpenRocket re-derives it when an 'auto' packed radius is stale (orview/side.py
    # does that for the drawing), which can shift a bottom / middle placed one slightly.
    if c.tag in ("masscomponent", "parachute", "streamer", "shockcord"):
        return max(0.0, c.num("packedlength", 0.0) or 0.0)
    return max(0.0, c.num("length", 0.0) or 0.0)


# OpenRocket's own default when a child has no position element (probed with ORProbe, 24.12)
_DEFAULT_AXIAL = {
    "trapezoidfinset": "bottom",
    "ellipticalfinset": "bottom",
    "freeformfinset": "bottom",
    "tubefinset": "bottom",
    "innertube": "bottom",
    "launchlug": "middle",
    "railbutton": "middle",
}


def _axial(el: ET.Element) -> tuple[str, float]:
    """(method, offset m) of a child, from either file format."""
    ao = el.find("axialoffset")
    if ao is not None:
        return ao.get("method", "top").lower(), _num(ao.text, 0.0)
    # format <= 1.8
    pos = el.find("position")
    if pos is not None:
        return pos.get("type", "top").lower(), _num(pos.text, 0.0)
    return _DEFAULT_AXIAL.get(el.tag, "top"), 0.0


def _radius(el: ET.Element, *tags: str, cached: bool = True) -> float | None:
    """The first of tags that is present, in metres; for 'auto', the value cached after it (None with cached=False
    or no cached value)."""
    for t in tags:
        v = el.findtext(t)
        if v is None:
            continue
        v = v.strip()
        if v.lower().startswith("auto"):
            rest = v[4:].strip()
            # OpenRocket caches the resolved value after 'auto'; it can be stale (see _resolve_radii)
            return _num(rest, None) if rest and cached else None
        return _num(v, None)
    return None


def fin_points(c: Comp) -> list[tuple[float, float]]:
    """Fin outline in fin coordinates (x from root LE, y outward), as OpenRocket defines it."""
    if c.tag == "freeformfinset":
        fp = c.el.find("finpoints")
        if fp is None:
            return []
        return [(_num(p.get("x"), 0.0), _num(p.get("y"), 0.0)) for p in fp.findall("point")]
    cr = c.num("rootchord", 0.0) or 0.0
    s = c.num("height", 0.0) or 0.0
    if c.tag == "trapezoidfinset":
        ct = c.num("tipchord", 0.0) or 0.0
        sw = c.num("sweeplength", 0.0) or 0.0
        return [(0.0, 0.0), (sw, s), (sw + ct, s), (cr, 0.0)]
    # An ellipse sampled at 65 points: x runs 0 -> cr along the root,
    # y rises to the span s at mid-chord
    if c.tag == "ellipticalfinset":
        n = 64
        return [(cr / 2 - cr / 2 * math.cos(math.pi * i / n), s * math.sin(math.pi * i / n)) for i in range(n + 1)]
    return []


def _config_id(root: ET.Element, rk: ET.Element) -> str:
    """The first simulation's flight configuration (as _sim_conditions), else OpenRocket's default one."""
    cid = (root.findtext("simulations/simulation/conditions/configid") or "").strip()
    return cid or _default_config_id(rk)


def _default_config_id(rk: ET.Element, first: bool = True) -> str:
    """The flight configuration marked default, else (first=True) the first one.

    The converter wants some config to read events from, so it falls back to the first; OpenRocket itself selects
    nothing when none is marked (Base drag hack: no motor in its side view), so the drawing passes first=False.
    """
    cfgs = rk.findall("motorconfiguration")
    for m in cfgs:
        if m.get("default") == "true":
            return m.get("configid", "")
    return cfgs[0].get("configid", "") if cfgs and first else ""


def _sims(root: ET.Element, rk: ET.Element) -> list[tuple[str, dict[str, float], str]]:
    """(name, launch conditions, flight configuration id) of every saved simulation, in OpenRocket's list order.

    The converter asks which one goes to RAS when there are several (user 12-01: the engineer picks).
    """
    out = []
    for i, sim in enumerate(root.iterfind("simulations/simulation"), 1):
        cid = (sim.findtext("conditions/configid") or "").strip() or _default_config_id(rk)
        out.append((_label(sim, f"simulation {i}"), _sim_conditions(root, sim), cid))
    return out


def _sim_conditions(root: ET.Element, sim: ET.Element | None = None) -> dict[str, float]:
    """Launch conditions of `sim` (default: the first simulation), plus the highest Mach of any.

    OpenRocket units: m, K, Pa, m/s; the rod angle is in degrees (RAS_QUESTIONS #57).
    """
    out = {}
    machs = [_num(fd.get("maxmach"), None) for fd in root.iterfind("simulations/simulation/flightdata")]
    machs = [m for m in machs if m is not None]
    # highest Mach any saved OpenRocket simulation reached: it only feeds the supersonic
    # fin-lift note and the airfoil choice text, which should warn if any flight goes that fast
    if machs:
        out["max_mach"] = max(machs)
    # launch mass / CG as OpenRocket computed them: first data point of the first simulation's main branch
    if sim is None:
        sim = root.find("simulations/simulation")
    db = sim.find("flightdata/databranch") if sim is not None else None
    dp = db.find("datapoint") if db is not None else None
    if dp is not None and dp.text:
        out.update(_phase_masses(db))
        # 1.0 when OpenRocket marked the simulation out of date (masses may be stale)
        out["sim_outdated"] = 0.0 if sim.get("status", "uptodate") == "uptodate" else 1.0
    cond = sim.find("conditions") if sim is not None else None
    if cond is None:
        return out
    # launchroddirection in deg, winddirection in rad (both compass bearings, 0 = north); windturbulence is the
    # intensity (std dev / mean)
    for tag in ("launchrodlength", "launchrodangle", "launchaltitude", "windaverage", "launchroddirection",
                "winddirection", "windturbulence"):
        v = _num(cond.findtext(tag), None)
        if v is not None:
            out[tag] = v
    # older files have no such flag and no directions: treat them as launched into the wind (a pure headwind)
    out["launchintowind"] = 0.0 if (cond.findtext("launchintowind") or "").strip().lower() == "false" else 1.0
    # OpenRocket 23.09+ can fly a MultiLevel wind profile instead of the single average: then <windaverage> is the
    # unused Average model's value, so keep the ground level (lowest altitude) and the strongest level
    if (cond.findtext("windmodeltype") or "").strip().lower() == "multilevel":
        levels = sorted(
            (_num(w.get("altitude"), 0.0), _num(w.get("speed"), 0.0), _num(w.get("direction"), 0.0))
            for w in cond.iterfind("wind[@model='multilevel']/windlevel")
        )
        if levels:
            out["multilevel"] = float(len(levels))
            out["windaverage"], out["winddirection"] = levels[0][1], levels[0][2]
            out["wind_max"] = max(s for _, s, _ in levels)
            out["wind_top_alt"] = levels[-1][0]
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
        # "isa", or no atmosphere element (OpenRocket's default)
        out["isa"] = 1.0
    return out


def _phase_masses(db: ET.Element) -> dict[str, float]:
    """Mass (kg) / CG (m from the nose tip) of what still flies: at launch (launch_*, = phase0_*) and right after each
    stage separation of the main branch (phase1_*, phase2_*...). OpenRocket's main branch drops the lower stage at the
    separation time itself (Two stage example: 2.574 kg -> 1.435 kg at t = 1.535 s)."""
    # OpenRocket <= 24.12 names the columns by their English display names ("CG location"); 26.11 (format 1.11)
    # writes the type keys instead ("cg_location"), so map those back to the old names
    keys = {"mass": "Mass", "cg_location": "CG location", "time": "Time"}
    types = [keys.get(t.strip(), t.strip()) for t in db.get("types", "").split(",")]
    if "Mass" not in types or "CG location" not in types:
        return {}
    # Column numbers of mass, CG and time in each data point
    im, ic = types.index("Mass"), types.index("CG location")
    it = types.index("Time") if "Time" in types else 0
    # (time, mass, CG) for every complete data point; a short or non-numeric row (a damaged file) is skipped
    rows = []
    for d in db.iterfind("datapoint"):
        v = [_num(x, None) for x in (d.text or "").split(",")]
        complete = len(v) > max(im, ic, it) and all(x is not None and math.isfinite(x) for x in (v[im], v[ic], v[it]))
        if complete:
            rows.append((v[it], v[im], v[ic]))
    if not rows:
        return {}
    launch_mass, launch_cg = rows[0][1], rows[0][2]
    out = {"launch_mass": launch_mass, "launch_cg": launch_cg, "phase0_mass": launch_mass, "phase0_cg": launch_cg}

    def event_times(kind: str) -> list[float]:
        """Sorted times of every flight event of this kind; events with no readable time are skipped."""
        times = (_num(e.get("time"), None) for e in db.iterfind("event") if e.get("type") == kind)
        return sorted(t for t in times if t is not None)

    # Stage separation times, then motor burnout and ignition times for the staging delays below
    seps = event_times("stageseparation")
    burnouts, ignitions = event_times("burnout"), event_times("ignition")
    for k, t in enumerate(seps, 1):
        # RAS's two staging delays (manual p.85): the coast from the lower
        # stage's burnout to separation, and from separation to the next
        # motor's ignition (before the following separation, if any)
        burnt = [b for b in burnouts if b <= t]
        if burnt:
            out[f"sep{k}_delay"] = round(t - burnt[-1], 6)
        nxt = seps[k] if k < len(seps) else math.inf
        lit = [i for i in ignitions if t <= i < nxt]
        if lit:
            out[f"ign{k}_delay"] = round(lit[0] - t, 6)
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
    """The finite number in v, else default.

    Every number in the file goes through here, so a missing tag, junk text, "NaN" or "inf" can never reach the
    geometry maths; the caller's default decides what a bad value means.
    """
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
    """True only for OpenRocket's "true" (any case or spacing); a missing tag is false."""
    return v is not None and v.strip().lower() == "true"


def _label(el: ET.Element, default: str | None = None) -> str:
    """The element's <name>, else default, else its tag.

    Names are free text: newlines / tabs are folded to single spaces so decision ids stay readable on one line.
    """
    return " ".join((el.findtext("name") or "").split()) or default or el.tag
