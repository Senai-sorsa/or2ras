# or2ras: OpenRocket → RASAero II converter

## Start here (new to the project)

1. Python 3.10+. The converter and the window need nothing else (stdlib + tkinter).
   For the tests: `python -m venv .venv` then `.venv/Scripts/pip install pytest hypothesis`.
2. Run it: `.venv/Scripts/python -m or2ras rocket.ork` opens the window. Pick an answer for each choice
   (the recommended one is marked), check the compare page, then save the `.CDX1`.
3. Test it: `.venv/Scripts/python -m pytest -q` (about 2 minutes).
4. Screenshot every page of the window: `.venv/Scripts/python -m tools.uicheck.check [rocket.ork]`
   (shots and `report.md` under `logs/ui_checks/<date>/`; flags long lines and changes too small to see).

Which notes to read: this README, then `ISSUES.md` (what is open now). `PROGRESS.md` is the detailed history,
`RAS_QUESTIONS.md` / `RAS_GEOMETRY_QUESTIONS.md` the probed RASAero facts behind each rule. `HANDOFF*.md` and
`DEMO.md` are old session briefs (history only).

Note: the installed `or2ras` script (pyproject) is the typed command line; `python -m or2ras` is the window.

**Main command: the window.**

```
python -m or2ras                  # open the window, then open an .ork
python -m or2ras rocket.ork       # open the window with this rocket loaded
```

The window (tkinter, no extra installs): open an `.ork`, see OpenRocket's side view, step through the questions with
a RAS-style preview of each option (the RAS Fins dialog for fin questions), then the compare page shows OpenRocket vs
the final RASAero drawing side by side plus a size table, and saves the `.CDX1` + `.log`. Extras: units drop-down,
keyboard shortcuts (Alt+Right/Left, Ctrl+O, Ctrl+S), save picture, open folder.
`python -m or2ras.ui [rocket.ork]` opens the older version 1 window.

**Typed command line: `python -m or2ras.type`** (same questions, same files):

```
python -m or2ras.type rocket.ork                 # asks about every non-exact choice, recommended = Enter
python -m or2ras.type rocket.ork -o out.CDX1 -f   # -f overwrites an existing out.CDX1
python -m or2ras.type rocket.ork -o results/      # -o can be a folder (the .CDX1 and .log keep the input's name)
python -m or2ras.type rocket.ork -y               # ask nothing: take every recommended answer (nozzle exits left unknown)
python -m or2ras.type rocket.ork --no-log         # write only the .CDX1
```

Off-screen screenshots of every page (dev only, Windows, needs pywin32 + Pillow):
`python -m or2ras.ui.app.shot rocket.ork OUT_DIR [--all-options]`.

One way only: `.ork` in, choices asked, `out.CDX1` and `out.log` out. Every choice is always asked; with no terminal attached (a pipe or script) the recommended option is taken and printed as a `[DECIDE]` line. The `.log` is the complete plain-text record: how to analyse it in RASAero, what each converted part came from, every choice with why it was recommended and its alternatives (flagged when not the recommended one), and every simplification, minor inaccuracy and dropped feature, worst first.
Live warnings print to the terminal as `[WARN ]`, `[MAJOR]` or `[ERROR]`.

Exit codes (`or2ras.type`; the window returns 2 if it cannot open, or if typed options are given to `python -m or2ras`):
- 0: converted.
- 1: converted with errors, the input was unreadable, or the output could not be written (read-only or locked).
- 2: usage error, a `.CDX1` input, or the output already exists (use `-f`/`--force` to overwrite). Also when the
  `.CDX1` or its `.log` would overwrite the input, or the `.log` would overwrite the `.CDX1` (`-o x.log`); `--force`
  does not override this, `--no-log` lifts the `.log` cases.
- 130: aborted at a prompt (Ctrl-C); nothing is written.

From Python: `from or2ras import convert_file; res = convert_file("r.ork"); res.xml, res.issues, res.decisions`.

## What cannot convert exactly, and what happens

**Rule (permanent, user 11-29): or2ras converts geometry, never tunes physics to match.** Every option is a shape RASAero can represent, and the recommended one is the geometrically closest. Nothing is resized or reshaped to match OpenRocket's (or RAS's, or real) CNa, CP or drag; model differences are reported as notes.

| OpenRocket | RASAero II | or2ras |
|---|---|---|
| ogive with a non-tangent parameter, parabolic, Haack with any other parameter | named shapes and a power law only | decision `nose-shape`: the closest Power Law (fitted by profile) and the three closest named shapes, each with its RMS radius gap; the smallest gap is recommended |
| a tail / transition whose front diameter differs from the part in front | every RAS part starts at the diameter in front (#44) | decision `tail-start:<part>`: a 15° step cut from the front of the tail, then OR's cone (always recommended: closest outline), or RAS's default start |
| FinCan front face (OR: flat) | the shoulder is always a cone | decision `fincan-shoulder:<part>`: 15° cone (recommended) or 30° cone (#47) |
| a diameter step with no transition | RAS ignores steps | decision `step:<part>`: a FinCan if it grows ≤30% and carries one fin set (anywhere on the body since 12-03) (written as a sleeve over a BodyTube of the same length, since a RAS FinCan adds no length), a 15° ramp (recommended otherwise, at any size: closest outline), or ignore. A can followed by more thin tube gets a ramp up and a ramp down, each cut from its own tube (length kept). OpenRocket gives a bare step no lift; the ramp adds 2Δ(d²)/Dref² CNa there (warned, info only, #32) |
| a tube carrying several fin sets, lugs or rails | one of each per part | the tube is cut into consecutive BodyTubes (exact) |
| 1, 2 or more than 8 fins | 3–8 only | decision `fin-count:<set>`: nearest count with the same fin shape (recommended), or drop |
| 5–8 fins | 0.875 × linear for any count (OR: 0.948 … 0.81) | kept; info note with RAS's −8 … +8% fin CNa difference (model, not tuned) |
| unlike fin sets at one station (wings plus ventral fins) | one identical set | decision `fin-combine:<set>`: one set with the per-fin average outline (root, tip, span, sweep, LE station; recommended), or separate (each shape kept, counts rounded) |
| an identical fin set on top of another (same station and roll angle) | one set per part | decision `fin-duplicate:<set>`: keep the fins once (recommended: the real outline; since 12-03), or count both (n + n fins evenly spaced, the old output) |
| fins on a nose cone, a flare or behind the body (leading edge on no RAS tube) | fins only on a tube or boattail, LE on the part | moved to the nearest tube; decision `fin-onto-tube:<set>`: OpenRocket's position (recommended; RAS runs it, its GUI blocks Save in that part's Edit) or slide the fins onto the tube (editable; CP moves with them; a forward slide puts the whole root on the tube, since fins overhanging aft into a flare lock RAS's Fins OK; since 12-03) |
| fins whose leading edge is exactly on the front end of their RAS body tube or boattail | RAS greys Save in that part's Edit dialog while distance from base equals the tube length (FinCan and booster are fine) | decision `fin-front-edge:<tube>`: move the LE 0.0001 in aft, RAS's 4-decimal step (recommended; a root filling the tube keeps its TE and tip) or keep it exact (Save greyed); since 12-03 |
| a booster wider than the part in front, with no transition and fins starting at its front | RAS needs a shoulder cone in front of a wider booster, and fins cannot sit on it (Edit -> Save greyed, G5) | decision `booster-shoulder:<stage>`: cut the cone from the end of the tube in front (recommended when that tube is long enough and finless there: fins and stack outline exact, the sustainer alone is the cone's length shorter), move the fins back onto the cylinder (CP 0.4-0.6 in aft in a 12-03 probe), or a shorter, steeper cone (supersonic CD +10 to +50 %); since 12-03. With several fin sets one behind the other on the booster, the front set is fixed this way and the others still go on their own BodyTubes (`booster-fins`) |
| a fin root longer than its body tube, overhanging onto a finless tube of the same diameter behind it | RAS's GUI locks OK in that tube's Fins dialog (Nimitz part 5, RAS GUI check 12-03) | the finless tube is folded into the finned one, no question: the same outline, the whole root on one part, headless RAS CD / CNa / CP identical; since 12-03 |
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
| OR's Barrowman CNa | `ModifiedBarrowman` True adds +35–110% subsonic CNa (body lift) | decision `modified-barrowman`: On recommended (user 11-30; includes body lift, so RAS CNa is higher and the CP further aft than OR's); Off is standard Barrowman, which matches OR (#28) |
| CD override, base-drag hack cone | none | warned, or decision `cd-override` |
| OR friction / base CD terms | different splits | compare **total** CD only; RAS fin friction includes blunt-edge pressure drag |
| supersonic fin lift (sims reach M ≥ 1) | model difference | info: OpenRocket's fin CNa above M1.5 is half of Ackeret theory (K1 = 2/β), RAS's about 1.2×; RAS CNa ≈ 2× OR's, CP further aft (#36) |

| nozzle exit (in the motor file, not the .ork) | nozzle exit diameter per stage (power-on base drag, manual p.75) | decision `nozzle:<stage>`: asked with no recommendation (the base / boattail end overstates it); Enter = unknown, written as 0 and warned; at most the base diameter (G12) |
| motor + launch weight / CG | Flight Simulation entry: weight / CG per phase (boosters: the stack they lift, RAS_QUESTIONS #49) and staging delays from OpenRocket's saved simulation | engines left blank (RAS cannot read OpenRocket's motors: pick them in RAS); no saved simulation: none written; phases OpenRocket's sim never reached (weight / CG 0) |
| parachutes (sustainer) | Recovery device 1 (apogee/ejection) and 2 (altitude, ft); Size = diameter in, auto CD 0.8 | streamers, extra chutes, other events, deploy delays and booster chutes are warned / noted and not written |
| inner tubes, centering rings, bulkheads, couplers, mass components | none | skipped with one info note: no aero in OR either (stripping them leaves OR's CD/CNa/CP identical, #34); they matter only for mass / CG, which a CDX1 does not carry |

The RAS rules come from probing RASAero's own solver, not from existing file pairs. See [RAS_QUESTIONS.md](RAS_QUESTIONS.md).

## RASAero → OpenRocket (`tools/verify/ras2or.py`, verification only)

Not part of the converter: used by the tests and probes to check round trips (`from verify.ras2or import convert_cdx1_file`, with `tools` on the path). RAS has no choices to make on the way back, so there are no decisions, only issues (same levels). Round trip RAS → OR → RAS returns the same parts, lengths, diameters and fin stations; the AeroPac sample differs only in the booster Location (below).

| RASAero II | OpenRocket | ras2or |
|---|---|---|
| NoseCone shapes, Power Law | ogive / conical / haack / ellipsoid / power | exact (Parabolic = power 0.5) |
| NoseCone `BluntRadius` | no blunt tip | dropped, warned |
| no NoseCone at the front | open front | written, warned |
| NoseCone after the first part | a nose only at the top | not written, error |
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
- Every bundled OR example is converted and checked against the probed RAS rules.
- About 40 synthetic edge cases are built from small XML (`tests/conftest.py`).
- The CLI is exercised.
- A live RASAero smoke test runs when `tools/rashost` is present.

## Layout

| Module | Role |
|---|---|
| `ork.py` | .ork parser |
| `convert.py` | base converter: public API, `run()` drives the steps in order |
| `steps/` | one mixin per conversion step: `nose`, `body` (tubes, transitions, boattails), `fincan` (step / fin-can detection), `attach` (what sits on which tube), `fins` (shapes, counts, airfoils, combining), `stages` (boosters), `settings` (surface, analysis switches, nozzle, site), `notes` (drag/stability notes), `common` (shared constants and types) |
| `nose.py`, `fins.py`, `finish.py` | geometry and roughness |
| `cdx1.py` | RAS writer and reader |
| `decisions.py`, `issues.py` | choices and warnings |
| `convlog.py`, `cli.py`, `type.py` | output: conversion log, typed command line (`type.py` is its `python -m or2ras.type` entry) |
| `gui_rules.py` | RASAero II GUI geometry rules checked on the finished design: violations (RAS refuses, changes or miscomputes it) and edit traps (opens fine, but an Edit dialog locks) |
| `ui/` | the window, version 1 (`python -m or2ras.ui`): `draw` (drawing backends), `orview` (OpenRocket side view), `rasview` (RAS drawing and part dialogs), `app` (wizard, step-by-step session, screenshots) |
| `ui2/` | the window, version 2 (`python -m or2ras`, the main command): the same wizard plus units, progress, shortcuts, size table, save picture, open folder; the conversion is unchanged |
| `tools/verify/` | verification only, outside the package: `ras2or.py` (CDX1 → ork) and `oracles.py` (OpenRocket Java probe and RASAero `tools/rashost` runners) |
