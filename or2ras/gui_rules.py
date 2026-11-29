"""RASAero II GUI geometry rules, checked on a finished RasDesign (user 11-29: a file RAS's GUI cannot open or build
is not valid geometry). Source: the user's guide rasaero_ii_geometry_rules_complete.md ("guide §x") and the RASAero II
Users Manual; RAS reads a CDX1 without re-validating it (guide §4), so a violation can load and still be wrong.
Rules not yet confirmed in the GUI are listed in RAS_GEOMETRY_QUESTIONS.md.
"""
from __future__ import annotations

from .cdx1 import FIN_COUNTS, RasDesign, RasPart

GUIDES_OK = ("BodyTube", "FinCan", "Booster")  # guide §1 / §3.8: only these carry launch guides
FINS_OK = ("BodyTube", "FinCan", "BoatTail", "Booster")  # guide §3.3
EPS = 1e-6
SHOWN = 0.00005  # guide §2.1: dimensions are entered to 4 decimals; a value below this shows as 0 in the GUI


def _fin_rules(i: int, p: RasPart) -> list[str]:
    f, out = p.fin, []
    if f is None:
        return out
    tag = f"part {i + 1} {p.kind} fins"
    if p.kind not in FINS_OK:
        out.append(f"{tag}: a {p.kind} cannot carry fins (guide §3.3)")
    if f.count not in FIN_COUNTS:
        out.append(f"{tag}: {f.count} fins, RAS allows 3-8 (guide §3.3, #7)")
    if f.chord <= 0 or f.span <= 0 or f.thickness <= 0 or f.tip_chord < 0:
        out.append(f"{tag}: root chord, span, thickness must be > 0 and tip chord >= 0 (guide §3.3)")
    if f.sweep < -2000:
        out.append(f"{tag}: sweep {f.sweep:.4f} < -2000 (guide §3.3)")
    d_base = f.location  # CDX1 Location = root LE to the aft end of its part = the GUI's distance from base
    if d_base < -EPS or d_base > p.length + EPS:
        out.append(f"{tag}: distance from base {d_base:.4f} in outside 0..{p.length:.4f} (guide §3.3"
                   + ("; 'Fins can not begin before the start of the BoatTail', manual" if p.kind == "BoatTail" else "")
                   + ")")
    t, mc = f.thickness, (f.chord + f.tip_chord) / 2
    if f.airfoil == "Hexagonal" and not (t / 2 - EPS <= f.fx1 <= mc + EPS and t / 2 - EPS <= f.fx3 <= mc + EPS
                                         and f.fx1 + f.fx3 <= mc + EPS):
        out.append(f"{tag}: Hexagonal needs t/2 <= LE, TE diamond <= mean chord and LE + TE <= mean chord "
                   f"(LE {f.fx1:.4f}, TE {f.fx3:.4f}, t {t:.4f}, mean chord {mc:.4f}; guide §3.3, §6.6)")
    if f.airfoil == "Hexagonal Blunt Base" and not t / 2 - EPS <= f.fx1 <= mc / 2 + EPS:
        out.append(f"{tag}: Hexagonal Blunt Base needs t/2 <= LE diamond <= mean chord / 2 "
                   f"(LE {f.fx1:.4f}, t {t:.4f}, mean chord {mc:.4f}; guide §3.3)")
    if f.airfoil == "Double Wedge" and not t / 2 - EPS <= f.fx1 <= mc - t / 2 + EPS:
        out.append(f"{tag}: Double Wedge needs t/2 <= LE diamond <= mean chord - t/2 "
                   f"(LE {f.fx1:.4f}, t {t:.4f}, mean chord {mc:.4f}; guide §3.3)")
    if f.airfoil not in ("Subsonic NACA", "Rounded", "Square") and f.le_radius > t / 2 + EPS:
        out.append(f"{tag}: LE radius {f.le_radius:.4f} > t/2 {t / 2:.4f} (unchecked by RAS, guide §6.10)")
    return out


def gui_violations(d: RasDesign) -> list[str]:
    """Every guide rule the design breaks, as messages. Empty = buildable in RAS's GUI as far as the guide says."""
    ps, out = d.parts, []
    if not ps or ps[0].kind != "NoseCone" or sum(p.kind == "NoseCone" for p in ps) != 1:
        out.append("exactly one NoseCone, first (guide §2.1)")
    if sum(p.kind == "BoatTail" for p in ps) > 1:
        out.append("only one Boattail is allowed (guide §2.1, RAS message)")
    if len(d.boosters) > 2:
        out.append(f"{len(d.boosters)} Boosters, RAS allows 2 (guide §2.1; GUI crash #61)")
    first_b = next((i for i, p in enumerate(ps) if p.kind == "Booster"), len(ps))
    stage_d = 0.0  # widest outer diameter of the stage(s) ahead, skipping a BoatTail (guide §2.3)
    for i, p in enumerate(ps):
        prev = ps[i - 1] if i else None
        tag = f"part {i + 1} {p.kind}"
        if p.kind != "NoseCone" and p.length <= 0:
            out.append(f"{tag}: length must be > 0 (guide §3)")
        for name in ("length", "diameter", "rear_diameter", "inside_diameter", "shoulder_length"):
            v = getattr(p, name)
            if 0 < v < SHOWN:
                out.append(f"{tag}: {name} {v:g} in shows as 0 at RAS's 4 decimals (guide §2.1)")
        if i > first_b and p.kind != "Booster":
            out.append(f"{tag}: nothing but a Booster can follow a Booster (guide §2.2.6)")
        if prev is not None and prev.kind == "BoatTail" and p.kind != "Booster":
            out.append(f"{tag}: only a Booster can follow the Boattail (guide §2.2.5)")
        if p.kind not in GUIDES_OK and (p.lug_diameter or p.rail_diameter or p.shoe_area):
            out.append(f"{tag}: a {p.kind} cannot carry launch guides (guide §3.8)")
        if sum(bool(x) for x in (p.lug_diameter, p.rail_diameter, p.shoe_area)) > 1:
            out.append(f"{tag}: one launch-guide type per tube (guide §3.8)")
        if prev is not None and prev.fin is not None and p.kind in ("Transition", "FinCan", "Booster"):
            over = prev.fin.chord - prev.fin.location
            if over > EPS:
                out.append(f"{tag}: cannot follow {prev.kind} fins overhanging {over:.4f} in "
                           "('Fin Overhang prevents Inserting a transition here'; guide §2.2.7)")
        out += _fin_rules(i, p)
        if prev is not None and prev.fin is not None and p.fin is not None and p.kind in ("BodyTube", "BoatTail"):
            over = prev.fin.chord - prev.fin.location  # overhang onto this part is allowed, but not into its fins
            if over > EPS and (p.length <= over + EPS or p.length - p.fin.location < over - EPS):
                out.append(f"{tag} fins: start inside the {over:.4f} in overhang of the fins ahead (guide §3.2 "
                           "'Length must be strictly greater than the upstream overhang', §3.3)")
        if p.kind == "NoseCone":
            if p.blunt_radius > p.diameter / 2 + EPS:
                out.append(f"{tag}: tip radius {p.blunt_radius:.4f} > base radius (unchecked by RAS, guide §6.10)")
            if p.shape == "Power Law" and p.power_law is not None and not 0 <= p.power_law <= 1:
                out.append(f"{tag}: power-law n {p.power_law} outside 0..1 (guide §3.1)")
            if p.shape == "Elliptical" and p.length < p.diameter / 2 - EPS:
                out.append(f"{tag}: Elliptical L < D/2 errors in RAS (guide §3.1, #59)")
        elif p.kind == "Transition" and p.rear_diameter <= 0:
            out.append(f"{tag}: rear diameter must be > 0 (guide §3.5)")
        elif p.kind == "BoatTail" and not 0 < p.rear_diameter <= p.diameter - 0.001 + EPS:
            out.append(f"{tag}: rear diameter {p.rear_diameter:.4f} must be > 0 and <= front - 0.001 "
                       f"({p.diameter:.4f}; guide §3.6)")
        elif p.kind == "FinCan":
            if prev is None or prev.kind != "BodyTube" or prev.fin is not None:
                out.append(f"{tag}: 'A FinCan can only be added to a Body tube' without fins (guide §3.4)")
            if p.fin is None:
                out.append(f"{tag}: a FinCan needs fins (guide §3.4)")
            if p.diameter <= p.inside_diameter + EPS or p.shoulder_length <= 0:
                out.append(f"{tag}: needs OD > ID and shoulder > 0 (guide §3.4)")
            if prev is not None and p.length + p.shoulder_length >= prev.length - EPS:
                out.append(f"{tag}: length + shoulder {p.length + p.shoulder_length:.4f} >= its tube "
                           f"{prev.length:.4f}: negative exposed tube (guide §6.7)")
        elif p.kind == "Booster":
            if p.fin is None:
                out.append(f"{tag}: a Booster needs fins (guide §3.7)")
            if p.diameter < stage_d - EPS:
                out.append(f"{tag}: {p.diameter:.4f} in is narrower than the stage ahead {stage_d:.4f} (guide §3.7)")
            elif p.diameter > stage_d + EPS and p.shoulder_length <= 0:
                out.append(f"{tag}: wider than the stage ahead needs a transition length > 0 (guide §3.7)")
        if p.kind != "BoatTail":
            stage_d = p.diameter if p.kind == "Booster" else max(stage_d, p.rear_diameter if p.kind == "Transition"
                                                                   else p.diameter)
    if ps:  # nozzle exit vs stage base diameter (guide §3.8, unchecked by RAS)
        sus = ps[:first_b]
        base = (sus[-1].rear_diameter if sus and sus[-1].kind in ("BoatTail", "Transition") else
                sus[-1].diameter if sus else 0)
        for name, noz, bd in [("sustainer", d.sustainer_nozzle, base)] + [
                (f"booster {k + 1}", n, b.diameter) for k, (n, b) in
                enumerate(zip((d.booster1_nozzle, d.booster2_nozzle), d.boosters))]:
            if noz > bd + EPS:
                out.append(f"{name} nozzle exit {noz:.4f} > base diameter {bd:.4f} (unchecked by RAS, guide §3.8)")
    return out
