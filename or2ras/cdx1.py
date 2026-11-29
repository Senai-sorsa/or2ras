"""RASAero II design model (inches) and the .CDX1 writer / reader.

Layout and tag order follow RASAero II's own sample file (AeroPac104KStageOne&Two-2.CDX1, FileVersion 2).
Rules checked against RASAero's own engine (tools/probes/ras_rules.py, see RAS_QUESTIONS.md):
- names must match exactly (an unknown nose shape or airfoil silently falls back to a default; an unknown
  Surface is rejected), so only names from the tables below are ever written;
- numbers are written with '.' as decimal separator and never in exponent form;
- diameters flow down the stack on load: a BodyTube/Transition/BoatTail fore diameter is the previous
  part's aft diameter, whatever the file says, so the writer keeps them consistent itself.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

# RAS User's Manual p.9 (nose shapes), p.13 (airfoils), p.35 Table 1 (surface finishes)
NOSE_SHAPES = ("Conical", "Tangent Ogive", "Von Karman Ogive", "Elliptical", "Parabolic", "Power Law", "LV-Haack")
AIRFOILS = ("Square", "Rounded", "Double Wedge", "Biconvex", "Hexagonal", "Hexagonal Blunt Base", "Single Wedge",
            "Subsonic NACA")
# RASAero surface finishes and their equivalent sand-grain roughness [in] (RASAero's own table, manual p.35).
SURFACES = {
    "Smooth (Zero Roughness)": 0.0,
    "Polished": 0.00005,
    "Sheet Metal": 0.00016,
    "Smooth Paint": 0.00025,
    "Camouflage Paint": 0.0004,
    "Rough Camouflage Paint": 0.0012,
    "Galvanized Metal": 0.006,
    "Cast Iron (Very Rough)": 0.01,
}
PART_KINDS = ("NoseCone", "BodyTube", "FinCan", "Transition", "BoatTail", "Booster")
FIN_COUNTS = range(3, 9)  # RASAero's fin model errors on 1, 2 and >= 9 ("Fin Count not handled")


@dataclass
class RasFin:
    count: int
    chord: float  # root chord [in]
    span: float  # semi-span, root to tip [in]
    sweep: float  # SweepDistance: axial root-LE to tip-LE [in]
    tip_chord: float
    thickness: float
    location: float  # root LE measured forward from the aft end of its part [in] (= chord + distance from base)
    airfoil: str = "Square"
    le_radius: float = 0.0
    fx1: float = 0.0  # LE wedge length (Double Wedge / Hexagonal / Single Wedge) [in]
    fx3: float = 0.0  # TE wedge length

    def __post_init__(self) -> None:
        if self.airfoil not in AIRFOILS:
            raise ValueError(f"airfoil {self.airfoil!r} is not a RASAero name {AIRFOILS}")


@dataclass
class RasPart:
    kind: str
    length: float
    diameter: float  # fore / outer diameter [in]
    location: float = 0.0  # fore end from nose tip [in]
    rear_diameter: float = 0.0  # Transition / BoatTail
    inside_diameter: float = 0.0  # FinCan / Booster
    shoulder_length: float = 0.0  # FinCan / Booster
    offset: float = 0.0  # FinCan
    shape: str = "Tangent Ogive"  # NoseCone
    blunt_radius: float = 0.0
    power_law: float | None = None
    lug_diameter: float = 0.0
    lug_length: float = 0.0
    rail_diameter: float = 0.0
    rail_height: float = 0.0
    shoe_area: float = 0.0
    nozzle_exit: float = 0.0  # Booster
    boattail_length: float = 0.0  # Booster: its own aft boattail (rear diameter in rear_diameter)
    fin: RasFin | None = None
    source: str = ""  # OpenRocket component(s) this came from (report only, not written)

    def __post_init__(self) -> None:
        if self.kind not in PART_KINDS:
            raise ValueError(f"unknown RAS part {self.kind!r}")
        if self.kind == "NoseCone" and self.shape not in NOSE_SHAPES:
            raise ValueError(f"nose shape {self.shape!r} is not a RASAero name {NOSE_SHAPES}")

    @property
    def aft_diameter(self) -> float:
        return self.rear_diameter if self.kind in ("Transition", "BoatTail") else self.diameter


# RASAero recovery: device 1 opens at apogee, device 2 when descending through Altitude2 (ft); Size = diameter (in)
RECOVERY_NONE: dict[str, str | float] = {
    "Altitude1": 1000.0, "Altitude2": 1000.0, "DeviceType1": "None", "DeviceType2": "None", "Event1": "False",
    "Event2": "False", "Size1": 1.0, "Size2": 1.0, "EventType1": "None", "EventType2": "None", "CD1": 1.33, "CD2": 1.33}


# RAS's SimulationList/Simulation fields in its writer's order (t.cs); lb, in, s. An empty engine is left out, as RAS
# does: its reader takes every other element's text and fails on an empty one.
SIM_FIELDS: dict[str, str | float] = {
    "SustainerEngine": "", "SustainerLaunchWt": 0.0, "SustainerNozzleDiameter": 0.0, "SustainerCG": 0.0,
    "SustainerIgnitionDelay": 0.0, "Booster1Engine": "", "Booster1LaunchWt": 0.0, "Booster1SeparationDelay": 0.0,
    "Booster1IgnitionDelay": 0.0, "Booster1CG": 0.0, "Booster1NozzleDiameter": 0.0, "IncludeBooster1": "False",
    "Booster2Engine": "", "Booster2LaunchWt": 0.0, "Booster2Delay": 0.0, "Booster2CG": 0.0,
    "Booster2NozzleDiameter": 0.0, "IncludeBooster2": "False", "FlightTime": 0.0, "TimetoApogee": 0.0,
    "MaxAltitude": 0.0, "MaxVelocity": 0.0, "OptimumWt": 0.0, "OptimumMaxAlt": 0.0}


@dataclass
class RasDesign:
    parts: list[RasPart]
    surface: str = "Smooth Paint"
    turbulence: bool = True
    modified_barrowman: bool = False  # probed #9: True adds +35-110% subsonic CNa; False matches OpenRocket
    sustainer_nozzle: float = 0.0
    booster1_nozzle: float = 0.0
    booster2_nozzle: float = 0.0
    comments: str = ""
    site: dict[str, float] = field(default_factory=lambda: {
        "Altitude": 0.0, "Pressure": 0.0, "RodAngle": 0.0, "RodLength": 0.0, "Temperature": 59.0, "WindSpeed": 0.0})
    recovery: dict[str, str | float] = field(default_factory=lambda: dict(RECOVERY_NONE))
    simulation: dict[str, str | float] | None = None  # one RAS flight simulation (SIM_FIELDS), None = none written

    def __post_init__(self) -> None:
        if self.surface not in SURFACES:
            raise ValueError(f"surface {self.surface!r} is not a RASAero name {tuple(SURFACES)}")

    @property
    def boosters(self) -> list[RasPart]:
        return [p for p in self.parts if p.kind == "Booster"]

    @property
    def length(self) -> float:
        return sum(p.length for p in self.parts)


# ------------------------------------------------------------------ writing


def fmt(v: float) -> str:
    """RASAero-safe number: '.' decimal, no exponent, at most 6 decimals, '-0' -> '0'."""
    if not math.isfinite(v):
        raise ValueError(f"non-finite value {v} cannot go into a CDX1")
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _sub(parent: ET.Element, tag: str, value) -> None:
    ET.SubElement(parent, tag).text = value if isinstance(value, str) else fmt(float(value))


def _guides(el: ET.Element, p: RasPart) -> None:
    _sub(el, "LaunchLugDiameter", p.lug_diameter)
    _sub(el, "LaunchLugLength", p.lug_length)
    _sub(el, "RailGuideDiameter", p.rail_diameter)
    _sub(el, "RailGuideHeight", p.rail_height)
    _sub(el, "LaunchShoeArea", p.shoe_area)


def _fin(parent: ET.Element, f: RasFin) -> None:
    el = ET.SubElement(parent, "Fin")
    _sub(el, "Count", str(int(f.count)))
    _sub(el, "Chord", f.chord)
    _sub(el, "Span", f.span)
    _sub(el, "SweepDistance", f.sweep)
    _sub(el, "TipChord", f.tip_chord)
    _sub(el, "Thickness", f.thickness)
    _sub(el, "LERadius", f.le_radius)
    _sub(el, "Location", f.location)
    _sub(el, "AirfoilSection", f.airfoil)
    _sub(el, "FX1", f.fx1)
    _sub(el, "FX3", f.fx3)


MIN_TAIL_D_IN = 0.01  # probed #30: a BoatTail ending at exactly 0 moves RAS's CP ~12 in aft (CNa, CD unchanged)


def _tail_d(d: float) -> float:
    return max(d, MIN_TAIL_D_IN)


def to_xml(d: RasDesign) -> ET.Element:
    root = ET.Element("RASAeroDocument")
    _sub(root, "FileVersion", "2")
    rd = ET.SubElement(root, "RocketDesign")
    parts = d.parts
    for i, p in enumerate(parts):
        el = ET.SubElement(rd, p.kind)
        _sub(el, "PartType", p.kind)
        _sub(el, "Length", p.length)
        # probed: RAS reads a Transition's <Diameter> as its AFT diameter (<RearDiameter> ignored; aft == fore errors)
        _sub(el, "Diameter", p.rear_diameter if p.kind == "Transition" else p.diameter)
        if p.kind == "NoseCone":
            _sub(el, "Shape", p.shape)
            _sub(el, "BluntRadius", p.blunt_radius)
            _sub(el, "Location", p.location)
            _sub(el, "Color", "Black")
            if p.shape == "Power Law":
                _sub(el, "PowerLaw", p.power_law if p.power_law is not None else 0.5)
        elif p.kind == "BodyTube":
            _guides(el, p)
            _sub(el, "Location", p.location)
            _sub(el, "Color", "Black")
            nxt = parts[i + 1] if i + 1 < len(parts) else None
            bt = nxt if nxt is not None and nxt.kind == "BoatTail" else None  # RAS mirrors a directly following BoatTail
            _sub(el, "BoattailLength", bt.length if bt else 0.0)
            _sub(el, "BoattailRearDiameter", _tail_d(bt.rear_diameter) if bt else 0.0)
            _sub(el, "BoattailOffset", 0.0)
            _sub(el, "Overhang", 0.0)
        elif p.kind == "FinCan":
            _sub(el, "InsideDiameter", p.inside_diameter)
            _guides(el, p)
            _sub(el, "Location", p.location)
            _sub(el, "ShoulderLength", p.shoulder_length)
            _sub(el, "Offset", p.offset)
            _sub(el, "Color", "Black")
        elif p.kind in ("Transition", "BoatTail"):
            _sub(el, "RearDiameter", _tail_d(p.rear_diameter) if p.kind == "BoatTail" else p.rear_diameter)
            _sub(el, "Location", p.location)
            _sub(el, "Color", "Black")
        elif p.kind == "Booster":
            _sub(el, "InsideDiameter", p.inside_diameter)
            _guides(el, p)
            _sub(el, "Location", p.location)
            _sub(el, "ShoulderLength", p.shoulder_length)
            _sub(el, "Color", "Black")
            _sub(el, "NozzleExitDiameter", p.nozzle_exit)
            _sub(el, "BoattailLength", p.boattail_length)
            _sub(el, "BoattailRearDiameter", p.rear_diameter if p.boattail_length > 0 else 0.0)
        if p.fin is not None:
            _fin(el, p.fin)
    _sub(rd, "Surface", d.surface)
    _sub(rd, "CP", "0")
    _sub(rd, "ModifiedBarrowman", "True" if d.modified_barrowman else "False")
    _sub(rd, "Turbulence", "True" if d.turbulence else "False")
    _sub(rd, "SustainerNozzle", d.sustainer_nozzle)
    _sub(rd, "Booster1Nozzle", d.booster1_nozzle)
    _sub(rd, "Booster2Nozzle", d.booster2_nozzle)
    nb = len(d.boosters)
    _sub(rd, "UseBooster1", "True" if nb >= 1 else "False")
    _sub(rd, "UseBooster2", "True" if nb >= 2 else "False")
    _sub(rd, "Comments", d.comments)
    site = ET.SubElement(root, "LaunchSite")
    for k in ("Altitude", "Pressure", "RodAngle", "RodLength", "Temperature", "WindSpeed"):
        _sub(site, k, d.site.get(k, 0.0))
    rec = ET.SubElement(root, "Recovery")
    for k, v in RECOVERY_NONE.items():
        _sub(rec, k, d.recovery.get(k, v))
    ET.SubElement(root, "MachAlt")
    if d.simulation is not None:
        sim = ET.SubElement(ET.SubElement(root, "SimulationList"), "Simulation")
        for k, v in SIM_FIELDS.items():
            v = d.simulation.get(k, v)
            if not (k.endswith("Engine") and not v):
                _sub(sim, k, v)
    return root


def write_string(d: RasDesign) -> str:
    root = to_xml(d)
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode") + "\n"


# ------------------------------------------------------------------ reading (round-trip checks / inspection)


def read_string(xml: str) -> RasDesign:
    root = ET.fromstring(xml.lstrip("﻿"))
    rd = root.find("RocketDesign")
    if root.tag != "RASAeroDocument" or rd is None:
        raise ValueError("not a RASAero II document")

    def f(el, tag, default=0.0):
        v = el.findtext(tag)
        if v is None or not v.strip():
            return default
        try:
            x = float(v.strip())
        except ValueError:
            raise ValueError(f"{el.tag}/{tag}: {v.strip()!r} is not a number") from None
        if not math.isfinite(x):  # would reach the output as nan/inf
            raise ValueError(f"{el.tag}/{tag}: {v.strip()!r} is not a finite number")
        return x

    parts = []
    for el in rd:
        if el.tag not in PART_KINDS:
            continue
        fin = None
        fe = el.find("Fin")
        if fe is not None:
            fin = RasFin(int(f(fe, "Count")), f(fe, "Chord"), f(fe, "Span"), f(fe, "SweepDistance"), f(fe, "TipChord"),
                         f(fe, "Thickness"), f(fe, "Location"), (fe.findtext("AirfoilSection") or "Square").strip(),
                         f(fe, "LERadius"), f(fe, "FX1"), f(fe, "FX3"))
        pl = el.findtext("PowerLaw")
        parts.append(RasPart(
            el.tag, f(el, "Length"), f(el, "Diameter"), f(el, "Location"),
            f(el, "Diameter") if el.tag == "Transition" else
            f(el, "BoattailRearDiameter") if el.tag == "Booster" else f(el, "RearDiameter"),
            f(el, "InsideDiameter"), f(el, "ShoulderLength"), f(el, "Offset"),
            (el.findtext("Shape") or "Tangent Ogive").strip(), f(el, "BluntRadius"),
            f(el, "PowerLaw") if pl is not None else None, f(el, "LaunchLugDiameter"), f(el, "LaunchLugLength"),
            f(el, "RailGuideDiameter"), f(el, "RailGuideHeight"), f(el, "LaunchShoeArea"),
            f(el, "NozzleExitDiameter"), f(el, "BoattailLength") if el.tag == "Booster" else 0.0, fin))
    site_el = root.find("LaunchSite")
    site = {c.tag: f(site_el, c.tag) for c in site_el} if site_el is not None else {}
    rec_el = root.find("Recovery")
    recovery = {k: (f(rec_el, k, v) if isinstance(v, float) else (rec_el.findtext(k) or v).strip())
                for k, v in RECOVERY_NONE.items()} if rec_el is not None else dict(RECOVERY_NONE)
    sim_el = root.find("SimulationList/Simulation")
    simulation = {k: (f(sim_el, k, v) if isinstance(v, float) else (sim_el.findtext(k) or v).strip())
                  for k, v in SIM_FIELDS.items()} if sim_el is not None else None
    return RasDesign(parts, (rd.findtext("Surface") or "").strip(), (rd.findtext("Turbulence") or "") == "True",
                     (rd.findtext("ModifiedBarrowman") or "") == "True", f(rd, "SustainerNozzle"),
                     f(rd, "Booster1Nozzle"), f(rd, "Booster2Nozzle"), rd.findtext("Comments") or "", site, recovery,
                     simulation)
