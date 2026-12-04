"""RASAero II GUI geometry rules, checked on a finished RasDesign (user 11-29: a file RAS's GUI cannot open or build
is not valid geometry). Source: the user's guide rasaero_ii_geometry_rules_complete.md ("guide §x") and the RASAero II
Users Manual; RAS reads a CDX1 without re-validating it (guide §4), so a violation can load and still be wrong.
The user's GUI checks (RAS_GEOMETRY_QUESTIONS.md G1-G13, 11-29) split the rules in two:
- gui_violations: RAS blocks Edit -> Save, changes the geometry on load, or computes the aero wrong;
- gui_edit_traps: the file opens, saves and computes as written, but a named Edit dialog locks its OK / Fins button
  (the toolbar's build-from-scratch locks, e.g. no Booster behind a fin overhang, do not reject a loaded file: G4).
"""

from __future__ import annotations

from .cdx1 import FIN_COUNTS, RasDesign, RasPart

# guide §1 / §3.8: only these parts carry launch guides
GUIDES_OK = ("BodyTube", "FinCan", "Booster")
# guide §3.3: only these parts carry fins
FINS_OK = ("BodyTube", "FinCan", "BoatTail", "Booster")
EPS = 1e-6
# guide §2.1: dimensions are entered to 4 decimals; a value below this shows as 0 in the GUI
SHOWN = 0.00005


def _fin_rules(i: int, p: RasPart) -> list[str]:
    """The fin set on part i: which parts take fins, the count, sizes, position and airfoil diamonds."""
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
    # CDX1 Location = root LE to the aft end of its part = the GUI's distance from base
    d_base = f.location
    if d_base < -EPS or d_base > p.length + EPS:
        # a BoatTail also gets the manual's own error message
        manual = "; 'Fins can not begin before the start of the BoatTail', manual" if p.kind == "BoatTail" else ""
        out.append(
            f"{tag}: distance from base {d_base:.4f} in outside 0..{p.length:.4f}: Edit -> Save blocked and the "
            f"aero uses this part's diameter at a station off it (guide §3.3, G5{manual})"
        )
    elif p.kind in ("BodyTube", "BoatTail") and round(d_base, 4) >= round(p.length, 4):
        # GUI check 12-03 (Lumina): distance from base equal to the tube length greys Save in the tube's Edit
        # dialog (a BoatTail's too); a FinCan or Booster with its fins at the front edge saves
        out.append(
            f"{tag}: distance from base {d_base:.4f} in equals the tube length: the leading edge is on the "
            "tube's front end and RAS greys Save in its Edit dialog (G5, GUI check 12-03)"
        )
    if p.kind == "BoatTail" and f.chord - f.location > EPS:
        out.append(
            f"{tag}: overhang {f.chord - f.location:.4f} in past the Boattail's rear: RAS extrapolates the taper "
            "for the root diameter at the trailing edge (G11)"
        )
    # the airfoil diamond lengths (fx1 = leading edge, fx3 = trailing edge) are bounded by
    # half the thickness and the mean chord
    t, mc = f.thickness, (f.chord + f.tip_chord) / 2
    hexagonal_ok = (t / 2 - EPS <= f.fx1 <= mc + EPS and t / 2 - EPS <= f.fx3 <= mc + EPS
                    and f.fx1 + f.fx3 <= mc + EPS)
    if f.airfoil == "Hexagonal" and not hexagonal_ok:
        out.append(
            f"{tag}: Hexagonal needs t/2 <= LE, TE diamond <= mean chord and LE + TE <= mean chord "
            f"(LE {f.fx1:.4f}, TE {f.fx3:.4f}, t {t:.4f}, mean chord {mc:.4f}; guide §3.3, §6.6)"
        )
    if f.airfoil == "Hexagonal Blunt Base" and not t / 2 - EPS <= f.fx1 <= mc / 2 + EPS:
        out.append(
            f"{tag}: Hexagonal Blunt Base needs t/2 <= LE diamond <= mean chord / 2 "
            f"(LE {f.fx1:.4f}, t {t:.4f}, mean chord {mc:.4f}; guide §3.3)"
        )
    if f.airfoil == "Double Wedge" and not t / 2 - EPS <= f.fx1 <= mc - t / 2 + EPS:
        out.append(
            f"{tag}: Double Wedge needs t/2 <= LE diamond <= mean chord - t/2 "
            f"(LE {f.fx1:.4f}, t {t:.4f}, mean chord {mc:.4f}; guide §3.3)"
        )
    if f.airfoil not in ("Subsonic NACA", "Rounded", "Square") and f.le_radius > t / 2 + EPS:
        out.append(f"{tag}: LE radius {f.le_radius:.4f} > t/2 {t / 2:.4f} (unchecked by RAS, guide §6.10)")
    return out


def gui_violations(d: RasDesign) -> list[str]:
    """Every rule the design breaks that makes RAS block a save, change the geometry or miscompute it."""
    return _check(d)[0]


def gui_edit_traps(d: RasDesign) -> list[str]:
    """Spots that open and compute fine but lock an Edit dialog in RAS's GUI (user GUI checks G4, G7, G9, G13)."""
    return _check(d)[1]


def base_diameters(d: RasDesign) -> list[float]:
    """Each stage's base diameter, sustainer first: the most its nozzle exit can be (guide §3.8).

    The sustainer's base is its last part's aft end (a BoatTail / Transition ends
    narrower); a Booster's is its own diameter.
    """
    ps = d.parts
    first_b = next((i for i, p in enumerate(ps) if p.kind == "Booster"), len(ps))
    sus = ps[:first_b]
    if not sus:
        base = 0.0
    elif sus[-1].kind in ("BoatTail", "Transition"):
        base = sus[-1].rear_diameter
    else:
        base = sus[-1].diameter
    return [base] + [b.diameter for b in d.boosters]


def _order_rules(i: int, ps: list[RasPart], first_b: int) -> tuple[list[str], list[str]]:
    """Part i's length and its place in the part order (what may follow a Booster or a BoatTail)."""
    p, out, trap = ps[i], [], []
    prev = ps[i - 1] if i else None
    tag = f"part {i + 1} {p.kind}"
    if p.kind != "NoseCone" and p.length <= 0:
        out.append(f"{tag}: length must be > 0 (guide §3)")
    for name in ("length", "diameter", "rear_diameter", "inside_diameter", "shoulder_length"):
        v = getattr(p, name)
        if 0 < v < SHOWN:
            trap.append(
                f"{tag}: {name} {v:g} in is kept on load but rounds to 0 if this part is saved from its "
                "Edit dialog (4 decimals; guide §2.1, G9)"
            )
    # G2/G3/G14: a BoatTail after the last Booster, or a Transition / BodyTube after any Booster, opens, edits
    # and is modelled with that booster's stage; a Booster after a BoatTail is misplaced (Location skips
    # BoatTail parts, not Transitions). Source: guide §2.2.6
    after_last_booster = not any(q.kind == "Booster" for q in ps[i + 1 :])
    tail_ok = p.kind in ("Transition", "BodyTube") or (p.kind == "BoatTail" and after_last_booster)
    if i > first_b and p.kind != "Booster" and not tail_ok:
        out.append(
            f"{tag}: nothing but a Booster can follow a Booster, except a BodyTube / Transition, or a "
            "BoatTail after the last one"
        )
    if prev is None:
        return out, trap
    if i > first_b and p.kind == "Booster" and prev.kind == "BoatTail":
        out.append(f"{tag}: placed after a BoatTail, whose length RAS leaves out of the Booster's Location (G2)")
    # A Booster right behind the NoseCone (sustainer = nose only) is fine: the engine runs it like the one-body
    # twin (#62) and the GUI opens, edits and saves it (G16 answered 12-01, RAS GUI edit pass), so no trap.
    if prev.kind == "BoatTail" and p.kind != "Booster" and i <= first_b:
        out.append(f"{tag}: only a Booster can follow the Boattail (guide §2.2.5)")
    return out, trap


def _guide_rules(tag: str, p: RasPart) -> list[str]:
    """Launch lug / rail guide / rail shoe rules for one part (guide §3.8)."""
    out = []
    if p.kind not in GUIDES_OK and (p.lug_diameter or p.rail_diameter or p.shoe_area):
        out.append(f"{tag}: a {p.kind} cannot carry launch guides (guide §3.8)")
    for what, od, size in (("lug", p.lug_diameter, p.lug_length), ("rail guide", p.rail_diameter, p.rail_height)):
        # probed 11-29 (#65): a lug's drag uses only its OD; a rail's needs both
        if (od > 0) != (size > 0):
            effect = "charges the full lug drag" if od > 0 and what == "lug" else "adds no drag"
            out.append(
                f"{tag}: {what} {od:g} x {size:g} in has one size 0; RAS needs both > 0 (guide §3.8, Manual "
                f"pp. 17-19) and silently {effect} (#65)"
            )
    if sum(bool(x) for x in (p.lug_diameter, p.rail_diameter, p.shoe_area)) > 1:
        out.append(f"{tag}: one launch-guide type per tube (guide §3.8)")
    return out


def _overhang(part: RasPart) -> float:
    """How far a part's fins reach past its aft end, in inches (0 or less when they end on the part)."""
    return part.fin.chord - part.fin.location


def _overhang_rules(i: int, ps: list[RasPart]) -> list[str]:
    """Edit traps from fins ahead of part i whose trailing edge overhangs their part's aft end (G4/G7/G13/G17)."""
    part, traps = ps[i], []
    previous = ps[i - 1] if i else None
    tag = f"part {i + 1} {part.kind}"
    previous_has_fins = previous is not None and previous.fin is not None

    # Fins overhanging straight into a Transition, FinCan or Booster: RAS opens and runs the file,
    # but locks OK in the fins' Edit dialog.
    # sources: guide §2.2.7; GUI checks G4 (lock) and G7 (transition diameter)
    if previous_has_fins and part.kind in ("Transition", "FinCan", "Booster"):
        overhang = _overhang(previous)
        if overhang > EPS:
            message = (
                f"{tag}: behind {previous.kind} fins overhanging {overhang:.4f} in: opens and runs, but OK in "
                "those fins' Edit dialog stays disabled until the overhang is 0"
            )
            if part.kind == "Transition":
                message += "; RAS takes the overhang's body diameter from the tube, not the transition"
            traps.append(message)

    # Fins overhanging onto the finless BodyTube right behind, ending on it: OK locks there too (G20, RAS GUI
    # 12-03: Nimitz part 5, also with the Booster shoulder 0 or the tip inside the root). The converter folds such
    # a tube into the finned one (body.py _merge_overhung_tubes); this catches the tubes it leaves.
    if previous_has_fins and part.kind == "BodyTube" and part.fin is None:
        overhang = _overhang(previous)
        if EPS < overhang <= part.length + EPS:
            traps.append(
                f"{tag}: behind {previous.kind} fins overhanging {overhang:.4f} in onto this tube: opens and runs, "
                "but OK in those fins' Edit dialog stays disabled until the overhang is 0 (RAS_GEOMETRY_QUESTIONS G20)"
            )

    # The same overhang can reach across short finless tubes into a Transition or Booster (audit C7.5).
    # A FinCan overlays the tube ahead of it, so it is left out. GUI-checked 12-01 (G17, RAS GUI save pass):
    # OK in the fins' Edit dialog is locked here too, and the finless tube under the overhang has Fins greyed.
    finned, gap = i - 1, 0.0
    while finned > 0 and ps[finned].kind == "BodyTube" and ps[finned].fin is None:
        gap += ps[finned].length
        finned -= 1
    crosses_a_tube = finned < i - 1 and ps[finned].fin is not None
    if part.kind in ("Transition", "Booster") and crosses_a_tube:
        reach = _overhang(ps[finned]) - gap
        if reach > EPS:
            traps.append(
                f"{tag}: the part {finned + 1} fins overhang {reach:.4f} in past the {gap:.4f} in of finless "
                "tube behind them into this part: opens and runs, but OK in those fins' Edit dialog stays "
                "disabled until the overhang is 0 (RAS_GEOMETRY_QUESTIONS G17)"
            )

    # An overhang onto a finned BodyTube or BoatTail is allowed, but not into that part's own fins.
    # sources: guide §3.2, §3.3; GUI check G13
    if previous_has_fins and part.fin is not None and part.kind in ("BodyTube", "BoatTail"):
        overhang = _overhang(previous)
        part_too_short = part.length <= overhang + EPS
        fins_start_inside = part.length - part.fin.location < overhang - EPS
        if overhang > EPS and (part_too_short or fins_start_inside):
            traps.append(
                f"{tag} fins: start inside the {overhang:.4f} in overhang of the fins ahead: opens and runs, "
                "but this tube's Fins button is disabled in Edit; RAS adds no "
                "fin-on-fin interference"
            )
    return traps


def _kind_rules(tag: str, p: RasPart, prev: RasPart | None, stage_d: float) -> tuple[list[str], list[str]]:
    """The rules of p's own part type (NoseCone, Transition, BoatTail, FinCan, Booster).

    stage_d is the diameter a Booster inherits as its Prev. Stage Diameter.
    """
    out, trap = [], []
    if p.kind == "NoseCone":
        if p.length <= 0 or p.diameter <= 0:
            out.append(f"{tag}: length and diameter must be > 0 (guide §3.1)")
        if p.blunt_radius > p.diameter / 2 + EPS:
            out.append(f"{tag}: tip radius {p.blunt_radius:.4f} > base radius (unchecked by RAS, guide §6.10)")
        if p.shape == "Power Law" and p.power_law is not None and not 0 <= p.power_law <= 1:
            out.append(f"{tag}: power-law n {p.power_law} outside 0..1 (guide §3.1)")
        if p.shape == "Elliptical" and p.length < p.diameter / 2 - EPS:
            out.append(f"{tag}: Elliptical L < D/2 errors in RAS (guide §3.1, #59)")
    elif p.kind == "Transition" and p.rear_diameter <= 0:
        out.append(f"{tag}: rear diameter must be > 0 (guide §3.5)")
    elif p.kind == "Transition" and prev is not None:
        # RAS takes the fore diameter from the part ahead; probed 11-29 (#64): an
        # equal rear errors "Value was either too large or too small for a Decimal"
        gap = abs(p.rear_diameter - prev.aft_diameter)
        if gap < EPS:
            out.append(f"{tag}: rear diameter equals the {prev.aft_diameter:.4f} in ahead; RAS errors (#64)")
        elif gap < SHOWN:
            trap.append(
                f"{tag}: rear diameter {gap:g} in off the diameter ahead runs, but saving it from its "
                "Edit dialog rounds it equal, which RAS errors on (4 decimals, #64)"
            )
    elif p.kind == "BoatTail" and not 0 < p.rear_diameter <= p.diameter - 0.001 + EPS:
        out.append(
            f"{tag}: rear diameter {p.rear_diameter:.4f} must be > 0 and <= front - 0.001 "
            f"({p.diameter:.4f}; guide §3.6)"
        )
    elif p.kind == "FinCan":
        if prev is None or prev.kind != "BodyTube" or prev.fin is not None:
            out.append(f"{tag}: 'A FinCan can only be added to a Body tube' without fins (guide §3.4)")
        if p.fin is None:
            out.append(f"{tag}: a FinCan needs fins (guide §3.4)")
        if p.diameter <= p.inside_diameter + EPS or p.shoulder_length <= 0:
            out.append(f"{tag}: needs OD > ID and shoulder > 0 (guide §3.4)")
        if prev is not None and p.length + p.shoulder_length >= prev.length - EPS:
            out.append(
                f"{tag}: length + shoulder {p.length + p.shoulder_length:.4f} >= its tube "
                f"{prev.length:.4f}: negative exposed tube (guide §6.7)"
            )
    elif p.kind == "Booster":
        if p.fin is None:
            out.append(f"{tag}: a Booster needs fins (guide §3.7)")
        if p.diameter < stage_d - EPS:
            out.append(
                f"{tag}: {p.diameter:.4f} in is narrower than the stage ahead {stage_d:.4f}: with no "
                "transition length RAS widens it on load, with one Edit -> Save is blocked and the aero "
                "has a plain step down (guide §3.7, G6)"
            )
        elif p.diameter > stage_d + EPS and p.shoulder_length <= 0:
            out.append(f"{tag}: wider than the stage ahead needs a transition length > 0 (guide §3.7)")
    return out, trap


def _check(d: RasDesign) -> tuple[list[str], list[str]]:
    """(violations, edit traps) of the whole design: the whole-rocket rules, then each part's, then the nozzles."""
    ps, out, trap = d.parts, [], []
    if not ps or ps[0].kind != "NoseCone" or sum(p.kind == "NoseCone" for p in ps) != 1:
        out.append("exactly one NoseCone, first (guide §2.1)")
    if sum(p.kind == "BoatTail" for p in ps) > 1:
        out.append("only one Boattail is allowed (guide §2.1, RAS message)")
    if len(d.boosters) > 2:
        out.append(f"{len(d.boosters)} Boosters, RAS allows 2 (guide §2.1; GUI crash #61)")
    first_b = next((i for i, p in enumerate(ps) if p.kind == "Booster"), len(ps))
    # the diameter a Booster inherits as its Prev. Stage Diameter: the aft end of the last part ahead, skipping
    # a BoatTail (guide §2.3; G15: booster 2 shows the flare's rear). Not the widest part: a sustainer that
    # narrows through a Transition hands its narrow end on (audit C7.1)
    stage_d = 0.0
    for i, p in enumerate(ps):
        tag = f"part {i + 1} {p.kind}"
        o, t = _order_rules(i, ps, first_b)
        out += o
        trap += t
        out += _guide_rules(tag, p)
        trap += _overhang_rules(i, ps)
        out += _fin_rules(i, p)
        o, t = _kind_rules(tag, p, ps[i - 1] if i else None, stage_d)
        out += o
        trap += t
        if p.kind != "BoatTail":
            stage_d = p.aft_diameter
    # nozzle exit vs stage base diameter (guide §3.8, unchecked by RAS)
    if ps:
        nozzles = (d.sustainer_nozzle, d.booster1_nozzle, d.booster2_nozzle)
        for k, (noz, bd) in enumerate(zip(nozzles, base_diameters(d))):
            name = f"booster {k}" if k else "sustainer"
            if noz > bd + EPS:
                out.append(
                    f"{name} nozzle exit {noz:.4f} > base diameter {bd:.4f}: RAS does not check it and its "
                    "power-on base drag goes negative (guide §3.8, G12)"
                )
    return out, trap
