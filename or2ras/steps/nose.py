"""Nose cones: OpenRocket profile -> the RASAero nose shape.

OpenRocket has more nose shapes than RASAero (secant ogives, the parabolic
series, Haack noses other than Von Karman and LV-Haack, ...).
A shape both programs share is copied exactly. For the rest the user picks
from RAS shapes of the same length and base diameter, ranked by how far their
outline is from the real nose (the RMS radius gap, as a share of the base
radius). The recommended pick is always the closest outline, never the one
whose drag or CP happens to match OpenRocket's (geometry first).
"""

from __future__ import annotations

import math

from .. import nose as nosemod
from ..cdx1 import RasPart
from ..decisions import Choice
from ..ork import Comp
from .common import ConversionError, _d, _in

# Shortest Elliptical nose RAS runs, as a multiple of its radius. With a length
# of the radius or less (a hemisphere or flatter) every RAS run stops with
# "Value was either too large or too small for a Decimal"; 1.001 R runs at
# diameters of 0.5-40 in and converges as the length approaches R
# (RAS_QUESTIONS #59).
ELL_MIN = 1.001

# Points along the nose for the RMS radius gap of a lengthened ellipse
_PROFILE_SAMPLES = 400


class NoseMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _nose_or_shape(self, comp: Comp) -> tuple[str, float]:
        """Return the OpenRocket nose shape and its shape parameter."""
        # When the file leaves them out, use OpenRocket's own defaults: an
        # ogive with parameter 1 (tangent), and a power / parabolic nose of 0.5
        shape = (comp.text("shape") or "ogive").lower()
        if shape == "ogive":
            default_parameter = 1.0
        elif shape in ("power", "parabolic"):
            default_parameter = 0.5
        else:
            default_parameter = 0.0
        return shape, float(comp.num("shapeparameter", default_parameter))

    def _nose(self, comp: Comp) -> tuple[RasPart, float]:
        """Convert an OpenRocket nose cone to a RAS NoseCone.

        A shape RAS has exactly is written as is. Otherwise the user picks
        between the closest power law and RAS's closest named shapes, each
        ranked by its RMS radius gap.

        Returns:
            tuple[RasPart, float]: The NoseCone and its base diameter in inches.

        Raises:
            ConversionError: If the nose has no length or radius.
        """
        shape, parameter = self._nose_or_shape(comp)
        length, radius = comp.length, comp.aft_r
        if length <= 0 or radius <= 0:
            raise ConversionError(f"nose cone '{comp.name}' has zero length or radius")
        diameter = _d(radius)
        # RAS crashes on an elliptical nose this short (see ELL_MIN)
        too_short_for_ellipse = length <= ELL_MIN * radius

        # Shapes RAS has exactly (conical, tangent ogive, elliptical, Von
        # Karman, LV-Haack and power law) are copied as they are
        exact = nosemod.exact_ras(shape, parameter)
        if exact:
            name, power = exact
            # RAS only takes power-law exponents from 0 to 1 (guide 3.1), so
            # anything else is clamped to the nearest end and flagged. n = 0 (a
            # flat-faced cylinder) runs headless in RAS (RAS_QUESTIONS #67)
            if name == "Power Law" and not 0 <= power <= 1:
                self.log.add("major", comp.name, f"power-law exponent {power:g} outside 0..1; RASAero cannot take it",
                             impact="drag+stability")
                power = min(max(power, 0.0), 1.0)
            if name == "Tangent Ogive":
                return self._ogive(comp, length, radius, diameter), diameter
            if name == "Elliptical" and too_short_for_ellipse:
                return self._short_ellipse(comp, length, radius, diameter), diameter
            return RasPart("NoseCone", _in(length), diameter, shape=name, power_law=power, source=comp.name), diameter

        # No exact match. Two kinds of candidates:
        # - the power law y = R (x / L)^n with the n that best fits the real
        #   outline. RAS lets n be any value in (0, 1], so it can usually
        #   follow the real profile more closely than a fixed named shape;
        # - RAS's named shapes, of which the three closest are offered.
        fitted_power, fitted_gap = nosemod.power_n_by_profile(shape, parameter, length, radius)
        named = [
            (name, gap)
            for name, gap in nosemod.named_by_profile(shape, parameter, length, radius)
            if not (name == "Elliptical" and too_short_for_ellipse)
        ]
        gaps = dict(named, **{"Power Law": fitted_gap})
        choices = [Choice("power-fit", f"Power Law n = {fitted_power:.4f}",
                          f"closest power-law profile: RMS radius gap {fitted_gap:.2%} of R")]
        choices += [Choice(f"named:{name}", name, f"RMS radius gap {gap:.2%} of R") for name, gap in named[:3]]

        # The recommended choice is whichever has the smallest radius gap,
        # i.e. the outline closest to the real nose. That is often the power
        # law, but a named shape wins when it is closer.
        def gap_of(choice: Choice) -> float:
            _, _, name = choice.key.partition(":")
            return gaps[name or "Power Law"]

        pick = self.ask(
            "nose-shape",
            "",
            f"nose '{comp.name}': OpenRocket {shape} (parameter {parameter:g})",
            "RASAero has no identical profile; these are its closest shapes (same length and base).",
            choices,
            min(choices, key=gap_of).key,
        )
        if pick == "power-fit":
            name = "Power Law"
            label = f"Power Law n = {fitted_power:.4f}"
            part = RasPart("NoseCone", _in(length), diameter, shape=name, power_law=fitted_power, source=comp.name)
        else:
            name = label = pick.split(":", 1)[1]
            part = RasPart("NoseCone", _in(length), diameter, shape=name, source=comp.name)
        # A gap over 3 % of the radius is big enough to move the CP, not just
        # the drag
        self.log.add(
            "warn",
            comp.name,
            f"{shape} {parameter:g} -> {label} (closest profile: RMS radius gap {gaps[name]:.2%} of R)",
            impact="drag+stability" if gaps[name] > 0.03 else "drag",
        )
        return part, diameter

    def _short_ellipse(self, comp: Comp, length: float, radius: float, diameter: float) -> RasPart:
        """Convert an elliptical nose no longer than ELL_MIN times its radius.

        RAS cannot run it (RAS_QUESTIONS #59). The closest shapes it can run are
        the same ellipse made ELL_MIN x R long, which makes the rocket longer, or
        the closest power law at the true length. A hemisphere is lengthened
        without asking, since 0.1 % is the same shape to drawing accuracy.
        """
        long_length = ELL_MIN * radius
        # Compare the real and the lengthened ellipse at evenly spaced points
        # along the longer one. Behind the end of the real (shorter) nose its
        # profile is just the tube radius, as in OpenRocket.
        stations = [(i + 0.5) * long_length / _PROFILE_SAMPLES for i in range(_PROFILE_SAMPLES)]
        squared_gaps = ((nosemod.profile("ellipsoid", 0, length, radius, x)
                         - nosemod.profile("ellipsoid", 0, long_length, radius, x)) ** 2 for x in stations)
        long_gap = math.sqrt(sum(squared_gaps) / _PROFILE_SAMPLES) / radius
        fitted_power, fitted_gap = nosemod.power_n_by_profile("ellipsoid", 0.0, length, radius)
        long_part = RasPart("NoseCone", _in(long_length), diameter, shape="Elliptical", source=comp.name)
        why = (
            f"elliptical nose L/D {length / (2 * radius):.3f}: "
            "RASAero cannot run an Elliptical nose of length <= radius (RAS_QUESTIONS #59)"
        )
        added = _in(long_length - length)

        # Within 1 % of a hemisphere the lengthened ellipse is the same shape
        # to drawing accuracy, so there is nothing worth asking
        if length >= 0.99 * radius:
            self.log.add("info", comp.name, f"{why}; written {added:.4f} in longer (RMS radius gap {long_gap:.2%})",
                         impact="minor")
            self.nose_added_in = added
            return long_part
        # Recommend whichever outline is closer: the slightly longer ellipse
        # (right shape, wrong length) or the power law (right length, shape
        # only approximated)
        pick = self.ask(
            "nose-short",
            comp.name,
            f"nose '{comp.name}': {why}",
            "Both are geometry; pick the closer outline.",
            [
                Choice(
                    "lengthen",
                    f"Elliptical {_in(long_length):.3f} in long",
                    f"same ellipse made {added:.3f} in longer "
                    f"(rocket longer by that much, CG from the tip shifts too): RMS radius gap {long_gap:.2%} of R",
                ),
                Choice(
                    "power-fit",
                    f"Power Law n = {fitted_power:.4f}",
                    f"true length: RMS radius gap {fitted_gap:.2%} of R",
                ),
            ],
            "lengthen" if long_gap <= fitted_gap else "power-fit",
        )
        if pick == "lengthen":
            self.log.add(
                "warn",
                comp.name,
                f"{why}; written {added:.3f} in longer, the rocket grows by that much "
                "(launch CGs moved aft with it)",
                impact="drag+stability",
            )
            self.nose_added_in = added
            return long_part
        self.log.add("warn", comp.name,
                     f"{why}; written as Power Law n = {fitted_power:.4f} (RMS radius gap {fitted_gap:.2%})",
                     impact="drag+stability")
        return RasPart("NoseCone", _in(length), diameter, shape="Power Law", power_law=fitted_power, source=comp.name)

    def _ogive(self, comp: Comp, length: float, radius: float, diameter: float) -> RasPart:
        """Write a tangent ogive exactly, noting where RAS puts its CP.

        RAS puts a tangent ogive's subsonic CP at 0.466 L whatever its fineness,
        but the true ogive's CP moves forward on stubby noses (0.43 L at L/D 1),
        so a short ogive has its CP slightly aft in RAS (RAS_QUESTIONS #4).
        """
        volume = nosemod.volume("ogive", 1.0, length, radius)
        ras_volume = nosemod.ras_volume("Tangent Ogive", length, radius)
        # In metres; positive when RAS's CP is aft of the true one
        cp_shift = (volume - ras_volume) / (math.pi * radius * radius)
        part = RasPart("NoseCone", _in(length), diameter, shape="Tangent Ogive", source=comp.name)
        # Under 0.5 % of the length is too small to mention; under 2 % it is
        # only worth a note
        if abs(cp_shift) < 0.005 * length:
            return part
        message = (
            f"tangent ogive L/D {length / (2 * radius):.2f}: RASAero places its CP at 0.466 L for any ogive, "
            f"{_in(cp_shift):.3f} in aft of the true ogive's (OpenRocket); the shape is converted exactly"
        )
        level = "info" if abs(cp_shift) < 0.02 * length else "warn"
        self.log.add(level, comp.name, message, impact="stability")
        return part
