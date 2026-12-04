"""Drag and stability notes: what RASAero adds or misses (lugs, rail guides, blunt fins, overhangs, notches).

Nothing here changes the CDX1. These are log entries for the places where
the converted geometry is exact but RAS and OpenRocket model it differently,
so the user knows which CD or CP difference to expect and why. The
constants are fits to probes of RAS itself (see RAS_QUESTIONS).
"""

from __future__ import annotations

import math

from ..cdx1 import RasPart
from .body import SLEEVE_TAGS
from .common import TOL_IN, _in


class NotesMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    # probed (RAS_QUESTIONS #15, #16): lug dCD = 5.75 (d/Dref)^2, length- and Mach-free;
    # rail guide dCD = K(M) d h / Dref^2 with K 6.73 at M0.3, ~8.0 from M0.6 (one entry per part)
    LUG_K = 5.75

    # The M0.3 value; the notes are all for M0.3
    RAIL_K = 6.73

    # K over Mach, probed 12-02 (audit M2, tools/probes/ras_guide_mach.py; any size, Dref 4 in): the lug is flat
    # to M0.9 then ~1.5x supersonic, the rail peaks ~1.8x at M0.9. A guide is rated by the highest K up to the
    # flight's max Mach (M0.3 when there is no sim)
    GUIDE_MACH = (0.3, 0.6, 0.9, 1.1, 1.5, 2.0, 3.0)

    # Lug K at each GUIDE_MACH
    LUG_KM = (5.75, 5.75, 5.75, 8.386, 8.588, 8.669, 8.668)

    # Rail guide K at each GUIDE_MACH
    RAIL_KM = (6.727, 8.021, 12.032, 10.531, 7.927, 7.162, 7.162)

    # probed (#25, #31): blunt fin sections get subsonic cd_wave = 0.29 x frontal/Aref (exact), and cd_fin_frict of
    # f(s/R) x frontal/Aref at short chords (#39: less on long root chords), Rounded = 0.356 x Square; OpenRocket's
    # fin drag is several times lower there
    # Rounded-edge friction as a share of square-edge friction
    FIN_EDGE_ROUNDED = 0.356

    # probed 11-28 (#39, n3 t 3 mm sweep (1-taper) cr/2, M0.3; body length has no effect): the friction part is
    # f(s/R) x this table [s/R 1, 2.4, 6][taper 0 .. 1][root chord FIN_EDGE_CR m]; chord and taper do not separate
    FIN_EDGE_SR = (1.0, 2.4, 6.0)

    # Taper ratio (tip chord / root chord) grid
    FIN_EDGE_TAPER = (0.0, 0.25, 0.5, 0.75, 1.0)

    # Root chord grid in metres
    FIN_EDGE_CR = (0.025, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8)

    # One block per s/R, one row per taper, one column per root chord
    FIN_EDGE_T = (
        (
            (1.465, 1.370, 1.201, 0.944, 0.747, 0.598, 0.478, 0.374, 0.244),
            (1.187, 1.133, 1.019, 0.765, 0.581, 0.440, 0.323, 0.230, 0.209),
            (0.998, 0.973, 0.900, 0.659, 0.479, 0.337, 0.225, 0.212, 0.192),
            (0.861, 0.853, 0.801, 0.599, 0.422, 0.271, 0.229, 0.216, 0.196),
            (0.755, 0.752, 0.702, 0.537, 0.376, 0.266, 0.262, 0.258, 0.251),
        ),
        (
            (1.233, 1.211, 1.146, 0.956, 0.770, 0.621, 0.497, 0.391, 0.255),
            (1.090, 1.078, 1.038, 0.838, 0.653, 0.500, 0.369, 0.264, 0.240),
            (0.995, 0.988, 0.960, 0.758, 0.574, 0.411, 0.278, 0.264, 0.240),
            (0.926, 0.922, 0.882, 0.693, 0.510, 0.338, 0.293, 0.281, 0.259),
            (0.874, 0.871, 0.813, 0.622, 0.435, 0.308, 0.303, 0.299, 0.290),
        ),
        (
            (1.101, 1.096, 1.080, 0.972, 0.819, 0.678, 0.552, 0.437, 0.289),
            (1.038, 1.034, 1.023, 0.880, 0.720, 0.568, 0.429, 0.311, 0.287),
            (0.996, 0.993, 0.978, 0.804, 0.634, 0.471, 0.326, 0.316, 0.295),
            (0.966, 0.963, 0.924, 0.736, 0.553, 0.374, 0.330, 0.324, 0.309),
            (0.943, 0.940, 0.877, 0.671, 0.469, 0.332, 0.327, 0.323, 0.313),
        ),
    )

    @staticmethod
    def _lerp(xs, ys, x: float) -> float:
        """Interpolate ys at x piecewise-linearly, clamped at both ends.

        Args:
            xs: Increasing grid points.
            ys: Values at those points.
            x (float): Where to interpolate.

        Returns:
            float: ys[0] below the grid, ys[-1] above it.
        """
        if x <= xs[0]:
            return ys[0]
        for x0, x1, y0, y1 in zip(xs, xs[1:], ys, ys[1:]):
            if x <= x1:
                return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
        return ys[-1]

    @classmethod
    def fin_edge_k(cls, airfoil: str, span_over_r: float, taper: float = 0.5, root_m: float = 0.0) -> float:
        """RAS M0.3 fin CD per frontal/Aref for a blunt section: 0.29 (subsonic cd_wave, thickness only) plus
        friction f(s/R) (fitted 1 % at taper 0.5, chord <= 2 R) x FIN_EDGE_T(s/R, taper, root chord [m]).
        Off-grid vs live RAS (86 fins, R 1-2 in): median 1.5 %, worst 13 %; sweep is not in the table (LE sweep =
        root chord reads 30 % off at 0.3 m). shortcut: no sweep axis, add one if long swept blunt fins matter."""
        # f(s/R): the fitted friction factor, floored so a tiny span
        # cannot blow up the 1/x terms
        x = max(span_over_r, 0.25)
        f = 1.684 + 2.309 / x + 0.467 / x**2
        lam = min(max(taper, 0.0), 1.0)
        # Read the table at this root chord and taper, once per s/R block,
        # then interpolate between the blocks in log(s/R)
        by_sr = [cls._lerp(cls.FIN_EDGE_TAPER, [cls._lerp(cls.FIN_EDGE_CR, row, root_m) for row in blk], lam)
                 for blk in cls.FIN_EDGE_T]
        f *= cls._lerp([math.log(v) for v in cls.FIN_EDGE_SR], by_sr, math.log(x))
        # 0.29: the subsonic wave drag, the same for both edge shapes
        return 0.29 + (cls.FIN_EDGE_ROUNDED * f if airfoil == "Rounded" else f)

    def _guide_k(self, ks) -> float:
        """The highest guide K (LUG_KM or RAIL_KM) the flight meets, from M0.3 to its max Mach (M0.3 if unknown)."""
        mm = self.max_mach if self.max_mach is not None else 0.3
        return max([self._lerp(self.GUIDE_MACH, ks, mm)] + [k for m, k in zip(self.GUIDE_MACH, ks) if m <= mm])

    def _lug_notes(self, parts: list[RasPart]) -> None:
        """Note the extra drag RAS gives lugs, rail guides and blunt fins.

        RAS charges a lug and a rail guide by their size alone, and a fin
        with a square or rounded edge by its frontal area, so its CD comes
        out higher than OpenRocket's for the same parts.
        """
        # RAS's reference diameter is the largest body diameter
        dref = max((p.diameter for p in parts), default=0.0)
        if dref <= 0:
            return
        for p in parts:
            d = getattr(p, "lug_diameter", 0.0) or 0.0
            if d > 0:
                self._drag_note(
                    p.source,
                    self._guide_k(self.LUG_KM) * (d / dref) ** 2,
                    # RAS: 5.75 (d/Dref)^2 on the lug OD subsonic (~8.7 supersonic), ignoring length;
                    # OpenRocket counts only the tube's ring and friction
                    f"{d:.3f} in launch lug",
                    "LaunchLugDiameter",
                )
            d, h = getattr(p, "rail_diameter", 0.0) or 0.0, getattr(p, "rail_height", 0.0) or 0.0
            if d > 0 and h > 0:
                self._drag_note(
                    p.source,
                    self._guide_k(self.RAIL_KM) * d * h / dref**2,
                    # RAS: about 6.7 d h / Dref^2 at M0.3, 12 at M0.9, 7-8 supersonic, for the whole entry
                    f"{d:.3f} x {h:.3f} in rail guide",
                    "RailGuideDiameter",
                )
            f = p.fin
            # Only blunt sections: an airfoiled fin has no frontal-area drag
            if f is not None and f.airfoil in ("Rounded", "Square") and f.thickness > 0:
                # All the fins' edge-on area as a share of Aref
                frontal = f.count * f.thickness * f.span / (math.pi / 4 * dref**2)
                # A quarter of Aref or more is enough to dominate the CD. RAS's own
                # estimate (fin_edge_k * frontal) is not printed: RAS-internal detail (user 11-30)
                thick = frontal >= 0.25
                self.log.add(
                    "warn" if thick else "info",
                    p.source,
                    f"{f.count} {f.airfoil.lower()}-edge fins, {f.thickness:.3f} in thick: RAS charges blunt "
                    f"fin edges by their frontal area, {'a lot ' if thick else ''}more drag than OpenRocket "
                    "(which charges more body friction instead); compare total CD only",
                    impact="drag",
                    fix="the real fin thickness and edge shape matter here: an airfoiled "
                    "section (Biconvex / Subsonic NACA in RAS) removes most of it" if thick else "",
                )

    def _overhang_note(self, part: RasPart, which: str) -> None:
        """probed 11-28: fins sliding aft past the end move the CP alike in both tools (CNa unchanged, even with the
        root LE behind the body), so an overhang converts exactly; a fin behind the body is wrong in both."""
        f = part.fin
        if f is None:
            return
        # How far the fin reaches behind the part's aft end: Location is
        # the root chord's distance from the aft end, and the fin's rear is
        # either the root trailing edge or the tip trailing edge
        over = max(f.chord, f.sweep + f.tip_chord) - f.location
        if over <= TOL_IN:
            return
        # Location at or below 0: the whole root is behind the part
        if f.location <= TOL_IN:
            self.log.add(
                "warn",
                part.source,
                f"fins start {max(0.0, -f.location):.2f} in behind {which} aft end: both "
                "OpenRocket and RASAero still count full body-mounted lift, which a detached fin does not have",
                impact="stability",
                fix="check the fin position in OpenRocket",
            )
        else:
            self.log.add(
                "info",
                part.source,
                f"fins overhang {which} aft end by {over:.2f} in (converted exactly: "
                "both tools treat them as body-mounted)",
            )

    def _notch_note(self, tail: RasPart, dref: float) -> None:
        """probed (RAS_QUESTIONS #22, #34): in the stack RAS nests a sustainer BoatTail inside the booster, keeps the
        tail's negative lift (as OpenRocket does: its step behind the tail has no lift, #32) and adds almost no drag
        for the notch. The converter lengthens the booster by the tail so its fins stay at OR's station."""
        if tail.kind not in ("BoatTail", "Transition") or not tail.rear_diameter or dref <= 0:
            return
        # _emit stores a Transition / BoatTail's fore diameter here
        fore = tail.diameter
        # Only a narrowing tail leaves a notch
        if tail.rear_diameter >= fore - TOL_IN:
            return
        # The tail's slender-body lift (negative for a narrowing cone)
        dcna = 2 * ((tail.rear_diameter / dref) ** 2 - (fore / dref) ** 2)
        self.log.add(
            "warn",
            tail.source,
            f"stack config: RAS nests this tail inside the booster; Booster Length includes the tail's "
            f"{tail.length:.2f} in so the booster fins stay at OpenRocket's station. Both tools count the "
            f"tail's lift (CNa {dcna:+.2f}/rad); RAS adds almost no notch drag. The sustainer config is "
            "unaffected",
            impact="stability",
        )

    def _drag_note(self, src: str, dcd: float, what: str, field: str, fix: str = "") -> None:
        """Note that RAS adds drag for a part; a dCD of 0.05 or more is a warning with a fix.
        The dCD itself is not printed (user 11-30: RAS-internal detail)."""
        big = dcd >= 0.05
        fix = fix or f"if the rocket flies without it (rail vs rod, removable), set {field} to 0 in RAS"
        self.log.add(
            "warn" if big else "info",
            src,
            f"{what}: RAS gives it {'a lot ' if big else ''}more drag than OpenRocket, so expect a higher RAS CD",
            impact="drag",
            fix=fix if big else "",
        )

    def _rocket_level_notes(self) -> None:
        """Log what applies to the whole rocket: dropped pods, the reference
        area, parts sticking out of the base, supersonic fin lift and CD overrides.
        """
        rk, log = self.rk, self.log
        # RAS has one body on the axis; pods and side boosters cannot be
        # written at all
        for st in rk.parallel:
            log.add(
                "major",
                st.name,
                f"{'pod set' if st.tag == 'podset' else 'parallel (side) booster'} dropped: "
                "RASAero models one axisymmetric stack only",
                impact="drag+stability",
                fix="Add the pods' drag by hand (RASAero 'CD multiplier' / a ballast part) or analyse them "
                "separately; their fins and bodies are NOT in the RAS file.",
            )
        if rk.reference_type not in ("maximum", ""):
            log.add(
                "info",
                "rocket",
                f"OpenRocket reference is '{rk.reference_type}'; RASAero always uses the "
                "maximum body diameter, so compare CDs only after rescaling to the same area",
            )
        # An inner part (usually the motor tube) sticking out behind the base is real outside geometry that
        # OpenRocket gives no aero, and RAS has no way to take it: a narrow tube behind the base would make RAS
        # compute base drag on the motor tube instead of the airframe. So it is only reported, never asked.
        # Only the bottom stage: in a stage above, the part reaches into the next stage (an interstage coupler).
        bottom = rk.stages[-1]
        for c in bottom.all():
            if c.tag in SLEEVE_TAGS and c.aft_x > bottom.aft_x + 1e-4:
                log.add(
                    "warn",
                    c.name,
                    f"sticks out {_in(c.aft_x - bottom.aft_x):.3f} in behind the base: OpenRocket gives it no "
                    "drag and RASAero has no part for it, so it is in neither file",
                    impact="drag",
                )
        fins = any(c.tag in ("trapezoidfinset", "ellipticalfinset", "freeformfinset")
                   for st in rk.stages for c in st.all())
        if fins and self.max_mach is not None and self.max_mach >= 1.0:  # probed #36
            log.add(
                "info",
                "rocket",
                # OpenRocket uses 2/beta (one surface's pressure coefficient), half of linear
                # (Ackeret) theory; RAS is about 1.2x Ackeret with body carry-over
                f"flight reaches M{self.max_mach:.2f}: above about Mach 1.5 RAS gives the fins about twice "
                "OpenRocket's lift (OpenRocket uses half of Ackeret theory), so RAS's CP sits further aft. "
                "A difference between the programs, not a conversion error",
                impact="stability",
            )
        # A CD override is not geometry, so RAS cannot take it (the base drag
        # hack is handled in body.py). Mass / CG overrides are flight-sim
        # inputs; RASAero takes mass from its own motor / weights page.
        for st in rk.stages:
            for c in st.all():
                if c.el.find("overridecd") is not None and not self._is_base_drag_hack(c):
                    log.add(
                        "warn",
                        c.name,
                        "OpenRocket CD override is not transferable: RASAero computes this "
                        "part's drag from its geometry",
                        impact="drag",
                        fix="If the override encodes test data, apply it in RASAero as a CD multiplier.",
                    )
