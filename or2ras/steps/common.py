"""Shared by every conversion step: units, tolerances, probed limits and the in-between data types."""

from __future__ import annotations

from dataclasses import dataclass, field

from .. import fins as finsmod
from ..cdx1 import RasPart
from ..ork import Comp, fin_points


IN = 0.0254
TOL_IN = 1e-3  # diameters closer than this [in] are the same diameter
STEP_RAMP_DEG = 15.0  # half angle used when a plain step has to become a ramp
RAS_SMOOTH_KS_IN = 0.0004  # probed (#11): surfaces at or below this give identical drag at M0.3 only (not by M0.8)
MIN_SHOULDER_IN = 1.0  # probed: a FinCan / Booster shoulder much shorter than ~1 in explodes supersonic wave drag
FINCAN_MAX_GROWTH = 1.30


class ConversionError(ValueError):
    """The design cannot be expressed in RASAero at all."""


def _d(r_m: float) -> float:
    return 2.0 * r_m / IN


def _in(x_m: float) -> float:
    return x_m / IN


class _Ids:
    """Stable, unique decision ids: 'fin-shape:Main fins', 'fin-shape:Main fins#2', ..."""

    def __init__(self) -> None:
        self.seen: dict[str, int] = {}

    def __call__(self, base: str, name: str = "") -> str:
        slug = f"{base}:{name}" if name else base
        n = self.seen.get(slug, 0) + 1
        self.seen[slug] = n
        return slug if n == 1 else f"{slug}#{n}"


@dataclass
class _Piece:
    """An OpenRocket body section on its way to becoming one or more RAS parts (metres, absolute x)."""
    kind: str  # tube | transition | boattail | fincan
    x0: float
    x1: float
    fore_d: float  # [in]
    aft_d: float  # [in]
    names: list[str]
    fins: list[_FinGroup] = field(default_factory=list)
    lugs: list[tuple[float, float, str]] = field(default_factory=list)  # (diameter in, length in, name)
    rails: list[tuple[float, float, str]] = field(default_factory=list)  # (diameter in, height in, name)
    shoulder: float = 0.0  # fincan ramp [in]
    inside_d: float = 0.0  # fincan [in]

    @property
    def length(self) -> float:
        return self.x1 - self.x0


@dataclass
class _FinGroup:
    comps: list[Comp]  # identical fin sets at the same station, merged
    count: int
    le_x: float  # absolute root LE [m]
    trap: finsmod.Trap | None = None  # set when unlike fin sets were combined into one RAS set
    thickness: float | None = None  # [m], with trap
    required: bool = False  # a booster's only fin set: RAS divides by zero without it, so no 'drop'

    @property
    def lead(self) -> Comp:
        return self.comps[0]

    @property
    def name(self) -> str:
        return self.lead.name

    def planform_area(self) -> float:
        if self.trap is not None:
            return self.trap.area
        a, _, _ = finsmod.polygon_area_centroid(fin_points(self.lead))
        return a

    def root_span(self) -> tuple[float, float]:
        """Absolute x of root LE and TE [m]."""
        root = self.trap.root if self.trap is not None else self.lead.length
        return self.le_x, self.le_x + root


def _place(parts: list[RasPart]) -> None:
    """Write each part's fore-end Location from the nose tip, over the whole stack.

    probed (RAS_QUESTIONS #34): RAS places Transition / BoatTail lift, and a Booster's shoulder lift, by <Location>
    (a trailing BoatTail at 0 moved the stack CP 6-14 in); NoseCone / BodyTube / FinCan ignore it. A FinCan is a
    sleeve over the tube in front (#21): no length. A Booster's Location is its shoulder's fore end, Length follows
    the shoulder (#18) only when the booster is wider than the part above; an equal or narrower booster's shoulder
    adds no length (#42). A BoatTail directly before a Booster nests inside it (adds no stack length), as in RAS's own
    files (AeroPac: tail and booster both at 63).
    """
    x, d_up = 0.0, 0.0
    for i, p in enumerate(parts):
        p.location = x if p.kind != "FinCan" else x - p.length
        nested = p.kind == "BoatTail" and i + 1 < len(parts) and parts[i + 1].kind == "Booster"
        if p.kind == "Booster":
            x += (p.shoulder_length if p.diameter > d_up + TOL_IN else 0.0) + p.length
        elif p.kind != "FinCan" and not nested:
            x += p.length
        if p.kind != "FinCan" and not nested:
            d_up = p.aft_diameter
