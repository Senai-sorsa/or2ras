# or2ras: OpenRocket → RASAero II converter

```
python -m or2ras rocket.ork                 # asks about every non-exact choice, recommended = Enter
python -m or2ras rocket.ork --yes           # take every recommended choice
python -m or2ras rocket.ork -o out.CDX1 --nozzle-in 1.2 --choice stages=merge --choice "fin-count:Canards=drop"
python -m or2ras rocket.ork --rasp-eng "D:/RASAero II/rasp.eng"   # motor list, if not in Documents
python -m or2ras rocket.ork --yes --compare # also run OpenRocket + RASAero and tabulate CD / CNa / CP
python -m or2ras design.CDX1                # the other way: writes design.ork + design.log + design.report.md
python -m or2ras design.CDX1 --compare      # ... plus RAS on the original vs OpenRocket on the .ork (stack if boosters)
```

Writes `out.CDX1`, `out.log` and `out.report.md`. The `.log` is the complete plain-text record: what each converted part came from, every choice (flagged when it is not the recommended one), and every simplification, minor inaccuracy and dropped feature, worst first. The `.report.md` holds the part mapping, every decision with its alternatives, and every warning together with what it affects and how to fix it.
Live warnings print to the terminal as `[WARN ]`, `[MAJOR]` or `[ERROR]`.

Exit codes:
- 0: converted.
- 1: converted with errors, or the input was unreadable.
- 2: usage error, a bad `--choice`, or the output already exists (use `--force` to overwrite).

From Python: `from or2ras import convert_file; res = convert_file("r.ork"); res.xml, res.issues, res.decisions`.

## What cannot convert exactly, and what happens

**Rule (permanent, user 11-29): or2ras converts geometry, never tunes physics to match.** Every option is a shape RASAero can represent, and the recommended one is the geometrically closest. Nothing is resized or reshaped to match OpenRocket's (or RAS's, or real) CNa, CP or drag; model differences are reported as notes.

| OpenRocket | RASAero II | or2ras |
|---|---|---|
| ogive with a non-tangent parameter, parabolic, Haack with any other parameter | named shapes and a power law only | decision `nose-shape`: the closest Power Law (fitted by profile) and the three closest named shapes, each with its RMS radius gap; the smallest gap is recommended |
| a tail / transition whose front diameter differs from the part in front | every RAS part starts at the diameter in front (#44) | decision `tail-start:<part>`: a 15° step cut from the front of the tail, then OR's cone (always recommended: closest outline), or RAS's default start |
| FinCan front face (OR: flat) | the shoulder is always a cone | decision `fincan-shoulder:<part>`: 15° cone (recommended) or 30° cone (#47) |
| a diameter step with no transition | RAS ignores steps | decision `step:<part>`: a FinCan if it grows ≤30% and carries the last fin set (written as a sleeve over a BodyTube of the same length, since a RAS FinCan adds no length), a 15° ramp (recommended otherwise, at any size: closest outline), or ignore. A can followed by more thin tube gets a ramp up and a ramp down, each cut from its own tube (length kept). OpenRocket gives a bare step no lift; the ramp adds 2Δ(d²)/Dref² CNa there (warned, info only, #32) |
| a tube carrying several fin sets, lugs or rails | one of each per part | the tube is cut into consecutive BodyTubes (exact) |
| 1, 2 or more than 8 fins | 3–8 only | decision `fin-count:<set>`: nearest count with the same fin shape (recommended), or drop |
| 5–8 fins | 0.875 × linear for any count (OR: 0.948 … 0.81) | kept; info note with RAS's −8 … +8% fin CNa difference (model, not tuned) |
| unlike fin sets at one station (wings plus ventral fins) | one identical set | decision `fin-combine:<set>`: one set with the per-fin average outline (root, tip, span, sweep, LE station; recommended), or separate (each shape kept, counts rounded) |
| freeform and elliptical fins | trapezoid | best-fit trapezoid on the same root and span (least area where the outlines differ), warned with the mismatch %; > 25 % is MAJOR |
| curved transition / tail cone (ogive, power, parabolic, Haack, ellipsoid; clipped or not) | cones only | `taper-shape` question: chained cones with their joints on OR's curve (recommended; fewest of 2–8 within 0.5 % of R) or one cone with the same ends. A curved tail carrying fins stays one cone. Note with the subsonic CP shift −2ΔV/(Aref·CNa) (matches OR within 0.02 in), warned at ≥ 0.1 cal |
| fins overhanging the aft end | Location < chord, allowed | exact (both tools move the CP alike); info note, warned if the fin starts behind the body |
| fins over a tail cone (overhanging the tube in front) | BoatTail-hosted fins are measured from the local cone radius | decision `fin-host:<set>`: on the tube with a negative Location (recommended: OR's exact outline, root at the tube radius) or on the BoatTail (root follows the cone) |
| tail cone to a point | exactly 0 aft diameter moves RAS's CP about 12 in aft | written as 0.01 in, info note |
| fin tabs | none | ignored (inside the body; no aero effect in either tool), info |
| launch site (ISA / extended ISA) | ft, °F, inHg; Pressure 0 = standard; does not change RAS aero | converted; extended-ISA base temperature and pressure are read |
| airfoil cross-section | several airfoils | decision `fin-airfoil`: Subsonic NACA below Mach 0.8, else Biconvex (from the saved sims' max Mach) |
| tube fins | none | decision `tube-fins`: n planar fins of the same size (chord = tube length, span = tube diameter, thickness = wall; recommended) or drop (MAJOR) |
| pods, parallel boosters | none | dropped, reported MAJOR |
| fins on a nose cone or transition | broken results | moved to a tube, or dropped |
| a stage without fins, or more than 3 stages | boosters must have fins, max 2 | decision `stages`: merge into one stack, or keep as boosters |
| OR surface finish (ks) | named surfaces, body only | decision `surface`, ranked by effective ks (at M0.3 RAS treats ≤ 0.0004 in as smooth; that limit falls with speed, #11) |
| launch lug (open tube; ring + friction drag), rail buttons (count) | lug ΔCD = 5.75·(d/D_ref)², length-free; one rail entry, ΔCD ≈ 6.7·d·h/D_ref² | geometry kept; warned with the estimated ΔCD (often large on small rockets) |
| booster stage with a shoulder / tail | Booster `Length` excludes the shoulder; boattail fields ignored | Length = stage − shoulder − tail; tail → `BoatTail` part after the last Booster (an intermediate tail is dropped, warned) |
| sustainer tail ending in front of a booster (a notch) | RAS nests a BoatTail directly before a Booster inside it; `Location` places the shoulder's lift (#34) | Booster Length absorbs the tail and Location = shoulder fore end, so fins and aft end keep OR's stations: CP matches OR within 0.03 in. Warned: RAS adds almost no notch drag |
| fin edge drag | Rounded / Square fins charged by frontal area n·t·s: wave 0.29× plus 'friction' f(span/R) × (Rounded 0.356×), several times OR's fin drag (#31) | note with RAS's estimated fin CD per set; warned when fin frontal area ≥ 25% of Aref |
| OR's Barrowman CNa | `ModifiedBarrowman` True adds +35–110% subsonic CNa (body lift) | written `False`, which matches OR (#28) |
| CD override, base-drag hack cone | none | warned, or decision `cd-override` |
| OR friction / base CD terms | different splits | compare **total** CD only; RAS fin friction includes blunt-edge pressure drag |
| supersonic fin lift (sims reach M ≥ 1) | model difference | info: OpenRocket's fin CNa above M1.5 is half of Ackeret theory (K1 = 2/β), RAS's about 1.2×; RAS CNa ≈ 2× OR's, CP further aft (#36) |

| motor + launch weight / CG | Flight Simulation entry: engine named as in RAS's rasp.eng (`--rasp-eng`), weight / CG per phase (boosters: the stack they lift) from OpenRocket's saved simulation | clusters (first motor), unknown motors (blank), phases OpenRocket's sim never reached (weight / CG 0) |
| parachutes (sustainer) | Recovery device 1 (apogee/ejection) and 2 (altitude, ft); Size = diameter in, auto CD 0.8 | streamers, extra chutes, other events, deploy delays and booster chutes are warned / noted and not written |
| inner tubes, centering rings, bulkheads, couplers, mass components | none | skipped with one info note: no aero in OR either (stripping them leaves OR's CD/CNa/CP identical, #34); they matter only for mass / CG, which a CDX1 does not carry |

The RAS rules come from probing RASAero's own solver headless, not from existing file pairs. The probe notes behind the `#NN` references in code comments are not published here.

## RASAero → OpenRocket (`ras2or`)

`python -m or2ras design.CDX1`, or `from or2ras import convert_cdx1_file`. RAS has no choices to make on the way back, so there are no decisions, only issues (same levels, same report columns). Round trip RAS → OR → RAS returns the same parts, lengths, diameters and fin stations; the AeroPac sample differs only in the booster Location (below).

| RASAero II | OpenRocket | ras2or |
|---|---|---|
| NoseCone shapes, Power Law | ogive / conical / haack / ellipsoid / power | exact (Parabolic = power 0.5) |
| NoseCone `BluntRadius` | no blunt tip | dropped, warned |
| NoseCone not first | open front | error |
| FinCan (sleeve over the tube in front, #21) | tube | the tube in front is cut, the shoulder becomes a cone ahead of the can (exact in RAS, #35), and a can-diameter tube carries the fins; warned if the can or shoulder runs past the tube, and when RAS itself cannot solve the file (shoulder 0, or the tube's own OD) |
| BoatTail / Transition | conical transition | exact |
| fins on a BoatTail | fins on a transition are refused | moved to the tube in front, overhanging to the same station; warned |
| fins on a NoseCone / Transition | refused | dropped, MAJOR |
| bare diameter step | step (no lift in OR, #32) | kept, warned |
| Booster shoulder (cone from the stage above, #33) | transition in the booster stage | exact; a plain tube when the diameters match |
| Booster narrower than the stage above | step | MAJOR |
| BoatTail nested in front of a Booster (#34) | stages cannot overlap | booster starts behind the tail and its tube is shortened by it: fins and aft end stay put, the shoulder's lift moves aft (AeroPac stack CP +0.47 in). Warned; MAJOR if the tail is longer than the booster |
| Booster `BoattailLength` / `BoattailRearDiameter` | | ignored by RAS too (#19), info |
| airfoil sections, FX1/FX3, LE radius | one generic airfoil, square or rounded | nearest cross-section; info that section drag does not carry |
| launch lug | launch lug | exact |
| rail guide (one entry, #16) | rail buttons | 2 buttons of that diameter and height |
| launch shoe | none | dropped, warned (ΔCD ≈ 9 A/Aref, #17) |
| surface (named) | finish (ks) | nearest OR finish by ks, on every part; info (RAS treats ≤ 0.0004 in as smooth at M0.3 only, OR never; a round trip of Smooth Paint comes back as Sheet Metal: M1.5 CD −0.007) |
| `ModifiedBarrowman` True | Barrowman only | MAJOR (+35–110% subsonic CNa in RAS, #28) |
| `Turbulence` False | always turbulent | warned (OR CD reads higher) |
| nozzle exit diameters, launch site | per simulation, needs a motor | not written, info |
| (no masses in a CDX1) | masses from default materials | info: set masses before trusting OR's CG and margin |

Items that never matter for aero in either direction: internals, recovery, mass objects, fin tabs, comments.

## Tests

```
.venv/Scripts/python -m pytest
```

- Unit tests cover geometry (nose volumes, fin equivalence with hypothesis, CDX1 round trip).
- OpenRocket's own example designs are converted and checked when available: they are not redistributed here, so point `OR2RAS_EXAMPLES` at a folder of them (OpenRocket ships them in its jar under `datafiles/examples`); otherwise those tests skip.
- About 40 synthetic edge cases are built from small XML (`tests/conftest.py`).
- The CLI is exercised.
- Live RASAero / OpenRocket oracle tests run only when the tools are present (`OR2RAS_RAS_HOST`, `OR2RAS_OR_JAR`, `OR2RAS_JAVA`); otherwise they skip. RASAero II is proprietary, so no RASAero binaries or .CDX1 files are included.

## Layout

| Module | Role |
|---|---|
| `ork.py` | .ork parser |
| `convert.py` | base converter: public API, `run()` drives the steps in order |
| `steps/` | one mixin per conversion step: `nose`, `body` (tubes, transitions, boattails), `fincan` (step / fin-can detection), `attach` (what sits on which tube), `fins` (shapes, counts, airfoils, combining), `stages` (boosters), `settings` (surface, analysis switches, nozzle, site), `notes` (drag/stability notes), `common` (shared constants and types) |
| `nose.py`, `fins.py`, `finish.py` | geometry and roughness |
| `cdx1.py` | RAS writer and reader |
| `decisions.py`, `issues.py` | choices and warnings |
| `convlog.py`, `report.py`, `cli.py` | output: conversion log, Markdown report, command line |
| `oracles.py` | OpenRocket (Java probe) and RASAero (`tools/rashost`) runners |

## License

GPL-3.0 (see LICENSE). RASAero II and OpenRocket are separate products and are not included.
