"""Diameter steps: a step up becomes a RAS FinCan (fin-can detection), a conical ramp, or is ignored."""

from __future__ import annotations

import math

from ..cdx1 import RasPart
from ..decisions import Choice
from .common import IN, TOL_IN, STEP_RAMP_DEG, FINCAN_MAX_GROWTH, ConversionError, _in, _Piece


class FinCanMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _step(self, pc: _Piece, cur_d: float, last: bool) -> tuple[list[RasPart], float]:
        """A tube whose diameter differs from the part in front, with no transition between them."""
        src, d = "+".join(pc.names), pc.fore_d
        if cur_d <= TOL_IN:  # every RAS part takes its fore diameter from the part in front
            raise ConversionError(f"'{pc.names[0]}' follows a part that ends in a point (0 in); RASAero cannot "
                                  "continue a body past a point - end the rocket there or give the tail a base")
        grow = d > cur_d
        ramp = min(abs(d - cur_d) / 2 / math.tan(math.radians(STEP_RAMP_DEG)), _in(pc.length) / 2)
        fincan_ok = grow and d <= FINCAN_MAX_GROWTH * cur_d and len(pc.fins) == 1 and last
        choices = [
            Choice("ramp", f"insert a {STEP_RAMP_DEG:.0f} deg conical Transition ({ramp:.2f} in, taken from the tube)",
                   "closest outline: the real diameter everywhere except the short ramp (RAS has no flat face)"),
            Choice("ignore", f"ignore the step (tube stays {cur_d:.3f} in in RAS)",
                   f"the whole tube is {cur_d:.3f} in instead of {d:.3f} in (OpenRocket gives a bare step no "
                   "lift, so its CP sits closer to this one)")]
        rec = "ramp"  # geometry-first (11-29): the ramp is always the closer outline
        if fincan_ok:
            choices.insert(0, Choice("fincan", f"RAS FinCan (OD {d:.3f}, ID {cur_d:.3f}, shoulder asked next)",
                                     "RASAero's own model of a sleeve fin can; its shoulder is a ramp"))
            rec = "fincan"
        pick = self.ask("step", pc.names[0], f"'{pc.names[0]}': {cur_d:.3f} in -> {d:.3f} in step",
                        "RASAero takes a tube's diameter from the part in front, so a plain step does not exist "
                        "there.", choices, rec)
        if pick == "ignore":
            self.log.add("warn", src, f"step {cur_d:.3f} -> {d:.3f} in ignored; tube is {cur_d:.3f} in in RAS",
                         impact="drag" if abs(d - cur_d) / cur_d < 0.05 else "drag+stability")
            return self._tube_parts(pc, cur_d), cur_d
        if pick == "fincan":
            sh = self._fincan_shoulder(pc, cur_d, d)
            p = RasPart("FinCan", _in(pc.length), d, inside_diameter=cur_d, shoulder_length=sh, source=src)
            p.offset = -p.length  # RAS's own default (a1.cs); drawing only, no aero effect (#9)
            p.fin = self._fin(pc.fins[0], pc.x1, d)
            # guide §3.8: one launch-guide type per part; FinCan first, then the tube under it
            guides = [("lug", g) for g in pc.lugs] + [("rail", g) for g in pc.rails]
            if len(guides) > 2:
                self.log.add("warn", src, "FinCan and the tube under it hold one launch-guide entry each (one type "
                             f"per part, guide §3.8); {len(guides) - 2} extra entr{'y' if len(guides) == 3 else 'ies'} "
                             "dropped", impact="drag")
            # probed (RAS_QUESTIONS #21): a FinCan is a sleeve over the aft end of the tube in front and adds no
            # length, so the tube it slides over is written out here
            under = RasPart("BodyTube", _in(pc.length), cur_d, source=f"{src} (tube under FinCan)")
            # probed 11-28: RAS lug/rail drag is position-free (#15), so a second one rides on the tube under the can
            for part, (kind, g) in zip((p, under), guides):
                if kind == "lug":
                    part.lug_diameter, part.lug_length = g[:2]
                else:
                    part.rail_diameter, part.rail_height = g[:2]
            return [under, p], d
        L = ramp * IN
        tr = RasPart("Transition", ramp, cur_d, rear_diameter=d, source=f"{src} (step ramp)")
        rest = _Piece("tube", pc.x0 + L, pc.x1, d, d, pc.names, pc.fins, pc.lugs, pc.rails)
        # probed (#32): OpenRocket gives a step between components no lift; the RAS ramp has slender-body lift
        dcna = 2 * (d ** 2 - cur_d ** 2) / self.dref ** 2
        self.log.add("warn", src, f"step {cur_d:.3f} -> {d:.3f} in replaced by a {ramp:.2f} in conical ramp; the ramp "
                     f"adds CNa {dcna:+.2f} at the step that OpenRocket does not count (a {'bulge' if grow else 'neck'} "
                     "pair moves RAS's CP about sum(CNa x) / CNa from OpenRocket's; choose step=ignore to match OR's CP)",
                     impact="drag+stability")
        return [tr] + self._tube_parts(rest, d), d

    def _fincan_shoulder(self, pc: _Piece, cur_d: float, d: float) -> float:
        """RAS manual p.25 (Fig. 26): a FinCan ends at the bottom of its body tube; its length places the shoulder,
        a cone from the tube to the can OD. OpenRocket's fin-can sleeve has a bare (90 deg) forward face; a RAS FinCan shoulder can only be a cone
        (length 0 divides by zero). probed 11-28 (RAS_QUESTIONS #47): RAS's shoulder wave drag depends on the cone
        angle only, ~tan^2(angle), so a near-flat cone gives meaningless supersonic drag (CD 35-450)."""
        rise = (d - cur_d) / 2
        choices = [Choice(f"ramp{a:.0f}", f"{a:.0f} deg cone ({rise / math.tan(math.radians(a)):.2f} in)", why)
                   for a, why in ((STEP_RAMP_DEG, "a typical faired / chamfered can front; RAS's supersonic shoulder "
                                   "drag stays moderate"),
                                  (2 * STEP_RAMP_DEG, "steeper, closer to OpenRocket's flat face; about 3x the 15 deg "
                                   "shoulder's supersonic wave drag in RAS"))]
        pick = self.ask("fincan-shoulder", pc.names[0], f"'{pc.names[0]}': FinCan front face ({cur_d:.3f} -> "
                        f"{d:.3f} in)", "OpenRocket's can has a flat forward face; a RASAero FinCan shoulder is always "
                        "a cone, cut out of the tube in front (steeper than ~30 deg its supersonic drag becomes "
                        "meaningless). The subsonic result does not depend on it.", choices, choices[0].key)
        deg = float(pick[4:])
        sh = rise / math.tan(math.radians(deg))
        self.log.add("warn", "+".join(pc.names), f"FinCan flat front face written as a {deg:.0f} deg cone shoulder "
                     f"({sh:.2f} in, cut from the tube in front); RAS has no flat face and its supersonic drag depends "
                     "on this angle", impact="drag", fix=f"--choice fincan-shoulder:{pc.names[0]}=ramp15|ramp30")
        return sh
