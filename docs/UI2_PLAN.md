# Window version 2 (or2ras.ui2): extras to keep or drop

Version 1 is unchanged for the user: `python -m or2ras` (no arguments) still opens it. Version 2 is the same wizard
plus the extras below:

    python -m or2ras.ui2 [rocket.ork]

Code: `or2ras/ui2/app.py` (`App2` subclasses v1's `App`, each extra marked `# extra N`). Tests: `tests/test_ui2.py`
(a whole walk in mm/cm/m with every extra; the saved .CDX1 is byte-for-byte the command line's).

None of the extras changes the conversion: the .CDX1 and .log come from the same `cli.write_outputs`, in inches
(RASAero II's unit), and every choice is still asked.

## The extras, one line each: keep / drop

| # | Extra | What it does | Cost | Notes |
|---|-------|--------------|------|-------|
| 1 | Units drop-down | in / ft / mm / cm / m (top right) for drawing grid labels, the OpenRocket length note, every "(in)" field, rail guide / lug sizes, shoe area, and the typed nozzle diameter (converted back to inches for the answer) | ~50 lines | Display only. Changing unit mid-question keeps the selected answer. Grid steps snap to round numbers of the new unit (50 mm, 1 ft). |
| 2 | Progress | Status line "Choice 3 of about 7" | ~10 lines | "about": the count assumes the rest are answered as recommended; another answer can add or remove questions. |
| 3 | Keyboard | Alt+Right next, Alt+Left back, Ctrl+O open, Ctrl+S save (compare page only) | 4 lines | Enter is not used for Next because it already updates the preview in the number box. |
| 4 | Sizes table | Compare page: length, max body diameter, fin sets, stages, OpenRocket vs RASAero II, in the chosen unit | ~25 lines | A quick check that the geometry survived (it should match; pods are dropped, so a pod rocket shows fewer fin sets). |
| 5 | Save picture | Compare page: both side views stacked in one PNG | ~20 lines | For a report or a team chat. |
| 6 | Open folder | Compare page: after saving, opens the folder with the .CDX1 and .log | ~10 lines | Windows: Explorer; elsewhere `open` / `xdg-open`. |

## Changes to version 1 needed (behaviour identical, all tests unchanged)

- `ui/app/wizard.py`:
  - Pages call `self.drawing(...)` / `self.field_rows(...)`, which are pass-through methods that v2 overrides.
  - `App.unit = ("in", 1.0)` is used by the nozzle-diameter question (×1 in v1, so the answer text is the same).
- `ui/draw/scene.py`: `Grid.unit` / `Grid.per_in` (defaults `"` and 1) for the grid labels.
- `tests/conftest.py`: one shared Tk window for all window tests. A second `Tk()` under pytest's output capture
  sometimes could not read Tcl's own `auto.tcl`, which skipped a test at random.

If v2 is dropped, delete `or2ras/ui2/` and `tests/test_ui2.py`. The hooks can stay; they do nothing at their defaults.

## Considered, not built

- **"Accept recommended for the rest"**: breaks the ALWAYS-ask rule, so it was left out on purpose.
- **Zoom / pan on the drawings**: more Tk event code than the rest put together. The drawings already refit on resize.
- **Recent files list**: needs a settings file, which is new state on disk.
- **CG / CP markers like RAS**: need an aero / mass model, and or2ras is geometry only.
- **Remember the chosen unit between runs**: needs a settings file. Easy to add later if the unit drop-down is kept.
