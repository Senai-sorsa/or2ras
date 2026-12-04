"""Fin sets: trapezoid, elliptical, freeform and tube fins, their counts, airfoils
and sets that share a station.

RASAero is much stricter about fins than OpenRocket:

- One fin set per body part, and it must be a trapezoid.
- Only 3 to 8 fins per set (FIN_COUNTS), all identical and evenly spaced.
- No tube fins, cant, fillets or named "airfoil" section.

Everything OpenRocket allows beyond that has to be turned into the closest
trapezoid RAS accepts. The rule throughout is "geometry first": the RAS fin is
the shape closest to the real one, never one resized to match OpenRocket's
lift or drag. Whenever there is more than one sensible answer the user is
asked (self.ask), and every change is written to the log (self.log).
"""

from __future__ import annotations

import math

from .. import fins as finsmod
from ..cdx1 import FIN_COUNTS, RasFin
from ..decisions import Choice, Custom
from ..ork import Comp, _radius, fin_points
from .common import IN, _in, _FinGroup

# 0.25 mm: below build precision, e.g. OR example Pods' 2.54e-4 m strake offset
TINY_OVERHANG_IN = 0.01
# RAS shows and saves lengths to 4 decimals: the smallest step its GUI tells apart [in]
RAS_STEP_IN = 1e-4

# Fields two fin sets must share to be merged into one set
_SAME_FIN_FIELDS = ("rootchord", "tipchord", "height", "sweeplength", "thickness", "cant")


def _trapezoid(comp: Comp) -> finsmod.Trap:
    """Return a trapezoidal fin set's outline from its OpenRocket fields."""
    return finsmod.Trap(comp.num("rootchord", 0.0) or 0.0, comp.num("tipchord", 0.0) or 0.0,
                        comp.num("height", 0.0) or 0.0, comp.num("sweeplength", 0.0) or 0.0)


def _closest_outline(group: _FinGroup) -> finsmod.Trap:
    """Return a fin group's outline, or the best-fit trapezoid of a freeform one.

    Unlike FinsMixin._freeform this logs nothing: it is only used to average
    outlines in _combine, and the real fit is logged later when the fin is
    written.
    """
    # Already reduced to a trapezoid (combined sets, tube fins)
    if group.trap is not None:
        return group.trap
    if group.lead.tag == "trapezoidfinset":
        return _trapezoid(group.lead)
    # Elliptical and freeform fins: fewer than 3 points has no area at all
    points = fin_points(group.lead)
    if len(points) < 3:
        return finsmod.Trap(0.0, 0.0, 0.0, 0.0)
    return finsmod.best_fit(points)[0]


class FinsMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _combine(self, groups: list[_FinGroup]) -> list[_FinGroup]:
        """Offer to combine unlike fin sets that share a station.

        A count RASAero cannot take (1 vertical + 2 ventral, strakes 1 + 2 + 2,
        ...) can become one RAS set with the total count and the fin-count-weighted
        average outline (root, tip, span, sweep, root LE station): the single shape
        closest to all the fins, not one sized to match area or CNa.
        """
        result = []
        rest = sorted(groups, key=lambda group: group.le_x)
        while rest:
            # Sets that start before the end of another set's root share its station
            cluster = [rest.pop(0)]
            while rest and rest[0].le_x < max(g.root_span()[1] for g in cluster) - 1e-9:
                cluster.append(rest.pop(0))
            total = sum(g.count for g in cluster)
            # Only worth offering when it helps: a lone set or a total that is still outside 3-8 fins are
            # left for the normal per-set conversion. Sets RAS takes as they are (3 big + 3 small
            # interleaved) are offered too since 12-03, but kept separate by default (fincombine probe:
            # combining moves RAS's CNa ~15 % and CP ~1 in; neither is the clear match)
            valid = all(g.count in FIN_COUNTS for g in cluster)
            if len(cluster) < 2 or total not in FIN_COUNTS:
                result += cluster
                continue
            names = " + ".join(f"{g.count}x '{g.name}'" for g in cluster)
            le_x = min(g.le_x for g in cluster)
            # (fin count, outline, LE offset from le_x) of each set
            outlines = [(g.count, _closest_outline(g), g.le_x - le_x) for g in cluster]
            # Nothing to average if none of the sets has any area
            if not any(outline.area > 0 for _, outline, _ in outlines):
                result += cluster
                continue

            # Average weighted by fin count, so a 2-fin set counts twice as much
            # as a single fin. value(t, o) picks one number from an outline t
            # and its offset o.
            def mean(value):
                weighted = (count * value(t, o) for count, t, o in outlines)
                return sum(weighted) / total

            # Per-fin average of each dimension (the least-squares closest single
            # outline), with the root LE at the mean station
            le_x += mean(lambda t, o: o)
            average = finsmod.Trap(mean(lambda t, o: t.root), mean(lambda t, o: t.tip),
                                   mean(lambda t, o: t.span), mean(lambda t, o: t.sweep))
            choices = [
                Choice("combine", f"one RAS set of {total} fins (root {_in(average.root):.3f}, span "
                                  f"{_in(average.span):.3f}, tip {_in(average.tip):.3f} in)",
                       "every dimension is the per-fin average of the real fins (the one shape closest to all "
                       "of them); count unchanged"),
                Choice("separate", "convert each set on its own",
                       "each set keeps its shape but is rounded to 3-8 fins (adds fins) or dropped, one RAS part each"
                       if not valid else
                       "each set keeps its shape and count, one RAS part each: RAS adds no fin-to-fin interference "
                       "between them, and the later part's Fins button is locked in the RAS GUI (it starts inside "
                       "the first set's overhang)"),
            ]
            pick = self.ask("fin-combine", cluster[0].name, f"fin sets at one station: {names}",
                            "RASAero needs 3-8 identical, evenly spaced fins per set; these sets share a station "
                            "but differ in count or shape.", choices, "separate" if valid else "combine")
            # Combining is recommended because one set with the real total count
            # keeps every fin; "separate" has to add or drop fins to reach 3-8
            if pick == "separate":
                result += cluster
                continue
            # The thickness is averaged the same way as the outline
            thicknesses = (g.count * (g.lead.num("thickness", 0.0) or 0.0) for g in cluster)
            thickness = sum(thicknesses) / total
            comps = [comp for g in cluster for comp in g.comps]
            combined = _FinGroup(comps, total, le_x, average, thickness)
            self.log.add("warn", combined.name,
                         f"{names} combined into one RAS set of {total} fins with the per-fin average outline "
                         f"(root {_in(average.root):.3f}, tip {_in(average.tip):.3f}, span {_in(average.span):.3f}, "
                         f"sweep {_in(average.sweep):.3f} in); real shapes, orientation and asymmetry lost",
                         impact="stability")
            result.append(combined)
        return result

    def _tube_fins(self, comp: Comp, required: bool = False) -> _FinGroup | None:
        """Convert a tube fin set to planar fins of the same size, or drop it.

        RASAero has no tube fins. Recommended (user 11-28, geometry first): n
        planar fins with chord = tube length, span = tube diameter and thickness =
        tube wall. No lift-sized stand-in (geometry-first rule, 11-29).
        """
        count = int(comp.num("fincount", comp.num("instancecount", 1))) or 1
        length = comp.length
        wall = comp.num("thickness", 0.0) or 0.0
        body_radius = comp.parent.aft_r if comp.parent is not None else 0.0
        # OpenRocket's tag is <radius> ("auto [cached]"); it ignores <outerradius>
        tube_radius = _radius(comp.el, "radius")
        if tube_radius is None or tube_radius <= 0:
            # Auto: the tubes touch each other and the body (OR TubeFinSet auto
            # radius). With n tubes around a body of radius R, neighbouring tube
            # centres are 2 (R + r) sin(pi / n) apart, and touching means that
            # equals 2 r, so r = R k / (1 - k) with k = sin(pi / n).
            k = math.sin(math.pi / count) if count >= 3 else 0.0
            tube_radius = body_radius * k / (1 - k) if 0 < k < 1 else 0.0
        if length <= 0 or tube_radius <= 0 or count < 1:
            self.log.add("major", comp.name, "tube fins dropped: no length / radius to size a stand-in",
                         impact="drag+stability")
            return None

        # "same" is recommended because it keeps the real size of the tubes; any
        # fin resized to give the tubes' lift would be a different rocket
        span = 2 * tube_radius
        choices = [Choice("same", f"{count} planar fins of the same size: chord {_in(length):.3f}, span "
                                  f"{_in(span):.3f} (tube diameter), thickness {_in(wall):.3f} in (tube wall)",
                           "geometry kept; a ring lifts about twice a flat fin of the same span, so RAS "
                           "CNa will be lower than the real tubes'")]
        if not required:
            choices.append(Choice("drop", "Drop them", "the RAS file has NO tube-fin lift or drag (usually unstable)"))
        pick = self.ask("tube-fins", comp.name,
                        f"tube fins '{comp.name}' ({count} x D {_in(span):.3f} in, L {_in(length):.3f} in)",
                        "RASAero has no tube fins. The closest geometry is a planar fin per tube with the same "
                        "length and the tube's diameter as span; RASAero then sees a flat fin, not a ring.",
                        choices, "same")
        if pick == "drop":
            self.log.add("major", comp.name, "tube fins dropped: RASAero has no tube fins", impact="drag+stability",
                         fix=f"re-run and pick 'same' at tube-fins:{comp.name}, or model them separately")
            return None
        # Record the real wetted area (inside and outside of each tube); the
        # RAS surface roughness is the area-weighted average of all parts'
        # finishes (effective_ks in settings.py). Only kept tubes count: dropped
        # ones are not in the RAS file (audit M12)
        self.wet.append((2 * count * 2 * math.pi * tube_radius * length, comp.roughness))
        self.log.add("warn", comp.name,
                     f"tube fins -> {count} planar fins of the same size (chord {_in(length):.3f}, span "
                     f"{_in(span):.3f} in = tube diameter, thickness = tube wall {_in(wall):.3f} in); RAS treats "
                     "them as flat fins: a ring's extra lift, the tube interior and half the wetted area are "
                     "not modelled", impact="drag+stability")
        # A rectangle: root = tip = tube length, no sweep
        outline = finsmod.Trap(length, length, span, 0.0)
        return _FinGroup([comp], count, comp.x, outline, wall, required=required)

    @staticmethod
    def _same_fins(a: Comp, b: Comp) -> bool:
        """Return whether two fin sets are identical and at the same station.

        Two such sets (say 2 + 2 fins rotated 90 deg) are one 4-fin set in RAS.
        """
        # Same kind of fin set, within 0.1 mm of each other along the body
        if a.tag != b.tag or abs(a.x - b.x) > 1e-4:
            return False
        for field in _SAME_FIN_FIELDS:
            if abs((a.num(field, 0.0) or 0.0) - (b.num(field, 0.0) or 0.0)) > 1e-6:
                return False
        same_outline = fin_points(a) == fin_points(b)
        return same_outline and a.text("crosssection") == b.text("crosssection")

    @staticmethod
    def _fin_angles(comp: Comp) -> list[float]:
        """Return the roll angle (deg, 0-360) of every fin of a set, from its first fin and count."""
        count = int(comp.num("fincount", 1)) or 1
        first = comp.num("angleoffset", comp.num("rotation", 0.0)) or 0.0
        return [(first + 360.0 * k / count) % 360.0 for k in range(count)]

    def _check_spacing(self, group: _FinGroup) -> None:
        """Warn if the fins of a group are not evenly spaced around the body.

        RAS has no roll angle for fins and assumes they are evenly spaced, so
        uneven fins (or two merged sets not rotated half a gap apart) can only
        be noted.
        """
        # The angle of every single fin, from each set's first fin and count
        angles = [a for comp in group.comps for a in self._fin_angles(comp)]
        if len(angles) < 2:
            return
        # Gap between each fin and the next, wrapping round from the last to
        # the first; more than 1 deg of difference counts as uneven
        angles.sort()
        gaps = [(b - a) for a, b in zip(angles, angles[1:] + [angles[0] + 360.0])]
        if max(gaps) - min(gaps) > 1.0:
            self.log.add("warn", group.name, f"fins not evenly spaced (gaps {', '.join(f'{x:.0f}' for x in gaps)} "
                                             "deg); RASAero assumes even spacing", impact="stability")

    def _record_fin_area(self, group: _FinGroup) -> None:
        """Add the real wetted area of a fin set that is written to RAS (both sides of every fin).

        RAS's one surface finish is the area-weighted roughness of what is in the file (effective_ks
        in settings.py), so the area is recorded here, once the set is kept, and not when it is read:
        a set dropped later (fin-count, booster sets, no area) must not pick the finish (audit M12).
        Tube fins record their own area in _tube_fins.
        """
        for comp in group.comps:
            if comp.tag == "tubefinset":
                continue
            count = int(comp.num("fincount", comp.num("instancecount", 1))) or 1
            area = finsmod.polygon_area_centroid(fin_points(comp))[0]
            self.wet.append((2 * count * area, comp.roughness))

    def _fin(self, group: _FinGroup, part_aft_x: float) -> RasFin | None:
        """Convert a fin group to the RAS fin of the part ending at part_aft_x.

        In order: note what RAS ignores (tabs, cant, fillets), reduce the outline
        to a trapezoid, bring the count into 3-8, pick the airfoil, and measure
        the fin's position from the end of its part as RAS wants it.

        Returns:
            RasFin | None: The fin, or None if the set has no area or is dropped.
        """
        comp = group.lead
        name = group.name
        # Fin tabs sit inside the body (mass only in both tools), so they are skipped without a log line
        # A combined set carries its averaged thickness; otherwise read it
        if group.thickness is not None:
            thickness = _in(group.thickness)
        else:
            thickness = _in(comp.num("thickness", 0.0) or 0.0)
        # RAS only has trapezoids: trapezoid sets are copied as they are, and
        # elliptical / freeform sets get the closest trapezoid
        if group.trap is not None:
            outline = group.trap
        elif comp.tag == "trapezoidfinset":
            outline = _trapezoid(comp)
        else:
            outline = self._freeform(comp)
        if outline.note:
            self.log.add("warn", name, outline.note, impact="stability")
        if outline.span <= 0 or outline.root <= 0:
            self.log.add("major", name, "fin set has no area; dropped", impact="drag+stability")
            return None
        # RAS only allows 3 to 8 fins per set; None means the user dropped it
        count = self._fin_count(group, outline.span, comp.parent.aft_r if comp.parent is not None else 0.0)
        if count is None:
            return None
        self._record_fin_area(group)
        airfoil, le_radius = self._airfoil(comp, thickness)
        cant = comp.num("cant", 0.0) or 0.0
        if abs(cant) > 1e-6:
            # Probed 11-28: 5 deg cant moves OpenRocket's CD +0.1 %, CNa/CP ~0;
            # what it drives is roll in flight
            self.log.add("warn", name, f"fin cant {cant:g} deg dropped: RASAero has no cant or roll. OpenRocket's "
                                       "static CD/CNa/CP barely change with it (5 deg: CD +0.1 %); the spin it gives "
                                       "in an OpenRocket flight has no RAS counterpart", impact="minor")
        if (comp.num("filletradius", 0.0) or 0.0) > 0:
            # Probed 11-28: OpenRocket's CD/CNa/CP are identical with and without
            # fillets (mass only)
            self.log.add("info", name, "fin fillets not written: RASAero has no fillets, and OpenRocket's "
                                       "aerodynamics ignore them too (mass only), so nothing aerodynamic is lost",
                         impact="none")
        # A freeform outline's first point may sit behind the component's
        # station, so the root leading edge is shifted by that point's x
        le_x = group.le_x
        points = fin_points(comp)
        if group.trap is None and comp.tag == "freeformfinset" and points:
            le_x += points[0][0]
        # Manual p.12: the fin location is from the root leading edge to the
        # bottom of its body tube
        return RasFin(count, _in(outline.root), _in(outline.span), _in(outline.sweep), _in(outline.tip),
                      thickness, _in(part_aft_x - le_x), airfoil, le_radius)

    def _freeform(self, comp: Comp) -> finsmod.Trap:
        """Return the best-fit trapezoid of an elliptical or freeform fin outline.

        RAS has trapezoids only: this is the closest outline, never an
        aero-equivalent one. The fit keeps the root and span and chooses the
        tip and sweep; "miss" is the share of the fin area that lies inside one
        shape but not the other (0 = a perfect match).
        """
        points = fin_points(comp)
        if len(points) < 3:
            return finsmod.Trap(0.0, 0.0, 0.0, 0.0, "fin outline with fewer than 3 points")
        area = finsmod.polygon_area_centroid(points)[0]
        kind = "elliptical" if comp.tag == "ellipticalfinset" else "freeform"
        outline, miss = finsmod.best_fit(points)
        shape = "best-fit trapezoid (same root and span"
        # user 12-02: the fit or their own tip chord (a dropdown). Not asked when the fit is exact
        if area > 0 and miss > 1e-3:
            outline, miss, shape = self._fin_shape(comp, kind, points, outline, miss)
        if area > 0:
            message = (f"{kind} fins -> {shape}; tip {_in(outline.tip):.3f} in, "
                       f"sweep {_in(outline.sweep):.3f} in): {miss:.1%} of the fin area lies outside one shape or "
                       f"the other, area {outline.area / area - 1:+.1%}")
        else:
            message = f"{kind} fins -> best-fit trapezoid"
        # Missing more than a quarter of the area is no longer the same fin:
        # flag it as major and tell the user what to do. Under 2 % it hardly
        # changes anything.
        fix = ""
        if miss > 0.25:
            fix = ("no trapezoid comes close: check the RAS fin against the drawing, or split the fin into "
                   "separate fin sets")
        self.log.add("major" if miss > 0.25 else "warn", comp.name, message,
                     impact="drag+stability" if miss > 0.02 else "minor", fix=fix)
        return outline

    def _fin_shape(self, comp: Comp, kind: str, points, fit: finsmod.Trap,
                   miss: float) -> tuple[finsmod.Trap, float, str]:
        """Ask which trapezoid stands in for an elliptical / freeform fin; return it, its mismatch and its name.

        Geometry first: the best fit (least area where the shapes differ) is recommended. The user may type
        their own tip chord instead; the root and span stay, and only the sweep is fitted to the outline. No
        area / centroid equivalent is offered (removed in the 11-29 geometry-first audit).
        """
        root_in = _in(fit.root)
        pick = self.ask("fin-shape", comp.name, f"'{comp.name}': {kind} fins -> trapezoid",
                        "RASAero has trapezoidal fins only, so the fin becomes a trapezoid on its own root chord and "
                        "span; type a tip chord to set it yourself (the sweep is then fitted to the outline).",
                        [Choice("fit", f"best-fit trapezoid: tip {_in(fit.tip):.3f} in, sweep {_in(fit.sweep):.3f} in "
                                       f"({miss:.1%} of the area differs)",
                                "closest outline: same root and span, tip and sweep chosen so the shapes overlap most")],
                        "fit",
                        Custom("Tip chord", "in", 0.0, round(2 * root_in, 3), "tip",
                               tuple(sorted({0.0, round(_in(fit.tip), 3), round(root_in / 2, 3), round(root_in, 3)}))))
        if pick.startswith("tip"):
            own, own_miss = finsmod.best_fit(points, tip=float(pick.removeprefix("tip")) * IN)
            return own, own_miss, "trapezoid with the chosen tip chord (same root and span"
        return fit, miss, "best-fit trapezoid (same root and span"

    def _fin_count(self, group: _FinGroup, span: float, radius: float) -> int | None:
        """Return the RAS fin count, or None to drop the set.

        RAS only allows 3 to 8 fins per set (FIN_COUNTS). Outside that range the
        user can round to the nearest count RAS takes, or drop the set. The fin
        shape is always kept, never resized to match CNa (geometry-first rule).
        span and radius (same units) set RAS's 5-8 fin factor for the lift notes.
        """
        count = group.count
        # 3-8 fins go through as they are. RAS and OpenRocket still scale the
        # lift of 5+ fins differently (fins shadow each other), so that is noted.
        if count in FIN_COUNTS:
            k = finsmod.ras_count_factor(count, span, radius) / finsmod.or_count_factor(count)
            # A model difference, not a conversion error: noted, not tuned
            if abs(k - 1) > 0.01:
                # RAS uses (1 + k/2) / (1 + k) x linear for 5-8 fins, k = r / (s + r) (0.875 at s = 2r),
                # OR 0.948/0.913/0.854/0.81 (#24, audit M1)
                self.log.add("info", group.name,
                             f"{count} fins: RASAero gives the set {abs(k - 1):.0%} {'less' if k < 1 else 'more'} "
                             "lift than OpenRocket (they count the fins' interference differently)",
                             impact="stability")
            return count
        # The closest count RAS allows: 1-2 fins become 3, 9 or more become 8.
        # cna_ratio is how much the set's normal force changes by doing so.
        near = min(max(count, FIN_COUNTS.start), FIN_COUNTS.stop - 1)
        cna_ratio = near * finsmod.ras_count_factor(near, span, radius) / (count * finsmod.or_count_factor(count))
        valid_areas = [other.count * other.planform_area() for other in self._groups_cache
                       if other is not group and other.count in FIN_COUNTS]
        # A single fin under 10 % of the largest real fin set is likely a
        # canopy or stub, not a lifting fin: dropping it is then recommended,
        # since turning it into 3 fins would add lift the rocket does not have
        tiny = count == 1 and bool(valid_areas) and group.planform_area() < 0.10 * max(valid_areas)
        if count < 3:
            model_note = " OpenRocket's CNa for 1-2 fins depends on the roll angle (0 to 2x the roll average)."
        elif count > 8:
            model_note = " OpenRocket gives more than 8 fins the CNa of 8."
        else:
            model_note = ""
        choices = [Choice("nearest", f"{near} identical fins",
                          f"keeps the fin shape; normal force x{cna_ratio:.2f} vs OpenRocket, "
                          f"fin drag x{near / count:.2f}")]
        # A booster's only fin set cannot be dropped: RAS divides by zero
        # without it
        if not group.required:
            choices.append(Choice("drop", "drop this fin set",
                                  "only for a canopy / stub that adds no real lift: "
                                  "dropping a canard moves the CP aft"))
        pick = self.ask("fin-count", group.name, f"'{group.name}' has {count} fins",
                        "RASAero's fin model only accepts 3 to 8 fins." + model_note,
                        choices, "drop" if tiny and not group.required else "nearest")
        if pick == "drop":
            self.log.add("major", group.name, f"{count}-fin set dropped (RASAero needs 3-8)", impact="drag+stability")
            return None
        self.log.add("major", group.name, f"{count} fins -> {near} identical fins", impact="drag+stability")
        return near

    def _airfoil(self, comp: Comp, thickness: float) -> tuple[str, float]:
        """Return the RAS airfoil and leading-edge radius (in) of a fin set.

        OpenRocket has three cross sections (square, rounded, airfoil); each
        maps to the closest RAS section.
        """
        section = (comp.text("crosssection") or "square").lower()
        if section == "square":
            # Probed: RAS books blunt-edge drag in fin friction, Square ~3x Rounded at t = 0.12 in. The log line
            # for it comes from the blunt-fin note in notes.py (one line per fin set, not two)
            return "Square", 0.0
        if section == "rounded":
            # Manual p.15 / #45: RAS's Rounded section is already round; LERadius
            # is ignored on it
            return "Rounded", thickness / 2
        # Subsonic NACA is recommended because, like OpenRocket's airfoil, it
        # has a rounded leading edge; Biconvex is sharp-edged and meant for
        # supersonic fins, so the max Mach is shown to help the user choose
        if section == "airfoil":
            max_mach = "unknown" if self.max_mach is None else f"{self.max_mach:.2f}"
            choices = [Choice("Subsonic NACA", "Subsonic NACA",
                              "rounded leading edge, like OpenRocket's airfoil section"),
                       Choice("Biconvex", "Biconvex", "sharp-edged (a different shape; RAS's supersonic section)")]
            pick = self.ask("fin-airfoil", comp.name, f"airfoil fins '{comp.name}' (max Mach {max_mach})",
                            "OpenRocket's 'airfoil' is a generic rounded section; RASAero needs a named one.",
                            choices, "Subsonic NACA")
            self.log.add("warn", comp.name, f"airfoil fins -> {pick}", impact="drag")
            return pick, 0.0
        # Anything else is a newer or broken file: fall back to Square
        self.log.add("warn", comp.name, f"unknown fin cross section '{section}' -> Square", impact="drag")
        return "Square", 0.0

    def _tiny_overhangs(self, parts: list) -> None:
        """A fin trailing edge a hair past its part's aft end, before a Transition / FinCan / Booster.

        The file opens and runs, but RAS's Edit dialog for those fins keeps OK disabled until the overhang is 0
        (user GUI check G4). Kept exact by default (geometry first); snapping flush is a warned option for users
        who will edit in the GUI.
        """
        for prev, nxt in zip(parts, parts[1:]):
            f = prev.fin
            # How far the root trailing edge sits behind the part's aft end
            over = f.chord - f.location if f is not None else 0.0
            # Only a hair of overhang, and only in front of the part types
            # whose Edit dialog then refuses OK
            if not 1e-6 < over <= TINY_OVERHANG_IN or nxt.kind not in ("Transition", "FinCan", "Booster"):
                continue
            # sources: guide §2.2.7; GUI check G4 (RAS_GEOMETRY_QUESTIONS)
            choices = [Choice("keep", "Keep the overhang (exact)",
                              "the fins cannot be re-saved from RAS's Edit dialog"),
                       Choice("flush", "Snap the fins flush (non-recommended)",
                              f"moves the fins {over:.4f} in forward so they can be edited in RAS's GUI")]
            pick = self.ask("fin-overhang", prev.source,
                            f"fins on '{prev.source}' overhang its aft end by {over:.4f} in "
                            f"({over * 25.4:.2f} mm), right in front of a {nxt.kind}",
                            "RASAero opens and runs the file, but its Edit dialog for these fins keeps OK disabled "
                            "while any overhang sits in front of a Transition / FinCan / Booster.",
                            choices, "keep")
            if pick == "flush":
                f.location = f.chord
                self.log.add("warn", prev.source, f"fins moved {over:.4f} in forward to sit flush with the aft end "
                                                  "so they can be edited in RAS's GUI", impact="minor")

    def _front_edge_fins(self, parts: list) -> None:
        """Fins whose root leading edge sits exactly on the front end of their BodyTube or BoatTail.

        RAS GUI check 12-03 (Lumina, offtube): distance from base equal to the tube length (to RAS's 4 decimals)
        greys Save in that tube's Edit dialog; 0.0001 in less saves. A FinCan or Booster with its fins at the
        front edge saves (SolPostSET1, Pods--powered); a BoatTail does not (btedge, same run folder). The recommended
        fix is RAS's own 4-decimal step.
        """
        for p in parts:
            f = p.fin
            on_front = f is not None and round(f.location, 4) >= round(p.length, 4)
            if p.kind not in ("BodyTube", "BoatTail") or not on_front or f.location > p.length + 1e-3:
                continue
            choices = [Choice("nudge", f"Move the leading edge {RAS_STEP_IN} in aft (RAS's 4-decimal step)",
                              "the tube's Edit dialog can then be saved in RAS"),
                       Choice("keep", "Keep the leading edge on the tube's front end (exact)",
                              "RAS greys Save in this tube's Edit dialog")]
            pick = self.ask("fin-front-edge", p.source,
                            f"fins on '{p.source}' start exactly at the front end of their RAS tube",
                            "RASAero's GUI greys Save in a body tube's Edit dialog while the fins' distance from "
                            "base equals the tube length.", choices, "nudge")
            if pick != "nudge":
                continue
            f.location = p.length - RAS_STEP_IN
            # fins that fill the whole tube keep their trailing edge and tip: only the root LE moves
            if f.chord > f.location:
                f.chord -= RAS_STEP_IN
                f.sweep -= RAS_STEP_IN
            self.log.add("info", p.source, f"fin leading edge moved {RAS_STEP_IN} in aft, off the tube's front end, "
                                           "so RAS's GUI can save the tube (Save is greyed with the fins exactly "
                                           "at the front)", impact="none")
