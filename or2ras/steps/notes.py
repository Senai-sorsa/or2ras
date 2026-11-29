"""Drag and stability notes: what RASAero adds or misses (lugs, rail guides, blunt fins, overhangs, notches)."""

from __future__ import annotations

import math

from ..cdx1 import RasPart
from ..ork import INNER_TAGS
from .common import IN, TOL_IN


class NotesMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    # probed (RAS_QUESTIONS #15, #16): lug dCD = 5.75 (d/Dref)^2, length- and Mach-free;
    # rail guide dCD = K(M) d h / Dref^2 with K 6.73 at M0.3, ~8.0 from M0.6 (one entry per part)
    LUG_K = 5.75

    RAIL_K = 6.73

    # probed (#25, #31): blunt fin sections get subsonic cd_wave = 0.29 x frontal/Aref (exact), and cd_fin_frict of
    # f(s/R) x frontal/Aref at short chords (#39: less on long root chords), Rounded = 0.356 x Square; OpenRocket's
    # fin drag is several times lower there
    FIN_EDGE_ROUNDED = 0.356

    # probed 11-28 (#39, n3 t 3 mm sweep (1-taper) cr/2, M0.3; body length has no effect): the friction part is
    # f(s/R) x this table [s/R 1, 2.4, 6][taper 0 .. 1][root chord FIN_EDGE_CR m]; chord and taper do not separate
    FIN_EDGE_SR = (1.0, 2.4, 6.0)

    FIN_EDGE_TAPER = (0.0, 0.25, 0.5, 0.75, 1.0)

    FIN_EDGE_CR = (0.025, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8)

    FIN_EDGE_T = (
        ((1.465, 1.370, 1.201, 0.944, 0.747, 0.598, 0.478, 0.374, 0.244),
         (1.187, 1.133, 1.019, 0.765, 0.581, 0.440, 0.323, 0.230, 0.209),
         (0.998, 0.973, 0.900, 0.659, 0.479, 0.337, 0.225, 0.212, 0.192),
         (0.861, 0.853, 0.801, 0.599, 0.422, 0.271, 0.229, 0.216, 0.196),
         (0.755, 0.752, 0.702, 0.537, 0.376, 0.266, 0.262, 0.258, 0.251)),
        ((1.233, 1.211, 1.146, 0.956, 0.770, 0.621, 0.497, 0.391, 0.255),
         (1.090, 1.078, 1.038, 0.838, 0.653, 0.500, 0.369, 0.264, 0.240),
         (0.995, 0.988, 0.960, 0.758, 0.574, 0.411, 0.278, 0.264, 0.240),
         (0.926, 0.922, 0.882, 0.693, 0.510, 0.338, 0.293, 0.281, 0.259),
         (0.874, 0.871, 0.813, 0.622, 0.435, 0.308, 0.303, 0.299, 0.290)),
        ((1.101, 1.096, 1.080, 0.972, 0.819, 0.678, 0.552, 0.437, 0.289),
         (1.038, 1.034, 1.023, 0.880, 0.720, 0.568, 0.429, 0.311, 0.287),
         (0.996, 0.993, 0.978, 0.804, 0.634, 0.471, 0.326, 0.316, 0.295),
         (0.966, 0.963, 0.924, 0.736, 0.553, 0.374, 0.330, 0.324, 0.309),
         (0.943, 0.940, 0.877, 0.671, 0.469, 0.332, 0.327, 0.323, 0.313)))

    @staticmethod
    def _lerp(xs, ys, x: float) -> float:
        """piecewise-linear, clamped at both ends"""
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
        x = max(span_over_r, 0.25)
        f = 1.684 + 2.309 / x + 0.467 / x ** 2
        lam = min(max(taper, 0.0), 1.0)
        by_sr = [cls._lerp(cls.FIN_EDGE_TAPER, [cls._lerp(cls.FIN_EDGE_CR, row, root_m) for row in blk], lam)
                 for blk in cls.FIN_EDGE_T]
        f *= cls._lerp([math.log(v) for v in cls.FIN_EDGE_SR], by_sr, math.log(x))
        return 0.29 + (cls.FIN_EDGE_ROUNDED * f if airfoil == "Rounded" else f)

    def _lug_notes(self, parts: list[RasPart]) -> None:
        dref = max((p.diameter for p in parts), default=0.0)
        if dref <= 0:
            return
        for p in parts:
            d = getattr(p, "lug_diameter", 0.0) or 0.0
            if d > 0:
                self._drag_note(p.source, self.LUG_K * (d / dref) ** 2,
                                f"{d:.3f} in lug (RAS: 5.75*(d/Dref)^2 on the lug OD, ignoring length; OpenRocket "
                                "counts only the tube's ring and friction)", "LaunchLugDiameter")
            d, h = getattr(p, "rail_diameter", 0.0) or 0.0, getattr(p, "rail_height", 0.0) or 0.0
            if d > 0 and h > 0:
                self._drag_note(p.source, self.RAIL_K * d * h / dref ** 2,
                                f"{d:.3f} x {h:.3f} in rail guide (RAS: about 6.7*d*h/Dref^2 at M0.3, about 8 from "
                                "M0.6, for the whole entry)", "RailGuideDiameter")
            f = p.fin
            if f is not None and f.airfoil in ("Rounded", "Square") and f.thickness > 0:
                frontal = f.count * f.thickness * f.span / (math.pi / 4 * dref ** 2)
                k = self.fin_edge_k(f.airfoil, f.span / (p.diameter / 2), f.tip_chord / f.chord if f.chord > 0 else 1.0,
                                    f.chord * IN)
                thick = frontal >= 0.25
                self.log.add("warn" if thick else "info", p.source,
                             f"RAS fin drag about CD {k * frontal:.3f} for these {f.count} "
                             f"{f.airfoil.lower()}-edge fins, {f.thickness:.3f} in thick (frontal area {frontal:.0%} of "
                             "Aref, at M0.3). RAS charges blunt fins by frontal area, several times OpenRocket's fin "
                             "drag, while OpenRocket charges more body friction: compare total CD only"
                             + ("; on a short body expect RAS CD well above OpenRocket's" if thick else ""),
                             impact="drag", fix="the real fin thickness and edge shape matter here: an airfoiled "
                             "section (Biconvex / Subsonic NACA in RAS) removes most of it" if thick else "")

    def _overhang_note(self, part: RasPart, which: str) -> None:
        """probed 11-28: fins sliding aft past the end move the CP alike in both tools (CNa unchanged, even with the
        root LE behind the body), so an overhang converts exactly; a fin behind the body is wrong in both."""
        f = part.fin
        if f is None:
            return
        over = max(f.chord, f.sweep + f.tip_chord) - f.location
        if over <= TOL_IN:
            return
        if f.location <= TOL_IN:
            self.log.add("warn", part.source, f"fins start {-f.location:.2f} in behind {which} aft end: both "
                         "OpenRocket and RASAero still count full body-mounted lift, which a detached fin does not have",
                         impact="stability", fix="check the fin position in OpenRocket")
        else:
            self.log.add("info", part.source, f"fins overhang {which} aft end by {over:.2f} in (converted exactly: "
                         "both tools treat them as body-mounted)")

    def _notch_note(self, tail: RasPart, dref: float) -> None:
        """probed (RAS_QUESTIONS #22, #34): in the stack RAS nests a sustainer BoatTail inside the booster, keeps the
        tail's negative lift (as OpenRocket does: its step behind the tail has no lift, #32) and adds almost no drag
        for the notch. The converter lengthens the booster by the tail so its fins stay at OR's station."""
        if tail.kind not in ("BoatTail", "Transition") or not tail.rear_diameter or dref <= 0:
            return
        fore = tail.diameter  # _emit stores a Transition / BoatTail's fore diameter here
        if tail.rear_diameter >= fore - TOL_IN:
            return
        dcna = 2 * ((tail.rear_diameter / dref) ** 2 - (fore / dref) ** 2)
        self.log.add("warn", tail.source,
                     f"stack config: RAS nests this tail inside the booster; Booster Length includes the tail's "
                     f"{tail.length:.2f} in so the booster fins stay at OpenRocket's station. Both tools count the "
                     f"tail's lift (CNa {dcna:+.2f}/rad); RAS adds almost no notch drag. The sustainer config is "
                     "unaffected", impact="stability")

    def _drag_note(self, src: str, dcd: float, what: str, field: str, fix: str = "") -> None:
        big = dcd >= 0.05
        fix = fix or f"if the rocket flies without it (rail vs rod, removable), set {field} to 0 in RAS"
        self.log.add("warn" if big else "info", src,
                     f"RAS adds about dCD {dcd:.3f} for this {what}; expect RAS CD above OpenRocket's", impact="drag",
                     fix=fix if big else "")

    def _rocket_level_notes(self) -> None:
        rk, log = self.rk, self.log
        for st in rk.parallel:
            log.add("major", st.name, f"{'pod set' if st.tag == 'podset' else 'parallel (side) booster'} dropped: "
                    "RASAero models one axisymmetric stack only", impact="drag+stability",
                    fix="Add the pods' drag by hand (RASAero 'CD multiplier' / a ballast part) or analyse them "
                        "separately; their fins and bodies are NOT in the RAS file.")
        if rk.reference_type not in ("maximum", ""):
            log.add("info", "rocket", f"OpenRocket reference is '{rk.reference_type}'; RASAero always uses the "
                    "maximum body diameter, so compare CDs only after rescaling to the same area")
        inner = sorted({c.tag for st in rk.stages for c in st.all() if c.tag in INNER_TAGS
                        and c.tag not in ("parachute", "streamer")})  # those go to Recovery
        if inner:
            log.add("info", "rocket", f"internal parts ignored (no aerodynamic effect): {', '.join(inner)}")
        fins = any(c.tag in ("trapezoidfinset", "ellipticalfinset", "freeformfinset") for st in rk.stages
                   for c in st.all())
        if fins and self.max_mach is not None and self.max_mach >= 1.0:  # probed #36
            log.add("info", "rocket", f"flight reaches M{self.max_mach:.2f}: above about M1.5 OpenRocket's fin lift "
                    "is half of linear (Ackeret) theory (it uses 2/beta, one surface's pressure coefficient), RASAero's "
                    "is about 1.2x it (body carry-over). Expect RAS supersonic CNa about 2x and its CP further aft: "
                    "a model difference, not a conversion error", impact="stability")
        for st in rk.stages:
            for c in st.all():
                if c.el.find("overridecd") is not None and not self._is_base_drag_hack(c):
                    log.add("warn", c.name, "OpenRocket CD override is not transferable: RASAero computes this "
                            "part's drag from its geometry", impact="drag",
                            fix="If the override encodes test data, apply it in RASAero as a CD multiplier.")
                if c.el.find("overridemass") is not None or c.el.find("overridecg") is not None:
                    pass  # mass/CG overrides are flight-sim inputs; RASAero takes mass from its own motor/weights page
