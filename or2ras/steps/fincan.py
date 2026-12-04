"""Diameter steps: a step up becomes a RAS FinCan, a conical ramp, or is ignored.

OpenRocket lets a tube simply be wider or narrower than the part in front of
it, with a flat face between them. RASAero cannot: every part's fore diameter
is the aft diameter of the part in front, and there are no flat faces. So
each step is written as one of:

- a FinCan: RAS's own sleeve that slides over the aft end of a tube and
  carries one fin set. Only for a modest step up (up to FINCAN_MAX_GROWTH)
  on a tube with one fin set, anywhere on the body (12-03: a mid-body can
  with fins behind it, and two cans on one rocket, run in RAS headless and
  GUI and match the ramp twin to 0.1 in of CP);
- a short conical ramp (STEP_RAMP_DEG half angle) cut from the front of the
  tube: the closest outline, so it is the recommended answer otherwise;
- nothing: the tube keeps the diameter of the part in front.
"""

from __future__ import annotations

import math

from ..cdx1 import RasPart
from ..decisions import Choice, Custom
from .body import _guided
from .common import IN, STEP_RAMP_DEG, FINCAN_MAX_GROWTH, TOL_IN, _in, _Piece, _ramp_clear_of_fins

# Tube left exposed in front of a held FinCan shoulder (in): RAS needs some (guide §6.7)
SHOULDER_GAP_IN = 0.01


class FinCanMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _step(self, piece: _Piece, front_diameter: float, last: bool) -> tuple[list[RasPart], float]:
        """Convert a tube whose diameter differs from the part in front of it.

        OpenRocket allows a bare diameter step; RASAero takes every part's fore
        diameter from the part in front, so the step must be modelled.

        Args:
            piece (_Piece): The tube behind the step.
            front_diameter (float): Aft diameter of the part in front, in inches.
            last (bool): Whether this tube carries the rocket's last fin set
                (no longer limits the FinCan since 12-03; kept for the callers).

        Returns:
            tuple[list[RasPart], float]: The RAS parts and their aft diameter in
                inches.
        """
        source = "+".join(piece.names)
        diameter = piece.fore_d
        # (_emit, the only caller, has already refused a front that ends in a point)
        grows = diameter > front_diameter
        # A cone rising (or falling) half the diameter change at STEP_RAMP_DEG (or the typed angle),
        # but never more than half the tube, so some real tube is always left
        rise = abs(diameter - front_diameter) / 2

        def ramp_at(angle: float) -> float:
            return _ramp_clear_of_fins(piece, min(rise / math.tan(math.radians(angle)), _in(piece.length) / 2))
        ramp_length = ramp_at(STEP_RAMP_DEG)
        # A RAS FinCan is a wider sleeve that holds exactly one fin set (anywhere: twocan_probe 12-03)
        can_be_fincan = grows and diameter <= FINCAN_MAX_GROWTH * front_diameter and len(piece.fins) == 1

        choices = [
            Choice(
                "ramp",
                f"insert a {STEP_RAMP_DEG:.0f} deg conical Transition ({ramp_length:.2f} in, taken from the tube)",
                "closest outline: the real diameter everywhere except the short ramp (RAS has no flat face)",
            ),
            Choice(
                "ignore",
                f"ignore the step (tube stays {front_diameter:.3f} in in RAS)",
                f"the whole tube is {front_diameter:.3f} in instead of {diameter:.3f} in "
                "(OpenRocket gives a bare step no lift, so its CP sits closer to this one)",
            ),
        ]
        # Geometry first: the ramp is always the closer outline
        recommended = "ramp"
        # When it fits, the FinCan is recommended instead because it is what
        # the step usually is in reality (a sleeve fin can) and RAS models it
        # directly
        if can_be_fincan:
            choices.insert(0, Choice("fincan",
                                     f"RAS FinCan (OD {diameter:.3f}, ID {front_diameter:.3f}, shoulder asked next)",
                                     "RASAero's own model of a sleeve fin can; its shoulder is a ramp"))
            recommended = "fincan"
        pick = self.ask("step", piece.names[0],
                        f"'{piece.names[0]}': {front_diameter:.3f} in -> {diameter:.3f} in step",
                        "RASAero takes a tube's diameter from the part in front, so a plain step does not exist there.",
                        choices, recommended,
                        # user 12-02: any ramp angle (or the length it gives) from a dropdown, like the FinCan shoulder
                        Custom("Ramp angle", "deg", 5.0, 45.0, "ramp", (5, 10, 15, 20, 30, 45), rise,
                               _ramp_clear_of_fins(piece, _in(piece.length) / 2)))  # the longest ramp it takes
        if pick.startswith("ramp") and pick != "ramp":
            ramp_length = ramp_at(float(pick.removeprefix("ramp")))
        if pick.startswith("ramp"):
            # the caps in ramp_at win over the angle asked for: say so, since the question showed rise / tan(angle)
            angle = float(pick.removeprefix("ramp") or STEP_RAMP_DEG)
            full = rise / math.tan(math.radians(angle))
            if ramp_length < full - 1e-6:
                why = ("it must leave at least half the tube" if ramp_length >= _in(piece.length) / 2 - 1e-6
                       else "it must end at the fins' root leading edge (RAS fins cannot start on the ramp)")
                self.log.add("warn", source,
                             f"step ramp held to {ramp_length:.2f} in, a "
                             f"{math.degrees(math.atan(rise / ramp_length)):.1f} deg cone instead of {angle:g} deg "
                             f"({full:.2f} in): {why}", impact="drag")

        # Ignoring a step under 5 % of the diameter mostly changes drag; a
        # bigger one changes the body's lift and so the stability too
        if pick == "ignore":
            small = abs(diameter - front_diameter) / front_diameter < 0.05
            self.log.add("warn", source, f"step {front_diameter:.3f} -> {diameter:.3f} in ignored; "
                                         f"tube is {front_diameter:.3f} in in RAS",
                         impact="drag" if small else "drag+stability")
            return self._tube_parts(piece, front_diameter), front_diameter
        if pick == "fincan":
            return self._fincan_parts(piece, front_diameter, diameter), diameter
        return self._ramp_parts(piece, front_diameter, diameter, ramp_length), diameter

    def _fincan_parts(self, piece: _Piece, front_diameter: float, diameter: float) -> list[RasPart]:
        """Return the tube a RAS FinCan slides over, then the FinCan itself.

        The FinCan has the tube's length, the larger diameter as its OD and the
        front diameter as its ID, so it fits exactly over the tube under it.
        """
        source = "+".join(piece.names)
        shoulder_length = self._fincan_shoulder(piece, front_diameter, diameter)
        fincan = RasPart("FinCan", _in(piece.length), diameter, inside_diameter=front_diameter,
                         shoulder_length=shoulder_length, source=source)
        # RAS's own default; it only moves the drawing, not the aero (RAS_QUESTIONS #9)
        fincan.offset = -fincan.length
        fincan.fin = self._fin(piece.fins[0], piece.x1)

        # One launch-guide type per part (guide §3.8): the FinCan takes the first,
        # the tube under it the second
        guides = [("lug", guide) for guide in piece.lugs]
        guides += [("rail", guide) for guide in piece.rails]
        if len(guides) > 2:
            self.log.add("warn", source,
                         "FinCan and the tube under it hold one launch-guide entry each (one type per part, guide "
                         f"§3.8); {len(guides) - 2} extra entr{'y' if len(guides) == 3 else 'ies'} dropped",
                         impact="drag")

        # A FinCan is a sleeve over the aft end of the tube in front and adds no
        # length (RAS_QUESTIONS #21), so the tube it slides over is written too
        under = RasPart("BodyTube", _in(piece.length), front_diameter, source=f"{source} (tube under FinCan)")
        # RAS's lug and rail drag does not depend on position (RAS_QUESTIONS #15)
        for part, (kind, guide) in zip((fincan, under), guides):
            if kind == "lug":
                part.lug_diameter, part.lug_length = guide[:2]
            else:
                part.rail_diameter, part.rail_height = guide[:2]
        return [under, fincan]

    def _ramp_parts(self, piece: _Piece, front_diameter: float, diameter: float, ramp_length: float) -> list[RasPart]:
        """Return a conical ramp cut from the front of the tube, then the rest of it."""
        source = "+".join(piece.names)
        # The ramp goes from the front diameter to the tube's own diameter...
        ramp = RasPart("Transition", ramp_length, front_diameter, rear_diameter=diameter,
                       source=f"{source} (step ramp)")
        # Fins at the very front leave no room on the piece (_ramp_clear_of_fins), so the ramp would sit
        # under them (G5). Cut it from the end of the plain tube in front instead (12-03, case G).
        ahead = self.ahead
        if (piece.fins and _in(min(g.le_x for g in piece.fins) - piece.x0) <= TOL_IN and ahead is not None
                and ahead.kind == "BodyTube" and ahead.fin is None and abs(ahead.diameter - front_diameter) < TOL_IN
                and ahead.length > ramp_length + SHOULDER_GAP_IN):
            ahead.length -= ramp_length
            self.log.add("warn", source,
                         f"step {front_diameter:.3f} -> {diameter:.3f} in: the {ramp_length:.2f} in ramp is cut from "
                         f"the end of '{ahead.source}' in front, since the fins start at the step",
                         impact="drag+stability",
                         fix=f"re-run and pick 'ignore' or another ramp angle at step:{piece.names[0]}")
            return [ramp] + self._tube_parts(piece, diameter)
        # ...and the tube behind it is shortened by the ramp's length, keeping
        # its fins and launch guides (ramp_length is in inches, x in metres)
        rest = _Piece("tube", piece.x0 + ramp_length * IN, piece.x1, diameter, diameter,
                      piece.names, piece.fins, piece.lugs, piece.rails)
        # OpenRocket gives a step between components no lift, but the RAS ramp has
        # slender-body lift (RAS_QUESTIONS #32). Slender-body theory gives a
        # change in area CNa = 2 (d_aft^2 - d_fore^2) / d_ref^2. A bulge or neck (a pair of
        # opposite steps) then moves RAS's CP by about sum(CNa x) / CNa (RAS_QUESTIONS #32).
        added_cna = 2 * (diameter**2 - front_diameter**2) / self.dref**2
        shape = "bulge" if diameter > front_diameter else "neck"
        self.log.add("warn", source,
                     f"step {front_diameter:.3f} -> {diameter:.3f} in replaced by a {ramp_length:.2f} in conical ramp; "
                     f"the ramp adds CNa {added_cna:+.2f} at the step that OpenRocket does not count; "
                     f"with the opposite step this {shape} moves RAS's CP away from OpenRocket's "
                     "('ignore the step' keeps OpenRocket's CP)",
                     impact="drag+stability",
                     fix=f"re-run and pick 'ignore' or any ramp5-ramp45 at step:{piece.names[0]}")
        return [ramp] + self._tube_parts(rest, diameter)

    def _hold_fincan_shoulders(self, parts: list[RasPart]) -> None:
        """Hold a FinCan's shoulder inside the tube it is cut from (run after _merge_under_tubes).

        The shoulder cone is cut from the tube in front, so can + shoulder must stay shorter than that tube (guide
        §6.7: no negative exposed tube). A short tube in front and a shallow cone broke this and RAS's GUI blocked the
        file. A steeper cone is also closer to OpenRocket's flat face (geometry first). Left as is when the tube was
        not folded (both pieces carry a launch guide): then the boundary between the two tubes moves forward (up to
        all but SHOULDER_GAP_IN of the front tube; same outline, and a RAS guide has no station) so the shoulder fits
        in the tube under it about as it would folded: a held cone past 45 deg gives RAS a meaningless supersonic CD.
        """
        for front, prev, can in zip(parts, parts[1:], parts[2:]):
            need = can.length + can.shoulder_length + SHOULDER_GAP_IN - prev.length
            if (can.kind == "FinCan" and need > 0 and prev.source.endswith("(tube under FinCan)")
                    and front.kind == "BodyTube" and front.fin is None
                    and abs(front.diameter - prev.diameter) < TOL_IN):
                move = min(need, front.length - SHOULDER_GAP_IN)
                if move <= 0:
                    continue
                front.length -= move
                prev.length += move
                self.log.add("info", can.source,
                             f"Tube joint moved {move:.2f} in forward so the FinCan shoulder sits in the tube under "
                             f"it (both tubes carry a launch guide, so they stay separate); same outline")
        for prev, can in zip(parts, parts[1:]):
            room = prev.length - can.length - SHOULDER_GAP_IN
            if can.kind != "FinCan" or prev.kind != "BodyTube" or room <= 0 or can.shoulder_length <= room:
                continue
            rise = (can.diameter - can.inside_diameter) / 2
            angle = math.degrees(math.atan(rise / room))
            # 12-03 probe: past 45 deg RAS's supersonic shoulder drag runs away (M1.2 CD 0.83 at 15 deg, 2.86 at 57)
            steep = ("over 45 deg RAS's supersonic CD is not meaningful (subsonic is): lengthen the tube in front "
                     "of the can in OpenRocket, or use the subsonic results only") if angle > 45 else ""
            self.log.add("warn", can.source,
                         f"FinCan shoulder held to {room:.2f} in, a {angle:.1f} deg "
                         f"cone instead of {can.shoulder_length:.2f} in: the tube in front is only "
                         f"{prev.length - can.length:.2f} in long", impact="drag", fix=steep)
            can.shoulder_length = room

    def _fincan_shoulder(self, piece: _Piece, front_diameter: float, diameter: float) -> float:
        """Ask for the cone angle of a FinCan's shoulder and return its length.

        OpenRocket's fin-can sleeve has a flat forward face. A RAS FinCan ends at
        the bottom of its body tube and its shoulder is always a cone from the tube
        to the can OD (manual p.25, Fig. 26); a zero-length shoulder divides by
        zero. RAS's shoulder wave drag grows with about tan^2 of the cone angle, so
        a near-flat cone gives meaningless supersonic drag (RAS_QUESTIONS #47).

        Returns:
            float: Shoulder length in inches.
        """
        # The cone climbs half the diameter difference (one side of the body)
        rise = (diameter - front_diameter) / 2
        # The longest shoulder the tube in front holds once the tube under the can is folded into it
        # (_merge_under_tubes' test), or one gap less when both carry a guide and only the joint moves
        # (_hold_fincan_shoulders keeps SHOULDER_GAP_IN of the front tube), so the question shows the length written
        ahead = self.ahead
        joins = (ahead is not None and ahead.kind == "BodyTube" and ahead.fin is None
                 and abs(ahead.diameter - front_diameter) < TOL_IN)
        split = joins and _guided(ahead) and len(piece.lugs) + len(piece.rails) > 1
        room = ahead.length - SHOULDER_GAP_IN * (2 if split else 1) if joins else 0.0
        cap = room if room > 0 else math.inf
        # 15 deg is recommended because it keeps RAS's supersonic shoulder drag
        # sensible; 30 deg is closer to the real flat face but about 3x that
        # drag. Anything steeper gives meaningless supersonic numbers.
        angles = ((STEP_RAMP_DEG, "a typical faired / chamfered can front; "
                                  "RAS's supersonic shoulder drag stays moderate"),
                  (2 * STEP_RAMP_DEG, "steeper, closer to OpenRocket's flat face; about 3x the 15 deg "
                                      "shoulder's supersonic wave drag in RAS"))
        cone = Custom("Cone angle", "deg", 5.0, 45.0, "ramp", (10, 15, 20, 25, 30, 45), rise, cap)
        choices = [Choice(f"ramp{angle:.0f}", f"{angle:.0f} deg{cone.cone(angle)}", why)
                   for angle, why in angles]
        pick = self.ask("fincan-shoulder", piece.names[0],
                        f"'{piece.names[0]}': FinCan front face ({front_diameter:.3f} -> {diameter:.3f} in)",
                        "OpenRocket's can has a flat forward face; a RASAero FinCan shoulder is always a cone, cut out "
                        "of the tube in front (steeper than ~30 deg its supersonic drag becomes meaningless). "
                        "The subsonic result does not depend on it.",
                        choices, choices[0].key,
                        # user 12-02: any angle (or the length it gives) from a dropdown, not just the two presets
                        cone)
        angle = float(pick.removeprefix("ramp"))
        shoulder_length = rise / math.tan(math.radians(angle))
        self.log.add("warn", "+".join(piece.names),
                     f"FinCan flat front face written as a {angle:g} deg cone shoulder ({shoulder_length:.2f} in, "
                     "cut from the tube in front); RAS has no flat face and its supersonic drag depends on this angle",
                     impact="drag", fix=f"re-run and pick ramp15, ramp30 or any ramp5-ramp45 at fincan-shoulder:{piece.names[0]}")
        return shoulder_length
