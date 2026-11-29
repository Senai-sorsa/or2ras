"""Surface finish: OpenRocket sets a roughness per component, RASAero one surface for the whole rocket.

Both programs use an equivalent sand-grain roughness ks in a roughness-limited skin-friction law, where Cf grows
like ks^0.2 (Schlichting / OpenRocket technical documentation). So one rocket-wide value is the wetted-area mean of
ks^0.2, and the nearest RAS surface is picked in ks^0.2 space. The names do NOT line up: OpenRocket's
"smooth paint" is 20 um but RASAero's "Smooth Paint" is 0.00025 in = 6.35 um (RAS User's Manual p.35, Table 1;
RAS's default is Smooth, zero roughness).
"""

from __future__ import annotations

from .cdx1 import SURFACES

IN = 0.0254


def effective_ks(items: list[tuple[float, float]]) -> float:
    """items: (wetted area, ks [m]). Area-weighted mean in ks^0.2, back to ks [m]."""
    tot = sum(a for a, _ in items)
    if tot <= 0:
        return 0.0
    return (sum(a * ks ** 0.2 for a, ks in items) / tot) ** 5


def ranked_surfaces(ks_m: float) -> list[tuple[str, float]]:
    """RAS surfaces nearest first: (name, distance in ks^0.2 [in^0.2])."""
    k = (ks_m / IN) ** 0.2
    return sorted(((name, abs(v ** 0.2 - k)) for name, v in SURFACES.items()), key=lambda t: t[1])


# by-name intent: what an engineer would pick in RASAero for the finish named in OpenRocket
BY_NAME = {
    "rough": "Rough Camouflage Paint",
    "roughunfinished": "Rough Camouflage Paint",
    "unfinished": "Camouflage Paint",
    "normal": "Smooth Paint",
    "smooth": "Smooth Paint",
    "optimum": "Sheet Metal",
    "polished": "Polished",
    "finishpolished": "Polished",
    "mirror": "Smooth (Zero Roughness)",
}


# probed 11-28 (RAS_QUESTIONS #41): RAS's Reynolds number is 2.33e7 per metre of rocket per unit Mach (sea level),
# and Turbulence = False is Prandtl-Schlichting transition at Re_x 5e5: Cf = Cf_turb - 1700/Re on a smooth body
RAS_RE_PER_M_MACH = 2.33e7


def laminar_body_ratio(length_m: float, mach: float = 0.3) -> float:
    """RAS smooth-body friction with Turbulence = False over Turbulence = True (whole-body Reynolds number)."""
    import math
    re = max(RAS_RE_PER_M_MACH * length_m * mach, 5e5)  # below Re_tr the body is all laminar: hold the floor
    cf_t = 0.455 / math.log10(re) ** 2.58
    return 1.0 - 1700.0 / re / cf_t
