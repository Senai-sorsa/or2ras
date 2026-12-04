"""OpenRocket component tree -> RASAero II design.

Every RASAero rule used here was checked against RASAero's own solver (tools/probes, RAS_QUESTIONS.md):
- a part's diameter flows from upstream: a BodyTube can never change diameter, only a Transition / BoatTail /
  FinCan / Booster can; a plain step in OpenRocket must become one of those or be ignored;
- each RAS part holds at most one fin set, one launch lug and one rail guide, so OpenRocket tubes carrying more
  are cut into consecutive RAS BodyTubes (exact: RAS sums the parts, and fin Location may overhang its part);
- fin Location = distance from the part's aft end to the root LE (in); fins only on BodyTube / FinCan /
  BoatTail / Booster (on a NoseCone or Transition RAS returns nonsense);
- fin count must be 3..8; a Transition with aft == fore diameter crashes RAS;
- boosters count only in the "stack" configuration (at most 2: RAS's GUI crashes on a 3rd, #61), and a
  booster without fins divides by zero.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path

from .cdx1 import RasDesign, RasPart, write_string
from .decisions import Choice, Custom, Decision, Resolver
from .gui_rules import gui_edit_traps, gui_violations
from .issues import IssueLog
from .ork import OrkRocket, load
from .steps.common import (  # noqa: F401  re-exported: callers and tests import them from here
    FINCAN_MAX_GROWTH,
    IN,
    MIN_SHOULDER_IN,
    RAS_SMOOTH_KS_IN,
    STEP_RAMP_DEG,
    TOL_IN,
    ConversionError,
    _d,
    _FinGroup,
    _Ids,
    _in,
    _Piece,
    _place,
)
from .steps.attach import AttachMixin
from .steps.body import BodyMixin
from .steps.fincan import FinCanMixin
from .steps.fins import FinsMixin
from .steps.nose import NoseMixin
from .steps.notes import NotesMixin
from .steps.settings import SettingsMixin
from .steps.stages import StagesMixin


# Every shape nose.profile knows; anything else is rejected up front in _check_sizes,
# because guessing a profile would silently change the part's volume and so its drag
OR_SHAPES = ("conical", "ogive", "ellipsoid", "power", "parabolic", "haack")
# Every size tag (metres) a component can carry; nothing real is over 100 m (real files peak at 3.7 m)
SIZE_TAGS = ("thickness", "radius", "outerradius", "innerradius", "foreradius", "aftradius", "foreshoulderradius",
             "foreshoulderlength", "aftshoulderradius", "aftshoulderlength", "diameter", "outerdiameter",
             "innerdiameter", "height", "baseheight", "flangeheight", "screwheight", "rootchord", "tipchord",
             "sweeplength", "tabheight", "tablength", "instanceseparation", "linelength", "packedlength", "packedradius")


def _float(v: str) -> float | None:
    """The number in v, or None if it is not one."""
    try:
        return float(v)
    except ValueError:
        return None


@dataclass
class ConversionResult:
    """Everything one conversion produced: the design, its CDX1 text and the log."""

    design: RasDesign
    xml: str
    issues: IssueLog
    decisions: list[Decision]
    rocket: OrkRocket
    # RASAero configuration to analyse: "sustainer" or "stack" (boosters attached)
    config: str
    # (RAS part, OpenRocket source)
    mapping: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when nothing in the log is an error."""
        return self.issues.count("error") == 0


# ---------------------------------------------------------------- public API


def convert_file(path: str | Path, resolver: Resolver | None = None, log: IssueLog | None = None) -> ConversionResult:
    """Read an .ork file and convert it (see convert_tree for the arguments)."""
    log = log if log is not None else IssueLog(echo=False)
    rocket = load(path, log)
    return convert_tree(rocket, resolver, log, source=Path(path).name)


def convert_tree(
    rocket: OrkRocket, resolver: Resolver | None = None, log: IssueLog | None = None, source: str = ""
) -> ConversionResult:
    """Convert a loaded OpenRocket rocket to a RASAero design.

    Args:
        rocket (OrkRocket): The parsed .ork.
        resolver (Resolver): Answers the choices; None takes every recommended one.
        log (IssueLog): Where the notes go; None makes a quiet one.
        source (str): File name for the CDX1 comments.

    Returns:
        ConversionResult: The design, its XML, the log and the decisions made.
    """
    # No resolver = take every recommended answer (what the CLI's -y does); the API and the tests rely on it
    resolver = resolver or Resolver("recommended")
    conv = _Converter(rocket, resolver, log if log is not None else IssueLog(echo=False))
    design, config = conv.run(source)
    xml = write_string(design)
    return ConversionResult(design, xml, conv.log, conv.res.made, rocket, config, conv.mapping)


# ---------------------------------------------------------------- the converter


class _Converter(NoseMixin, BodyMixin, FinCanMixin, AttachMixin, FinsMixin, StagesMixin, SettingsMixin, NotesMixin):
    """Runs the steps in or2ras/steps/ in order and holds the state they share.

    Each mixin is one step of the conversion in its own module, so a reviewer can read one kind of RAS part at
    a time. They share the attributes set in __init__ (plus dref and sim_name, set by the body and settings
    steps) and the ask() helper below.
    """

    def __init__(self, rocket: OrkRocket, res: Resolver, log: IssueLog) -> None:
        self.rk, self.res, self.log = rocket, res, log
        # Keeps decision ids unique: two OpenRocket fin sets both named "Fins" get "...:Fins" and "...:Fins#2"
        self.ids = _Ids()
        # (RAS part, OpenRocket source) pairs, filled at the end of run() for the log's part table
        self.mapping: list[tuple[str, str]] = []
        # Highest Mach in OpenRocket's stored simulations (None if none); the airfoil choice and supersonic note use it
        self.max_mach = rocket.sim_conditions.get("max_mach")
        # Inches a too-short elliptical nose was lengthened by (steps/nose.py): every station behind it,
        # so also each CG measured from the tip, moves aft by this much
        self.nose_added_in = 0.0
        # (area m^2, ks m) per part, for the surface finish
        self.wet: list[tuple[float, float]] = []
        # The RAS part written just before the body piece being converted (steps/body.py), for the FinCan shoulder
        self.ahead: RasPart | None = None
        self._groups_cache: list[_FinGroup] = []
        # (name, shape, written as, V_RAS - V_OR in^3, fix) for the shape notes
        self.shape_dv: list[tuple[str, str, str, float, str]] = []

    def ask(self, base: str, name: str, title: str, why: str, choices: list[Choice], rec: str,
            custom: Custom | None = None) -> str:
        """Ask one choice and return the picked key.

        Every non-exact conversion goes through here, so the user is always given the choice (user 11-29). The
        Resolver decides how: a terminal prompt, a GUI page, or the recommended answer (-y).

        Args:
            base (str): Choice kind, e.g. "fin-overhang".
            name (str): The OpenRocket part it is about; with base it makes
                the unique decision id.
            title (str): One-line question.
            why (str): What RAS does that makes the choice necessary.
            choices (list[Choice]): The options.
            rec (str): Key of the recommended option.
            custom (Custom | None): A typed value the question also takes (fin can shoulder angle).
        """
        return self.res.ask(Decision(self.ids(base, name), title, why, choices, rec, custom=custom))

    # ------------------------------------------------------------ top level

    def _check_sizes(self) -> None:
        """Reject impossible geometry up front instead of crashing in the maths (fuzz: radius 0, 1e308, inf)."""
        for st in self.rk.stages:
            for c in st.all():
                sizes = (("length", c.length), ("fore radius", c.fore_r), ("aft radius", c.aft_r))
                for what, v in sizes:
                    # metres; nothing real is 100 m
                    if not math.isfinite(v) or abs(v) > 100.0:
                        raise ConversionError(f"{c.name}: {what} {v!r} m is not a plausible size")
                    # plan C: a negative transition aft radius was written to RAS as a negative diameter
                    if v < 0:
                        raise ConversionError(f"{c.name}: {what} is {v} m; OpenRocket allows no negative size")
                # A tube with no radius has no reference area to scale RAS's coefficients by
                if c.tag == "bodytube" and min(c.fore_r, c.aft_r) <= 0:
                    raise ConversionError(
                        f"{c.name}: body tube radius is {min(c.fore_r, c.aft_r)} m; "
                        "set a positive radius in OpenRocket"
                    )
                # Read the shape the way steps/nose.py and steps/body.py do:
                # any case, and an empty tag falls back to a known default
                # (audit H4: "Ogive" or <shape/> was rejected here)
                shape = (c.text("shape") or "ogive").lower()
                if c.tag in ("nosecone", "transition") and shape not in OR_SHAPES:
                    raise ConversionError(f"{c.name}: unknown OpenRocket shape {c.text('shape', '')!r}")
                # fuzz: a 1e9 m fin chord, lug, rail button, inner tube or parachute was written to RAS as-is,
                # and an inf or nan fin size became 0 with no error
                fin = c.tag.endswith("finset")
                for tag in SIZE_TAGS:
                    v = _float(c.text(tag, "0"))
                    if v is not None and (not math.isfinite(v) or abs(v) > 100.0):
                        raise ConversionError(f"{c.name}: {'fin ' if fin else ''}{tag} {v!r} m is not a plausible size")
                # OpenRocket's own setters never store these negative (a swept-forward fin has a negative sweep)
                if fin:
                    for tag in ("thickness", "rootchord", "tipchord", "height"):
                        v = _float(c.text(tag, "0"))
                        if v is not None and v < 0:
                            raise ConversionError(f"{c.name}: fin {tag} is {v} m; OpenRocket allows no negative size")

    def run(self, source: str) -> tuple[RasDesign, str]:
        """Do the whole conversion and return (design, RAS configuration).

        Order: check sizes, plan the stages, build the sustainer's parts
        (steps/body.py), then each booster (steps/stages.py), place them all
        nose to tail, then the rocket-wide fields (steps/settings.py), the
        drag notes and finally the GUI-rule check.
        """
        rk = self.rk
        self._check_sizes()
        self._rocket_level_notes()
        # Which OpenRocket stages become the sustainer and which the boosters: [sustainer, booster 1, booster 2],
        # each a list of OpenRocket stages. Never more than 2 boosters: RAS's GUI crashes opening a 3rd (#61)
        stages = self._stage_plan()

        # --- Sustainer ---
        # RAS has one sustainer body, so every merged top stage's parts go into it, nose first
        body = [c for st in stages[0] for c in st.body]
        parts, aft_d = self._body(body)

        # --- Boosters ---
        boosters = []
        # A sustainer BoatTail with a booster behind it is nested inside the booster
        nest = parts[-1] if len(stages) > 1 and parts[-1].kind == "BoatTail" else None
        if nest:
            # RAS nests the tail in the booster; its shoulder starts from the tube (#34)
            aft_d = nest.diameter
        # One entry per RAS booster. When the stage plan put several OpenRocket stages in one group
        # (see _stage_plan for why), that group becomes a single booster holding all their parts, in order
        merged = []
        for group in stages[1:]:
            if len(group) == 1:
                merged.append(group[0])
                continue
            merged_name = " + ".join(g.name for g in group)
            merged_body = [c for g in group for c in g.body]
            merged.append(replace(group[0], name=merged_name, body=merged_body))
        for i, st in enumerate(merged, 1):
            # The next booster's diameter: a flaring tail wider than it would break GUI rule G6,
            # so the flare choice in _booster needs to know it (None for the lowest booster)
            nxt = self._booster_d(merged[i]) if i < len(merged) else None
            # Only the lowest booster ends the rocket: RAS allows one BoatTail, as the last part only
            # ahead: the part right in front of this booster (fins under its shoulder may cut the cone from it)
            ahead = boosters[-1] if boosters else parts[-1]
            b, aft_d = self._booster(st, aft_d, i, last=i == len(stages) - 1, next_d=nxt, ahead=ahead)
            boosters += b

        # Notes on the sustainer's own aft end, then on the whole stack's
        self._overhang_note(parts[-1], "the sustainer's")
        self._shape_notes(parts)
        if boosters:
            self._notch_note(parts[-1], max(p.diameter for p in parts + boosters))
            self._overhang_note(boosters[-1], "the stack's")

        # --- Place everything nose to tail ---
        # A nested sustainer BoatTail adds no stack length in _place (it sits inside the booster, as in RAS's
        # own files), so the booster is lengthened by the tail and then moved back by it after placing
        parts += boosters
        # keep the booster fins / aft end at OR's stations (#34)
        if nest:
            boosters[0].length += nest.length
        _place(parts)
        # and its shoulder lift behind the tail, where OR has it
        if nest:
            boosters[0].location += nest.length
        design = RasDesign(parts)
        # user 11-29: RAS's GUI crashes opening a 3rd Booster ("Index was outside the bounds"): never write one
        assert len(design.boosters) <= 2, "or2ras built more than 2 RAS Boosters"

        # --- Rocket-wide fields ---
        # None of these change the geometry: each is one CDX1 field for the whole rocket (steps/settings.py)
        design.surface = self._surface()
        self._analysis_settings(design)
        # the pick first: the nozzle exit OpenRocket 26.11 saves is per motor configuration
        self._pick_simulation()
        self._nozzles(design, stages)
        design.site = self._site()
        design.recovery = self._recovery()
        design.simulation = self._simulation(design, stages)
        design.comments = f"Converted from {source or rk.name} by or2ras (OpenRocket {rk.or_version})."

        # --- Notes and GUI checks ---
        self._lug_notes(parts)
        self._front_edge_fins(parts)
        self._tiny_overhangs(parts)
        # user 11-29: a file RAS's GUI cannot open or build is not valid geometry; RAS loads a CDX1 without
        # re-validating it (guide §4), so check the guide's GUI rules here (open points: RAS_GEOMETRY_QUESTIONS.md).
        # A violation is major (the GUI blocks or rewrites the part); an edit trap only bites if the part is edited
        for v in gui_violations(design):
            self.log.add("major", "RAS GUI", f"RAS's GUI blocks or changes this: {v}")
        for v in gui_edit_traps(design):
            self.log.add("warn", "RAS GUI edit", v)
        for p in parts:
            self.mapping.append((p.kind, p.source))
        # Boosters only count in RAS's "stack" configuration, so the log tells the user which one to analyse
        return design, ("stack" if boosters else "sustainer")
