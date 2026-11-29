"""Nose cones: OpenRocket profile -> the RASAero nose shape."""

from __future__ import annotations

import math

from .. import nose as nosemod
from ..cdx1 import RasPart
from ..decisions import Choice
from ..ork import Comp
from .common import ConversionError, _d, _in


# probed 11-29 (RAS_QUESTIONS #59): an Elliptical nose with L <= D/2 (hemisphere or flatter) stops every RAS run with
# "Value was either too large or too small for a Decimal"; L = 1.001 R runs at D 0.5-40 in and converges on L -> R+
ELL_MIN = 1.001


class NoseMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _nose_or_shape(self, c: Comp) -> tuple[str, float]:
        shape = (c.text("shape") or "ogive").lower()
        p = c.num("shapeparameter", 1.0 if shape == "ogive" else 0.5 if shape in ("power", "parabolic") else 0.0)
        return shape, float(p)

    def _nose(self, c: Comp) -> tuple[RasPart, float]:
        shape, p = self._nose_or_shape(c)
        L, R = c.length, c.aft_r
        if L <= 0 or R <= 0:
            raise ConversionError(f"nose cone '{c.name}' has zero length or radius")
        d = _d(R)
        exact = nosemod.exact_ras(shape, p)
        if exact:
            name, n = exact
            if name == "Power Law" and not 0 < n <= 1:
                self.log.add("major", c.name, f"power-law exponent {n:g} outside (0, 1]; RASAero cannot take it",
                             impact="drag+stability")
                n = min(max(n, 0.1), 1.0)
            if name == "Tangent Ogive":
                return self._ogive(c, L, R, d), d
            if name == "Elliptical" and L <= ELL_MIN * R:
                return self._short_ellipse(c, L, R, d), d
            return RasPart("NoseCone", _in(L), d, shape=name, power_law=n, source=c.name), d
        n_fit, gap_fit = nosemod.power_n_by_profile(shape, p, L, R)
        named = [(nm, g) for nm, g in nosemod.named_by_profile(shape, p, L, R)  # #59: RAS cannot run this one
                 if not (nm == "Elliptical" and L <= ELL_MIN * R)]
        gaps = dict(named, **{"Power Law": gap_fit})
        choices = [Choice("power-fit", f"Power Law n = {n_fit:.4f}", f"closest power-law profile: RMS radius gap "
                          f"{gap_fit:.2%} of R")]
        choices += [Choice(f"named:{nm}", nm, f"RMS radius gap {g:.2%} of R") for nm, g in named[:3]]
        rec = min(choices, key=lambda ch: gaps[ch.key.split(":", 1)[1] if ":" in ch.key else "Power Law"]).key
        pick = self.ask("nose-shape", "", f"nose '{c.name}': OpenRocket {shape} (parameter {p:g})",
                        "RASAero has no identical profile; these are its closest shapes (same length and base).",
                        choices, rec)
        if pick == "power-fit":
            nm, part = "Power Law", RasPart("NoseCone", _in(L), d, shape="Power Law", power_law=n_fit, source=c.name)
            label = f"Power Law n = {n_fit:.4f}"
        else:
            nm = label = pick.split(":", 1)[1]
            part = RasPart("NoseCone", _in(L), d, shape=nm, source=c.name)
        self.log.add("warn", c.name, f"{shape} {p:g} -> {label} (closest profile: RMS radius gap {gaps[nm]:.2%} of R)",
                     impact="drag+stability" if gaps[nm] > 0.03 else "drag")
        return part, d

    def _short_ellipse(self, c: Comp, L: float, R: float, d: float) -> RasPart:
        """#59: RAS cannot run an Elliptical nose of L <= R. Closest representable shapes: the same ellipse made
        ELL_MIN x R long (the rocket grows by the difference), or the closest Power Law at the true length."""
        L2 = ELL_MIN * R
        n = 400
        xs = [(i + 0.5) * L2 / n for i in range(n)]  # OpenRocket's profile is R behind its nose (the tube)
        gap_long = math.sqrt(sum((nosemod.profile("ellipsoid", 0, L, R, x) - nosemod.profile("ellipsoid", 0, L2, R, x))
                                 ** 2 for x in xs) / n) / R
        n_fit, gap_fit = nosemod.power_n_by_profile("ellipsoid", 0.0, L, R)
        long_part = RasPart("NoseCone", _in(L2), d, shape="Elliptical", source=c.name)
        why = (f"elliptical nose L/D {L / (2 * R):.3f}: RASAero cannot run an Elliptical nose of length <= radius "
               "(RAS_QUESTIONS #59)")
        if L >= 0.99 * R:  # a hemisphere: 0.1 % longer is the same shape to drawing accuracy
            self.log.add("info", c.name, f"{why}; written {_in(L2 - L):.4f} in longer (RMS radius gap {gap_long:.2%})",
                         impact="minor")
            return long_part
        pick = self.ask("nose-short", c.name, f"nose '{c.name}': {why}", "Both are geometry; pick the closer outline.", [
            Choice("lengthen", f"Elliptical {_in(L2):.3f} in long", f"same ellipse made {_in(L2 - L):.3f} in longer "
                   f"(rocket longer by that much, CG from the tip shifts too): RMS radius gap {gap_long:.2%} of R"),
            Choice("power-fit", f"Power Law n = {n_fit:.4f}", f"true length: RMS radius gap {gap_fit:.2%} of R")],
            "lengthen" if gap_long <= gap_fit else "power-fit")
        if pick == "lengthen":
            self.log.add("warn", c.name, f"{why}; written {_in(L2 - L):.3f} in longer, the rocket grows by that much",
                         impact="drag+stability")
            return long_part
        self.log.add("warn", c.name, f"{why}; written as Power Law n = {n_fit:.4f} (RMS radius gap {gap_fit:.2%})",
                     impact="drag+stability")
        return RasPart("NoseCone", _in(L), d, shape="Power Law", power_law=n_fit, source=c.name)

    def _ogive(self, c: Comp, L: float, R: float, d: float) -> RasPart:
        """#4: RAS puts a tangent ogive's subsonic CP at 0.466 L whatever the fineness; the true ogive's CP moves
        forward on stubby noses (0.43 L at L/D 1), so a short ogive converts with its CP slightly aft in RAS."""
        vol = nosemod.volume("ogive", 1.0, L, R)
        shift = (vol - nosemod.ras_volume("Tangent Ogive", L, R)) / (math.pi * R * R)  # m, + = RAS CP aft
        keep = RasPart("NoseCone", _in(L), d, shape="Tangent Ogive", source=c.name)
        if abs(shift) < 0.005 * L:
            return keep
        msg = (f"tangent ogive L/D {L / (2 * R):.2f}: RASAero places its CP at 0.466 L for any ogive, "
               f"{_in(shift):.3f} in aft of the true ogive's (OpenRocket); the shape is converted exactly")
        self.log.add("info" if abs(shift) < 0.02 * L else "warn", c.name, msg, impact="stability")
        return keep
