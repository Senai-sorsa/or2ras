# OpenRocket's RASAero export: issues found (12-01)

OpenRocket 24.12 has its own CDX1 exporter (`RASAeroSaver`). This log lists what it loses, gets wrong or does not
tell the user, and how or2ras handles each. It covers 22 real rockets (17 OpenRocket examples + 5 club rockets) and 16 small designs, one per behaviour.

**How it was checked.** `tools/probes/or_export_compare.py` runs OpenRocket's exporter headless
(`tools/orexport`), reads its CDX1, converts the same .ork with or2ras and puts three numbers side by side at
Mach 0.3:
- OpenRocket's own aero (ORProbe);
- RAS (headless engine) on OpenRocket's file;
- RAS on ours.

Both conversions use OpenRocket's settings (Turbulence off, standard Barrowman, no nozzle), so the gaps are
geometry only. `tools/probes/or_export_warnings.py` builds one design per OpenRocket export message
(RASAeroExport.warning1-13 / error1-33) and shows or2ras's answer. Neither program is ground truth; the numbers
only show what a dropped part does to CNa / CP. Nothing in or2ras was tuned to them.

CNa is per rad and CP is in inches from the nose tip. "OR / OR file / ours" means OpenRocket's own aero, RAS on
OpenRocket's export, and RAS on or2ras's file.

## A. The file is broken or is a fraction of the rocket

| # | What OpenRocket does | Evidence | or2ras |
|---|---|---|---|
| A1 | **Rejects its own LV-Haack nose.** The check wants exactly 0.33; LV-Haack is 1/3 (0.3333). The message, "only supports ... 0 or 0.33, not 0.33", contradicts itself. | SOL_4_30, Invictus_RSE, synthetic p = 1/3 | Written as RAS LV-Haack |
| A2 | **A refused nose is left out, but the file is still written.** RAS then fails with "Attempted to divide by zero" (same for a secant ogive or a parabolic nose). | SOL_4_30: RAS-ERROR on OpenRocket's file; ours CD 0.482, CNa 13.62, CP 165.7 (OR 0.503 / 14.45 / 164.4) | Secant ogive and parabolic become the closest Power Law, with the profile gap in the log |
| A3 | **A fin count outside 3-8 drops the fins, their tube and every part after it.** This also hits single fins that together make a set (3 × 1 fin at 120°) and 2-fin wings. | Simulation extensions: body ends at 64.6 in instead of 106.5, CNa 2.00 (OR 17.97). Pods--airframes: only the nose cone is written (5.4 in long) | Single fins at equal angles are combined into one set. Other counts are a question to the engineer, with a major in the log |
| A4 | **A transition right after the nose drops the rest of the rocket.** | Synthetic: CNa 2.00, ending at 11.8 in (OR 9.12). Ours: CNa 8.94 | Written as drawn (RAS runs it, #64) |
| A5 | **A booster that starts with a transition is dropped**, flare and all. | Nimitz: no Booster in the file | Written as a Booster with its shoulder, exact |
| A6 | **The middle stage of 3 is dropped** when its tube has no trapezoid fins. | Three stage low power: 1 Booster (ours 2) | Every stage kept up to RAS's limit of 3 |
| A7 | **A radius mismatch drops the part.** | Base drag hack: hack cone dropped with an error | The hack cone (tip-first) is dropped on purpose, logged at info: it is not airframe |

## B. Silent: lost with no message

| # | What OpenRocket does | Evidence | or2ras |
|---|---|---|---|
| B1 | **Two fin sets on one tube: only the last set is written.** | Synthetic 4 fins + 3 canards. OR file: CNa 9.27, CP 12.3. Ours: 18.96 / 29.4. OR: 19.23 / 29.4 | The tube is split at the fin sets, one set per part |
| B2 | **An external coupler or fin can (wider than its tube) disappears.** The only message is the same "Unsupported component 'Tube Coupler'" printed for every internal coupler. | AIRMAIL: the 6.15 in fin can over the 6.0 in tube is gone | Written as a RAS FinCan |
| B3 | **Fin cant is dropped.** | Synthetic cant 3° | Warned (RAS has no cant or roll) |
| B4 | **A component CD override is ignored.** OpenRocket's CD with the override is 1.177; the file flies 0.503. | Synthetic | Warned (RAS computes drag from geometry) |
| B5 | **Rounded fins get LERadius 0.** | Every rounded fin set | Thickness / 2 |
| B6 | **Turbulence False and Modified Barrowman False are always written**, never asked. | Every file | Both are questions with a stated recommendation |
| B7 | **Lengths are rounded to 4 decimals** (29.9999-style values). | Every file | Written to 6 decimals |

Fillets are silent in both programs. OpenRocket's own aero does not change with them either (CD 0.582 with or
without), so nothing is lost.

## C. Warned, but no help

| # | What OpenRocket says | Effect | or2ras |
|---|---|---|---|
| C1 | "Unsupported component 'Freeform Fin Set' / 'Elliptical Fin Set' / 'Tube Fin Set', ignoring" | The rocket loses its fins: Clustered motors CNa 2.00 (OR 9.44), Tube fin rocket CNa 2.00 (OR 40.11) | Best-fit trapezoid with the area error stated; tube fins asked. Clustered motors: CNa 9.19, CP 20.55 (OR 9.44 / 20.48) |
| C2 | "Unsupported component 'Pod Set' / 'Booster Set', ignoring" | Parallel booster staging: CNa 9.42 (OR 18.02) | Same loss, logged as major with what is missing |
| C3 | "Unknown surface finish: Rough (500 µm), defaulting to Smooth" | One of OpenRocket's own finishes is called unknown and written as zero roughness | Area-weighted roughness → nearest RAS surface, both numbers in the log |
| C4 | "Instance count of 'Launch lug' not set to 2 ... adjusting length" | Lug length halved | Length kept; warned that RAS counts a pair |
| C5 | Parachute "only apogee and altitude events ... not 'First ejection charge'" (an **error**) | The most common OpenRocket setup is refused; EventType None is written | Written as Apogee, warned that RAS has no ejection-delay event |

## D. Message quality

- The rocket is still written after errors, with no sign which parts are missing (A2-A7). This was seen headless;
  whether the GUI blocks the save was not checked.
- The "no motor" warning carries raw HTML (`<html>... <br>&nbsp -->`).
- An internal coupler and an external fin can get the same message (B2).
- One fin-count error per set, with no hint that three single fins can be combined (A3).

## E. Small file differences (harmless, recorded for completeness)

- Writes `<CD>0</CD>` where RAS's own files write `<CP>0</CP>`
  (`C:\Program Files (x86)\RASAero II\AeroPac104KStageOne&Two-2.CDX1`).
- BoatTail Diameter = rear diameter (3.6 / 3.6 on AIRMAIL). RAS ignores that field (RAS_QUESTIONS #56), so it
  flies the same.
- One Simulation per motor configuration, repeated configurations included (A simple model rocket: C6 three
  times). or2ras writes the simulated configuration once.

## or2ras gaps this turned up

Both are fixed (12-01, see PROGRESS):
- An empty lower stage was still offered as "boosters". That choice could never give a file; OpenRocket refuses it
  as error10.
- A flipped nose got the generic "needs a nose cone first" message. It now says the nose is flipped, as
  OpenRocket's warning1 does.

Every other OpenRocket message has an or2ras counterpart: a warning, a major, or a question to the engineer
(`tools/probes/or_export_warnings.py`).

## OpenRocket 26.11 (re-run 12-02)

`or_export_compare.py` re-run on 26.11.beta.01 (`logs/or_update/or_export_compare_26.11.txt`, diff against
`or_export_compare_24.12.txt`). Every or2ras row is identical on both releases; only OpenRocket's own aero moved
(finned CNa about +25 %, its new fin-body interference). What 26.11's exporter does now:

| # | 26.11 | Evidence (OR file vs ours, CNa / CP) |
|---|---|---|
| A1, A2 | **Fixed** for LV-Haack: the nose is written and RAS runs. **Still open** for a secant ogive (ogive, parameter < 1) and an OpenRocket parabolic nose: re-checked 12-02 with 26.11's exporter, the NoseCone is left out (error 'RASAero only supports Ogive nose cones with shape parameter 1' / 'RASAero does not support Parabolic nose cones') and the file is still written. New in 26.11: a power 0.5 nose is written as RAS 'Parabolic', which is right (RAS 'Parabolic' = Power Law 0.5, or2ras/nose.py) |  SOL_4_30, Invictus_RSE: 13.85 / 165.75 (ours 13.62 / 165.73) |
| A3 | Unchanged: fins, tube and the rest still dropped | Simulation extensions 2.00, ends 64.6 in; Pods--airframes nose only |
| A5 | Unchanged: the Booster that starts with a transition is dropped | Nimitz: no Booster |
| A6 | **Fixed**: all three stages written | Three stage low power: 2 Boosters, same numbers as ours |
| B1 | First set kept, **now warned** (warningB4); still loses a set | - |
| B2 | Unchanged for a coupler fin can (a pod-set fin can is now a FinCan) | AIRMAIL: no FinCan |
| C1 | **Freeform / elliptical now an equal-area trapezoid** (warningB3). Tube fins still dropped | Clustered motors 9.16 / 20.53 (ours 9.19 / 20.55); Base drag hack 6.29 / 4.50 (ours 6.16 / 4.50); Tube fin rocket still 2.00 |
| C3 | **Fixed**: finish of most of the area, warned (warningB1) | 3D printable: Rough -> Cast Iron, as ours |
| C5 | **Fixed** for the ejection charge (apogee + warning14). Lower stage separation is still an error | Deployable payload: the 8 in chute is warned, the 10 in one (lower stage separation) is still an error |
| D | The "no motor" warning still carries raw HTML | Deployable payload |
| E | `<CD>0</CD>` fixed | - |

New 26.11 messages and or2ras's answer:
- warning15, a second apogee / altitude device: or2ras warns the same (one apogee and one altitude device).
- warningB2, a streamer is not exported: or2ras warns the same.
- error15, a body tube wider or narrower than the part ahead: or2ras asks (FinCan, conical ramp or ignore).
- "RASAero flies only one motor in stage ...": **or2ras had no counterpart; added 12-02** (a warning per clustered
  mount with a motor in the simulated configuration, affects flight sim only: Airstart timing, Clustered motors).
- "RASAero cannot ignite stage ... before the stage below separates": or2ras writes the staging delays from
  OpenRocket's simulation and logs them.
- "Motor ... not available in RASAero's catalog; the motor field was omitted": or2ras always leaves the engines blank
  and says so.
- The nozzle exit diameter is now written from the motor. or2ras offers the same value (one exit of the same total
  area for a cluster) and asks.

Still open on OpenRocket's side: A2 (other noses), A3-A5, A7, B1-B7, C1 for tube fins, C2 (pods). or2ras covers all
of them.
