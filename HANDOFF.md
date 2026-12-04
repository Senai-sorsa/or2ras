> Superseded on 2026-12-01 by HANDOFF_FINAL.md (final passes, checks, GUI testing). Kept for history.

# or2ras handoff (2026-11-29, ~20:00)

Written mid-task at the user's request. A session on another account takes over from here.

## Project

- **What it is:** standalone OpenRocket `.ork` -> RASAero II `.CDX1` converter in `C:\Users\Senai\or2ras`.
- **Commands:**
  - Tests: `cd /c/Users/Senai/or2ras && .venv/Scripts/python -m pytest -q`
  - Ruff: `.venv/Scripts/python -m ruff check --select F,E9 or2ras tests tools`
  - End-to-end probe: `PYTHONPATH=. timeout 590 .venv/Scripts/python tools/probes/e2e_bases.py` (needs the RAS headless host; it had 0 problems before the refactor).
- **Project docs:** `PROGRESS.md` (Done/Next), `RAS_QUESTIONS.md` (probed RAS facts, numbered; #64 is the latest), `RAS_GEOMETRY_QUESTIONS.md`.
- **RASAero manual:** `C:\Users\Senai\Downloads\RASAero II Users Manual.pdf`. Its text was extracted to the old session's scratchpad as `manual.txt`, which may be gone; re-extract it if you need it.

## Rules (from the user, all standing)

- **Never touch:** Aero-ARKNET, `C:\Users\Senai\dynamics` (reading is OK) or flight_sim. Another session works there; never interfere.
- **Don't break anything.**
- **Commits and pushes:**
  - No commits in `or2ras` (it is not a git repo).
  - The public repo is `C:\Users\Senai\or2ras-public` (github.com/Senai-sorsa/or2ras). Commit or push there only when asked.
  - Git email: `321803553+Senai-sorsa@users.noreply.github.com`. Never publish the real email.
  - Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - The public repo must exclude: `PROGRESS.md`, `RAS_QUESTIONS.md`, `RAS_GEOMETRY_QUESTIONS.md`, `samples/`, `tools/probes/`, `*.ork`, `tools/rashost` (RAS DLLs must never be published), `*.CDX1`, `tests/fixtures/or_examples`. Keep its README curated.
  - The latest `or2ras` changes are NOT pushed.
- **Runtime limits:**
  - Don't launch the RAS GUI.
  - No GPU-heavy runs.
  - Don't retry nvidia-smi.
  - The PowerShell memory check was denied; don't work around it.
- **Hook:** a hook blocks `rm`/`rmdir`/`del`, including the Python `del` keyword. Use `mv` or `.pop()`.
- **Geometry first (permanent):** convert geometry only; never tune options to match aerodynamics. Modelling stretches are allowed only as non-recommended options, only if verified, and always warned.
- **What counts as valid:** "if I can't open it in RAS (unhandled errors) it's not valid geometry". Engine-only (headless) runs approve nothing; only the RAS GUI does. Every approved thing needs more tests.
- **Pronouns:** use they/them for the user.

## NEW user direction (11-29, latest; this overrides older plans)

> "I want this system to not be overcomplicated. Only run 1 way - just let someone input a file, then give them the choices (ALWAYS give them the choices) then at the end, make both the log and the RAS file. We dont need to go backwards (this is only for verification). Look for ways to cut down and make the code more modular (as simplistic and easy to review as possible - while still no loss in quality). No overcomplication or scope creep."

The user also said: "Make sure the 30 min loop is running." The loop and checkup cron jobs (below) were scheduled in the old session only, so they die with it. If the new session should keep looping, recreate them there.

## Refactor in progress (half done; the test run was not confirmed)

Pre-refactor copies of `cli.py`, `convlog.py`, `__init__.py`, `decisions.py`, `README.md` and `report.py` (saved as `report_moved.py`) are in `C:\Users\Senai\AppData\Local\Temp\claude\2ccca1ab37cedfef\41c52341-d23b-408d-a9d9-40781b646e98\scratchpad\or2ras_removed\`.

### Done (code edited)

1. **`or2ras/cli.py` rewritten to be one-way:**
   - Usage: `python -m or2ras rocket.ork [-o out.CDX1] [-f]` (each nozzle exit is asked; engines are left for RAS).
   - It always asks every choice through `Resolver()` in interactive mode. With no terminal it takes the recommended option and prints a `[DECIDE]` line.
   - It writes only `.CDX1` and `.log`.
   - A `.CDX1` input is refused (exit 2).
   - Removed: `--yes`, `--choice`, `--compare`, `--no-report`, `--quiet`, `_parse_choices`, `_ras2or`.
2. **`.report.md` dropped:** `or2ras/report.py` was moved out of the package to the scratchpad backup.
3. **`or2ras/convlog.py` render_log:**
   - New `config` parameter, which adds the line "analyse in RASAero as: X" (with a note on the full stack for `stack`).
   - Each choice now lists `why:` and the alternatives as `or <key>: <label> - <detail>`.
   - The `--choice` wording is gone.
4. **Verification-only code moved out of the package:**
   - `or2ras/ras2or.py` -> `tools/verify/ras2or.py` (imports changed to `or2ras.*`).
   - `or2ras/oracles.py` -> `tools/verify/oracles.py` (`ROOT` is now `parents[2]`).
   - Added `tools/verify/__init__.py`.
   - `pyproject.toml` pytest `pythonpath` is now `[".", "tools"]`.
   - Tests and probes import `verify.oracles` / `verify.ras2or`. The probes add a `sys.path` entry for `tools` (`parents[1]`).
5. **`or2ras/__init__.py`:** no longer exports `convert_cdx1_file` / `convert_design`; its docstring is one-way.
6. **`decisions.py`:** docstring updated (the CLI always asks; `recommended` mode and overrides are for tests and scripts only). Error text now says "choice" instead of "--choice".
7. **Fix hints in warnings:** the `--choice X=Y` hints now read "re-run and pick 'Y' at X". Changed in `steps/attach.py`, `steps/body.py` (2), `steps/fincan.py`, `steps/fins.py` and `steps/stages.py`, plus a comment in `ork.py`.
8. **Tests updated:**
   - `test_cli_decisions.py`:
     - New tests: `test_cli_writes_cdx1_and_log_only`, `test_cli_always_asks_at_a_terminal`, `test_cli_is_one_way`.
     - The log test now monkeypatches `cli.Resolver`.
     - The legacy code-page subprocess test now passes `input=b""`. Windows NUL counts as a TTY, so that test must not use DEVNULL.
   - `test_convert_edge.py`: the report-table test was removed and two fix-text asserts were updated.
   - `test_inputs.py`: the choice-parsing test was removed.
   - `test_ras2or.py`: the reverse-CLI and compare-CLI tests were replaced with function-level ones (`test_cdx1_to_ork_then_cli_back`, `test_garbage_cdx1_is_a_clean_error`, `test_bad_cdx1_number_is_a_clean_error`).

### Must do next

1. **Pytest and ruff are green after the refactor: 485 passed, ruff clean.** That was the full run after all the edits above. The count is lower than the earlier 489 because the reverse/compare/report CLI tests were removed or merged.
2. **Check `tools/verify/oracles.py`** still finds `tools/rashost` and the OR jars via `ROOT`. Then re-run `e2e_bases`.
3. **Update `README.md`** (the or2ras one; the public one later): usage lines 4-10 and 13, the exit codes, the RAS -> OR section around line 67, and the module table around line 117 (`report.py` is gone, `ras2or`/`oracles` are now in `tools/verify`).
4. **Continue simplifying without quality loss.** Ideas, not yet checked:
   - Resolver modes (keep `overrides` as the test API).
   - Duplication between `or2ras/nose.py` and `steps/nose.py`, and between `or2ras/fins.py` and `steps/fins.py`.
   - `steps/notes.py` (drag notes: are they scope creep?).
   - Is `gui_rules.py` needed in the main flow?
   - Review the `convert.py` / `steps` mixin structure for modularity.
   - Every removal must keep tests green.
5. **Update `PROGRESS.md`:** add a Done entry for this refactor and the guide/transition items below, and rewrite Next around the user's simplicity direction.

## Done earlier this session (all tests were green before the refactor)

- **Audit of 11-29** (`C:\Users\Senai\Downloads\or2ras_comprehensive_audit.md`):
  - Applied C2, C5 (warn), C6, H7, C9, H8, H12, M3. Rejected C1 (probed) and C3 (#34). Details in `PROGRESS.md` and in `RAS_QUESTIONS` #63.
  - **C2:** the tube under a FinCan is folded into the equal-diameter finless tube ahead of it (`_merge_under_tubes` in `steps/body.py`). The tubes stay split if both carry guides. Not yet verified in the GUI.
  - **Site temperature:** ISA (59 F - 3.566e-3 F/ft), manual p.61.
  - **Pressure:** pad pressure is reduced to its sea-level equivalent (manual p.62).
  - **Recovery:** warns on an altitude-only event 2 (manual p.63).
  - **`ork.py`:** the zip reader prefers `rocket.ork`; damaged archives raise `OrkError`; stage tags at the top level are warned about.
  - **Motors:** Kosdon maps to KBA.
  - **CLI:** choice IDs containing `=` were handled; that parsing is now removed with `--choice`.
- **C7 / H10:**
  - `gui_rules` flags a Transition whose rear diameter equals the diameter ahead. Probed as #64: RAS fails with "Value was either too large or too small for a Decimal"; 0.0001 in runs. A gap under 0.00005 is reported as an Edit-dialog trap.
  - `gui_rules` flags a NoseCone with length or diameter <= 0.
  - `read_string` restores a Transition's fore diameter from the part ahead.
  - Probe: `tools/probes/ras_transition_eq.py` (+ `_out.txt`).
- **C7 partial guides** (this iteration; NOT yet in `PROGRESS` or `RAS_QUESTIONS`; add it as #65):
  - Probe `tools/probes/ras_guide_partial.py` (+ `_out.txt`) found:
    - lug drag uses only the outer diameter (OD); a lug with zero length still adds full drag;
    - a lug with zero diameter adds nothing;
    - a rail guide needs both diameter and height; with either at 0 it adds nothing;
    - a shoe area of 0.5 in² adds about 0.36 CD.
  - The converter already drops zero-size guides with a warning (`steps/attach.py` `_guide_size`).
  - `gui_rules` now flags half-filled lug/rail entries. Watch the variable names there: an earlier version shadowed the design `d` and broke 346 tests; it was fixed by renaming to `od`/`size`.
  - Tests are in `tests/test_gui_rules.py`. The suite was at 489 passed before the refactor began.

## Still open from the old plan (lower priority than simplification)

- Audit leftovers: C4, C7, C8, C10, C11, H2, H5/H13, H6, H11, M15, M16, M20 all have a verdict in `PROGRESS` Done (12-01). Only G16 (Booster right after the nose, from C7) and G17 (fin overhang across a short tube) remain, both waiting on the user's RAS GUI check.
- Testing plan (A)-(D):
  - (A) Cite the RAS manual where it backs a rule.
  - (B) Triage dynamics OR/RAS pairs (evidence, not ground truth).
  - (C) Cover every OR setting with variants.
  - (D) Probe RAS limits headless.
- Not GUI-verified: the FinCan merge (C2) and all of the gui_rules additions.

## Cron jobs in the old session (they die with it; recreate if wanted)

- `ab448f94`, `7,37 * * * *`: the 30-minute improvement loop. Its prompt is the testing plan (A)-(D) plus the rules above. It should now also carry the simplicity direction.
- `b3660c82`, every 2 hours at :13: checkup (CronList, recreate the loop if missing, pytest + ruff, `PROGRESS` freshness, 3-line status).
