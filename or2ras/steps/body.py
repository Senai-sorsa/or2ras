"""Body sections: tubes, transitions, boattails; tubes are cut so each RAS part holds one fin set/lug/rail.

RAS User's Manual: body tube + fins + guide inputs p.11, Transition p.22, BoatTail p.26 ("added to the bottom of
the rocket": one, at the end; the GUI enforces it, RAS_QUESTIONS #50)."""

from __future__ import annotations

import math

from .. import fins as finsmod
from .. import nose as nosemod
from ..cdx1 import MIN_TAIL_D_IN, RasPart
from ..decisions import Choice
from ..ork import FIN_TAGS, Comp
from .common import IN, STEP_RAMP_DEG, TOL_IN, ConversionError, _d, _in, _Piece, _place


class BodyMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _body(self, comps: list[Comp]) -> tuple[list[RasPart], float]:
        if not comps or comps[0].tag != "nosecone" or comps[0].el.findtext("isflipped", "").strip() == "true":
            raise ConversionError("RASAero needs a nose cone as the first part of the top stage")
        nose_c = comps[0]
        nose, cur_d = self._nose(nose_c)
        parts = [nose]
        self.wet.append((nosemod.wet_area(*self._nose_or_shape(nose_c), nose_c.length, nose_c.aft_r),
                         nose_c.roughness))
        pieces = self._pieces(comps[1:])
        self._attach(comps, pieces)
        self.dref = max([cur_d] + [max(pc.fore_d, pc.aft_d) for pc in pieces])  # this body's; for the step note
        for i, pc in enumerate(pieces):
            # probed (RAS_QUESTIONS #6): a BoatTail behind a FinCan starts from the can's OD, so a tail may follow it
            new, cur_d = self._emit(pc, cur_d, last=all(q.kind == "boattail" for q in pieces[i + 1:]))
            parts += new
        _place(parts)
        return parts, cur_d

    def _pieces(self, comps: list[Comp]) -> list[_Piece]:
        out: list[_Piece] = []
        for i, c in enumerate(comps):
            if c.length <= 1e-9:
                if c.tag != "bodytube" and abs(c.fore_r - c.aft_r) > 1e-6:
                    self.log.add("info", c.name, "zero-length transition = a plain step; handled as a step")
                continue
            fd, ad = _d(c.fore_r), _d(c.aft_r)
            self.wet.append((self._lateral_area(c), c.roughness))
            if c.tag == "bodytube" or abs(fd - ad) < TOL_IN:
                if c.tag != "bodytube":
                    self.log.add("info", c.name, f"{c.tag} with equal end diameters -> BodyTube")
                out.append(_Piece("tube", c.x, c.aft_x, ad, ad, [c.name]))
                continue
            if self._is_base_drag_hack(c) and 0 < i == len(comps) - 1:
                # geometry-first audit 11-29: a cone hanging from the base by its tip is not a buildable shape, so the
                # closest outline of the real rocket ends at the base; keeping it adds a neck + flare RAS body
                pick = self.ask("cd-override", c.name, f"'{c.name}': OpenRocket 'base drag hack' cone",
                                f"A tail cone that starts from a point ({_d(c.fore_r):.3f} in) behind the base: an "
                                "OpenRocket modelling device, not part of the airframe. RASAero takes every part's "
                                "fore diameter from the part in front, so it cannot hang from a point.", [
                                    Choice("drop", "Drop it: the rocket ends at its base",
                                           "the real airframe's outline"),
                                    Choice("keep", f"Keep it ({_in(c.length):.2f} in long, {_d(c.aft_r):.3f} in aft)",
                                           "adds a body that is not on the rocket: a neck down from the base, then "
                                           "the cone")],
                                "drop")
                if pick == "drop":
                    self.log.add("info", c.name, "base-drag-hack cone dropped: not airframe geometry (a cone hanging "
                                 "from the base by its tip)")
                    self.wet.pop()
                    continue
                self.log.add("warn", c.name, "base-drag-hack cone kept: RAS gets a neck + flare body that is not on "
                             "the rocket (an OpenRocket modelling device, not geometry)", impact="drag+stability")
            clipped = c.tag != "nosecone" and c.text("shapeclipped", "true").lower() != "false"
            ds = self._taper(c, fd, ad, clipped)
            xs = [c.x + c.length * j / (len(ds) - 1) for j in range(len(ds))]
            out += [_Piece("transition", a, b, d0, d1, [c.name]) for a, b, d0, d1 in zip(xs, xs[1:], ds, ds[1:])]
        if out and out[-1].kind == "transition" and out[-1].aft_d < out[-1].fore_d:
            out[-1].kind = "boattail"
        return out

    def _taper(self, c: Comp, fd: float, ad: float, clipped: bool) -> list[float]:
        """Diameters [in] at equally spaced stations along a taper: [fd, ad] for one cone. RAS transitions and
        boattails are cones only (#27), so a curved OpenRocket taper is asked: one cone with the same ends, or
        chained cones whose joints sit on OpenRocket's curve (geometrically closer; recommended, 11-29)."""
        shape = (c.text("shape") or "conical").lower()
        if shape == "conical":
            return [fd, ad]
        p = c.num("shapeparameter", 1.0 if shape == "ogive" else 0.5 if shape in ("power", "parabolic") else 0.0)
        label = f"flipped {shape} nose cone" if c.tag == "nosecone" else shape
        L = c.length / IN
        try:
            v = nosemod.transition_volume(shape, p, L, fd / 2, ad / 2, clipped)
            nodes, gap = nosemod.cone_chain(shape, p, L, fd / 2, ad / 2, clipped)
            gap1 = nosemod.chain_gap_single(shape, p, L, fd / 2, ad / 2, clipped)
        except ValueError:
            self.shape_dv.append((c.name, label, "conical", 0.0, ""))
            return [fd, ad]
        hosts_fins = any(a.tag in FIN_TAGS or a.tag == "tubefinset" for a in c.walk() if a is not c)
        k = len(nodes) - 1
        ds = [fd] + [2 * r for r in nodes[1:-1]] + [ad]
        pick = "cone"
        if hosts_fins:  # a RAS BoatTail carries the fins as one part; chaining would split them off it
            self.log.add("info", c.name, f"{label} taper carries fins: kept as one cone (a RAS fin set sits on one "
                         "part)")
        else:
            pick = self.ask("taper-shape", c.name, f"'{c.name}': {label} taper ({fd:.3f} -> {ad:.3f} in)",
                            "RASAero transitions and boattails are cones only; a curve becomes one cone or a chain of "
                            "cones, each starting at the end diameter of the one in front.", [
                                Choice(f"cones{k}", f"{k} chained cones with their joints on OpenRocket's curve",
                                       f"closest outline: max radius gap {100 * gap:.1f}% of R; {k} RAS parts"),
                                Choice("cone", "one cone with the same ends and length",
                                       f"max radius gap {100 * gap1:.1f}% of R; one RAS part")], f"cones{k}")
        chain = pick != "cone"
        if not chain:
            ds = [fd, ad]
        h = L / (len(ds) - 1)
        frusta = sum(math.pi * h / 12 * (d0 * d0 + d0 * d1 + d1 * d1) for d0, d1 in zip(ds, ds[1:]))
        what = f"{k} chained cones" if chain else "conical"
        self.shape_dv.append((c.name, label, what, frusta - v,
                              "" if chain or hosts_fins else f"--choice taper-shape:{c.name}=cones{k}"))
        return ds

    def _shape_notes(self, parts: list[RasPart]) -> None:
        """Probed 11-28 (#27): RAS transitions and boattails are cones only (no shape input). OpenRocket's CP for a
        curved taper is the slender-body one, so the written outline moves the rocket CP by -2 dV / (Aref CNa),
        dV = V_RAS - V_OR (matches OpenRocket within 0.01 in for every shape). Info only: it does not pick the
        geometry (geometry-first rule)."""
        if not self.shape_dv:
            return
        dref = max(p.diameter for p in parts)
        aref = math.pi * dref * dref / 4
        cna = self._cna_estimate(parts, dref)
        for name, shape, what, dv, fix in self.shape_dv:
            d = -2 * dv / (aref * cna) if cna > 0 else 0.0
            where = (f"{abs(d):.2f} in ({abs(d) / dref:.2f} cal) {'aft' if d > 0 else 'forward'}" if abs(d) >= 0.005
                     else "less than 0.01 in")
            self.log.add("warn" if abs(d) >= 0.1 * dref else "info", name,
                         f"{shape} taper -> {what} (RASAero transitions and boattails are cones only): "
                         f"volume {-dv:+.2f} in^3 vs OpenRocket's curve moves the subsonic CP about {where} "
                         f"(rocket CNa est. {cna:.1f}/rad); ends and length are kept", impact="stability",
                         fix=fix)

    @staticmethod
    def _cna_estimate(parts: list[RasPart], dref: float) -> float:
        """Slender-body nose and tapers plus Barrowman fins (RAS count factor), per the max-diameter Aref."""
        cna = 0.0
        for p in parts:
            if p.kind == "NoseCone":
                cna += 2 * (p.diameter / dref) ** 2
            elif p.kind in ("Transition", "BoatTail"):
                cna += 2 * (p.rear_diameter ** 2 - p.diameter ** 2) / dref ** 2
            if p.fin is not None and p.fin.span > 0:
                f = p.fin
                t = finsmod.Trap(f.chord, f.tip_chord, f.span, f.sweep)
                cna += (finsmod.barrowman_cna(t, f.count, p.diameter / 2) * finsmod.ras_count_factor(f.count)
                        * (p.diameter / dref) ** 2)
        return cna

    def _lateral_area(self, c: Comp) -> float:
        r0, r1 = c.fore_r, c.aft_r
        return math.pi * (r0 + r1) * math.hypot(c.length, r1 - r0)

    @staticmethod
    def _is_base_drag_hack(c: Comp) -> bool:
        # the CD override is not required: the hack's mass / CG / CP / CD overrides vary between recipes, the shape
        # (an expanding cone from a point, behind the base) is what makes it non-airframe
        return c.tag == "transition" and c.aft_r > 0 and c.fore_r < 0.05 * c.aft_r

    def _emit(self, pc: _Piece, cur_d: float, last: bool) -> tuple[list[RasPart], float]:
        src = "+".join(pc.names)
        if pc.kind in ("transition", "boattail"):
            if abs(pc.fore_d - cur_d) > TOL_IN and abs(pc.fore_d - cur_d) / cur_d >= 0.002:
                return self._transition_step(pc, cur_d, last)
            if abs(pc.aft_d - cur_d) < TOL_IN:
                self.log.add("info", src, "transition ends at the upstream diameter -> BodyTube")
                return self._tube_parts(pc, cur_d), cur_d
            kind = "BoatTail" if pc.kind == "boattail" and pc.aft_d < cur_d else "Transition"
            p = RasPart(kind, _in(pc.length), cur_d, rear_diameter=pc.aft_d, source=src)
            if kind == "BoatTail" and pc.aft_d < MIN_TAIL_D_IN:
                self.log.add("info", src, f"tail cone to a point: written with a {MIN_TAIL_D_IN} in aft diameter "
                             "(RAS moves the CP about 12 in aft at exactly 0; no other effect)", impact="stability")
            if pc.fins:
                if kind == "BoatTail":
                    p.fin = self._fin(pc.fins[0], pc.x1, pc.aft_d)
                else:  # cannot happen: transitions never host fins after _attach
                    self.log.add("major", src, "fins on a transition dropped", impact="drag+stability")
            return [p], pc.aft_d
        d = pc.fore_d
        if abs(d - cur_d) <= TOL_IN or abs(d - cur_d) / max(cur_d, 1e-9) < 0.002:
            return self._tube_parts(pc, cur_d), cur_d
        return self._step(pc, cur_d, last)

    def _transition_step(self, pc: _Piece, cur_d: float, last: bool) -> tuple[list[RasPart], float]:
        """A transition / tail whose fore diameter is not the diameter of the part in front (a bare step, e.g. a
        fin-can sleeve ending at the tail, or a gap tube under a can). probed 11-28 (RAS_QUESTIONS #44): RAS starts
        every part at the diameter in front (after a FinCan: its OD) and ignores the part's own fore diameter; a
        conical step Transition in front keeps the rest of the cone exact (FinCan + step + BoatTail = its twin)."""
        src, L_in = "+".join(pc.names), _in(pc.length)
        what = "tail" if pc.kind == "boattail" else "transition"
        ramp = min(abs(pc.fore_d - cur_d) / 2 / math.tan(math.radians(STEP_RAMP_DEG)), L_in / 2)
        d_mid = pc.fore_d + (pc.aft_d - pc.fore_d) * ramp / L_in  # the OR cone's diameter where the step ends
        choices = [
            Choice("step", f"insert a {STEP_RAMP_DEG:.0f} deg conical step ({cur_d:.3f} -> {d_mid:.3f} in over "
                   f"{ramp:.2f} in, taken from the front of the {what})",
                   f"keeps the {what}'s own cone from there on; the step's pressure drag becomes a short cone"),
            Choice("start", f"start the {what} at {cur_d:.3f} in (RAS's default)",
                   f"same length and aft diameter, but a {'steeper' if cur_d > pc.fore_d else 'shallower'} cone "
                   "than OpenRocket's")]
        rec = "step"  # geometry-first (11-29): keeps the rest of OpenRocket's cone
        pick = "start" if abs(d_mid - cur_d) <= TOL_IN else self.ask(
            "tail-start", pc.names[0], f"'{pc.names[0]}' starts at {pc.fore_d:.3f} in, the part in front ends at "
            f"{cur_d:.3f} in", "RASAero starts every part at the diameter of the part in front (after a FinCan: the "
            f"can's OD) and ignores the {what}'s own fore diameter.", choices, rec)
        if pick == "start":
            self.log.add("warn", src, f"{what} starts at {pc.fore_d:.3f} in but the part in front ends at "
                         f"{cur_d:.3f} in; RAS starts it at {cur_d:.3f} in (its cone angle changes)",
                         impact="drag+stability", fix=f"--choice tail-start:{pc.names[0]}=step")
            rest = _Piece(pc.kind, pc.x0, pc.x1, cur_d, pc.aft_d, pc.names, pc.fins, pc.lugs, pc.rails)
            return self._emit(rest, cur_d, last)
        tr = RasPart("Transition", ramp, cur_d, rear_diameter=d_mid, source=f"{src} (step ramp)")
        rest = _Piece(pc.kind, pc.x0 + ramp * IN, pc.x1, d_mid, pc.aft_d, pc.names, pc.fins, pc.lugs, pc.rails)
        self.log.add("warn", src, f"bare step {cur_d:.3f} -> {pc.fore_d:.3f} in in front of the {what} written as a "
                     f"{ramp:.2f} in conical step (RAS has no bare steps); the {what} keeps its cone from there",
                     impact="drag")
        new, d = self._emit(rest, d_mid, last)
        return [tr] + new, d

    def _tube_parts(self, pc: _Piece, d: float) -> list[RasPart]:
        """Cut a tube so that each RAS BodyTube carries at most one fin set, one lug and one rail guide."""
        src = "+".join(pc.names)
        fins_ = sorted(pc.fins, key=lambda g: g.le_x)
        # guide §3.8 / Manual p.17 (rail, lug, shoe or none): one launch-guide type per part, so a lug and a rail guide get separate segments (RAS
        # lug / rail drag is position-free, RAS_QUESTIONS #15)
        k = max(1, len(fins_), len(pc.lugs) + len(pc.rails))
        cuts = [pc.x0]
        for a, b in zip(fins_, fins_[1:]):
            te = a.le_x + a.lead.length
            c = (te + b.le_x) / 2 if te <= b.le_x else (a.le_x + b.le_x) / 2
            cuts.append(c)
        cuts.append(pc.x1)
        if any(b - a < 1e-4 for a, b in zip(cuts, cuts[1:])):
            cuts = [pc.x0 + pc.length * i / len(fins_) for i in range(len(fins_) + 1)] if fins_ else [pc.x0, pc.x1]
        while len(cuts) - 1 < k:  # more lugs / rails than fin sets: halve the longest section
            i = max(range(len(cuts) - 1), key=lambda j: cuts[j + 1] - cuts[j])
            cuts.insert(i + 1, (cuts[i] + cuts[i + 1]) / 2)
        if k > 1:
            self.log.add("info", src, f"split into {k} RAS BodyTubes (RAS holds one fin set / lug / rail per part; "
                         "the sum is exact)")
        seg = []  # each fin set goes on the segment holding its root-chord midpoint
        for g in fins_:
            mid = sum(g.root_span()) / 2
            seg.append(next((j for j in range(len(cuts) - 1) if mid < cuts[j + 1]), len(cuts) - 2))
        if len(set(seg)) < len(seg):  # two would share a segment: one per segment, in order
            seg = list(range(len(fins_)))
        out = []
        for j in range(len(cuts) - 1):
            p = RasPart("BodyTube", _in(cuts[j + 1] - cuts[j]), d, source=src if k == 1 else f"{src} [{j + 1}/{k}]")
            if j in seg:
                p.fin = self._fin(fins_[seg.index(j)], cuts[j + 1], d)
            if j < len(pc.lugs):
                p.lug_diameter, p.lug_length = pc.lugs[j][:2]
            elif j - len(pc.lugs) < len(pc.rails):
                p.rail_diameter, p.rail_height = pc.rails[j - len(pc.lugs)][:2]
            out.append(p)
        return out
