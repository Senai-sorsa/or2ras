"""RASAero II (.CDX1) -> OpenRocket (.ork, plain XML) - the reverse direction, built on the same probed rules.

What RASAero's parts mean (RAS_QUESTIONS.md) and how they become OpenRocket components:
- NoseCone -> nosecone with the same profile (nose.RAS_NAMED; Power Law n -> OR power n). A blunt tip is dropped.
- BodyTube -> bodytube. Its BoattailLength/RearDiameter only mirror a following BoatTail part (#19): not written.
- FinCan -> a sleeve over the aft end of the tube in front (#21): that tube is cut, the aft piece gets the can's
  diameter and fins. InsideDiameter / ShoulderLength / Offset are internal.
- Transition / BoatTail -> conical transition from the previous aft diameter (#1).
- Booster -> its own OpenRocket stage: a conical shoulder from the stage-above aft diameter to the booster diameter
  over ShoulderLength (probed #33: CNa and CD equal that cone exactly), then a tube of Length. InsideDiameter,
  NozzleExitDiameter change nothing in RAS (#33): not written; the Booster boattail fields (aero-ignored, #19) become
  a conical transition behind the last booster's tube (geometry first; on an inner booster they add no
  Location, G8, so they are not written). Location only
  places the shoulder's lift (#34). A sustainer BoatTail right before a Booster nests inside it in RAS (#34); OR
  stages cannot overlap, so the booster starts behind the tail with its tube shortened by the tail (warned).
- Fins -> trapezoidfinset, 'bottom' offset = chord - Location (#6). OpenRocket forbids fins on a transition, so
  BoatTail fins move to the tube in front, overhanging (#30). Airfoils other than Square/Rounded -> 'airfoil'.
- Lug -> 2 launch lugs, rail guide -> 2 rail buttons (one RAS entry is a pair, #2 / #8), shoe -> dropped.
- Surface -> the OpenRocket finish nearest in ks^0.2 on every external part.
OpenRocket ignores internal parts aerodynamically (probed 11-28), so none are invented; masses come from
OpenRocket's default materials, i.e. the OR stability margin is NOT from the RAS file (CDX1 carries no masses).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from or2ras import nose as nosemod
from or2ras.cdx1 import SURFACES, RasDesign, RasFin, read_string
from or2ras.issues import IssueLog
from or2ras.finish import laminar_body_ratio
from or2ras.ork import OR_FINISH_ROUGHNESS_M

IN = 0.0254
CROSS = {"Square": "square", "Rounded": "rounded"}  # every other RAS airfoil -> OR "airfoil"
RAIL_BUTTONS = 2


def nearest_or_finish(ks_m: float) -> str:
    """OpenRocket finish nearest in ks^0.2 (skin friction grows like ks^0.2, see finish.py)."""
    k = ks_m ** 0.2
    return min(OR_FINISH_ROUGHNESS_M, key=lambda n: (abs(OR_FINISH_ROUGHNESS_M[n] ** 0.2 - k), n))


@dataclass
class _Piece:  # one OpenRocket body component [in]
    tag: str  # nosecone / bodytube / transition
    name: str
    length: float
    r0: float  # fore radius
    r1: float  # aft radius
    shape: str = "conical"
    param: float = 0.0
    fins: list[tuple[RasFin, float]] = field(default_factory=list)  # (fin, OR bottom offset [in])
    lug: tuple[float, float] | None = None  # (diameter, length)
    rail: tuple[float, float] | None = None  # (diameter, height)


@dataclass
class Ras2OrResult:
    xml: str
    issues: IssueLog
    stages: list[list[_Piece]]
    finish: str


def _m(v_in: float) -> str:
    return f"{v_in * IN:.6g}"


class _Builder:
    def __init__(self, d: RasDesign, log: IssueLog):
        self.d, self.log = d, log
        self.stages: list[list[_Piece]] = [[]]

    @property
    def cur(self) -> list[_Piece]:
        return self.stages[-1]

    def _prev_r(self) -> float:
        for st in reversed(self.stages):
            if st:
                return st[-1].r1
        return 0.0

    def build(self) -> list[list[_Piece]]:
        """Turn every RAS part into OpenRocket pieces, in order; each Booster starts a new list (a new stage)."""
        nb = 0
        for i, p in enumerate(self.d.parts, 1):
            name = f"{p.kind} {i}"
            if p.length <= 0:
                self.log.add("warn", name, "zero-length part skipped", impact="none")
                continue
            r = p.diameter / 2
            if p.kind == "NoseCone":
                self._nose(p, name)
            elif p.kind == "BodyTube":
                self._step_check(name, r)
                self.cur.append(_Piece("bodytube", name, p.length, r, r))
            elif p.kind == "FinCan":
                self._fincan(p, name)
            elif p.kind in ("Transition", "BoatTail"):
                r1 = p.rear_diameter / 2
                if self.cur and abs(p.diameter / 2 - self._prev_r()) > 1e-6:
                    self.log.add("info", name, f"Diameter {p.diameter:.3f} in differs from the part in front "
                                 f"({2 * self._prev_r():.3f} in): RAS ignores it and starts from the part in front "
                                 "(#35); so does the .ork", impact="none")
                self.cur.append(_Piece("transition", name, p.length, self._prev_r(), r1))
            elif p.kind == "Booster":
                nb += 1
                prev = self.d.parts[i - 2] if i >= 2 else None
                self._booster(p, name, nb, prev if prev is not None and prev.kind == "BoatTail" else None)
            if p.kind != "FinCan":
                self._guides(p, name, self.cur[-1] if self.cur else None)
            if p.fin is not None:
                self._fin(p, name)
            has_tail = p.kind == "Booster" and p.boattail_length > 0 and 0 < p.rear_diameter < p.diameter
            if has_tail and any(q.kind == "Booster" for q in self.d.parts[i:]):
                # G8: the fields add no length or Location, so the next booster starts at this one's aft end and
                # RAS draws the tail overlapping it; writing it would push every later stage aft by its length
                self.log.add("info", name, "Booster BoattailLength/RearDiameter not written: another Booster follows "
                             "at this booster's aft end (the fields add no length, G8) and RAS's aerodynamics ignore "
                             "them (#19)", impact="none")
            elif has_tail:
                # geometry first: the fields are the GUI's only booster tail (guide §3.7) though RAS's aero ignores
                # them (#19, guide §6.4); OR gets a conical transition behind the tube (after its fins and guides)
                self.cur.append(_Piece("transition", f"{name} boattail", p.boattail_length, p.diameter / 2,
                                       p.rear_diameter / 2))
                self.log.add("info", name, "Booster BoattailLength/RearDiameter written as a transition: RAS's "
                             "aerodynamics ignore them (#19), OpenRocket does not, so drag differs", impact="drag")
        return self.stages

    # ------------------------------------------------------------------ parts

    def _nose(self, p, name: str) -> None:
        """The NoseCone: an OpenRocket nosecone with the same profile, allowed only as the first part."""
        if self.cur or len(self.stages) > 1:
            self.log.add("error", name, "a NoseCone after the first part cannot be written: OpenRocket allows a nose "
                         "only at the top of the rocket", impact="drag+stability")
            return
        shape, param = (("power", p.power_law if p.power_law is not None else 0.5) if p.shape == "Power Law"
                        else nosemod.RAS_NAMED[p.shape])
        self.cur.append(_Piece("nosecone", name, p.length, 0.0, p.diameter / 2, shape, param))
        L, R = p.length, p.diameter / 2
        if p.shape == "Tangent Ogive" and L > 0 and R > 0:  # #4: RAS's ogive CP is 0.466 L at any fineness
            shift = ((nosemod.volume("ogive", 1.0, L, R) - nosemod.ras_volume("Tangent Ogive", L, R))
                     / (3.141592653589793 * R * R))
            if abs(shift) >= 0.005 * L:
                self.log.add("warn" if abs(shift) >= 0.02 * L else "info", name,
                             f"tangent ogive L/D {L / (2 * R):.2f}: RASAero places its CP at 0.466 L for any ogive; "
                             f"OpenRocket's true ogive puts it {shift:.3f} in further forward", impact="stability")
        if p.blunt_radius > 0:
            self.log.add("warn", name, f"blunt tip radius {p.blunt_radius:.3f} in dropped: OpenRocket noses come to a "
                         "point (supersonic wave drag will read lower in OpenRocket)", impact="drag",
                         fix="Approximate it with a short nose + transition only if the bluntness is large.")

    def _step_check(self, name: str, r: float) -> None:
        r_prev = self._prev_r()
        if r_prev > 0 and abs(r - r_prev) > 1e-6:
            # probed #9 / #32: RAS ignores a bare step; OpenRocket gives it no lift but does charge its drag
            self.log.add("warn", name, f"diameter step {2 * r_prev:.3f} -> {2 * r:.3f} in with no transition: RAS "
                         "ignores it, OpenRocket adds its pressure/base drag (no lift in either)", impact="drag",
                         fix="Add a Transition in RAS (and OpenRocket) if the real rocket has one.")

    def _fincan(self, p, name: str) -> None:
        """A FinCan: a sleeve over the aft end of the tube in front, so that tube is cut and its aft piece widened."""
        prev = self.cur[-1] if self.cur else None
        r = p.diameter / 2
        if prev is None or prev.tag != "bodytube":
            self.log.add("warn", name, "FinCan not behind a BodyTube: written as its own tube (RAS sleeves a FinCan "
                         "over the tube in front, #21)", impact="stability")
            self.cur.append(_Piece("bodytube", name, p.length, r, r))
        else:
            L = min(p.length, prev.length)
            if p.length > prev.length + 1e-9:
                self.log.add("warn", name, f"FinCan ({p.length:.3f} in) longer than the tube it sleeves "
                             f"({prev.length:.3f} in): cut to the tube's length", impact="stability")
            r_tube = prev.r1
            # probed #35: RAS fails on a FinCan with ShoulderLength 0 (divide by zero) or the tube's own OD (overflow)
            if p.shoulder_length <= 0:
                self.log.add("warn", name, "FinCan ShoulderLength 0: RASAero cannot solve this file (divide by zero); "
                             "written as a bare step", impact="drag+stability", fix="Give the FinCan a shoulder in RAS.")
            if abs(r - r_tube) < 1e-6:
                self.log.add("warn", name, "FinCan with the tube's own diameter: RASAero cannot solve this file "
                             "(Decimal overflow); written as plain tube", impact="none")
            # probed #35: the shoulder is a cone in front of the can, cut out of the body ahead of it
            sh = max(0.0, min(p.shoulder_length, prev.length - L)) if abs(r - r_tube) > 1e-6 else 0.0
            if p.shoulder_length - sh > 1e-9 and abs(r - r_tube) > 1e-6:
                self.log.add("warn", name, f"FinCan shoulder {p.shoulder_length:.3f} in runs past the tube in front: "
                             f"cut to {sh:.3f} in", impact="stability")
            if prev.length - L > 1e-9:
                prev.length -= L + sh
                can = _Piece("bodytube", name, L, r, r)
                if prev.length < 1e-9:  # the shoulder used up the rest of the tube
                    self.cur.remove(prev)
                    # The can's aft end is the old tube's, so the offsets still hold there
                    can.fins, can.lug, can.rail = prev.fins, prev.lug, prev.rail
                else:
                    # Fin offsets count from the tube's aft end, which just moved L + sh forward (audit H14)
                    prev.fins = [(f, off + L + sh) for f, off in prev.fins]
                if sh:
                    self.cur.append(_Piece("transition", f"{name} shoulder", sh, r_tube, r))
                self.cur.append(can)
            else:  # the can covers the whole tube: just widen it
                # Check the new diameter against the part ahead of the tube (audit H14)
                self.cur.pop()
                self._step_check(name, r)
                self.cur.append(prev)
                prev.r0 = prev.r1 = r
                prev.name += f" + {name}"
        if p.offset:
            self.log.add("info", name, f"FinCan Offset {p.offset:.3f} in not written (internal fit)")
        self._guides(p, name, self.cur[-1])

    def _booster(self, p, name: str, n: int, nested=None) -> None:
        """A Booster: a new stage made of a conical shoulder (from the diameter above) and a tube."""
        r_above, r = self._prev_r(), p.diameter / 2
        tail = 0.0
        if nested is not None and self.cur and self.cur[-1].tag == "transition":
            # probed #34: RAS stacks the booster right after the tube, the BoatTail nested inside it (shoulder from
            # the tube diameter). OR stages cannot overlap: start after the tail, keep the fins / aft end stations.
            tail, r_above = self.cur[-1].length, self.cur[-1].r0
            self.log.add("warn", name, f"RAS nests the {tail:.2f} in BoatTail in front inside this booster; "
                         "OpenRocket stages cannot overlap, so the booster starts behind the tail and its tube is "
                         f"{tail:.2f} in shorter (fins and aft end stay at RAS's stations). The booster's shoulder "
                         f"lift moves {tail:.2f} in aft, and OpenRocket adds the notch's drag", impact="drag+stability")
        self.stages.append([])
        sh, L = p.shoulder_length, p.length
        if sh > 0 and r > r_above + 1e-6:  # #18: a widening shoulder is a cone in front of Length
            self.cur.append(_Piece("transition", f"{name} shoulder", sh, r_above, r))
        elif r < r_above - 1e-6 and sh > 0:
            # probed #42: RAS uses the narrow diameter, the shoulder adds no length and the down-ramp no lift
            self.log.add("warn", name, f"booster {p.diameter:.3f} in narrower than the stage above "
                         f"({2 * r_above:.3f} in): written as a bare step, which OpenRocket (like RAS) gives no lift; "
                         "the step's drag is each program's own", impact="drag")
        elif r < r_above - 1e-6:
            self.log.add("warn", name, f"booster Diameter {p.diameter:.3f} in narrower than the stage above but no "
                         f"ShoulderLength: RAS ignores it and uses {2 * r_above:.3f} in (#42), so the .ork does too",
                         impact="drag+stability", fix="Give the Booster a ShoulderLength in RAS to make it narrow.")
            r = r_above
        else:
            if abs(r - r_above) > 1e-6:
                self._step_check(name, r)
            if sh > 0:
                self.log.add("info", name, f"equal-diameter booster: RAS ignores its {sh:.2f} in ShoulderLength (#42)")
        L -= tail
        if L < 0.1:
            self.log.add("major", name, f"booster tube {L + tail:.2f} in does not clear the nested {tail:.2f} in "
                         "BoatTail: written as 0.1 in, so the booster's aft end moves aft", impact="drag+stability")
            L = 0.1
        self.cur.append(_Piece("bodytube", name, L, r, r))

    def _fin(self, p, name: str) -> None:
        """The part's fin set, on the OpenRocket piece that carries it (RAS measures the location from the aft end)."""
        f = p.fin
        host = self.cur[-1] if self.cur else None
        off = f.chord - f.location  # OR 'bottom': fin trailing edge aft of the host's aft end
        if p.kind == "BoatTail" and host is not None and host.tag == "transition" and len(self.cur) > 1 \
                and self.cur[-2].tag == "bodytube":
            off += host.length
            host = self.cur[-2]
            self.log.add("warn", name, "fins on a BoatTail moved onto the tube in front, overhanging the tail "
                         "(OpenRocket forbids fins on a transition). OpenRocket measures their span from the tube "
                         "radius, RAS from the local cone radius: expect OpenRocket CNa a little higher (#30)",
                         impact="stability")
        elif host is None or host.tag != "bodytube":
            self.log.add("major", name, f"fins on a {p.kind} dropped: OpenRocket allows fins on body tubes only "
                         "(and RAS gives nonsense there, #5)", impact="stability")
            return
        host.fins.append((f, off))
        if f.airfoil not in CROSS:
            self.log.add("info", name, f"airfoil '{f.airfoil}' -> OpenRocket 'airfoil' cross-section: OpenRocket has "
                         "one generic airfoil, so RAS's section-specific drag (wedge/biconvex wave drag, FX1/FX3, "
                         "LE radius) does not carry over", impact="drag")
        elif f.le_radius > 0:
            self.log.add("info", name, f"fin LE radius {f.le_radius:.3f} in not written (no OpenRocket input)",
                         impact="drag")

    def _guides(self, p, name: str, host: _Piece | None) -> None:
        """The part's launch lug or rail guide, on the piece it belongs to (one of each per piece)."""
        if host is None:
            return
        # An OpenRocket piece here holds one lug and one rail, so a FinCan's guide
        # replaces the one on the tube it widens (audit H14)
        for kind, old, new in (("launch lug", host.lug, p.lug_diameter > 0 and p.lug_length > 0),
                               ("rail guide", host.rail, p.rail_diameter > 0 and p.rail_height > 0)):
            if old and new:
                self.log.add("warn", name, f"{kind} on '{host.name}' replaced by this part's (one per OpenRocket "
                             "tube here)", impact="drag")
        if p.lug_diameter > 0 and p.lug_length > 0:
            host.lug = (p.lug_diameter, p.lug_length)
            self.log.add("info", name, "launch lug -> 2 OpenRocket lugs (one RAS entry is a pair, #8); RAS charges dCD 5.75 (d/Dref)^2 (#15), OpenRocket only the open "
                         "tube's ring + friction: expect OpenRocket CD lower", impact="drag")
        if p.rail_diameter > 0 and p.rail_height > 0:
            host.rail = (p.rail_diameter, p.rail_height)
            self.log.add("info", name, f"rail guide -> {RAIL_BUTTONS} OpenRocket rail buttons (one RAS entry is a "
                         "pair, #2)", impact="drag")
        if p.shoe_area > 0:
            self.log.add("warn", name, f"launch shoe ({p.shoe_area:.4f} in^2) dropped: OpenRocket has no shoe "
                         f"component (RAS adds dCD about 9 A/Aref, #17)", impact="drag",
                         fix="Model it as a rail button of the same frontal area if its drag matters.")


# ---------------------------------------------------------------------- XML


def _el(parent: ET.Element, tag: str, text=None, **attrs) -> ET.Element:
    e = ET.SubElement(parent, tag, attrs)
    if text is not None:
        e.text = str(text)
    return e


def _write(stages: list[list[_Piece]], finish: str, name: str, comment: str) -> str:
    """The OpenRocket XML (file format 1.10) of the built stages, every surface with the given finish."""
    root = ET.Element("openrocket", version="1.10", creator="or2ras")
    rk = _el(root, "rocket")
    _el(rk, "name", name)
    if comment:
        _el(rk, "comment", comment)
    _el(rk, "referencetype", "maximum")
    subs = _el(rk, "subcomponents")
    for si, st in enumerate(stages):
        se = _el(subs, "stage")
        _el(se, "name", "Sustainer" if si == 0 else f"Booster {si}")
        ss = _el(se, "subcomponents")
        for pc in st:
            e = _el(ss, pc.tag)
            _el(e, "name", pc.name)
            _el(e, "finish", finish)
            _el(e, "length", _m(pc.length))
            if pc.tag == "nosecone":
                _el(e, "shape", pc.shape)
                _el(e, "shapeparameter", f"{pc.param:.6g}")
                _el(e, "aftradius", _m(pc.r1))
            elif pc.tag == "bodytube":
                _el(e, "radius", _m(pc.r1))
            else:
                _el(e, "shape", "conical")
                _el(e, "foreradius", _m(pc.r0))
                _el(e, "aftradius", _m(pc.r1))
            kids = _el(e, "subcomponents")
            for k, (f, off) in enumerate(pc.fins):
                fe = _el(kids, "trapezoidfinset")
                _el(fe, "name", f"{pc.name} fins" + (f" {k + 1}" if k else ""))
                _el(fe, "finish", finish)
                _el(fe, "axialoffset", _m(off), method="bottom")
                _el(fe, "fincount", f.count)
                _el(fe, "thickness", _m(f.thickness))
                _el(fe, "crosssection", CROSS.get(f.airfoil, "airfoil"))
                _el(fe, "rootchord", _m(f.chord))
                _el(fe, "tipchord", _m(f.tip_chord))
                _el(fe, "sweeplength", _m(f.sweep))
                _el(fe, "height", _m(f.span))
            if pc.lug:
                le = _el(kids, "launchlug")
                _el(le, "name", f"{pc.name} lug")
                _el(le, "finish", finish)
                _el(le, "axialoffset", "0", method="middle")
                _el(le, "radius", _m(pc.lug[0] / 2))
                _el(le, "length", _m(pc.lug[1]))
                _el(le, "instancecount", RAIL_BUTTONS)  # one RAS entry is a pair (User's Manual p.19, #8)
                _el(le, "instanceseparation", _m(min(max(pc.length / 2 - pc.lug[1], 0.0), 12.0)))
            if pc.rail:
                d, h = pc.rail
                re_ = _el(kids, "railbutton")
                _el(re_, "name", f"{pc.name} rail buttons")
                _el(re_, "finish", finish)
                _el(re_, "axialoffset", "0", method="middle")
                _el(re_, "outerdiameter", _m(d))
                _el(re_, "innerdiameter", _m(d * 0.6))
                _el(re_, "height", _m(h))
                _el(re_, "instancecount", RAIL_BUTTONS)
                _el(re_, "instanceseparation", _m(min(pc.length / 2, 12.0)))
    ET.indent(root, space="  ")
    return "<?xml version='1.0' encoding='utf-8'?>\n" + ET.tostring(root, encoding="unicode") + "\n"


def _check_sizes(d: RasDesign) -> None:
    """Reject sizes RASAero itself would not accept, before they become an .ork OpenRocket loads as garbage."""
    for i, p in enumerate(d.parts, 1):
        where = f"part {i} ({p.kind})"
        if p.length <= 0 or p.diameter <= 0:
            raise ValueError(f"{where}: length {p.length} / diameter {p.diameter} in must be > 0")
        sizes = [p.length, p.diameter, p.rear_diameter, p.inside_diameter, p.shoulder_length, p.boattail_length]
        if p.fin:
            f = p.fin
            sizes += [f.chord, f.span, f.tip_chord, f.thickness, abs(f.sweep)]
            if not 1 <= f.count <= 8 or f.chord <= 0 or f.span <= 0:
                raise ValueError(f"{where}: fins need count 1-8 and chord/span > 0 (got {f.count}, {f.chord}, "
                                 f"{f.span})")
        if min(sizes) < 0 or max(sizes) > 4000:  # inches; 100 m
            raise ValueError(f"{where}: a size is negative or over 4000 in ({min(sizes)} .. {max(sizes)})")


def convert_design(d: RasDesign, log: IssueLog | None = None, name: str = "Rocket") -> Ras2OrResult:
    """Convert a read RAS design to OpenRocket XML, logging every setting OpenRocket cannot hold."""
    log = log or IssueLog(echo=False)
    _check_sizes(d)
    if not d.parts or d.parts[0].kind != "NoseCone":
        log.add("warn", "rocket", "the design does not start with a NoseCone: OpenRocket will show an open front",
                impact="drag")
    stages = _Builder(d, log).build()
    ks = SURFACES[d.surface] * IN
    fin = nearest_or_finish(ks)
    log.add("info", "rocket", f"surface '{d.surface}' (ks {SURFACES[d.surface]:.5f} in) -> OpenRocket finish '{fin}' "
            f"({OR_FINISH_ROUGHNESS_M[fin] * 1e6:g} um) on every part"
            + ("; at M0.3 RAS treats every surface up to 0.0004 in as smooth (not by M0.8, #11), OpenRocket does not"
               if 0 < SURFACES[d.surface] <= 0.0004 else ""), impact="drag")
    if d.modified_barrowman:
        log.add("major", "rocket", "ModifiedBarrowman = True: RAS adds body lift (+35-110 % subsonic CNa, #28) that "
                "OpenRocket's Barrowman does not have; expect OpenRocket's CP well aft of RAS's", impact="stability")
    if not d.turbulence:  # #41: laminar to Re_x 5e5, and the roughness penalty mostly disappears
        L_in = sum(p.length for p in d.parts)
        cut = 1.0 - laminar_body_ratio(L_in * IN)
        rough = SURFACES[d.surface] > 0.0004
        log.add("warn", "rocket",  # always: fins at low Re can lose up to half their friction even on a long body
                f"Turbulence = False: RAS runs the boundary layer laminar to Re_x 5e5 (Prandtl-Schlichting), so body "
                f"friction is about {cut:.0%} lower at M0.3 on this {L_in:.1f} in rocket"
                + (f"; on '{d.surface}' it also drops most of the roughness penalty (up to -48 %)" if rough else "")
                + "; small fins read up to ~50 % laminar. OpenRocket is always fully turbulent: its CD reads higher",
                impact="drag")
    if d.sustainer_nozzle or d.booster1_nozzle or d.booster2_nozzle:
        log.add("info", "rocket", "nozzle exit diameters not written: OpenRocket's base drag has no nozzle input")
    if any(d.site.get(k) for k in ("Altitude", "RodLength", "WindSpeed")):
        log.add("info", "rocket", "launch site not written: OpenRocket keeps it per simulation, and a simulation "
                "needs a motor the CDX1 does not carry")
    devices = [str(d.recovery.get(f"DeviceType{k}")) for k in (1, 2)
               if str(d.recovery.get(f"DeviceType{k}", "None")) != "None"]
    if devices:  # audit M16: was dropped with no message
        log.add("info", "rocket", f"recovery ({', '.join(devices)}) not written: an OpenRocket parachute needs a "
                "packed position and mass the CDX1 does not carry, and it does not change OpenRocket's aerodynamics; "
                "add it in OpenRocket for descent", impact="descent")
    log.add("info", "rocket", "masses come from OpenRocket's default materials (a CDX1 has none): set component "
            "masses or overrides before trusting OpenRocket's CG and stability margin", impact="stability")
    if len(stages) > 3:
        log.add("warn", "rocket", f"{len(stages) - 1} boosters: RAS uses at most 2", impact="none")
    return Ras2OrResult(_write(stages, fin, name, d.comments.strip()), log, stages, fin)


def convert_cdx1_file(path: str | Path, log: IssueLog | None = None) -> Ras2OrResult:
    p = Path(path)
    return convert_design(read_string(p.read_text(encoding="utf-8-sig")), log, p.stem)
