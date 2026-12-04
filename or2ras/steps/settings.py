"""Rocket-wide settings: surface finish, analysis switches (Turbulence, Modified Barrowman), nozzle, site.

None of these change the geometry. They are the CDX1 fields that apply to the
whole rocket: one surface finish (OpenRocket sets one per part), the two
analysis switches, the nozzle exit diameter, the launch site, the recovery
devices and one flight simulation (launch weights, CGs and staging delays;
no engines: RAS cannot read OpenRocket's motors, so they are picked in RAS).

OpenRocket works in SI; RAS's CDX1 wants feet, inches, pounds, mph, deg F and
inHg, so the unit factors below are spelled out where they are used.
"""

from __future__ import annotations

import dataclasses
import math

from ..cdx1 import RECOVERY_NONE, SIM_FIELDS, SURFACES, RasDesign
from ..decisions import Choice, Decision
from ..finish import BY_NAME, effective_ks, ranked_surfaces
from ..gui_rules import base_diameters
from ..ork import INNER_TAGS, _num
from .common import IN, RAS_SMOOTH_KS_IN, ConversionError, _d


class SettingsMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _surface(self) -> str:
        """Ask for RAS's single surface finish and return its name.

        The recommended finish is the one closest to the rocket's effective
        roughness in skin-friction terms. Skin friction grows roughly with
        ks^0.2, so the distance is measured on that scale, and every part's
        roughness is weighted by its wetted area (self.wet).
        """
        ks = effective_ks(self.wet)
        # RAS finishes, closest first
        ranked = ranked_surfaces(ks)
        finishes = sorted({c.finish for st in self.rk.stages for c in st.all() if c.tag not in INNER_TAGS})
        # When every part has the same OpenRocket finish, flag the RAS finish
        # with the same name. The name is not the recommendation, because
        # same-named finishes have different roughness in the two programs.
        by_name = BY_NAME.get(finishes[0]) if len(finishes) == 1 else None
        # The page keeps one short line per finish (user 11-30: too much text). The
        # engineering behind the ranking stays here:
        # - same-named finishes differ (OpenRocket 'smooth paint' 20 um, RAS 'Smooth Paint' 6.35 um);
        # - closeness is measured in skin-friction terms (Cf ~ ks^0.2, wetted-area weighted);
        # - at M0.3 RAS gives every finish up to RAS_SMOOTH_KS_IN (Camouflage Paint) the same drag,
        #   but that smooth limit falls with speed (M0.8: Smooth Paint +2 %, Camouflage +5 %
        #   friction; M1.5: Sheet Metal +0.4 %), so for fast rockets the ranking matters (#11).
        choices = []
        for nm, _dist in ranked:
            note = []
            if nm == by_name:
                note.append("same name as in OpenRocket, but not the same roughness")
            if SURFACES[nm] <= RAS_SMOOTH_KS_IN:
                note.append("drags like Smooth at low speed")
            choices.append(Choice(nm, f"{nm} ({SURFACES[nm] * 25.4e3:.3g} um)", "; ".join(note)))
        pick = self.ask(
            "surface",
            "",
            f"Surface finish (OpenRocket: {', '.join(finishes)})",
            "RASAero II has one finish for the whole rocket. The recommended one is closest "
            f"to your parts' average roughness ({ks * 1e6:.1f} um).",
            choices,
            ranked[0][0],
        )
        # A warning when the pick is not the closest finish, or when several
        # OpenRocket finishes had to share one RAS finish
        if pick != ranked[0][0] or len(finishes) > 1:
            self.log.add(
                "warn",
                "surface",
                f"surface -> {pick} (effective OpenRocket ks {ks * 1e6:.1f} um)",
                impact="drag",
            )
        else:
            self.log.add(
                "info",
                "surface",
                f"surface -> {pick} (effective OpenRocket ks {ks * 1e6:.1f} um)",
            )
        return pick

    def _nozzles(self, design: RasDesign, stages) -> None:
        """Ask each stage's nozzle exit diameter; unknown ones are written as 0.

        OpenRocket does not store it (it is in the motor file), so it is asked
        with no recommendation. The boattail end / base diameter would be a poor
        guess: the exit is narrower than the motor, which is narrower than its
        mount, which fits inside the base, so the base overstates it (typically
        by 1.5-2.5x) and understates power-on base drag. The base is only the
        upper limit (wider makes RAS's base drag negative, guide §3.8, G12).
        """
        slots = ("sustainer", "booster1", "booster2")
        unknown = []
        for k, base in enumerate(base_diameters(design)):
            # The stage's motor mount inside diameter (the motor's size), as a hint only.
            # An inner tube keeps its size as outerradius, a body tube as radius
            group = stages[k] if k < len(stages) else []
            mounts = [c for st in group for c in st.all() if c.el.find("motormount") is not None]
            mount = max((_d((c.num("outerradius", 0.0) or c.num("radius", 0.0) or c.aft_r) - c.num("thickness", 0.0))
                         for c in mounts), default=0.0)
            name = f"booster {k}" if k else "sustainer"
            given = self._or_nozzle(mounts)
            self._cluster_note(mounts, name)
            if given is not None and given > base + 1e-9:
                # wider than the base makes RAS's power-on base drag negative (G12): asked as if absent
                self.log.add("warn", "nozzle", f"{name} nozzle exit {given:.3f} in from the OpenRocket motor "
                             f"configuration is wider than the base ({base:.3f} in); not used")
                given = None
            d = Decision(
                self.ids("nozzle", slots[k]),
                # RAS uses it for power-on base drag and the thrust gain with altitude (manual p.75)
                f"{name.capitalize()} nozzle exit diameter",
                "Not in the .ork (OpenRocket keeps it with the motor). It is smaller than the motor"
                + (f" (mount inside {mount:.3f} in)" if mount > 0 else f" (base {base:.3f} in)")
                + ". Leave it unknown to enter it later in RAS."
                if given is None else
                # OpenRocket 26.11 saves the motor's nozzle exit; a cluster is one exit of the same total area
                f"OpenRocket's motor configuration gives {given:.3f} in (all of the stage's motors as one exit "
                "of the same area).",
                [Choice("unknown", "Unknown (written as 0)", "")],
                "unknown",
            )
            if given is not None:
                d.suggested = f"{given:g}"
                d.choices.insert(0, Choice(d.suggested, f"{given:g} in", "from the OpenRocket motor configuration"))
            value = self.res.ask_number(d, base)
            if value is None:
                unknown.append(name)
            else:
                setattr(design, slots[k] + "_nozzle", value)
        if unknown:
            self.log.add(
                "warn",
                "nozzle",
                f"{', '.join(unknown)} nozzle exit diameter unknown (OpenRocket keeps it in the motor "
                "file); written as 0",
                impact="drag",
                # Manual p.75 is the source; the page number stays here, not in the user's log (plan 11-30 E)
                fix="Enter it in RAS: it sets the power-on base drag and the thrust gain with altitude.",
            )

    def _cluster_note(self, mounts, name: str) -> None:
        """Warn per mount that clusters several motors in the picked configuration: RAS flies one motor per stage
        (OpenRocket 26.11's own export warns the same). The aero is unaffected."""
        from ..ui.orview.side import CLUSTERS  # pure geometry table; lazy so steps never load the UI package

        for c in mounts:
            n = len(CLUSTERS.get((c.el.findtext("clusterconfiguration") or "single").strip(), ((0, 0),)))
            if n > 1 and any((m.get("configid") or "") == self.rk.config_id
                             for m in c.el.find("motormount").findall("motor")):
                self.log.add("warn", c.name, f"{n} clustered motors: RASAero flies one motor in the {name}; "
                             "the aero is not affected", impact="flight sim",
                             fix="In RAS's Flight Simulation pick one motor with the cluster's total thrust "
                                 "(or a motor file for the whole cluster).")

    def _or_nozzle(self, mounts) -> float | None:
        """The stage's nozzle exit (in) from OpenRocket 26.11's <nozzleexitdiameter>, or None.

        Each mount's motor for the picked simulation's configuration; n clustered motors of exit d count as
        one exit of d * sqrt(n) (same area, as OpenRocket 26.11's own RAS export). None unless every mount
        with a motor in that configuration gives one.
        """
        from ..ui.orview.side import CLUSTERS  # pure geometry table; lazy so steps never load the UI package

        area = 0.0
        for c in mounts:
            for m in c.el.find("motormount").findall("motor"):
                if (m.get("configid") or "") != self.rk.config_id:
                    continue
                v = _num(m.findtext("nozzleexitdiameter"), 0.0)  # metres; absent before OpenRocket 26.11
                if v <= 0:
                    return None
                n = len(CLUSTERS.get((c.el.findtext("clusterconfiguration") or "single").strip(), ((0, 0),)))
                area += n * (v / IN) ** 2
        return math.sqrt(area) if area > 0 else None

    def _pick_simulation(self) -> None:
        """Ask which saved OpenRocket simulation feeds RAS's launch site, flight weights and recovery events.

        user 12-01: when a file holds several launches (worst case, average day, another motor) the engineer
        decides which transfers. The pick replaces the parser's first-simulation values, so the steps after it
        read the chosen one. max_mach stays the highest of all (it only tunes warnings).
        """
        sims = self.rk.sims
        self.sim_name = sims[0][0] if sims else ""
        if len(sims) < 2:
            return
        choices = []
        for i, (name, s, _) in enumerate(sims, 1):
            # what differs between OpenRocket's launches, so the engineer can tell them apart in the prompt
            wind = s.get("windaverage", 0.0) * 2.236936
            bits = [f"wind {wind:.1f} mph" + (" ground, multilevel" if s.get("multilevel") else ""),
                    f"rod {s.get('launchrodangle', 0.0):.1f} deg",
                    f"site {s.get('launchaltitude', 0.0) / 0.3048:.0f} ft"]
            if "phase0_mass" in s:
                bits.append(f"{s['phase0_mass'] * 2.20462262:.2f} lb at launch")
            else:
                bits.append("never run: no weights")
            choices.append(Choice(f"{i}: {name}", name, ", ".join(bits)))
        key = self.ask(
            "simulation",
            "",
            f"Which of OpenRocket's {len(sims)} simulations goes to RAS's Flight Simulation?",
            "RAS holds one launch site and one set of flight weights. Only RAS's flight sim uses them: the aero "
            "is the same whichever is picked.",
            choices,
            choices[0].key,
        )
        name, cond, cid = sims[int(key.split(":")[0]) - 1]
        # keep the all-simulations max Mach: it only decides how loud the supersonic notes are
        cond = dict(cond)
        if "max_mach" in self.rk.sim_conditions:
            cond["max_mach"] = self.rk.sim_conditions["max_mach"]
        self.rk = dataclasses.replace(self.rk, sim_conditions=cond, config_id=cid)
        self.sim_name = name

    def _site(self) -> dict[str, float]:
        """Return RAS's launch-site fields from the OpenRocket simulation picked (the only one, or the first if none).

        Units: altitude and rod length in ft, rod angle in deg, wind in mph,
        temperature in deg F, pressure in inHg (left at 0 unless OpenRocket
        saved its own). Anything OpenRocket did not save keeps the default.
        """
        s = self.rk.sim_conditions
        # fuzz: a 1e9 m site altitude was written to RAS (with a -11.7 million deg F temperature); real sites and
        # OpenRocket's own limits sit far inside these bounds
        for tag, lo, hi, unit in (("launchaltitude", -1000.0, 30000.0, "m"), ("launchrodlength", 0.0, 100.0, "m"),
                                  ("launchrodangle", -90.0, 90.0, "deg"), ("windaverage", 0.0, 100.0, "m/s"),
                                  ("wind_max", 0.0, 100.0, "m/s")):
            if tag in s and not lo <= s[tag] <= hi:
                raise ConversionError(f"launch site: {tag} {s[tag]:g} {unit} is not a plausible launch condition")
        site = {
            "Altitude": 0.0,
            "Pressure": 0.0,
            "RodAngle": 0.0,
            "RodLength": 0.0,
            "Temperature": 59.0,
            "WindSpeed": 0.0,
        }
        # m -> ft
        if "launchaltitude" in s:
            site["Altitude"] = s["launchaltitude"] / 0.3048
        if "launchrodlength" in s:
            site["RodLength"] = s["launchrodlength"] / 0.3048
        # OpenRocket saves the rod angle in degrees (wind direction in rad)
        if "launchrodangle" in s:
            site["RodAngle"] = s["launchrodangle"]
        # manual p.60/62: + = headwind; any wind switches RAS to a 3-DOF weathercocking sim. m/s -> mph.
        # RAS has one speed and no direction, so write the part blowing against the rod's tilt. OpenRocket's "launch
        # into wind" points the rod at the wind's compass bearing (where it blows from), so the headwind is
        # speed x cos(rod bearing - wind bearing); with the flag set, or a vertical rod, it is all headwind
        lost = []  # what RAS's single launch site cannot hold; reported in one boxed line
        speed = s.get("windaverage", 0.0)
        head = speed
        if speed and s.get("launchrodangle", 0.0) and not s.get("launchintowind", 1.0):
            delta = math.radians(s.get("launchroddirection", 0.0)) - s.get("winddirection", 0.0)
            head = speed * math.cos(delta)
            if abs(speed * math.sin(delta)) > 0.05:
                lost.append(
                    f"the {abs(speed * math.sin(delta)) * 2.236936:.1f} mph crosswind (OpenRocket's wind is "
                    f"{math.degrees(delta) % 360:.0f} deg off the rod's tilt; only its headwind part is written)"
                )
        site["WindSpeed"] = head * 2.236936
        if s.get("multilevel"):
            lost.append(
                f"OpenRocket's {s['multilevel']:.0f}-level wind profile (ground {speed * 2.236936:.1f} mph up to "
                f"{s['wind_max'] * 2.236936:.1f} mph by {s['wind_top_alt'] / 0.3048:,.0f} ft): RAS takes one speed, "
                "so the ground level is written (the wind that matters most on and just off the rail)"
            )
        if speed and s.get("windturbulence", 0.0) > 0:
            lost.append(f"wind turbulence ({s['windturbulence'] * 100:.0f}% intensity): RAS's wind is steady")
        # manual p.61: RAS's Temperature is the launch site's; OpenRocket's ISA puts 59 F at sea level, -6.5 K/km
        # (6.5 K/km = 3.566e-3 F/ft)
        site["Temperature"] = 59.0 - 3.56616e-3 * site["Altitude"]
        # Without ISA, OpenRocket saved its own temperature and pressure
        if not s.get("isa"):
            # K -> deg F
            if "launchtemperature" in s:
                site["Temperature"] = (s["launchtemperature"] - 273.15) * 9 / 5 + 32
            # OpenRocket: pressure at the pad; RAS (manual p.62): its sea-level equivalent
            if "launchpressure" in s:
                # standard-atmosphere p(h)/p0, h in ft (floored so a very high site cannot reach 0)
                ratio = max(1 - 6.87535e-6 * site["Altitude"], 0.05) ** 5.2561
                # Pa -> inHg, then back down to sea level
                site["Pressure"] = s["launchpressure"] / 3386.389 / ratio
        # The site only feeds RAS's flight sim, never the aero (RAS_QUESTIONS #23), so it is logged, not asked
        if self.rk.sims:
            self.log.add(
                "info",
                "launch site",
                f"from OpenRocket's simulation '{self.sim_name}': altitude {site['Altitude']:.0f} ft, "
                f"rod {site['RodLength']:.1f}"
                f" ft at {site['RodAngle']:.1f} deg, wind {site['WindSpeed']:.1f} mph (+ = headwind), "
                f"{site['Temperature']:.1f} F" + (", standard pressure" if not site["Pressure"] else
                                                   f", {site['Pressure']:.2f} inHg sea-level equivalent"),
            )
        if lost:
            self.log.add(
                "warn",
                "launch site",
                "not carried to RAS's Flight Simulation: " + "; ".join(lost),
                impact="flight sim",
                fix="Only RAS's flight sim is affected (aero is not). Check the Launch Site in RAS, or compare "
                "with the matching OpenRocket simulation.",
            )
        return site

    def _recovery(self) -> dict[str, str | float]:
        """Sustainer parachutes -> RAS's two devices, as OpenRocket's own RASAero exporter maps them: an apogee
        (or ejection-charge) chute is device 1, an altitude chute device 2 (RAS opens it descending through
        Altitude2). RAS simulates only the sustainer's descent and has no streamers or other deploy events
        (manual p.63: two recovery events)."""
        rec = dict(RECOVERY_NONE)
        # The motor configuration OpenRocket simulated; deployment can be
        # overridden per configuration
        cid = self.rk.config_id
        for i, st in enumerate(self.rk.stages):
            for c in st.all():
                if c.tag not in ("parachute", "streamer"):
                    continue
                ev = c.text("deployevent", "ejection").lower()
                alt, delay = c.num("deployaltitude", 0.0), c.num("deploydelay", 0.0)
                # per-configuration override
                for dc in c.el.findall("deploymentconfiguration"):
                    if dc.get("configid") == cid:
                        ev = (dc.findtext("deployevent") or ev).strip().lower()
                        alt = _num(dc.findtext("deployaltitude"), alt)
                        delay = _num(dc.findtext("deploydelay"), delay)
                if ev == "never":
                    continue
                if i > 0:
                    self.log.add(
                        "info",
                        c.name,
                        f"{c.tag} in booster stage '{st.name}' not written: RASAero "
                        "simulates only the sustainer's descent",
                    )
                    continue
                if c.tag == "streamer":
                    self.log.add(
                        "warn",
                        c.name,
                        "streamer not written: RASAero recovery devices are parachutes "
                        "only",
                        impact="descent",
                    )
                    continue
                # RAS has two devices: 1 opens at apogee, 2 at an altitude. An
                # ejection-charge chute is closest to apogee; anything else
                # (e.g. at burnout) has no RAS equivalent.
                slot = "1" if ev in ("apogee", "ejection") else "2" if ev == "altitude" else ""
                if not slot:
                    self.log.add(
                        "warn",
                        c.name,
                        f"parachute deploys at '{ev}', which RASAero cannot do (apogee or "
                        "altitude only); not written",
                        impact="descent",
                    )
                    continue
                if rec["DeviceType" + slot] != "None":
                    self.log.add(
                        "warn",
                        c.name,
                        f"second {'apogee' if slot == '1' else 'altitude'} parachute not "
                        "written: RASAero has one apogee and one altitude device",
                        impact="descent",
                    )
                    continue
                cd_txt = c.text("cd", "auto").lower()
                # OpenRocket's automatic parachute CD is 0.8
                cd = 0.8 if cd_txt == "auto" else _num(cd_txt, 0.8)
                # fuzz: a 1e9 parachute CD was written to RAS as-is; real canopies sit near 0.3-2.5
                if not 0.0 < cd <= 10.0:
                    raise ConversionError(f"{c.name}: parachute CD {cd:g} is not a plausible drag coefficient")
                # m -> in
                dia = c.num("diameter", 0.0) / 0.0254
                rec.update({"DeviceType" + slot: "Parachute", "Event" + slot: "True", "Size" + slot: dia,
                            "CD" + slot: cd, "EventType" + slot: "Apogee" if slot == "1" else "Altitude"})
                if slot == "2":
                    # fuzz: a 1e9 m deploy altitude was written to RAS as-is (same ceiling as the launch site)
                    if not 0.0 <= alt <= 30000.0:
                        raise ConversionError(f"{c.name}: deployaltitude {alt:g} m is not a plausible deploy altitude")
                    rec["Altitude2"] = alt / 0.3048
                what = "apogee" if slot == "1" else f"{alt / 0.3048:.0f} ft"
                self.log.add(
                    "info",
                    c.name,
                    f"parachute {dia:.1f} in, CD {cd:.2f}{' (OpenRocket auto)' if cd_txt == 'auto' else ''} "
                    f"-> RAS recovery device {slot} at {what}",
                )
                if ev == "ejection":
                    self.log.add(
                        "warn",
                        c.name,
                        "deploys at the motor's ejection charge; written as apogee (RASAero "
                        "has no ejection-delay event)",
                        impact="descent",
                    )
                if delay > 0:
                    self.log.add(
                        "warn",
                        c.name,
                        f"{delay:.1f} s deploy delay dropped (RASAero has none)",
                        impact="descent",
                    )
        if rec["Event2"] == "True" and rec["Event1"] != "True":
            self.log.add(
                "warn",
                "recovery",
                "altitude parachute with no apogee device: every RAS manual recovery "
                "sequence (p.63) pairs Event 2 with Event 1; check in the RAS GUI that it deploys",
                impact="descent",
            )
        return rec

    def _simulation(self, design: RasDesign, stages) -> dict[str, str | float] | None:
        """One RAS flight simulation from OpenRocket's saved one: launch weights, CGs and staging delays.

        Engines are left blank (RAS cannot read OpenRocket's motors; they are
        picked in RAS's Flight Simulation). Not aero: the CDX1's aero is unaffected.
        """
        s = self.rk.sim_conditions
        # No saved OpenRocket simulation: nothing to write
        if "phase0_mass" not in s:
            return None
        sim = dict(SIM_FIELDS)
        sim["SustainerNozzleDiameter"] = design.sustainer_nozzle
        sim["Booster1NozzleDiameter"] = design.booster1_nozzle
        sim["Booster2NozzleDiameter"] = design.booster2_nozzle
        nb = len(stages) - 1
        sim["IncludeBooster1"], sim["IncludeBooster2"] = str(nb >= 1), str(nb >= 2)
        # probed in RAS's code (#49): each phase flies with its own weight / CG only (nothing added from the stages
        # above), CG from the nose tip; so a booster's entry is the whole stack it lifts, the sustainer's is itself
        got, missing, delays = [], [], []
        for g, slot in enumerate(("Sustainer", "Booster1", "Booster2")[: len(stages)]):
            # OpenRocket separations before this phase starts
            k = sum(len(grp) for grp in stages[g + 1 :])
            if f"phase{k}_mass" not in s:
                missing.append(slot)
                continue
            # kg -> lb, m -> in
            sim[slot + "LaunchWt"] = s[f"phase{k}_mass"] * 2.20462262
            # CG is from the nose tip, so a lengthened nose moves it aft (audit C12)
            sim[slot + "CG"] = s[f"phase{k}_cg"] / 0.0254 + self.nose_added_in
            got.append(f"{slot} {sim[slot + 'LaunchWt']:.2f} lb / CG {sim[slot + 'CG']:.2f} in")
            # Staging delays of the separation that starts this phase (k > 0).
            # Booster2Delay's meaning is not confirmed, so booster 2's coast
            # before separating is only reported, never written
            if k:
                ign, sep = s.get(f"ign{k}_delay", 0.0), s.get(f"sep{k}_delay", 0.0)
                sim[slot + "IgnitionDelay"] = ign
                if slot == "Sustainer":
                    sim["Booster1SeparationDelay"] = sep
                elif sep > 0:
                    self.log.add(
                        "warn",
                        "simulation",
                        f"booster 2 coasts {sep:.2f} s after burnout before separating in "
                        "OpenRocket; not written (RAS's Booster2Delay is unverified)",
                        fix="Check Booster 2's delay in RAS's Flight Simulation.",
                    )
                if sep and slot == "Sustainer":
                    delays.append(
                        f"booster 1 coasts {sep:.2f} s after burnout before separating"
                    )
                if ign:
                    delays.append(f"{slot} ignites {ign:.2f} s after separation")
        old = bool(s.get("sim_outdated"))
        if got:
            self.log.add(
                "warn" if old else "info",
                "simulation",
                f"weights from OpenRocket's simulation '{self.sim_name}': "
                + ", ".join(got)
                + (" (boosters: the whole stack they lift)" if nb else "")
                + (" (marked outdated in OpenRocket: re-run it there)" if old else ""),
            )
        if delays:
            self.log.add(
                "info",
                "simulation",
                "staging delays from OpenRocket's simulation: " + "; ".join(delays),
            )
        self.log.add(
            "info",
            "simulation",
            "engines left blank: pick them in RAS's Flight Simulation (RAS cannot read OpenRocket's motors)",
        )
        if missing:
            self.log.add(
                "warn",
                "simulation",
                f"{', '.join(missing)}: OpenRocket's simulation has no separation "
                "for it; weight and CG written as 0",
                fix="Enter them in RAS's Flight Simulation.",
            )
        return sim

    def _analysis_settings(self, design: RasDesign) -> None:
        """RASAero analysis switches: not geometry, so asked rather than silently set (user 11-28)."""
        # Turbulence True is recommended because it matches OpenRocket (which
        # always runs the boundary layer fully turbulent) and RAS's own
        # example file, so the two programs' friction drag compare like for like.
        # False keeps it laminar up to Re_x 5e5; the manual (p.37) defaults to False
        # and suggests True above ~Mach 3 or behind poorly faired stage joints.
        design.turbulence = (
            self.ask(
                "turbulence",
                "",
                "RASAero 'Turbulence' setting",
                "An analysis setting, not geometry. On treats the airflow over the "
                "rocket as fully turbulent, as OpenRocket does.",
                [
                    Choice("on", "On (fully turbulent)", "same as OpenRocket"),
                    Choice("off", "Off (laminar at first)", "lower friction drag"),
                ],
                "on",
            )
            == "on"
        )
        # Modified Barrowman True is recommended (user 11-30): it adds the body
        # lift that standard Barrowman leaves out. It is not OpenRocket's method,
        # so RAS's subsonic CNa comes out higher (+35-110 % on typical rockets,
        # test_ras_modified_barrowman_and_finless_sustainer) and its CP further aft
        # than OpenRocket's. RAS's own example and manual (p.36) default to False.
        design.modified_barrowman = (
            self.ask(
                "modified-barrowman",
                "",
                "RASAero 'Modified Barrowman' setting",
                "An analysis setting, not geometry. On adds the body's own lift below "
                "Mach 1, so the CP moves aft. Off is standard Barrowman, as OpenRocket uses.",
                [
                    Choice("on", "On (Modified Barrowman)", "includes body lift"),
                    Choice("off", "Off (standard Barrowman)", "same as OpenRocket"),
                ],
                "on",
            )
            == "on"
        )
