# or2ras demo (prepared 12-03)

Everything here was checked on 12-03: the CLI on the three files below, and the window's pages (off-screen
screenshots in `logs/demo_12-03/`, a fallback if the live window misbehaves). Run from the repo folder.

## Before the demo
- `.venv/Scripts/python -B -m pytest -q` should end with 725 passed, 1 skipped (about 2 minutes).
- Copy the demo files somewhere short (e.g. `C:/demo/`): file dialogs are easier to show than long test paths.
- Have RASAero II open, so a written `.CDX1` can be opened straight after saving.

## Script (about 5 minutes)
1. **The problem (30 s).** OpenRocket's own RASAero export silently drops or bends parts RAS cannot hold; or2ras
   asks about each one, recommends the closest geometry, and writes down everything it changed.
2. **The window (3 min).** `.venv/Scripts/python -B -m or2ras.ui2 "tests/fixtures/or_examples/Two stage high power rocket.ork"`
   - Design page: OpenRocket's side view and summary (check it is the right file).
   - Choices: each question shows the OpenRocket part, the options (recommended marked) and a RASAero II preview;
     click another option to show the preview change. The first one is the stages question (sustainer + Booster).
   - "Use recommended for the rest" jumps to the review table.
   - Compare page: OpenRocket above RASAero II, the yellow box of what does not transfer as drawn, the notes table
     (select a note to read it in full), the size table. Save writes the `.CDX1` and the `.log`.
3. **Open the `.CDX1` in RASAero II (30 s)** to show it loads with the same parts.
4. **The command line (1 min).**
   `.venv/Scripts/python -B -m or2ras.type "tests/fixtures/or_examples/A simple model rocket.ork" -o C:/demo/out/ -y -f`
   prints the warnings and `0 errors, 0 major, 7 warnings, 5 choices`. Drop `-y` to answer each question in the
   terminal (Enter takes the recommendation). Show the `.log`: every choice, why it was recommended, and what changed.

## Files that show something
| File | Shows |
|---|---|
| A simple model rocket | a clean single-stage conversion (0 major) |
| Two stage high power rocket | stages become a RAS Booster (7 choices, 0 major); good for the window |
| Pods--airframes and winglets | what RAS cannot hold: pods dropped, reported as 4 major issues |

## If asked: limits
- One way only: `.ork` in, `.CDX1` out (`tools/verify/ras2or.py` goes back, for checking only).
- RASAero II has one sustainer and at most 2 Boosters, each one tube with one fin set; no pods or parallel stages.
- Motors and nozzle exit diameters are not in the `.ork` design: left for the user to set in RAS.
- Geometry first: the closest outline is always recommended; CD / CNa / CP differences are only reported, because
  RASAero and OpenRocket compute aero differently on purpose.
- Tested with OpenRocket 24.12 and the 26.11 beta (file formats 1.7 to 1.11).
