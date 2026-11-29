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

    @staticmethod
    def _booster_d(st: Stage) -> float | None:
        """The RAS Booster diameter of a stage: its widest tube (or widest part if it has no tube)."""
        body = [c for c in st.body if c.length > 1e-9]
        if not body:
            return None
        tubes = [c for c in body if c.tag == "bodytube"]
        return max((_d(c.aft_r) for c in tubes), default=max(_d(max(c.fore_r, c.aft_r)) for c in body))

    def _booster(self, st: Stage, up_d: float, i: int, last: bool = True,
                 next_d: float | None = None) -> tuple[list[RasPart], float]:
        body = [c for c in st.body if c.length > 1e-9]
        if not body:
            raise ConversionError(f"booster stage '{st.name}' has no body")
        for c in body:
            self.wet.append((self._lateral_area(c), c.roughness))
        d = self._booster_d(st)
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
                # user GUI check 11-29 (RAS_GEOMETRY_QUESTIONS G2): a BoatTail part after the LAST Booster opens,
                # edits and saves, and the aero models it with that booster stage (#19). The Booster's own Boattail
                # fields also open (G1), but the aero ignores them (#19, guide §6 bug #4) and they add no length (G8).
                # Only the last booster gets here: a later Booster's Location skips a BoatTail (G2).
                pick = self.ask("booster-tail", st.name, f"booster '{st.name}' ends in a boattail ({bt_len:.2f} in, "
                                f"{d:.3f} -> {rear:.3f} in)", "A BoatTail part after the last Booster opens and edits "
                                "in RAS's GUI and its drag is modelled; the Booster's own boattail fields are "
                                "drawn but RAS's aerodynamics ignore them (base drag as a cylinder, rocket shorter).", [
                                    Choice("boattail-part", "BoatTail part after the booster",
                                           "exact tail, drag modelled (#19); GUI-checked (G2)"),
                                    Choice("booster-fields", "Booster boattail fields (non-recommended)",
                                           "drawn, but RAS's aero sees a cylinder ending at the tail's start (G8)")],
                                "boattail-part")
                if pick == "boattail-part":
                    tail_part = RasPart("BoatTail", bt_len, d, rear_diameter=rear, source=f"stage '{st.name}' tail")
                else:
                    p.boattail_length, p.rear_diameter = bt_len, rear
                self.log.add("warn", st.name, f"booster boattail {bt_len:.2f} in to {rear:.3f} in "
                             + ("written as a BoatTail part after the last booster (GUI-checked G2; RAS_QUESTIONS #19). "
                                "Do not add another Booster behind it in RAS: its Location skips a BoatTail"
                                if pick == "boattail-part" else "written in the Booster's boattail fields: RAS's "
                                "aerodynamics ignore them and the aero rocket ends at the tail's start "
                                "(#19, guide §6 bug #4, G8)"), impact="drag")
                if any(c.tag == "bodytube" for c in tail):
                    self.log.add("warn", st.name, "booster tail has steps / small tubes; modelled as one boattail "
                                 f"{bt_len:.2f} in to {rear:.3f} in", impact="drag")
            elif rear > d + TOL_IN:
                # probed 11-29 (RAS_QUESTIONS #60): a Transition after the last Booster runs in the stack config and
                # RAS then uses the flare's aft diameter as reference; a BoatTail widening aft gives negative CD.
                # User GUI check 11-29 (G3): it opens, draws, computes and Edit -> Save works. Between two Boosters
                # (G15): it opens, booster 2's Prev. Stage Diameter is the flare's rear and its OD is kept; the engine
                # gives the single-body twin exactly (#62 case 4). The next booster starts from the flare's rear;
                # if it is narrower than that rear it breaks G6, so then the cylinder is recommended.
                into_narrow = not last and next_d is not None and next_d < rear - TOL_IN
                pick = self.ask("booster-flare", st.name, f"booster '{st.name}' ends in a flare ({bt_len:.2f} in, "
                                f"{d:.3f} -> {rear:.3f} in)", "A Transition after a Booster opens and edits in RAS's "
                                "GUI (G3, G15; the toolbar cannot insert one, but the file is valid). RAS then uses "
                                "the flare's aft diameter as reference diameter (#60).", [
                                    Choice("transition", "Transition after the booster",
                                           "exact flare geometry; GUI-checked (G3, G15)"),
                                    Choice("cylinder", "Booster cylinder (non-recommended)", "flare dropped, its "
                                           f"length kept as {d:.3f} in cylinder")],
                                "cylinder" if into_narrow else "transition")
                if pick == "transition":
                    tail_m = sum(c.length for c in tail)
                    tail_part = RasPart("Transition", bt_len, d, rear_diameter=rear, source=f"stage '{st.name}' flare")
                self.log.add("warn", st.name, f"booster flare {d:.3f} -> {rear:.3f} in "
                             + ("written as a Transition after the booster (GUI-checked G3/G15; RAS_QUESTIONS #60)"
                                if pick == "transition" else "dropped: written as plain cylinder"),
                             impact="drag+stability")
        groups: list[_FinGroup] = []
        tubes: list[RasPart] = []
        guides: dict[str, tuple[str, float, float]] = {}
        self._groups_cache = groups
        for c in (a for b in st.body for a in b.walk() if a.parent is not None):
            if c.tag == "tubefinset":
                # a booster's only fins: no 'drop' (RAS divides by zero on a finless booster), as for fin-count
                only = not groups and not any(a.tag in FIN_TAGS and a.tag != "tubefinset"
                                              for b in st.body for a in b.walk())
                g = self._tube_fins(c, required=only)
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
            elif c.tag == "launchlug" and not guides.get("lug"):
                guides["lug"] = (c.name, _d(c.num("radius", 0.0) or 0.0), _in(c.num("length", 0.0) or 0.0))
            elif c.tag == "railbutton" and not guides.get("rail"):
                guides["rail"] = (c.name, _in(c.num("outerdiameter", 0.0) or 0.0), _in(c.num("height", 0.0) or 0.0))
        if not groups:
            self.log.add("error", st.name, "booster without fins: RASAero divides by zero on it",
                         impact="drag+stability", fix="Re-run with --choice stages=merge.")
        else:
            groups[:] = self._combine(groups)
            # G14/G14b (user GUI check + answer 11-29): a finned BodyTube after a Booster opens and belongs to that
            # booster's stage (RAS cuts stages only at Booster parts; it drops with the booster, no 3rd stage). So
            # fin sets one behind the other each keep their own part: the Booster ends at the next set's root LE.
            chain = sorted(groups, key=lambda g: g.le_x)
            end_x = st.aft_x - tail_m
            cuts = [g.le_x for g in chain[1:]]
            fits = (len(chain) > 1 and all(a.root_span()[1] <= b.le_x + 1e-9 for a, b in zip(chain, chain[1:]))
                    and _in(cuts[0] - (st.aft_x - st.length)) - sh >= MIN_SHOULDER_IN
                    and _in(chain[0].le_x - (st.aft_x - st.length)) >= sh - 1e-6  # its fins on its cylinder (G5)
                    and cuts[-1] < end_x - 1e-9 and chain[-1].root_span()[1] <= end_x + 1e-9)
            pick = "drop"
            if fits:
                names = ", ".join(f"'{g.name}'" for g in chain)
                pick = self.ask("booster-fins", st.name, f"booster '{st.name}' has {len(chain)} fin sets one behind "
                                f"the other ({names})", "A RAS Booster carries one fin set. A BodyTube with fins after "
                                "a Booster opens in RAS's GUI and is part of that booster's stage (G14/G14b): it drops "
                                "with the booster. The GUI draws each tube as its own box.", [
                                    Choice("tube", "BodyTube per extra fin set behind the Booster",
                                           "every fin set kept at its station (G14/G14b)"),
                                    Choice("drop", "keep only the largest fin set (non-recommended)",
                                           "the other fin sets are dropped")], "tube")
            if pick == "tube":
                for g, x0, x1 in zip(chain[1:], cuts, cuts[1:] + [end_x]):
                    self._check_spacing(g)
                    t = RasPart("BodyTube", _in(x1 - x0), d, source=f"stage '{st.name}' fins '{g.name}'")
                    t.fin = self._fin(g, x1, d)
                    tubes.append(t)
                keep, fin_aft = chain[0], cuts[0]
                self.log.add("warn", st.name, f"booster fin sets {', '.join(repr(g.name) for g in chain[1:])} written "
                             f"on {len(tubes)} BodyTube(s) after Booster {i} (G14/G14b: same stage, drops with it; "
                             "RAS draws them as separate boxes). Launch guides stay on the Booster only: RAS would "
                             "add a 2nd set on the tube to the stage's drag", impact="none")
            else:
                # keep the largest set whose root lies on the Booster's cylinder: one reaching ahead of it or past its
                # end would be the only set left and still break G5 (fuzz 11-29: the valid set was dropped for it)
                front = st.aft_x - st.length
                groups.sort(key=lambda g: (_in(g.le_x - front) < sh - 1e-6 or g.root_span()[1] > end_x + 1e-9,
                                           -g.count * g.planform_area()))
                for g in groups[1:]:
                    self.log.add("major", g.name, f"dropped: a RAS booster carries one fin set (kept "
                                 f"'{groups[0].name}')" + ("" if fits else "; keeping it on a BodyTube after the booster (G14) needs "
                                                           "the sets one behind the other, inside the stage"),
                                 impact="drag+stability")
                keep, fin_aft = groups[0], end_x
            self._check_spacing(keep)
            keep.required = True
            p.fin = self._fin(keep, fin_aft, d)
            if p.fin is None:
                self.log.add("error", st.name, "booster left without fins: RASAero divides by zero on it",
                             impact="drag+stability")
        # guide §3.8 / Manual p.17 (rail, lug, shoe or none): one launch-guide type per part. The Booster takes the lug; a rail guide too goes on a G14 tube
        # behind it (lug / rail drag is position-free, RAS_QUESTIONS #15), else it is dropped
        if "lug" in guides:
            p.lug_diameter, p.lug_length = guides["lug"][1:]
        if "rail" in guides:
            host = p if "lug" not in guides else (tubes[0] if tubes else None)
            if host is None:
                self.log.add("warn", guides["rail"][0], f"dropped: booster '{st.name}' also has launch lug "
                             f"'{guides['lug'][0]}' and a RAS part takes one launch-guide type (guide §3.8)",
                             impact="drag")
            else:
                host.rail_diameter, host.rail_height = guides["rail"][1:]
        # probed (RAS_QUESTIONS #1): RAS adds ShoulderLength in front of Length, so Length excludes shoulder and tail
        p.length -= sh + (tail_part.length if tail_part else p.boattail_length) + sum(t.length for t in tubes)
        if p.length < MIN_SHOULDER_IN:
            self.log.add("warn", st.name, f"booster cylinder only {p.length:.2f} in after shoulder / tail; "
                         f"set to {MIN_SHOULDER_IN} in (rocket {MIN_SHOULDER_IN - p.length:.2f} in longer)",
                         impact="drag+stability")
            p.length = MIN_SHOULDER_IN
        self.log.add("info", st.name, f"stage -> RAS Booster {i}: shoulder {sh:.2f} in + cylinder {p.length:.2f} in"
                     + "".join(f" + finned BodyTube {t.length:.2f} in" for t in tubes)
                     + (f" + {tail_part.kind} {tail_part.length:.2f} in" if tail_part else
                        f" + boattail fields {p.boattail_length:.2f} in" if p.boattail_length else "")
                     + "; analyse with the 'stack' configuration")
        return [p] + tubes + ([tail_part] if tail_part else []), (tail_part.rear_diameter if tail_part else d)
