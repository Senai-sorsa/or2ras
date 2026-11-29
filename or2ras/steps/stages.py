"""Multi-stage: which OpenRocket stages become RAS Boosters; each booster's shoulder, fins and tail."""

from __future__ import annotations

import math

from .. import fins as finsmod
from ..cdx1 import RasPart
from ..decisions import Choice
from ..ork import FIN_TAGS, Stage, fin_points
from .common import TOL_IN, STEP_RAMP_DEG, MIN_SHOULDER_IN, ConversionError, _d, _in, _FinGroup


class StagesMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _stage_plan(self) -> list[list[Stage]]:
        """Group OpenRocket stages into [sustainer, booster1, booster2] (each a list of merged stages)."""
        st = self.rk.stages
        if len(st) == 1:
            return [[st[0]]]
        finned = [any(c.tag in FIN_TAGS for c in s.all()) for s in st]
        reasons = []
        if not all(finned[1:]):
            reasons.append("a booster stage has no fins (RASAero divides by zero on a finless booster)")
        if not finned[0]:  # #29: RAS solves it (stack = merged body exactly), so the staging is kept; just say so
            self.log.add("info", "stages", "the top stage has no fins: in RASAero the sustainer alone is nose-only "
                         "and unstable (true after separation); analyse the full stack for the launch")
        # #61: RAS's engine runs any number of Boosters, but its GUI crashes opening a 3rd ("Index was outside the
        # bounds of the array", user 11-29) and the manual (p.32) allows two: a file RAS cannot open is not valid
        if len(st) > 3:
            reasons.append(f"{len(st)} stages: RASAero opens at most a sustainer + 2 boosters (manual p.32)")
        rec = "merge" if reasons else "boosters"
        why = ("RASAero has one sustainer plus at most 2 Booster parts, each a single tube with one fin set. "
               + ("Here: " + "; ".join(reasons) + "." if reasons else "All stages fit that model."))
        pick = self.ask("stages", "", f"{len(st)} OpenRocket stages", why, [
            Choice("boosters", "Sustainer + RAS Boosters" + (" (2 kept)" if len(st) > 3 else ""), "keeps staging "
                   "for RASAero flight sims; each booster becomes one tube with its largest fin set"
                   + ("; the lowest stages merge into booster 2" if len(st) > 3 else "")),
            Choice("merge", "One sustainer (all stages stacked)", "exact full-stack geometry for aero; no staging")],
            rec)
        if pick == "merge":
            self.log.add("info", "stages", "all stages converted as one RAS sustainer body (no staging in RAS)")
            return [st]
        if len(st) > 3:
            self.log.add("major", "stages", f"only 2 of {len(st) - 1} boosters kept; the lowest stages are merged "
                         "into booster 2", impact="drag+stability")
            return [[st[0]], [st[1]], st[2:]]
        return [[s] for s in st]

    def _booster(self, st: Stage, up_d: float, i: int, last: bool = True) -> tuple[list[RasPart], float]:
        body = [c for c in st.body if c.length > 1e-9]
        if not body:
            raise ConversionError(f"booster stage '{st.name}' has no body")
        for c in body:
            self.wet.append((self._lateral_area(c), c.roughness))
        tubes = [c for c in body if c.tag == "bodytube"]
        d = max((_d(c.aft_r) for c in tubes), default=max(_d(max(c.fore_r, c.aft_r)) for c in body))
        p = RasPart("Booster", _in(st.length), d, source=f"stage '{st.name}'")
        sh = 0.0  # manual p.32: a booster of another diameter gets a conic transition of entered length
        if d < up_d - TOL_IN:
            # probed (RAS_QUESTIONS #42): with no ShoulderLength RAS ignores a narrower Diameter (uses the stage
            # above); with one it uses it, adds no length and gives the down-ramp no lift = OR's lift-free step (#32)
            lead = body[0] if body[0].tag == "transition" and body[0].aft_r < body[0].fore_r else None
            p.shoulder_length = min(_in(lead.length) if lead else 1.0, p.length / 2)
            p.inside_diameter = up_d
            self.log.add("warn" if lead else "info", st.name,
                         f"booster ({d:.3f} in) narrower than the stage above ({up_d:.3f} in): written with a "
                         f"{p.shoulder_length:.2f} in shoulder so RAS uses the narrow diameter (without one it would "
                         "silently use the wider one). RAS gives the step no lift, like OpenRocket"
                         + (f"; OpenRocket's narrowing transition '{lead.name}' does lift (negative), RAS's does not"
                            if lead else ""), impact="stability" if lead else "none")
        elif d > up_d + TOL_IN:
            p.inside_diameter = up_d
            lead = body[0] if body[0].tag == "transition" and body[0].aft_r > body[0].fore_r else None
            sh = _in(lead.length) if lead else abs(d - up_d) / 2 / math.tan(math.radians(STEP_RAMP_DEG))
            if sh < MIN_SHOULDER_IN:
                self.log.add("warn", st.name, f"booster shoulder {sh:.2f} in raised to {MIN_SHOULDER_IN} in "
                             "(a shorter RAS shoulder is a near-vertical ramp: huge supersonic wave drag)",
                             impact="drag")
                sh = MIN_SHOULDER_IN
            p.shoulder_length = sh
        tail_part, tail_m = None, 0.0
        tail = []
        for c in reversed(body):
            if c.tag == "bodytube" and _d(c.aft_r) >= d - TOL_IN:
                break
            tail.append(c)
        if tail:
            rear = _d(tail[0].aft_r)
            bt_len = _in(sum(c.length for c in tail))
            if rear < d - TOL_IN and not last:
                self.log.add("warn", st.name, f"booster tail ({bt_len:.2f} in to {rear:.3f} in) dropped: it sits "
                             "inside the next booster's shoulder in the stack", impact="drag")
            elif rear < d - TOL_IN:
                tail_m = sum(c.length for c in tail)
                # guide §2.2.6 / §3.7: nothing can follow a Booster in RAS's GUI, which gives a Booster its own
                # Boattail Length / Rear Diameter instead; RAS's aero ignores those (#19, guide §6.4), while a BoatTail
                # part after the Booster is modelled by the engine but not GUI-verified (user 11-29 rule, #19/#63)
                pick = self.ask("booster-tail", st.name, f"booster '{st.name}' ends in a boattail ({bt_len:.2f} in, "
                                f"{d:.3f} -> {rear:.3f} in)", "RASAero's GUI only offers a booster boattail as the "
                                "Booster's own fields, which its aerodynamics ignore (base drag as a cylinder); a "
                                "BoatTail part after the Booster is modelled but the GUI cannot build it.", [
                                    Choice("booster-fields", "Booster boattail fields", "GUI-valid geometry; RAS's "
                                           "aero treats the booster as ending in a cylinder"),
                                    Choice("boattail-part", "BoatTail part after the booster (NOT GUI-verified)",
                                           "tail drag modelled (#19), but RAS's GUI may refuse the file")],
                                "booster-fields")
                if pick == "boattail-part":
                    tail_part = RasPart("BoatTail", bt_len, d, rear_diameter=rear, source=f"stage '{st.name}' tail")
                else:
                    p.boattail_length, p.rear_diameter = bt_len, rear
                self.log.add("warn", st.name, f"booster boattail {bt_len:.2f} in to {rear:.3f} in "
                             + ("written as a BoatTail part after the booster (not GUI-buildable; RAS_QUESTIONS #19)"
                                if pick == "boattail-part" else "written in the Booster's boattail fields: RAS's "
                                "aerodynamics ignore them (#19, guide §6.4)"), impact="drag")
                if any(c.tag == "bodytube" for c in tail):
                    self.log.add("warn", st.name, "booster tail has steps / small tubes; modelled as one boattail "
                                 f"{bt_len:.2f} in to {rear:.3f} in", impact="drag")
            elif rear > d + TOL_IN and not last:
                self.log.add("warn", st.name, f"booster flare ({bt_len:.2f} in to {rear:.3f} in) kept as plain "
                             "cylinder: RAS stacks the next booster's shoulder right behind it", impact="drag+stability")
            elif rear > d + TOL_IN:
                # probed 11-29 (RAS_QUESTIONS #60): a Transition after the last Booster runs in the stack config and
                # RAS then uses the flare's aft diameter as reference; a BoatTail widening aft gives negative CD
                pick = self.ask("booster-flare", st.name, f"booster '{st.name}' ends in a flare ({bt_len:.2f} in, "
                                f"{d:.3f} -> {rear:.3f} in)", "RASAero's GUI only puts a BoatTail (narrowing) "
                                "behind a booster; a Transition there is not insertable in the GUI (engine runs it, GUI load "
                                "unverified: user 11-29, a file RAS's GUI cannot open is not valid, #60/#61).", [
                                    Choice("cylinder", "Booster cylinder", "flare dropped, its length kept as "
                                           f"{d:.3f} in cylinder"),
                                    Choice("transition", "Transition after the booster (NOT GUI-verified)",
                                           "exact flare geometry, but RAS's GUI may refuse the file; RAS's "
                                           "reference diameter becomes the flare's aft diameter")], "cylinder")
                if pick == "transition":
                    tail_m = sum(c.length for c in tail)
                    tail_part = RasPart("Transition", bt_len, d, rear_diameter=rear, source=f"stage '{st.name}' flare")
                self.log.add("warn", st.name, f"booster flare {d:.3f} -> {rear:.3f} in "
                             + ("written as a Transition after the booster (not GUI-insertable, GUI load unverified; RAS_QUESTIONS #60)"
                                if pick == "transition" else "dropped: written as plain cylinder"),
                             impact="drag+stability")
        groups: list[_FinGroup] = []
        self._groups_cache = groups
        for c in (a for b in st.body for a in b.walk() if a.parent is not None):
            if c.tag == "tubefinset":
                g = self._tube_fins(c)
                if g is not None:
                    groups.append(g)
            elif c.tag in FIN_TAGS:
                n = int(c.num("fincount", 1) or 1)
                self.wet.append((2 * n * finsmod.polygon_area_centroid(fin_points(c))[0], c.roughness))
                same = next((g for g in groups if self._same_fins(g.lead, c)), None)
                if same:
                    same.comps.append(c)
                    same.count += n
                else:
                    groups.append(_FinGroup([c], n, c.x))
            elif c.tag == "launchlug" and not p.lug_diameter:
                p.lug_diameter, p.lug_length = _d(c.num("radius", 0.0) or 0.0), _in(c.num("length", 0.0) or 0.0)
            elif c.tag == "railbutton" and not p.rail_diameter:
                p.rail_diameter = _in(c.num("outerdiameter", 0.0) or 0.0)
                p.rail_height = _in(c.num("height", 0.0) or 0.0)
        if not groups:
            self.log.add("error", st.name, "booster without fins: RASAero divides by zero on it",
                         impact="drag+stability", fix="Re-run with --choice stages=merge.")
        else:
            groups[:] = self._combine(groups)
            groups.sort(key=lambda g: -g.count * g.planform_area())
            for g in groups[1:]:
                self.log.add("major", g.name, f"dropped: a RAS booster carries one fin set (kept '{groups[0].name}')",
                             impact="drag+stability")
            self._check_spacing(groups[0])
            groups[0].required = True
            p.fin = self._fin(groups[0], st.aft_x - tail_m, d)
            if p.fin is None:
                self.log.add("error", st.name, "booster left without fins: RASAero divides by zero on it",
                             impact="drag+stability")
        # probed (RAS_QUESTIONS #1): RAS adds ShoulderLength in front of Length, so Length excludes shoulder and tail
        p.length -= sh + (tail_part.length if tail_part else p.boattail_length)
        if p.length < MIN_SHOULDER_IN:
            self.log.add("warn", st.name, f"booster cylinder only {p.length:.2f} in after shoulder / tail; "
                         f"set to {MIN_SHOULDER_IN} in (rocket {MIN_SHOULDER_IN - p.length:.2f} in longer)",
                         impact="drag+stability")
            p.length = MIN_SHOULDER_IN
        self.log.add("info", st.name, f"stage -> RAS Booster {i}: shoulder {sh:.2f} in + cylinder {p.length:.2f} in"
                     + (f" + {tail_part.kind} {tail_part.length:.2f} in" if tail_part else
                        f" + boattail fields {p.boattail_length:.2f} in" if p.boattail_length else "")
                     + "; analyse with the 'stack' configuration")
        return [p] + ([tail_part] if tail_part else []), (tail_part.rear_diameter if tail_part else d)
