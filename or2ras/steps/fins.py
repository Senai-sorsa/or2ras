"""Fin sets: shapes (trapezoid, elliptical, freeform, tube fins), counts, airfoils, sets sharing a station."""

from __future__ import annotations

import math

from .. import fins as finsmod
from ..cdx1 import FIN_COUNTS, RasFin
from ..decisions import Choice
from ..ork import Comp, _radius, fin_points
from .common import IN, _in, _FinGroup


class FinsMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _combine(self, groups: list[_FinGroup]) -> list[_FinGroup]:
        """Unlike fin sets at one station (1 vertical + 2 ventral, strakes 1 + 2 + 2, ...) with a count RASAero cannot
        take: offer one RAS set with the total count and the fin-count-weighted average outline (root, tip, span,
        sweep, root LE station): the single shape closest to all the fins, not one sized to match area or CNa."""
        out, rest = [], sorted(groups, key=lambda g: g.le_x)
        while rest:
            cl = [rest.pop(0)]
            while rest and rest[0].le_x < max(g.root_span()[1] for g in cl) - 1e-9:
                cl.append(rest.pop(0))
            total = sum(g.count for g in cl)
            if len(cl) < 2 or all(g.count in FIN_COUNTS for g in cl) or total not in FIN_COUNTS:
                out += cl
                continue
            names = " + ".join(f"{g.count}x '{g.name}'" for g in cl)
            le = min(g.le_x for g in cl)
            parts = []  # (weight = fin count, Trap, LE offset from `le`)
            for g in cl:
                c = g.lead
                if g.trap is not None:
                    tr = g.trap
                elif c.tag == "trapezoidfinset":
                    tr = finsmod.Trap(c.num("rootchord", 0.0) or 0.0, c.num("tipchord", 0.0) or 0.0,
                                      c.num("height", 0.0) or 0.0, c.num("sweeplength", 0.0) or 0.0)
                else:
                    pts = fin_points(c)
                    tr = finsmod.best_fit(pts)[0] if len(pts) >= 3 else finsmod.Trap(0.0, 0.0, 0.0, 0.0)
                parts.append((g.count, tr, g.le_x - le))
            wsum = total
            if not any(t.area > 0 for _, t, _ in parts):
                out += cl
                continue

            def mean(f):
                return sum(w * f(t, o) for w, t, o in parts) / wsum

            # per-fin average of each dimension (least-squares closest single outline); root LE at the mean station
            le += mean(lambda t, o: o)
            comb = finsmod.Trap(mean(lambda t, o: t.root), mean(lambda t, o: t.tip), mean(lambda t, o: t.span),
                                mean(lambda t, o: t.sweep))
            pick = self.ask("fin-combine", cl[0].name, f"fin sets at one station: {names}",
                            "RASAero needs 3-8 identical, evenly spaced fins per set; these sets share a station "
                            "but differ in count or shape.", [
                                Choice("combine", f"one RAS set of {total} fins (root {_in(comb.root):.3f}, span "
                                       f"{_in(comb.span):.3f}, tip {_in(comb.tip):.3f} in)",
                                       "every dimension is the per-fin average of the real fins (the one "
                                       "shape closest to all of them); count unchanged"),
                                Choice("separate", "convert each set on its own",
                                       "each set keeps its shape but is rounded to 3-8 fins (adds fins) or "
                                       "dropped, one RAS part each")], "combine")
            if pick == "separate":
                out += cl
                continue
            th = sum(g.count * (g.lead.num("thickness", 0.0) or 0.0) for g in cl) / total
            new = _FinGroup([c for g in cl for c in g.comps], total, le, comb, th)
            self.log.add("warn", new.name, f"{names} combined into one RAS set of {total} fins with the "
                         f"per-fin average outline (root {_in(comb.root):.3f}, tip {_in(comb.tip):.3f}, span "
                         f"{_in(comb.span):.3f}, sweep {_in(comb.sweep):.3f} in); real shapes, orientation and "
                         "asymmetry lost", impact="stability")
            out.append(new)
        return out

    def _tube_fins(self, c: Comp, required: bool = False) -> _FinGroup | None:
        """RASAero has no tube fins. Recommended (user 11-28, geometry first): n planar fins of the same size -
        chord = tube length, span = tube diameter, thickness = tube wall; or drop. No lift-sized stand-in
        (geometry-first rule, 11-29)."""
        n = int(c.num("fincount", c.num("instancecount", 1)) or 1)
        L, t = c.length, c.num("thickness", 0.0) or 0.0
        R = c.parent.aft_r if c.parent is not None else 0.0
        ro = _radius(c.el, "radius")  # OR's tag is <radius> ("auto [cached]"); <outerradius> is ignored by OR
        if ro is None or ro <= 0:  # auto: tubes touch each other and the body (OR TubeFinSet auto radius)
            k = math.sin(math.pi / n) if n >= 3 else 0.0
            ro = R * k / (1 - k) if 0 < k < 1 else 0.0
        drop = Choice("drop", "Drop them", "the RAS file has NO tube-fin lift or drag (usually unstable)")
        if L <= 0 or ro <= 0 or n < 1:
            self.log.add("major", c.name, "tube fins dropped: no length / radius to size a stand-in",
                         impact="drag+stability")
            return None

        pick = self.ask("tube-fins", c.name, f"tube fins '{c.name}' ({n} x D {_in(2 * ro):.3f} in, L {_in(L):.3f} in)",
                        "RASAero has no tube fins. The closest geometry is a planar fin per tube with the same "
                        "length and the tube's diameter as span; RASAero then sees a flat fin, not a ring.",
                        [Choice("same", f"{n} planar fins of the same size: chord {_in(L):.3f}, span "
                                f"{_in(2 * ro):.3f} (tube diameter), thickness {_in(t):.3f} in (tube wall)",
                                "geometry kept; a ring lifts about twice a flat fin of the same span, so RAS "
                                "CNa will be lower than the real tubes'")] + ([] if required else [drop]), "same")
        self.wet.append((2 * n * 2 * math.pi * ro * L, c.roughness))  # inside + outside of each tube
        if pick == "drop":
            self.log.add("major", c.name, "tube fins dropped: RASAero has no tube fins", impact="drag+stability",
                         fix="re-run with --choice tube-fins:" + c.name + "=same, or model them separately")
            return None
        span, thick = 2 * ro, t
        self.log.add("warn", c.name, f"tube fins -> {n} planar fins of the same size (chord {_in(L):.3f}, span "
                     f"{_in(span):.3f} in = tube diameter, thickness = tube wall {_in(t):.3f} in); RAS treats "
                     "them as flat fins: a ring's extra lift, the tube interior and half the wetted area are "
                     "not modelled", impact="drag+stability")
        return _FinGroup([c], n, c.x, finsmod.Trap(L, L, span, 0.0), thick, required=required)

    @staticmethod
    def _same_fins(a: Comp, b: Comp) -> bool:
        if a.tag != b.tag or abs(a.x - b.x) > 1e-4:
            return False
        for t in ("rootchord", "tipchord", "height", "sweeplength", "thickness", "cant"):
            if abs((a.num(t, 0.0) or 0.0) - (b.num(t, 0.0) or 0.0)) > 1e-6:
                return False
        return fin_points(a) == fin_points(b) and a.text("crosssection") == b.text("crosssection")

    def _check_spacing(self, g: _FinGroup) -> None:
        angles = []
        for c in g.comps:
            n = int(c.num("fincount", 1) or 1)
            a0 = c.num("angleoffset", c.num("rotation", 0.0)) or 0.0
            angles += [(a0 + 360.0 * k / n) % 360.0 for k in range(n)]
        if len(angles) < 2:
            return
        angles.sort()
        gaps = [(b - a) for a, b in zip(angles, angles[1:] + [angles[0] + 360.0])]
        if max(gaps) - min(gaps) > 1.0:
            self.log.add("warn", g.name, f"fins not evenly spaced (gaps {', '.join(f'{x:.0f}' for x in gaps)} deg); "
                         "RASAero assumes even spacing", impact="stability")

    def _fin(self, g: _FinGroup, part_aft_x: float, body_d: float) -> RasFin | None:
        c = g.lead
        name = g.name
        if (c.num("tabheight", 0.0) or 0.0) > 0 and (c.num("tablength", 0.0) or 0.0) > 0:
            self.log.add("info", name, "fin tabs ignored: they sit inside the body (no aero effect in OpenRocket or "
                         "RASAero; mass only)")
        t = _in(g.thickness if g.thickness is not None else (c.num("thickness", 0.0) or 0.0))
        if g.trap is not None:
            tr = g.trap
        elif c.tag == "trapezoidfinset":
            tr = finsmod.Trap(c.num("rootchord", 0.0) or 0.0, c.num("tipchord", 0.0) or 0.0,
                              c.num("height", 0.0) or 0.0, c.num("sweeplength", 0.0) or 0.0)
        else:
            tr = self._freeform(c)
        if tr.note:
            self.log.add("warn", name, tr.note, impact="stability")
        if tr.span <= 0 or tr.root <= 0:
            self.log.add("major", name, "fin set has no area; dropped", impact="drag+stability")
            return None
        n, scale = self._fin_count(g, tr, body_d * IN / 2)
        if n is None:
            return None
        if scale != 1.0:  # equal-normal-force option: span and LE sweep scaled together (same sweep angle)
            tr = finsmod.Trap(tr.root, tr.tip, tr.span * scale, tr.sweep * scale)
        airfoil, le_r = self._airfoil(c, t)
        cant = c.num("cant", 0.0) or 0.0
        if abs(cant) > 1e-6:
            # probed 11-28: 5 deg cant moves OpenRocket's CD +0.1 %, CNa/CP ~0; what it drives is roll in flight
            self.log.add("warn", name, f"fin cant {cant:g} deg dropped: RASAero has no cant or roll. OpenRocket's "
                         "static CD/CNa/CP barely change with it (5 deg: CD +0.1 %); the spin it gives in an "
                         "OpenRocket flight has no RAS counterpart", impact="minor")
        if (c.num("filletradius", 0.0) or 0.0) > 0:
            # probed 11-28: OpenRocket's CD/CNa/CP are identical with and without fillets (mass only)
            self.log.add("info", name, "fin fillets not written: RASAero has no fillets, and OpenRocket's "
                         "aerodynamics ignore them too (mass only), so nothing aerodynamic is lost", impact="none")
        pts = fin_points(c)
        le_x = g.le_x + pts[0][0] if g.trap is None and c.tag == "freeformfinset" and pts else g.le_x
        # manual p.12: the fin location is from the root leading edge to the bottom of its body tube
        return RasFin(n, _in(tr.root), _in(tr.span), _in(tr.sweep), _in(tr.tip), t, _in(part_aft_x - le_x),
                      airfoil, le_r)

    def _freeform(self, c: Comp) -> finsmod.Trap:
        pts = fin_points(c)
        if len(pts) < 3:
            return finsmod.Trap(0.0, 0.0, 0.0, 0.0, "fin outline with fewer than 3 points")
        area = finsmod.polygon_area_centroid(pts)[0]
        kind = "elliptical" if c.tag == "ellipticalfinset" else "freeform"
        ol, miss = finsmod.best_fit(pts)  # RAS has trapezoids only: the closest outline, never an aero-equivalent
        self.log.add("major" if miss > 0.25 else "warn", c.name, f"{kind} fins -> best-fit trapezoid (same root and span; tip "
                     f"{_in(ol.tip):.3f} in, sweep {_in(ol.sweep):.3f} in): {miss:.1%} of the fin area lies "
                     f"outside one shape or the other, area {ol.area / area - 1:+.1%}" if area > 0 else
                     f"{kind} fins -> best-fit trapezoid", impact="drag+stability" if miss > 0.02 else "minor",
                     fix="no trapezoid comes close: check the RAS fin against the drawing, or split the fin into "
                     "separate fin sets" if miss > 0.25 else "")
        return ol

    def _fin_count(self, g: _FinGroup, tr: finsmod.Trap, body_r: float) -> tuple[int | None, float]:
        """(RAS fin count or None = drop, span scale). The span scale is always 1: the fin shape is kept, never
        resized to match CNa (geometry-first rule)."""
        n = g.count
        if n in FIN_COUNTS:
            k = finsmod.ras_count_factor(n) / finsmod.or_count_factor(n)
            if abs(k - 1) > 0.01:  # a model difference, not a conversion error: noted, not tuned
                self.log.add("info", g.name, f"{n} fins: RASAero's fin-set CNa is {k - 1:+.0%} vs OpenRocket's "
                             "(RAS uses 0.875 x linear for every 5-8 fin count, OR 0.948/0.913/0.854/0.81)",
                             impact="stability")
            return n, 1.0
        near = min(max(n, FIN_COUNTS.start), FIN_COUNTS.stop - 1)
        cna_k = near * finsmod.ras_count_factor(near) / (n * finsmod.or_count_factor(n))
        valid = [x.count * x.planform_area() for x in self._all_groups() if x is not g and x.count in FIN_COUNTS]
        tiny = n == 1 and bool(valid) and g.planform_area() < 0.10 * max(valid)
        pick = self.ask("fin-count", g.name, f"'{g.name}' has {n} fins",
                        "RASAero's fin model only accepts 3 to 8 fins." + (
                            " OpenRocket's CNa for 1-2 fins depends on the roll angle (0 to 2x the roll average)."
                            if n < 3 else
                            " OpenRocket gives more than 8 fins the CNa of 8." if n > 8 else ""), [
                            Choice("nearest", f"{near} identical fins", f"keeps the fin shape; normal force "
                                   f"x{cna_k:.2f} vs OpenRocket, fin drag x{near / n:.2f}")] + ([] if g.required else [
                            Choice("drop", "drop this fin set", "only for a canopy / stub that adds no real lift: "
                                   "dropping a canard moves the CP aft")]), "drop" if tiny and not g.required else "nearest")
        if pick == "drop":
            self.log.add("major", g.name, f"{n}-fin set dropped (RASAero needs 3-8)", impact="drag+stability")
            return None, 1.0
        self.log.add("major", g.name, f"{n} fins -> {near} identical fins", impact="drag+stability")
        return near, 1.0

    def _all_groups(self) -> list[_FinGroup]:
        return self._groups_cache

    def _airfoil(self, c: Comp, t: float) -> tuple[str, float]:
        cs = (c.text("crosssection") or "square").lower()
        if cs == "square":
            if t > 0.05:  # probed: RAS books blunt-edge drag in fin friction, Square ~3x Rounded at t = 0.12 in
                self.log.add("info", c.name, f"square-edged fins {t:.3f} in thick: RASAero's square-edge drag is "
                             "large (counted in its fin 'friction'); use Rounded if the real edges are sanded")
            return "Square", 0.0
        if cs == "rounded":  # manual p.15 / #45: RAS's Rounded section is already round; LERadius is ignored on it
            return "Rounded", t / 2
        if cs == "airfoil":
            mm = "unknown" if self.max_mach is None else f"{self.max_mach:.2f}"
            pick = self.ask("fin-airfoil", c.name, f"airfoil fins '{c.name}' (max Mach {mm})",
                            "OpenRocket's 'airfoil' is a generic rounded section; RASAero needs a named one.", [
                                Choice("Subsonic NACA", "Subsonic NACA", "rounded leading edge, like OpenRocket's "
                                       "airfoil section"),
                                Choice("Biconvex", "Biconvex", "sharp-edged (a different shape; RAS's supersonic "
                                       "section)")],
                            "Subsonic NACA")
            self.log.add("warn", c.name, f"airfoil fins -> {pick}", impact="drag")
            return pick, 0.0
        self.log.add("warn", c.name, f"unknown fin cross section '{cs}' -> Square", impact="drag")
        return "Square", 0.0
