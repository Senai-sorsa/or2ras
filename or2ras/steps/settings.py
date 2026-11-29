"""Rocket-wide settings: surface finish, analysis switches (Turbulence, Modified Barrowman), nozzle, site."""

from __future__ import annotations

from .. import motors
from ..cdx1 import RECOVERY_NONE, SIM_FIELDS, SURFACES, RasDesign
from ..decisions import Choice
from ..finish import BY_NAME, effective_ks, ranked_surfaces
from ..ork import INNER_TAGS, _num
from .common import RAS_SMOOTH_KS_IN, _d


class SettingsMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _surface(self) -> str:
        ks = effective_ks(self.wet)
        ranked = ranked_surfaces(ks)
        finishes = sorted({c.finish for st in self.rk.stages for c in st.all() if c.tag not in INNER_TAGS})
        by_name = BY_NAME.get(finishes[0]) if len(finishes) == 1 else None
        choices = []
        for nm, dist in ranked:
            tag = []
            if nm == by_name:
                tag.append("same NAME as OpenRocket's finish")
            if SURFACES[nm] <= RAS_SMOOTH_KS_IN:
                tag.append("same RAS drag as Smooth at M0.3; not at M0.8+")
            choices.append(Choice(nm, f"{nm} (ks {SURFACES[nm] * 25.4e3:.1f} um)",
                                  "; ".join(tag + [f"distance {dist:.3f} in ks^0.2"])))
        pick = self.ask("surface", "", f"surface finish (OpenRocket: {', '.join(finishes)}; effective ks "
                        f"{ks * 1e6:.1f} um)",
                        "OpenRocket sets roughness per part, RASAero one for the whole rocket, and same-named "
                        "finishes differ (OpenRocket 'smooth paint' 20 um vs RAS 'Smooth Paint' 6.35 um). "
                        "Recommended = nearest in skin-friction terms (Cf ~ ks^0.2, wetted-area weighted). "
                        f"At M0.3 RAS gives every surface up to {RAS_SMOOTH_KS_IN} in (Camouflage Paint) the same drag; the smooth "
                        "limit falls with speed (M0.8: Smooth Paint +2 %, Camouflage +5 % friction; M1.5: Sheet Metal "
                        "+0.4 %), so for fast rockets the ranking matters (#11).",
                        choices, ranked[0][0])
        if pick != ranked[0][0] or len(finishes) > 1:
            self.log.add("warn", "surface", f"surface -> {pick} (effective OpenRocket ks {ks * 1e6:.1f} um)",
                         impact="drag")
        else:
            self.log.add("info", "surface", f"surface -> {pick} (effective OpenRocket ks {ks * 1e6:.1f} um)")
        return pick

    def _nozzle(self, design: RasDesign, nozzle_in: float | None, nb: int) -> None:
        if nozzle_in is not None:
            design.sustainer_nozzle = nozzle_in
            return
        mounts = [c for st in self.rk.stages for c in st.all() if c.el.find("motormount") is not None]
        dia = max((_d(c.num("radius", 0.0) or c.aft_r) for c in mounts), default=0.0)
        self.log.add("warn", "nozzle", "nozzle exit diameter unknown (OpenRocket keeps it in the motor file); "
                     "written as 0" + (f"; motor mount is {dia:.2f} in" if dia else ""), impact="drag",
                     fix="Pass --nozzle-in <exit diameter> (RAS manual p.75: it sets power-on base drag and the "
                     "thrust gain with altitude).")
        if nb:
            self.log.add("warn", "nozzle", "booster nozzle exit diameters written as 0", impact="drag")

    def _site(self) -> dict[str, float]:
        s = self.rk.sim_conditions
        site = {"Altitude": 0.0, "Pressure": 0.0, "RodAngle": 0.0, "RodLength": 0.0, "Temperature": 59.0,
                "WindSpeed": 0.0}
        if "launchaltitude" in s:
            site["Altitude"] = s["launchaltitude"] / 0.3048
        if "launchrodlength" in s:
            site["RodLength"] = s["launchrodlength"] / 0.3048
        if "launchrodangle" in s:
            site["RodAngle"] = s["launchrodangle"]  # OpenRocket saves the rod angle in degrees (wind direction in rad)
        if "windaverage" in s:  # manual p.60/62: + = headwind; any wind switches RAS to a 3-DOF weathercocking sim
            site["WindSpeed"] = s["windaverage"] * 2.236936
        if not s.get("isa"):
            if "launchtemperature" in s:
                site["Temperature"] = (s["launchtemperature"] - 273.15) * 9 / 5 + 32
            if "launchpressure" in s:
                site["Pressure"] = s["launchpressure"] / 3386.389
        return site

    def _recovery(self) -> dict[str, str | float]:
        """Sustainer parachutes -> RAS's two devices, as OpenRocket's own RASAero exporter maps them: an apogee
        (or ejection-charge) chute is device 1, an altitude chute device 2 (RAS opens it descending through
        Altitude2). RAS simulates only the sustainer's descent and has no streamers or other deploy events
        (manual p.63: two recovery events)."""
        rec = dict(RECOVERY_NONE)
        cid = self.rk.config_id
        for i, st in enumerate(self.rk.stages):
            for c in st.all():
                if c.tag not in ("parachute", "streamer"):
                    continue
                ev, alt, delay = c.text("deployevent", "ejection").lower(), c.num("deployaltitude", 0.0),                     c.num("deploydelay", 0.0)
                for dc in c.el.findall("deploymentconfiguration"):  # per-configuration override
                    if dc.get("configid") == cid:
                        ev = (dc.findtext("deployevent") or ev).strip().lower()
                        alt = _num(dc.findtext("deployaltitude"), alt)
                        delay = _num(dc.findtext("deploydelay"), delay)
                if ev == "never":
                    continue
                if i > 0:
                    self.log.add("info", c.name, f"{c.tag} in booster stage '{st.name}' not written: RASAero "
                                 "simulates only the sustainer's descent")
                    continue
                if c.tag == "streamer":
                    self.log.add("warn", c.name, "streamer not written: RASAero recovery devices are parachutes "
                                 "only", impact="descent")
                    continue
                slot = "1" if ev in ("apogee", "ejection") else "2" if ev == "altitude" else ""
                if not slot:
                    self.log.add("warn", c.name, f"parachute deploys at '{ev}', which RASAero cannot do (apogee or "
                                 "altitude only); not written", impact="descent")
                    continue
                if rec["DeviceType" + slot] != "None":
                    self.log.add("warn", c.name, f"second {'apogee' if slot == '1' else 'altitude'} parachute not "
                                 "written: RASAero has one apogee and one altitude device", impact="descent")
                    continue
                cd_txt = c.text("cd", "auto").lower()
                cd = 0.8 if cd_txt == "auto" else _num(cd_txt, 0.8)  # OpenRocket's automatic parachute CD is 0.8
                dia = c.num("diameter", 0.0) / 0.0254
                rec.update({"DeviceType" + slot: "Parachute", "Event" + slot: "True", "Size" + slot: dia,
                            "CD" + slot: cd, "EventType" + slot: "Apogee" if slot == "1" else "Altitude"})
                if slot == "2":
                    rec["Altitude2"] = alt / 0.3048
                what = "apogee" if slot == "1" else f"{alt / 0.3048:.0f} ft"
                self.log.add("info", c.name, f"parachute {dia:.1f} in, CD {cd:.2f}{' (OpenRocket auto)' if cd_txt == 'auto' else ''} "
                             f"-> RAS recovery device {slot} at {what}")
                if ev == "ejection":
                    self.log.add("warn", c.name, "deploys at the motor's ejection charge; written as apogee (RASAero "
                                 "has no ejection-delay event)", impact="descent")
                if delay > 0:
                    self.log.add("warn", c.name, f"{delay:.1f} s deploy delay dropped (RASAero has none)",
                                 impact="descent")
        return rec

    def _stage_motor(self, group) -> tuple[str, str, str] | None:
        """(designation, manufacturer, mount) flown by this stage group in the simulated configuration."""
        cid, found = self.rk.config_id, []
        for st in group:
            for c in st.all():
                mm = c.el.find("motormount")
                if mm is None:
                    continue
                ms = mm.findall("motor")
                m = next((x for x in ms if x.get("configid") == cid), None) if cid else (ms[0] if ms else None)
                if m is not None and (m.findtext("designation") or "").strip():
                    found.append(((m.findtext("designation") or "").strip(),
                                  (m.findtext("manufacturer") or "").strip(), c.name,
                                  c.text("clusterconfiguration", "single")))
        if not found:
            return None
        cluster = found[0][3] not in ("single", "")
        if len(found) > 1 or cluster:
            what = f"cluster '{found[0][3]}'" if cluster else f"{len(found)} motor mounts"
            self.log.add("warn", found[0][2], f"{what} in one stage; a RASAero stage has one engine, the first "
                         "motor is written")
        return found[0][:3]

    def _simulation(self, design: RasDesign, stages) -> dict[str, str | float] | None:
        """One RAS flight simulation as OpenRocket's own exporter writes it: engines matched by name in RAS's motor
        list, launch weight and CG from OpenRocket's saved simulation. Not aero: the CDX1's aero is unaffected."""
        picks = [self._stage_motor(g) for g in stages[:3]]
        if not any(picks):
            return None
        sim = dict(SIM_FIELDS)
        db, motor_lb = None, {}
        path = self.rasp_eng or motors.default_path()
        if path is None:
            self.log.add("warn", "simulation", "RASAero's motor list (Documents/RASAero II/rasp.eng) not found; "
                         "engines left blank", fix="Pass --rasp-eng <path to rasp.eng>.")
        else:
            try:
                db = motors.load(path)
            except OSError as e:
                self.log.add("warn", "simulation", f"cannot read RASAero's motor list {path}: {e}; engines left "
                             "blank", fix="Pass --rasp-eng <path to rasp.eng>.")
        for i, pick in enumerate(picks):
            if not pick or db is None:
                continue
            slot = ("Sustainer", "Booster1", "Booster2")[i]
            des, mfr, mount = pick
            cands = motors.candidates(des, motors.ras_maker(mfr), db)
            if not cands:
                self.log.add("warn", mount, f"motor {mfr} {des} is not in RASAero's motor list; {slot} engine left "
                             "blank (launch weight / CG still written)",
                             fix="Put the motor in a RASP .eng file, load it in RAS via File > Select Motor File "
                             "(manual p.76) and pick it in the Flight Simulation; --rasp-eng <that file> lets or2ras "
                             "write the name.")
                continue
            exact = cands[0].split("  (")[0] == des
            choices = [Choice(f"m{j + 1}", c, "same name" if c.split("  (")[0] == des else
                              "same motor, other name (suffix / part of the name): check it in RAS")
                       for j, c in enumerate(cands)]
            choices.append(Choice("none", "leave the engine blank", "pick it in RAS"))
            key = "m1" if exact else self.ask("motor", slot.lower(), f"{slot} engine for {mfr} {des}",
                                              "RASAero refers to engines by their name in its rasp.eng list; "
                                              "this motor is there only under another name.", choices, "m1")
            if key == "none":
                continue
            name = next(c.label for c in choices if c.key == key)
            sim[slot + "Engine"] = name
            motor_lb[slot] = next(kg for n, mk, kg in db if motors.ras_name(n, mk) == name) * 2.20462262
            if name.split("  (")[0] != des:
                self.log.add("warn", mount, f"{mfr} {des} written as RAS engine '{name}' (another name)")
            else:
                self.log.add("info", mount, f"{slot} engine: {name}")
        s = self.rk.sim_conditions
        sim["SustainerNozzleDiameter"], sim["Booster1NozzleDiameter"], sim["Booster2NozzleDiameter"] = \
            design.sustainer_nozzle, design.booster1_nozzle, design.booster2_nozzle
        nb = len(stages) - 1
        sim["IncludeBooster1"], sim["IncludeBooster2"] = str(nb >= 1), str(nb >= 2)
        # probed in RAS's code (#49): each phase flies with its own weight / CG only (nothing added from the stages
        # above), CG from the nose tip; so a booster's entry is the whole stack it lifts, the sustainer's is itself
        if "phase0_mass" not in s:
            self.log.add("warn", "simulation", "no saved OpenRocket simulation data: launch weights and CGs written "
                         "as 0", fix="Run the simulation in OpenRocket and save, or enter them in RAS.")
            return sim
        got, missing = [], []
        for g, slot in enumerate(("Sustainer", "Booster1", "Booster2")[:len(stages)]):
            k = sum(len(grp) for grp in stages[g + 1:])  # OpenRocket separations before this phase starts
            if f"phase{k}_mass" not in s:
                missing.append(slot)
                continue
            sim[slot + "LaunchWt"] = s[f"phase{k}_mass"] * 2.20462262
            sim[slot + "CG"] = s[f"phase{k}_cg"] / 0.0254
            got.append(f"{slot} {sim[slot + 'LaunchWt']:.2f} lb / CG {sim[slot + 'CG']:.2f} in")
        old = bool(s.get("sim_outdated"))
        if got:
            self.log.add("warn" if old else "info", "simulation",
                         "weights from OpenRocket's first simulation: " + ", ".join(got)
                         + (" (boosters: the whole stack they lift)" if nb else "")
                         + (" (marked outdated in OpenRocket: re-run it there)" if old else ""))
        if missing:
            self.log.add("warn", "simulation", f"{', '.join(missing)}: OpenRocket's simulation has no separation "
                         "for it; weight and CG written as 0", fix="Enter them in RAS's Flight Simulation.")
        for slot, lb in motor_lb.items():  # RAS refuses to fly a phase lighter than its motor (af.Designer.cs ~1383)
            if 0 < sim[slot + "LaunchWt"] <= lb:
                self.log.add("warn", "simulation", f"{slot} weight {sim[slot + 'LaunchWt']:.2f} lb is not above its "
                             f"RAS engine's {lb:.2f} lb: RASAero will refuse to run the simulation (OpenRocket's motor "
                             "data differs from rasp.eng's)", fix="Check the motor / weights in RAS's Flight Simulation.")
        return sim

    def _analysis_settings(self, design: RasDesign) -> None:
        """RASAero analysis switches: not geometry, so asked rather than silently set (user 11-28)."""
        design.turbulence = self.ask("turbulence", "", "RASAero 'Turbulence' setting",
                                     "An analysis option, not geometry. True runs the boundary layer fully turbulent "
                                     "(as OpenRocket does); False lets RAS keep it laminar up to Re_x 5e5, which "
                                     "lowers friction drag. RASAero's shipped example uses True; its manual (p.37) "
                                     "defaults to False and suggests True above ~Mach 3 or behind poorly faired "
                                     "stage joints.", [
                                         Choice("on", "True (fully turbulent)", "RASAero's example setting"),
                                         Choice("off", "False (laminar run first)", "lower friction drag")],
                                     "on") == "on"
        design.modified_barrowman = self.ask("modified-barrowman", "", "RASAero 'Modified Barrowman' setting",
                                             "An analysis option, not geometry. True adds body lift to the "
                                             "Barrowman method (+35-110 % subsonic CNa on typical rockets, CP moves "
                                             "aft); False is standard Barrowman, as OpenRocket uses. RASAero's "
                                             "shipped example and its manual (p.36) default to False.", [
                                                 Choice("off", "False (standard Barrowman)", "RASAero's example "
                                                        "setting"),
                                                 Choice("on", "True (Modified Barrowman)", "adds body lift below "
                                                        "Mach 1")], "off") == "on"
