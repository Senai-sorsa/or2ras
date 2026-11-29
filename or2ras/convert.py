"""OpenRocket component tree -> RASAero II design.

Every RASAero rule used here was checked against RASAero's own solver (tools/probes, RAS_QUESTIONS.md):
- a part's diameter flows from upstream: a BodyTube can never change diameter, only a Transition / BoatTail /
  FinCan / Booster can; a plain step in OpenRocket must become one of those or be ignored;
- each RAS part holds at most one fin set, one launch lug and one rail guide, so OpenRocket tubes carrying more
  are cut into consecutive RAS BodyTubes (exact: RAS sums the parts, and fin Location may overhang its part);
- fin Location = distance from the part's aft end to the root LE (in); fins only on BodyTube / FinCan /
  BoatTail / Booster (on a NoseCone or Transition RAS returns nonsense);
- fin count must be 3..8; a Transition with aft == fore diameter crashes RAS;
- boosters count only in the "stack" configuration (at most 2: RAS's GUI crashes on a 3rd, #61), and a booster without fins divides by zero.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path

from .cdx1 import RasDesign, write_string
from .decisions import Choice, Decision, Resolver
from .gui_rules import gui_edit_traps, gui_violations
from .issues import IssueLog
from .ork import OrkRocket, load
from .steps.common import (  # noqa: F401  re-exported: callers and tests import them from here
    FINCAN_MAX_GROWTH, IN, MIN_SHOULDER_IN, RAS_SMOOTH_KS_IN, STEP_RAMP_DEG, TOL_IN, ConversionError, _d, _FinGroup,
    _Ids, _in, _Piece, _place)
from .steps.attach import AttachMixin
from .steps.body import BodyMixin
from .steps.fincan import FinCanMixin
from .steps.fins import FinsMixin
from .steps.nose import NoseMixin
from .steps.notes import NotesMixin
from .steps.settings import SettingsMixin
from .steps.stages import StagesMixin


OR_SHAPES = ("conical", "ogive", "ellipsoid", "power", "parabolic", "haack")  # every shape nose.profile knows


def _float(v: str) -> float | None:
    try:
        return float(v)
    except ValueError:
        return None


TINY_OVERHANG_IN = 0.01  # 0.25 mm: below build precision, e.g. OR example Pods' 2.54e-4 m strake offset


@dataclass
class ConversionResult:
    design: RasDesign
    xml: str
    issues: IssueLog
    decisions: list[Decision]
    rocket: OrkRocket
    config: str  # RASAero configuration to analyse: "sustainer" or "stack" (boosters attached)
    mapping: list[tuple[str, str]] = field(default_factory=list)  # (RAS part, OpenRocket source)

    @property
    def ok(self) -> bool:
        return self.issues.count("error") == 0


# ---------------------------------------------------------------- public API


def convert_file(path: str | Path, resolver: Resolver | None = None, log: IssueLog | None = None,
                 nozzle_in: float | None = None, rasp_eng: str | Path | None = None) -> ConversionResult:
    log = log if log is not None else IssueLog(echo=False)
    rocket = load(path, log)
    return convert_tree(rocket, resolver, log, nozzle_in, source=Path(path).name, rasp_eng=rasp_eng)


def convert_tree(rocket: OrkRocket, resolver: Resolver | None = None, log: IssueLog | None = None,
                 nozzle_in: float | None = None, source: str = "", rasp_eng: str | Path | None = None
                 ) -> ConversionResult:
    """rasp_eng: RASAero's motor list for the flight simulation's engine names (None = where RAS keeps it)."""
    conv = _Converter(rocket, resolver or Resolver("recommended"), log if log is not None else IssueLog(echo=False))
    conv.rasp_eng = rasp_eng
    design, config = conv.run(nozzle_in, source)
    xml = write_string(design)
    return ConversionResult(design, xml, conv.log, conv.res.made, rocket, config, conv.mapping)


# ---------------------------------------------------------------- the converter


class _Converter(NoseMixin, BodyMixin, FinCanMixin, AttachMixin, FinsMixin, StagesMixin, SettingsMixin,
                 NotesMixin):
    """Runs the steps in or2ras/steps/ in order and holds the state they share."""

    def __init__(self, rocket: OrkRocket, res: Resolver, log: IssueLog) -> None:
        self.rk, self.res, self.log = rocket, res, log
        self.ids = _Ids()
        self.mapping: list[tuple[str, str]] = []
        self.max_mach = rocket.sim_conditions.get("max_mach")
        self.wet: list[tuple[float, float]] = []  # (area m^2, ks m) for the surface finish
        self._groups_cache: list[_FinGroup] = []
        self.rasp_eng: str | Path | None = None
        self.shape_dv: list[tuple[str, str, str, float, str]] = []  # (name, shape, written as, V_RAS - V_OR in^3, fix)

    def _tiny_overhangs(self, parts: list) -> None:
        """A fin trailing edge a hair past its part's aft end, before a Transition / FinCan / Booster: the file opens and
        runs, but RAS's Edit dialog for those fins keeps OK disabled until the overhang is 0 (user GUI check G4). Kept
        exact by default (geometry first); snapping flush is a warned option for users who will edit in the GUI."""
        for prev, nxt in zip(parts, parts[1:]):
            f = prev.fin
            over = f.chord - f.location if f is not None else 0.0
            if not 1e-6 < over <= TINY_OVERHANG_IN or nxt.kind not in ("Transition", "FinCan", "Booster"):
                continue
            pick = self.ask("fin-overhang", prev.source, f"fins on '{prev.source}' overhang its aft end by {over:.4f} in "
                            f"({over * 25.4:.2f} mm), right in front of a {nxt.kind}",
                            "RASAero opens and runs the file, but its Edit dialog for these fins keeps OK disabled "
                            "while any overhang sits in front of a Transition / FinCan / Booster (guide §2.2.7, G4).", [
                                Choice("keep", "Keep the overhang (exact)", "the fins cannot be re-saved from RAS's "
                                       "Edit dialog"),
                                Choice("flush", "Snap the fins flush (non-recommended)",
                                       f"moves the fins {over:.4f} in forward so they can be edited in RAS's GUI")],
                            "keep")
            if pick == "flush":
                f.location = f.chord
                self.log.add("warn", prev.source, f"fins moved {over:.4f} in forward to sit flush with the aft end "
                             f"(GUI rule, guide §2.2.7; RAS_GEOMETRY_QUESTIONS G4)", impact="minor")

    def ask(self, base: str, name: str, title: str, why: str, choices: list[Choice], rec: str) -> str:
        return self.res.ask(Decision(self.ids(base, name), title, why, choices, rec))

    # ------------------------------------------------------------ top level

    def _check_sizes(self) -> None:
        """Reject impossible geometry up front instead of crashing in the maths (fuzz: radius 0, 1e308, inf)."""
        for st in self.rk.stages:
            for c in st.all():
                for what, v in (("length", c.length), ("fore radius", c.fore_r), ("aft radius", c.aft_r)):
                    if not math.isfinite(v) or abs(v) > 100.0:  # metres; nothing real is 100 m
                        raise ConversionError(f"{c.name}: {what} {v!r} m is not a plausible size")
                    if v < 0:  # plan C: a negative transition aft radius was written to RAS as a negative diameter
                        raise ConversionError(f"{c.name}: {what} is {v} m; OpenRocket allows no negative size")
                if c.tag == "bodytube" and min(c.fore_r, c.aft_r) <= 0:
                    raise ConversionError(f"{c.name}: body tube radius is {min(c.fore_r, c.aft_r)} m; "
                                          "set a positive radius in OpenRocket")
                if c.tag in ("nosecone", "transition") and c.text("shape", "ogive") not in OR_SHAPES:
                    raise ConversionError(f"{c.name}: unknown OpenRocket shape {c.text('shape', '')!r}")
                if c.tag.endswith("finset"):  # OpenRocket's own setters never store these negative
                    for tag in ("thickness", "rootchord", "tipchord", "height"):
                        v = _float(c.text(tag, "0"))
                        if v is not None and v < 0:
                            raise ConversionError(f"{c.name}: fin {tag} is {v} m; OpenRocket allows no negative size")

    def run(self, nozzle_in: float | None, source: str) -> tuple[RasDesign, str]:
        rk = self.rk
        self._check_sizes()
        self._rocket_level_notes()
        stages = self._stage_plan()
        body = [c for st in stages[0] for c in st.body]
        parts, aft_d = self._body(body)
        boosters = []
        nest = parts[-1] if len(stages) > 1 and parts[-1].kind == "BoatTail" else None
        if nest:
            aft_d = nest.diameter  # RAS nests the tail in the booster; its shoulder starts from the tube (#34)
        merged = [group[0] if len(group) == 1 else replace(  # merged lowest stages: one booster of all their parts
            group[0], name=" + ".join(g.name for g in group), body=[c for g in group for c in g.body])
            for group in stages[1:]]
        for i, st in enumerate(merged, 1):
            nxt = self._booster_d(merged[i]) if i < len(merged) else None
            b, aft_d = self._booster(st, aft_d, i, last=i == len(stages) - 1, next_d=nxt)
            boosters += b
        self._overhang_note(parts[-1], "the sustainer's")
        self._shape_notes(parts)
        if boosters:
            self._notch_note(parts[-1], max(p.diameter for p in parts + boosters))
            self._overhang_note(boosters[-1], "the stack's")
        parts += boosters
        if nest:  # keep the booster fins / aft end at OR's stations (#34)
            boosters[0].length += nest.length
        _place(parts)
        if nest:  # and its shoulder lift behind the tail, where OR has it
            boosters[0].location += nest.length
        design = RasDesign(parts)
        # user 11-29: RAS's GUI crashes opening a 3rd Booster ("Index was outside the bounds"): never write one
        assert len(design.boosters) <= 2, "or2ras built more than 2 RAS Boosters"
        design.surface = self._surface()
        self._analysis_settings(design)
        self._nozzle(design, nozzle_in, len(boosters))
        design.site = self._site()
        design.recovery = self._recovery()
        design.simulation = self._simulation(design, stages)
        design.comments = f"Converted from {source or rk.name} by or2ras (OpenRocket {rk.or_version})."
        self._lug_notes(parts)
        self._tiny_overhangs(parts)
        # user 11-29: a file RAS's GUI cannot open or build is not valid geometry; RAS loads a CDX1 without
        # re-validating it (guide §4), so check the guide's GUI rules here (open points: RAS_GEOMETRY_QUESTIONS.md)
        for v in gui_violations(design):
            self.log.add("major", "RAS GUI", f"RAS's GUI blocks or changes this: {v}")
        for v in gui_edit_traps(design):
            self.log.add("warn", "RAS GUI edit", v)
        for p in parts:
            self.mapping.append((p.kind, p.source))
        return design, ("stack" if boosters else "sustainer")
