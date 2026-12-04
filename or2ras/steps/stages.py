"""Multi-stage: which OpenRocket stages become RAS Boosters; each booster's shoulder, fins and tail.

RAS models staging very differently from OpenRocket. The top stage (the
sustainer) is a normal body, but each lower stage is a single "Booster" part:
one cylinder with an optional shoulder in front, one fin set and one launch
guide entry. RAS limits worked around here:

- at most 2 Boosters (the GUI crashes opening a 3rd);
- every Booster needs fins (RAS divides by zero on a finless one);
- a Booster's own boattail fields are drawn but ignored by the aero, so a
  real tail is written as a separate BoatTail part when it can be;
- one fin set per Booster; extra sets go on finned BodyTubes behind it,
  which RAS counts as part of the same stage.
"""

from __future__ import annotations

import math

from ..cdx1 import RasPart
from ..decisions import Choice
from ..ork import FIN_TAGS, Stage
from .body import SLEEVE_TAGS
from .common import (
    TOL_IN,
    STEP_RAMP_DEG,
    MIN_SHOULDER_IN,
    ConversionError,
    _d,
    _in,
    _FinGroup,
)


class StagesMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _stage_plan(self) -> list[list[Stage]]:
        """Group OpenRocket stages into [sustainer, booster1, booster2] (each a list of merged stages)."""
        st = self.rk.stages
        # A single-stage rocket needs no plan
        if len(st) == 1:
            return [[st[0]]]
        # Collect the reasons RAS Boosters would not fit this rocket; any
        # reason makes "merge" (one stacked body) the recommended answer
        finned = [any(c.tag in FIN_TAGS for c in s.all()) for s in st]
        reasons = []
        if not all(finned[1:]):
            reasons.append(
                "a booster stage has no fins (RASAero divides by zero on a finless booster)"
            )
        # An empty lower stage (OpenRocket's own export refuses it, RASAeroExport.error10) has nothing to make
        # a Booster from, so "boosters" is not offered at all: every answer offered must give a file (12-01)
        empty = [s.name for s in st[1:] if not any(c.length > 1e-9 for c in s.body)]
        if empty:
            reasons.append(f"stage {', '.join(repr(n) for n in empty)} has no body parts to make a Booster from")
        # A finless top stage is fine for RAS (#29: the stack is the merged
        # body exactly), so the staging is kept and only noted
        if not finned[0]:
            self.log.add(
                "info",
                "stages",
                "the top stage has no fins: in RASAero the sustainer alone is nose-only "
                "and unstable (true after separation); analyse the full stack for the launch",
            )
        # #61: RAS's engine runs any number of Boosters, but its GUI crashes opening a 3rd ("Index was outside the
        # bounds of the array", user 11-29) and the manual (p.32) allows two: a file RAS cannot open is not valid
        if len(st) > 3:
            reasons.append(
                f"{len(st)} stages: RASAero opens at most a sustainer + 2 boosters (manual p.32)"
            )
        # Boosters are recommended when they fit because they keep the staging
        # for RAS's flight sim; merging keeps the exact geometry but no staging
        rec = "merge" if reasons else "boosters"
        why = (
            "RASAero has one sustainer plus at most 2 Booster parts, each a single tube with one fin set. "
            + (
                "Here: " + "; ".join(reasons) + "."
                if reasons
                else "All stages fit that model."
            )
        )
        pick = self.ask(
            "stages",
            "",
            f"{len(st)} OpenRocket stages",
            why,
            ([] if empty else [
                Choice(
                    "boosters",
                    "Sustainer + RAS Boosters" + (" (2 kept)" if len(st) > 3 else ""),
                    "keeps staging "
                    "for RASAero flight sims; each booster becomes one tube with its largest fin set"
                    + (
                        "; the lowest stages merge into booster 2"
                        if len(st) > 3
                        else ""
                    ),
                ),
            ]) + [
                Choice(
                    "merge",
                    "One sustainer (all stages stacked)",
                    "exact full-stack geometry for aero; no staging",
                ),
            ],
            rec,
        )
        if pick == "merge":
            self.log.add(
                "info",
                "stages",
                "all stages converted as one RAS sustainer body (no staging in RAS)",
            )
            return [st]
        # More than 2 boosters: keep the first and stack all the lower stages
        # into the second, since RAS only opens two
        if len(st) > 3:
            self.log.add(
                "major",
                "stages",
                f"only 2 of {len(st) - 1} boosters kept; the lowest stages are merged "
                "into booster 2",
                impact="drag+stability",
            )
            return [[st[0]], [st[1]], st[2:]]
        return [[s] for s in st]

    @staticmethod
    def _booster_d(st: Stage) -> float | None:
        """The RAS Booster diameter of a stage: its widest tube (or widest part if it has no tube)."""
        body = [c for c in st.body if c.length > 1e-9]
        if not body:
            return None
        tubes = [c for c in body if c.tag == "bodytube"]
        return max(
            (_d(c.aft_r) for c in tubes),
            default=max(_d(max(c.fore_r, c.aft_r)) for c in body),
        )

    def _booster(
        self,
        st: Stage,
        up_d: float,
        i: int,
        last: bool = True,
        next_d: float | None = None,
        ahead: RasPart | None = None,
    ) -> tuple[list[RasPart], float]:
        """Convert one lower stage into a RAS Booster and any parts behind it.

        Args:
            st (Stage): The OpenRocket stage (or merged stages).
            up_d (float): Aft diameter of the stage above, in inches.
            i (int): Booster number (1 or 2), for the log.
            last (bool): Whether this is the lowest booster.
            next_d (float | None): Diameter of the booster below, if any.
            ahead (RasPart | None): The part right in front of this booster
                (a fin-front question may cut the shoulder from it).

        Returns:
            tuple[list[RasPart], float]: The Booster, then any finned
                BodyTubes and tail part behind it, and the aft diameter in
                inches.

        Raises:
            ConversionError: If the stage has no body.
        """
        body = [c for c in st.body if c.length > 1e-9]
        if not body:
            raise ConversionError(f"booster stage '{st.name}' has no body")
        # A base-drag-hack cone at the rocket's base (the last booster) is dropped as on the sustainer
        # (body.py): not airframe geometry. Keeping it would need a neck + flare behind a Booster, which
        # is not GUI-checked, so drop is the only answer here (audit M7: it was silently written as
        # extra Booster cylinder). hack_m is its length, kept free of fins and taken off the Booster.
        hack_m = 0.0
        if last and len(body) > 1 and self._is_base_drag_hack(body[-1]):
            hack = body.pop()
            hack_m = hack.length
            self.ask(
                "cd-override",
                hack.name,
                f"'{hack.name}': OpenRocket 'base drag hack' cone",
                f"A cone hanging behind the base by its {_d(hack.fore_r):.3f} in tip: an OpenRocket "
                "drag trick, not part of the airframe.",
                [Choice("drop", "Drop it: the rocket ends at its base", "the real airframe's outline")],
                "drop",
            )
            self.log.add(
                "info",
                hack.name,
                "base-drag-hack cone dropped: not airframe geometry (a cone hanging from the base by its tip)",
            )
        for c in body:
            self.wet.append((self._lateral_area(c), c.roughness))
        d = self._booster_d(st)
        self._booster_width_notes(st, body, d)
        # Start with the whole stage length; the shoulder, tail and finned
        # tubes are taken off it at the end
        p = RasPart("Booster", _in(st.length), d, source=f"stage '{st.name}'")
        sh = self._booster_shoulder(st, p, body, d, up_d)
        tail_part, tail_m = self._booster_tail(st, p, body, d, last, next_d)
        tubes, guides, counts = self._booster_fins(st, p, d, i, sh, tail_m + hack_m)
        self._booster_guides(st, p, tubes, guides, counts)
        # probed (RAS_QUESTIONS #1): RAS adds ShoulderLength in front of Length, so Length excludes shoulder and tail
        p.length -= (
            sh
            + (tail_part.length if tail_part else p.boattail_length)
            + sum(t.length for t in tubes)
            + _in(hack_m)
        )
        if p.length < MIN_SHOULDER_IN:
            self.log.add(
                "warn",
                st.name,
                f"booster cylinder only {p.length:.2f} in after shoulder / tail; "
                f"set to {MIN_SHOULDER_IN} in (rocket {MIN_SHOULDER_IN - p.length:.2f} in longer)",
                impact="drag+stability",
            )
            p.length = MIN_SHOULDER_IN
        # Fins that start under the shoulder (their distance from base is past the cylinder: G5)
        if p.fin is not None and p.fin.location > p.length + 1e-6:
            self._booster_front_fins(st, p, ahead)
        # Summary of how the stage was written
        self.log.add(
            "info",
            st.name,
            # A narrower booster's shoulder is written but adds no length (#42),
            # so it is reported as written, not as the sh taken off the length
            f"stage -> RAS Booster {i}: shoulder {p.shoulder_length:.2f} in"
            + (" (adds no length, #42)" if p.shoulder_length and not sh else "")
            + f" + cylinder {p.length:.2f} in"
            + "".join(f" + finned BodyTube {t.length:.2f} in" for t in tubes)
            + (
                f" + {tail_part.kind} {tail_part.length:.2f} in"
                if tail_part
                else f" + boattail fields {p.boattail_length:.2f} in"
                if p.boattail_length
                else ""
            )
            + "; analyse with the 'stack' configuration",
        )
        return [p] + tubes + ([tail_part] if tail_part else []), (
            tail_part.rear_diameter if tail_part else d
        )

    def _booster_width_notes(self, st: Stage, body, d: float) -> None:
        """Report body that the Booster's one diameter d (inches) misdraws, instead of changing it silently."""
        # A RAS Booster has one diameter. Narrower tubes behind the last full-width tube are the tail
        # (_booster_tail reports them); narrower tubes in front of it are widened, so they are reported here
        last_full = max((k for k, c in enumerate(body) if c.tag == "bodytube" and _d(c.aft_r) >= d - TOL_IN),
                        default=0)
        for c in body[:last_full]:
            if c.tag == "bodytube" and _d(c.aft_r) < d - TOL_IN:
                self.log.add(
                    "warn",
                    c.name,
                    f"{_d(c.aft_r):.3f} in tube in booster stage '{st.name}' written at the Booster's "
                    f"{d:.3f} in (a RAS Booster has one diameter): {_in(c.length):.2f} in of body is wider than drawn",
                    impact="drag+stability",
                )
        # An inner part sticking out of a booster tube (a fin-can sleeve drawn as a coupler) is asked about on the
        # sustainer (body.py _sleeves). A Booster has one diameter and a FinCan behind one is not GUI-checked, so
        # here it stays inside, as OpenRocket treats it, and is reported
        for tube in (c for c in body if c.tag == "bodytube"):
            for part in tube.walk():
                outer_d = _d(part.num("outerradius") or 0.0)
                sticks_out = outer_d > _d(tube.aft_r) + TOL_IN
                if part is not tube and part.tag in SLEEVE_TAGS and part.length > 1e-9 and sticks_out:
                    self.log.add(
                        "warn",
                        part.name,
                        f"sticks out of booster tube '{tube.name}' ({outer_d:.3f} in over {_d(tube.aft_r):.3f} in) "
                        "but left out, as OpenRocket does: a RAS Booster has one diameter",
                        impact="drag+stability",
                    )

    def _booster_shoulder(self, st: Stage, p: RasPart, body, d: float, up_d: float) -> float:
        """Write the Booster's shoulder: its change of diameter from the stage above (inches).

        Returns sh, how much of the stage length the shoulder takes (0 when the
        booster is narrower: that shoulder adds no length, #42).
        """
        # Manual p.32: a booster of another diameter gets a conic transition of
        # the entered length; sh is how much of the stage length that takes
        sh = 0.0
        if d < up_d - TOL_IN:
            # probed (RAS_QUESTIONS #42): with no ShoulderLength RAS ignores a narrower Diameter (uses the stage
            # above); with one it uses it, adds no length and gives the down-ramp no lift = OR's lift-free step (#32).
            # The shoulder is the stage's own narrowing transition if it starts with one, else 1 in, and never
            # more than half the booster.
            lead = (
                body[0]
                if body[0].tag == "transition" and body[0].aft_r < body[0].fore_r
                else None
            )
            p.shoulder_length = min(_in(lead.length) if lead else 1.0, p.length / 2)
            p.inside_diameter = up_d
            self.log.add(
                "warn" if lead else "info",
                st.name,
                f"booster ({d:.3f} in) narrower than the stage above ({up_d:.3f} in): written with a "
                f"{p.shoulder_length:.2f} in shoulder so RAS uses the narrow diameter (without one it would "
                "silently use the wider one). RAS gives the step no lift, like OpenRocket"
                + (
                    f"; OpenRocket's narrowing transition '{lead.name}' does lift (negative), RAS's does not"
                    if lead
                    else ""
                ),
                impact="stability" if lead else "none",
            )
        elif d > up_d + TOL_IN:
            # Wider than the stage above: the shoulder is the stage's own
            # flaring transition if it starts with one, else a STEP_RAMP_DEG
            # cone over the diameter change
            p.inside_diameter = up_d
            lead = (
                body[0]
                if body[0].tag == "transition" and body[0].aft_r > body[0].fore_r
                else None
            )
            sh = (
                _in(lead.length)
                if lead
                else abs(d - up_d) / 2 / math.tan(math.radians(STEP_RAMP_DEG))
            )
            if sh < MIN_SHOULDER_IN:
                self.log.add(
                    "warn",
                    st.name,
                    f"booster shoulder {sh:.2f} in raised to {MIN_SHOULDER_IN} in "
                    "(a shorter RAS shoulder is a near-vertical ramp: huge supersonic wave drag)",
                    impact="drag",
                )
                sh = MIN_SHOULDER_IN
            p.shoulder_length = sh
        return sh

    def _booster_front_fins(self, st: Stage, p: RasPart, ahead: RasPart | None) -> None:
        """Make room for fins that start under the Booster's shoulder (RAS greys Edit -> Save for them, G5).

        OpenRocket has a flat step where a wider booster starts; RAS needs a shoulder cone there (guide §3.7), and
        or2ras carves it out of the stage's front, where these fins start. Headless probe 12-03 (HANDOFF 6(a)),
        RAS stack aero against the blocked file's, which has the exact fin station:
          ahead: cut the cone from the end of the tube in front: CP within 0.15 in, CNa and CD equal; only the
                 sustainer alone gets the cone's length shorter (in RAS the shoulder drops with the booster)
          shift: fins moved back onto the cylinder: CP 0.4-0.6 in aft (stability overstated)
          short: the cone shortened to end at the fins: a steep cone, supersonic CD +10 % (26 deg) to +50 % (45 deg)
        The first feasible one is recommended in that order. With none feasible the file stays as built (G5 major).
        """
        sh = p.shoulder_length
        over = p.fin.location - p.length  # how far the root leading edge reaches into the shoulder [in]
        left = sh - over  # shoulder length in front of the fins [in]
        rise = (p.diameter - p.inside_diameter) / 2  # the cone's radial height [in], for its angle
        options = []
        # The tube in front must keep MIN_SHOULDER_IN, and its own fins must end clear of the cut
        if (
            ahead is not None
            and ahead.kind == "BodyTube"
            and abs(ahead.diameter - p.inside_diameter) < TOL_IN
            and ahead.length - sh >= MIN_SHOULDER_IN
            and (ahead.fin is None or ahead.fin.location - ahead.fin.chord >= sh - 1e-6)
        ):
            options.append(("ahead", "Cut the shoulder from the end of the tube in front",
                            f"fins and stack outline exact; the sustainer alone is {sh:.2f} in shorter "
                            "(the shoulder drops with the booster)"))
        # Moved back, the root must still end on the cylinder
        if p.length - p.fin.chord >= -1e-6:
            options.append(("shift", f"Move the fins {over:.2f} in back onto the booster's cylinder",
                            "CP a little aft of OpenRocket's: stability overstated"))
        # A shorter cone needs some shoulder left in front of the fins
        if left > 0.05:
            angle = math.degrees(math.atan(rise / left))
            options.append(("short", f"Shorten the shoulder to {left:.2f} in",
                            f"a {angle:.0f} deg cone: RAS's supersonic drag rises (wave drag)"))
        if not options:
            self.log.add("major", st.name,
                         f"booster fins start {over:.2f} in inside its {sh:.2f} in shoulder and cannot be moved: "
                         "RAS's GUI will not save an edit of them (G5)", impact="stability")
            return
        pick = self.ask(
            "booster-shoulder",
            st.name,
            f"booster '{st.name}' fins start {over:.2f} in inside its {sh:.2f} in shoulder",
            "OpenRocket has a flat step here; RAS needs a shoulder cone in front of a wider booster, and fins "
            "cannot sit on it (Edit -> Save is greyed for them).",
            [Choice(k, label + ("" if n == 0 else " (non-recommended)"), why)
             for n, (k, label, why) in enumerate(options)],
            options[0][0],
        )
        # Apply the pick; the stack length stays the same in every case
        if pick == "ahead":
            ahead.length -= sh
            if ahead.fin is not None:
                ahead.fin.location -= sh
            p.length += sh
            msg = f"shoulder cut from the end of '{ahead.source}' in front, so the fins keep their station"
        elif pick == "shift":
            p.fin.location = p.length
            msg = f"fins moved {over:.2f} in back, to the front of the cylinder"
        else:
            p.shoulder_length, p.length = left, p.length + over
            msg = f"shoulder shortened to {left:.2f} in, ending at the fins"
        self.log.add("warn", st.name, f"booster fins started {over:.2f} in inside the {sh:.2f} in shoulder: {msg}",
                     impact="stability" if pick == "shift" else "drag")

    def _booster_tail(
        self, st: Stage, p: RasPart, body, d: float, last: bool, next_d: float | None
    ) -> tuple[RasPart | None, float]:
        """Write what sits behind the last full-width tube: a boattail or a flare.

        Returns the RAS part written after the Booster (None when there is none
        or it goes in the Booster's own fields) and its length in metres, which
        the fin placement must leave free.
        """
        tail = []
        for c in reversed(body):
            if c.tag == "bodytube" and _d(c.aft_r) >= d - TOL_IN:
                break
            tail.append(c)
        if not tail:
            return None, 0.0
        # tail[0] is the last component, so its aft end is the rear diameter
        rear = _d(tail[0].aft_r)
        bt_len = _in(sum(c.length for c in tail))
        if rear < d - TOL_IN and not last:
            # A narrowing tail on an upper booster is hidden inside the next
            # booster's shoulder when stacked, so it is dropped
            self.log.add(
                "warn",
                st.name,
                f"booster tail ({bt_len:.2f} in to {rear:.3f} in) dropped: it sits "
                "inside the next booster's shoulder in the stack",
                impact="drag",
            )
            return None, 0.0
        if rear < d - TOL_IN:
            return self._booster_boattail(st, p, tail, d, rear, bt_len)
        if rear > d + TOL_IN:
            into_narrow = not last and next_d is not None and next_d < rear - TOL_IN
            return self._booster_flare(st, tail, d, rear, bt_len, into_narrow)
        return None, 0.0

    def _booster_boattail(
        self, st: Stage, p: RasPart, tail, d: float, rear: float, bt_len: float
    ) -> tuple[RasPart | None, float]:
        """The last booster narrows aft: a BoatTail part after it, or the Booster's own boattail fields."""
        tail_part = None
        tail_m = sum(c.length for c in tail)
        # user GUI check 11-29 (RAS_GEOMETRY_QUESTIONS G2): a BoatTail part after the LAST Booster opens,
        # edits and saves, and the aero models it with that booster stage (#19). The Booster's own Boattail
        # fields also open (G1), but the aero ignores them (#19, guide §6 bug #4) and they add no length (G8).
        # Only the last booster gets here: a later Booster's Location skips a BoatTail (G2).
        # The BoatTail part is recommended because RAS's aero actually sees it.
        pick = self.ask(
            "booster-tail",
            st.name,
            f"booster '{st.name}' ends in a boattail ({bt_len:.2f} in, "
            f"{d:.3f} -> {rear:.3f} in)",
            "A BoatTail part after the last Booster opens and edits "
            "in RAS's GUI and its drag is modelled; the Booster's own boattail fields are "
            "drawn but RAS's aerodynamics ignore them (base drag as a cylinder, rocket shorter).",
            [
                Choice(
                    "boattail-part",
                    "BoatTail part after the booster",
                    "exact tail, drag modelled (#19); GUI-checked (G2)",
                ),
                Choice(
                    "booster-fields",
                    "Booster boattail fields (non-recommended)",
                    "drawn, but RAS's aero sees a cylinder ending at the tail's start (G8)",
                ),
            ],
            "boattail-part",
        )
        if pick == "boattail-part":
            tail_part = RasPart(
                "BoatTail",
                bt_len,
                d,
                rear_diameter=rear,
                source=f"stage '{st.name}' tail",
            )
        else:
            p.boattail_length, p.rear_diameter = bt_len, rear
        # Sources stay here, not in the user's log (plan 11-30 E): the BoatTail part was GUI-checked (G2,
        # RAS_QUESTIONS #19); the Booster's own boattail fields are ignored by RAS's aero (#19, guide §6 bug #4, G8)
        self.log.add(
            "warn",
            st.name,
            f"booster boattail {bt_len:.2f} in to {rear:.3f} in "
            + (
                "written as a BoatTail part after the last booster. "
                "Do not add another Booster behind it in RAS: its Location skips a BoatTail"
                if pick == "boattail-part"
                else "written in the Booster's boattail fields: RAS's "
                "aerodynamics ignore them and the aero rocket ends at the tail's start"
            ),
            impact="drag",
        )
        if any(c.tag == "bodytube" for c in tail):
            self.log.add(
                "warn",
                st.name,
                "booster tail has steps / small tubes; modelled as one boattail "
                f"{bt_len:.2f} in to {rear:.3f} in",
                impact="drag",
            )
        return tail_part, tail_m

    def _booster_flare(
        self, st: Stage, tail, d: float, rear: float, bt_len: float, into_narrow: bool
    ) -> tuple[RasPart | None, float]:
        """A booster widens aft: a Transition after it, or the flare dropped to a cylinder.

        into_narrow: the next booster is narrower than the flare's rear (G6), so the cylinder is recommended.
        """
        tail_part, tail_m = None, 0.0
        # probed 11-29 (RAS_QUESTIONS #60): a Transition after the last Booster runs in the stack config and
        # RAS then uses the flare's aft diameter as reference; a BoatTail widening aft gives negative CD.
        # User GUI check 11-29 (G3): it opens, draws, computes and Edit -> Save works. Between two Boosters
        # (G15): it opens, booster 2's Prev. Stage Diameter is the flare's rear and its OD is kept; the engine
        # gives the single-body twin exactly (#62 case 4). The next booster starts from the flare's rear;
        # if it is narrower than that rear it breaks G6, so then the cylinder is recommended.
        # Otherwise the Transition is recommended: it is the exact flare.
        pick = self.ask(
            "booster-flare",
            st.name,
            f"booster '{st.name}' ends in a flare ({bt_len:.2f} in, "
            f"{d:.3f} -> {rear:.3f} in)",
            # Sources (G3, G15 GUI checks; RAS_QUESTIONS #60) stay in the comments, not on the page (plan 11-30 E)
            "A Transition after a Booster opens and edits in RAS's "
            "GUI (its toolbar cannot insert one, but the file is valid). RAS then uses "
            "the flare's aft diameter as reference diameter.",
            [
                Choice(
                    "transition",
                    "Transition after the booster",
                    "exact flare geometry; opens in RAS's GUI",
                ),
                Choice(
                    "cylinder",
                    "Booster cylinder (non-recommended)",
                    f"flare dropped, its length kept as {d:.3f} in cylinder",
                ),
            ],
            "cylinder" if into_narrow else "transition",
        )
        if pick == "transition":
            tail_m = sum(c.length for c in tail)
            tail_part = RasPart(
                "Transition",
                bt_len,
                d,
                rear_diameter=rear,
                source=f"stage '{st.name}' flare",
            )
        self.log.add(
            "warn",
            st.name,
            f"booster flare {d:.3f} -> {rear:.3f} in "
            + (
                "written as a Transition after the booster"
                if pick == "transition"
                else "dropped: written as plain cylinder"
            ),
            impact="drag+stability",
        )
        return tail_part, tail_m

    def _booster_parts(
        self, st: Stage
    ) -> tuple[list[_FinGroup], dict[str, tuple[str, float, float]], dict[str, int]]:
        """Collect a booster stage's fin sets and launch guides, in body order.

        groups: fin sets (identical sets at one station merged, as in attach.py);
        guides: the first lug / rail found, by kind (name, size, size); counts: instances of each kind.
        """
        groups: list[_FinGroup] = []
        guides: dict[str, tuple[str, float, float]] = {}
        counts: dict[str, int] = {}
        # _fin_count compares fin sizes within this stage only
        self._groups_cache = groups
        for c in (a for b in st.body for a in b.walk() if a.parent is not None):
            if c.tag == "tubefinset":
                # a booster's only fins: no 'drop' (RAS divides by zero on a finless booster), as for fin-count
                only = not groups and not any(
                    a.tag in FIN_TAGS and a.tag != "tubefinset"
                    for b in st.body
                    for a in b.walk()
                )
                g = self._tube_fins(c, required=only)
                if g is not None:
                    groups.append(g)
            elif c.tag in FIN_TAGS:
                n = int(c.num("fincount", 1)) or 1
                same = next((g for g in groups if self._same_fins(g.lead, c)), None)
                if same:
                    same.comps.append(c)
                    same.count += n
                else:
                    groups.append(_FinGroup([c], n, c.x))
            elif c.tag in ("launchlug", "railbutton"):
                kind = "lug" if c.tag == "launchlug" else "rail"
                size = self._guide_size(c)
                if size is not None:
                    counts[kind] = counts.get(kind, 0) + int(
                        c.num("instancecount", 1) or 1
                    )
                    guides.setdefault(kind, (c.name, *size))
        return groups, guides, counts

    def _booster_keep_one(self, st: Stage, groups: list[_FinGroup], sh: float, end_x: float, fits: bool) -> _FinGroup:
        """Keep one fin set on the Booster (the 'drop' pick or no other way), log a major for each dropped set."""
        # keep the largest set whose root lies on the Booster's cylinder: one reaching ahead of it or past its
        # end would be the only set left and still break G5 (fuzz 11-29: the valid set was dropped for it).
        # Sort key: sets that fit the cylinder first (False < True), then the largest total fin area.
        front = st.aft_x - st.length
        groups.sort(
            key=lambda g: (
                _in(g.le_x - front) < sh - 1e-6
                or g.root_span()[1] > end_x + 1e-9,
                -g.count * g.planform_area(),
            )
        )
        for g in groups[1:]:
            self.log.add(
                "major",
                g.name,
                f"dropped: a RAS booster carries one fin set (kept "
                f"'{groups[0].name}')"
                + (
                    ""
                    if fits
                    else "; keeping it on a BodyTube after the booster needs "
                    "the sets one behind the other, inside the stage"
                ),
                impact="drag+stability",
            )
        return groups[0]

    def _booster_fins(
        self, st: Stage, p: RasPart, d: float, i: int, sh: float, tail_m: float
    ) -> tuple[list[RasPart], dict[str, tuple[str, float, float]], dict[str, int]]:
        """Put the stage's fins on the Booster (extra sets on finned BodyTubes behind it, G14).

        Returns those BodyTubes, the first launch lug / rail found by kind
        (name, size, size) and the instance count of each kind.
        """
        # tubes: finned BodyTubes written behind the Booster
        groups, guides, counts = self._booster_parts(st)
        tubes: list[RasPart] = []
        if not groups:
            self.log.add(
                "error",
                st.name,
                "booster without fins: RASAero divides by zero on it",
                impact="drag+stability",
                fix="Re-run and pick 'merge' at the stages choice.",
            )
        else:
            groups[:] = self._combine(groups)
            # G14/G14b (user GUI check + answer 11-29): a finned BodyTube after a Booster opens and belongs to that
            # booster's stage (RAS cuts stages only at Booster parts; it drops with the booster, no 3rd stage). So
            # fin sets one behind the other each keep their own part: the Booster ends at the next set's root LE.
            chain = sorted(groups, key=lambda g: g.le_x)
            # The Booster's cylinder ends where the tail part begins
            end_x = st.aft_x - tail_m
            # Each extra fin set starts a new BodyTube at its root leading edge
            cuts = [g.le_x for g in chain[1:]]
            # That only works when: there is more than one set; the sets do
            # not overlap; the Booster keeps at least MIN_SHOULDER_IN of
            # cylinder behind its shoulder; its own fins start on the Booster
            # (fins under the shoulder are fixed later by the booster-shoulder
            # question, G5); and every set ends before the tail
            fits = (
                len(chain) > 1
                and all(
                    a.root_span()[1] <= b.le_x + 1e-9 for a, b in zip(chain, chain[1:])
                )
                and _in(cuts[0] - (st.aft_x - st.length)) - sh >= MIN_SHOULDER_IN
                and _in(chain[0].le_x - (st.aft_x - st.length)) >= -1e-6
                and cuts[-1] < end_x - 1e-9
                and chain[-1].root_span()[1] <= end_x + 1e-9
            )
            # A single set needs no question; keeping every set on its own
            # tube is recommended because no fins are lost
            pick = "drop"
            if fits:
                names = ", ".join(f"'{g.name}'" for g in chain)
                pick = self.ask(
                    "booster-fins",
                    st.name,
                    f"booster '{st.name}' has {len(chain)} fin sets one behind "
                    f"the other ({names})",
                    "A RAS Booster carries one fin set. A BodyTube with fins after "
                    "a Booster opens in RAS's GUI and is part of that booster's stage: it drops "
                    "with the booster. The GUI draws each tube as its own box.",
                    [
                        Choice(
                            "tube",
                            "BodyTube per extra fin set behind the Booster",
                            "every fin set kept at its station",
                        ),
                        Choice(
                            "drop",
                            "keep only the largest fin set (non-recommended)",
                            "the other fin sets are dropped",
                        ),
                    ],
                    "tube",
                )
            if pick == "tube":
                # Each extra set's tube runs from its leading edge to the next
                # set's (the last one to the tail); the first set stays on the
                # Booster, which ends at the first cut
                for g, x0, x1 in zip(chain[1:], cuts, cuts[1:] + [end_x]):
                    self._check_spacing(g)
                    t = RasPart(
                        "BodyTube",
                        _in(x1 - x0),
                        d,
                        source=f"stage '{st.name}' fins '{g.name}'",
                    )
                    t.fin = self._fin(g, x1)
                    tubes.append(t)
                keep, fin_aft = chain[0], cuts[0]
                self.log.add(
                    "warn",
                    st.name,
                    f"booster fin sets {', '.join(repr(g.name) for g in chain[1:])} written "
                    f"on {len(tubes)} BodyTube(s) after Booster {i} (same stage, drops with it; "
                    "RAS draws them as separate boxes). Launch guides stay on the Booster only: RAS would "
                    "add a 2nd set on the tube to the stage's drag",
                    impact="none",
                )
            else:
                keep, fin_aft = self._booster_keep_one(st, groups, sh, end_x, fits), end_x
            self._check_spacing(keep)
            # The Booster's fins cannot be dropped, so no "drop" choice is
            # offered for them later (see _fin_count)
            keep.required = True
            p.fin = self._fin(keep, fin_aft)
            if p.fin is None:
                self.log.add(
                    "error",
                    st.name,
                    "booster left without fins: RASAero divides by zero on it",
                    impact="drag+stability",
                )
        return tubes, guides, counts

    def _booster_guides(self, st: Stage, p: RasPart, tubes: list[RasPart], guides, counts) -> None:
        """Write the stage's launch lug / rail guide on the Booster or the first tube behind it."""
        # RAS allows one launch-guide type per part (rail, lug, shoe or none;
        # guide §3.8, Manual p.17). The Booster takes the lug; a rail guide as
        # well goes on a G14 tube behind it, else it is dropped. Where it sits
        # does not matter, since RAS's lug / rail drag ignores position
        # (RAS_QUESTIONS #15).
        # One entry is a pair of guides sized by the first one found (Manual
        # pp. 17-19), so any other count is written as 2 with a warning
        for kind, n in counts.items():
            if n != 2:
                what = "launch lug" if kind == "lug" else "rail guide"
                self.log.add(
                    "warn",
                    guides[kind][0],
                    f"{n} {what}(s) on booster '{st.name}': its one RASAero entry "
                    f"is a pair, so RAS counts 2",
                    impact="drag",
                )
        if "lug" in guides:
            p.lug_diameter, p.lug_length = guides["lug"][1:]
        if "rail" in guides:
            # The rail goes on the Booster unless it already has the lug; then
            # on the first finned tube behind it, if there is one
            host = p if "lug" not in guides else (tubes[0] if tubes else None)
            if host is None:
                self.log.add(
                    "warn",
                    guides["rail"][0],
                    f"dropped: booster '{st.name}' also has launch lug "
                    f"'{guides['lug'][0]}' and a RAS part takes one launch-guide type (guide §3.8)",
                    impact="drag",
                )
            else:
                host.rail_diameter, host.rail_height = guides["rail"][1:]
