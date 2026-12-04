# or2ras handoff: final passes, checks and GUI testing (2026-12-01)

This is the brief for the separate session that finishes or2ras for testing, including automated GUI testing. It
replaces `HANDOFF.md` (11-29). Keep that file for history, but where they disagree, this one wins.

**Read first:** this file, then `PROGRESS.md` "Next" and the newest Done lines (the bottom of Done), then
`RAS_GEOMETRY_QUESTIONS.md` "Open".

---

## 0. Starting from a different Claude account

The session that wrote this ran on another account. You **cannot** see:
- its memory;
- its transcripts;
- its scratchpad;
- its scheduled loops;
- its hooks.

Everything you need is in this file and in the project files. In particular:

- **Memory you don't have** (user feedback, apply it as standing rules):
  1. **Heavy explanatory comments.**
     - In readability passes, comment a lot: say what each block does and *why* a choice is the recommended one
       (e.g. "power law is recommended because ..."). State RAS limits inline (e.g. "RAS only allows 3 to 8 fins
       per set").
     - Comments must be true, so check them against the code first.
     - This overrides any "comment only the why" habit. User-facing strings stay byte-identical.
     - Style: flight_sim's human-written parts (full names, Google-style docstrings).
  2. **Don't stop early** (user: "dont stop so early").
     - Chain tasks: finish one item and go straight to the next in section 5.
     - Pause only before a big test run or a completely different kind of task.
     - When the list is done, look for blind spots: clearer code, and ways for the headless RAS tool to catch errors
       that the RAS GUI would show.
- **The no-delete hook may not exist on your account.** The rule still applies:
  - never run `rm`, `rmdir`, `del` or `Remove-Item` on project files;
  - to get rid of a file, `mv` it into `C:\Users\Senai\or2ras\_trash\` (create the folder if needed);
  - in Python, use `.pop()` or rebinding rather than `del`.
- **The "ponytail" skill may not be installed.** Its behaviour is a rule here anyway:
  - write the smallest complete change;
  - no speculative features;
  - end each reply with one or two lines on what you skipped or did not check, and any risk.
- **Project instructions on disk still apply:** `C:\Users\Senai\CLAUDE.md` ("Dont break anything"; think first,
  root causes, focused changes, verify before calling it done).
- **No loops are running for you.** If the user wants them, see section 8.
- **No scratchpad files carry over.** The check scripts are in the repo (`tools/probes/fixture_hash.py`,
  `string_check.py`). Before editing a module, make a backup with `cp` into your own temp or scratchpad folder.
- **Privacy:** the user's real email must never appear in anything that is published or sent out.

### Environment (checked 12-01)

| Item | Value |
|---|---|
| OS | Windows 11 |
| Shell | Git Bash for commands; paths like `/c/Users/Senai/or2ras` |
| Python | `.venv/Scripts/python` (3.12.10) |
| Python packages | pytest 9.2, hypothesis, ruff 0.17.6, Pillow, pywin32 |
| RAS headless host | `tools/rashost/rasaero-host.exe` (needs its DLLs next to it; never publish them) |
| OpenRocket | 24.12 at `C:\Program Files\OpenRocket` (`jar\OpenRocket-24.12.jar`, `jre\bin\java.exe`) |
| Java tools | built `.class` files in `tools/orprobe/build` and `tools/orexport/build` |

**Folders never to edit** (reading is fine for dynamics and flight_sim):
- Aero-ARKNET: `C:\Users\Senai\Aero-ARKNET`, `C:\Users\Senai\Aero-ARKNET-drive`.
- `C:\Users\Senai\dynamics`.
- Every flight_sim copy, e.g. `C:\Users\Senai\Tempest-ARKNET\flight_sim_trial` and
  `C:\Users\Senai\Aero-useful-dyn-tools\scratch\flight_sim_copy`.
- Ask the user which flight_sim copy is the style reference if it matters.

### First thing to run: confirms the setup works on this account

```bash
cd /c/Users/Senai/or2ras
.venv/Scripts/python --version                                            # 3.12.x
.venv/Scripts/python -m ruff check --select F,E9 or2ras tests tools       # All checks passed!
PYTHONPATH=. .venv/Scripts/python tools/probes/fixture_hash.py tests/fixtures 2>/dev/null | tail -1
#   18 daad37242b6bca148ff6833b244be0999e920443a2707d1f0c69a4159cf14e9d
.venv/Scripts/python -m pytest -q 2>&1 | tail -1                           # 649 passed, 1 skipped (12-02)
```

If any of these fails before you have changed anything, **stop and tell the user**. Something changed between
sessions; don't "fix" it blindly. If the hash differs, find out why before going on: another session may have edited
the converter, so read the newest `PROGRESS.md` Done lines.

---

## 1. What or2ras is

A standalone converter from an OpenRocket `.ork` file to a RASAero II `.CDX1` file. It lives in
`C:\Users\Senai\or2ras`, which is **not a git repo**. The converter itself uses only the Python standard library.

```
python -m or2ras.type rocket.ork                 # asks every non-exact choice; Enter = recommended
python -m or2ras.type rocket.ork -o out.CDX1 -f   # -f overwrites
python -m or2ras.type rocket.ork -o results/      # -o can be a folder
python -m or2ras.type rocket.ork -y               # take every recommended answer (nozzle exits left unknown)
python -m or2ras.type rocket.ork --no-log         # .CDX1 only
python -m or2ras [rocket.ork]                # the window (version 2): open .ork, step through the choices, compare, save
python -m or2ras.ui [rocket.ork]             # the older version 1 window
```

**Exit codes:**
- 0: converted.
- 1: converted with errors, or unreadable input.
- 2: usage error, a `.CDX1` given as input, or the output already exists (no `-f`).
- 130: Ctrl-C at a prompt; nothing is written.

**Python API:**
```python
from or2ras import convert_file
r = convert_file("r.ork")
# results: r.xml, r.issues, r.decisions, r.mapping, r.config, r.design
```

### Layout

| Path | What it holds |
|---|---|
| `or2ras/cli.py` | the one-way CLI; `write_outputs` (shared by CLI and GUIs) |
| `or2ras/convert.py` | `Converter` = the mixins in `or2ras/steps/` (`nose`, `body`, `fincan`, `attach`, `fins`, `stages`, `settings`, `notes`, `common`) |
| `or2ras/ork.py` | `.ork` reader: zip, gzip or plain XML |
| `or2ras/cdx1.py` | `.CDX1` writer and reader |
| `or2ras/decisions.py` | `Choice` and `Resolver` (interactive, recommended, overrides) |
| `or2ras/convlog.py` | the `.log` renderer |
| `or2ras/issues.py` | the issue log |
| `or2ras/gui_rules.py` | RAS GUI rule checker |
| `or2ras/nose.py`, `or2ras/fins.py` | geometry and math helpers |
| `or2ras/finish.py` | surface finishes |
| `or2ras/ui/` | GUI v1 (`app/wizard.py`, `app/session.py`, `app/shot.py`, `draw/`, `orview/`, `rasview/`) |
| `or2ras/ui2/` | GUI v2 (`App2` subclasses v1; each extra is marked `# extra N`; see `docs/UI2_PLAN.md`) |
| `tools/verify/` | verification only, outside the package: `oracles.py` (OpenRocket Java probe + RAS headless host), `ras2or.py` (CDX1 -> ork) |
| `tools/probes/` | probes and checks (see section 4) |
| `tools/rashost/` | headless RASAero engine host. **Never publish.** |
| `tools/orexport`, `tools/orprobe`, `tools/orfigure` | Java tools built against the installed OpenRocket jar |
| `tests/` | pytest; fixtures in `tests/fixtures` (18 `.ork`, including `or_examples/`) |
| `samples/` | `.CDX1` files for the user's RAS GUI checks (G14-G17, boosters) |
| `docs/` | plans (`PLAN_11-30.md`, `UI2_PLAN.md`) |
| `logs/or_update/` | the OpenRocket 26.11 check (`OR_26.11_UPDATE.md`, exporter diff, 24.12 baseline) |
| `PROGRESS.md` | Done / Next |
| `RAS_QUESTIONS.md` | probed RAS facts, numbered; #68 is the latest (#65 added 11-29, checked 12-02) |
| `RAS_GEOMETRY_QUESTIONS.md` | GUI questions G1-G17 |
| `OR_EXPORT_ISSUES.md` | gaps in OpenRocket's own RASAero exporter |

**RASAero manual:** `C:\Users\Senai\Downloads\RASAero II Users Manual.pdf`. Its text can be re-extracted if needed.

**Audit:** `C:\Users\Senai\Downloads\or2ras_comprehensive_audit.md` (11-29). Every C, H and M item has a verdict in
`PROGRESS` Done; G16 and G17 were answered by the RAS GUI passes on 12-01/12-02.

---

## 2. ALL standing rules (from the user; none expire)

### Never touch
- Never edit **Aero-ARKNET**, **`C:\Users\Senai\dynamics`** (reading is OK) or **flight_sim** (reading is OK, as a
  style reference). Other sessions work there; never interfere.
- **Don't break anything.** Tests and ruff must be green after every change.

### Git and publishing
- **No commits in `or2ras`.** It is not a git repo.
- The public repo is `C:\Users\Senai\or2ras-public` (github.com/Senai-sorsa/or2ras). Commit or push there **only
  when the user asks**. The latest or2ras changes are NOT pushed.
- Git email: `321803553+Senai-sorsa@users.noreply.github.com`. **Never publish the user's real email.**
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- The public repo must **exclude**:
  - `PROGRESS.md`, `RAS_QUESTIONS.md`, `RAS_GEOMETRY_QUESTIONS.md`, `HANDOFF*.md`;
  - `samples/`, `tools/probes/`, `*.ork`, `*.CDX1`, `tests/fixtures/or_examples`;
  - `tools/rashost` (**RAS DLLs must never be published**).

  Keep its README curated.

### Runtime limits
- **Don't launch the RAS GUI** unless the user lifts this rule for GUI testing (see section 5).
- No GPU-heavy runs.
- No `nvidia-smi`.
- The PowerShell memory check was denied; don't work around it.
- The auto-mode classifier denied downloading or running the OpenRocket 26.11 installer. **The user installs it;
  do not work around this.**
- **Hook:** `rm`, `rmdir`, `del` and the Python `del` keyword are blocked. Use `mv`, `.pop()`, or rebind.

### Engineering rules
- **Geometry first (permanent):** convert geometry; never tune options to match aerodynamics (OpenRocket's, RAS's or
  real). Modelling stretches are allowed only as **non-recommended** options, only if verified, and always warned.
- **Valid = opens in the RAS GUI without unhandled errors.** Headless engine runs approve nothing. Every approved
  thing needs more tests.
- **Simplicity (user 11-29, overrides older plans):**

  > "I want this system to not be overcomplicated. Only run 1 way - just let someone input a file, then give them
  > the choices (ALWAYS give them the choices) then at the end, make both the log and the RAS file. We dont need to
  > go backwards (this is only for verification). Look for ways to cut down and make the code more modular (as
  > simplistic and easy to review as possible - while still no loss in quality). No overcomplication or scope
  > creep."

- The UX additions of 12-01 **stay**; do not revert them: `-y`, `-o` folder, `--no-log`, the GUI's "Use recommended
  for the rest" button and its log checkbox, and `all`.

### How to work
- Readability: code should read as human-written, in the style of flight_sim's human-written parts (read only).
- Make small, focused changes. No behaviour change unless it fixes a bug.
- **Comments:** heavy and explanatory. Say *why* a pick is recommended and what RAS limit forces it.
- **Chaining:** chain tasks; pause only before a big test or a very different task.
- **Ponytail full mode:** end replies with what was skipped and the risks. **Status:** end loop iterations with a
  3-line status.
- **Pronouns:** use they/them for the user.

---

## 3. The checks (run after every change)

```bash
cd /c/Users/Senai/or2ras
.venv/Scripts/python -m pytest -q                                        # expect 649 passed, 1 skipped (12-02; ~1.6 min)
.venv/Scripts/python -m ruff check --select F,E9 or2ras tests tools      # expect "All checks passed!"
PYTHONPATH=. .venv/Scripts/python tools/probes/fixture_hash.py tests/fixtures 2>/dev/null | tail -1
#   expect: 18 daad37242b6bca148ff6833b244be0999e920443a2707d1f0c69a4159cf14e9d
PYTHONPATH=. timeout 590 .venv/Scripts/python tools/probes/e2e_bases.py 2>&1 | tail -1
#   after ANY converter change; expect "problems 0" (~5 min, uses tools/rashost headless, not the GUI)
```

**The fixture hash** covers the `.CDX1` and `.log` of every fixture with recommended answers. Its expected value
may change only when the output is *meant* to change (a bug fix, or a default the user approved). Record the new
hash in `PROGRESS` with the reason.

**Readability-pass recipe** (used for every module so far):
1. `cp <module> <scratchpad>/<name>_before_pass.py`.
2. Make the edits: join formatter-split calls, Choice lists, `log.add` calls and signatures. Name long
   sub-expressions. Use parentheses, not backslashes. Lines stay ≤ 120 characters (`awk 'length > 120'`).
3. `.venv/Scripts/python tools/probes/string_check.py <backup> <module>` must print `strings identical: True`. An
   intentionally added docstring is the only allowed "added" string.
4. Run the fixture hash, ruff, pytest and e2e (section 3).
5. Add a Done line in `PROGRESS.md` saying what changed, the line counts before and after, and the check results.

---

## 4. Tools for testing

| Tool | What it does |
|---|---|
| `tools/probes/e2e_bases.py [filter]` | Every example and dynamics rocket, with the recommended answers and **every alternative**, run through RAS headless (sustainer and stack configs). Lists any CDX1 that RAS refuses. |
| `tools/probes/gui_audit.py [filter]` | The same runs through `or2ras.gui_rules`, with no RAS needed. Lists every RAS GUI rule broken. Known hits (accepted): the 2 non-recommended Pods G5 alternatives and the harness nozzle. |
| `tools/probes/e2e_extremes.py`, `odd_geometry.py` | Extreme and odd geometry. |
| `tools/probes/ras_*.py` (+ `_out.txt`) | Headless RAS probes behind `RAS_QUESTIONS` entries. |
| `tools/probes/or_export_compare.py`, `or_export_warnings.py` | OpenRocket's own RASAero export vs or2ras. |
| `tools/probes/fixture_hash.py`, `string_check.py` | The refactor safety checks (section 3). |
| `python -m or2ras.ui.app.shot rocket.ork OUT_DIR [--all-options]` | **Automated GUI screenshots of or2ras's own window.** Off-screen, every page (needs pywin32 + Pillow, Windows). |
| `tests/test_ui.py` (11 tests), `tests/test_ui2.py` (4 tests) | Automated walks through GUI v1 and v2. The v2 walk checks that the saved `.CDX1` is byte-for-byte the CLI's. |

Paths can be overridden with the environment variables `OR2RAS_OR_JAR`, `OR2RAS_JAVA` and `OR2RAS_RAS_HOST`.
`tools/verify/oracles.py` picks whichever `OpenRocket-*.jar` is installed.

**Fuzzing:** earlier sessions fuzzed in a scratchpad, not in the repo (`varc/*.py`; e.g. 5502 variants on 8 rockets,
all clean). Re-create such scripts in the new session's scratchpad if needed. Report only errors on invalid input.

---

## 5. To do: in this order

### 5a. Finish the readability passes (no behaviour change)

Done 12-01: `steps/settings`, `fincan`, `attach`, `fins`, `body`, `stages`, `nose`, `notes`, plus `cdx1.py` and
`decisions.py`.

Left:
1. `or2ras/convert.py` (302 lines).
2. `or2ras/ork.py` (690 lines). Careful: this is the input trust boundary. Keep every validation and error path.
3. Optional: lines over 120 characters that predate the passes:

   | File | Line | Length |
   |---|---|---|
   | `decisions.py` | 190 | 128 |
   | `steps/fincan.py` | 65 | 123 |
   | `steps/fins.py` | 423 | 121 (a docstring) |
   | `steps/nose.py` | 155 | 122 |
   | `steps/settings.py` | 150 | 122 |
   | `steps/settings.py` | 240 | 130 |
   | `steps/stages.py` | 262 | 125 |

4. The GUI packages (`or2ras/ui`, `or2ras/ui2`) have not had a pass. Do them only if wanted. `tests/test_ui*.py`
   guard them, and the fixture hash does not cover GUI code.

### 5b. Final checks before handing the tool to testers

1. The full suite (section 3), `e2e_bases` (0 problems) and `gui_audit` (only the known accepted hits).
2. One manual CLI run on a fixture, interactive and with `-y`. Confirm that only `.CDX1` + `.log` are written, that
   the log has the "analyse in RASAero as" line, and that every choice has its "why" and alternatives.
3. Confirm a `.CDX1` input is refused with exit code 2.
4. GUI v1 and v2: run `shot.py` on 2-3 fixtures (one with boosters, one with a fin can) with `--all-options`. Look
   at the PNGs for clipped text or empty previews.
5. `README.md`: check the usage, the exit codes and the module table against the code. It was not re-checked after the
   12-01 passes. The public README is separate and curated.
6. `PROGRESS.md`: Next item 0 can be closed once 5a is done.

### 5c. Automated GUI testing of RASAero II itself (needs the user's go-ahead)

The standing rule is **don't launch the RAS GUI**. Run any RAS GUI automation only if the user explicitly says so
for that session, and ask before the first launch.

What needs a GUI verdict ("valid = opens in RAS without unhandled errors"):

| Item | Sample | Question |
|---|---|---|
| G16 | `samples/TEST_G16_booster_after_nose.CDX1` | A Booster right behind the NoseCone: does it open, edit and save? **Answered 12-02: yes; warning removed.** |
| G17 | `samples/TEST_G17_overhang_across_short_tube.CDX1` | Does the fins' Edit OK stay disabled (like G4)? Does the overhang's body diameter come from the tube (G7)? **Answered 12-02: OK greyed; G7 does not arise.** |
| G14 | `samples/TEST_booster_plus_finned_tube.CDX1` | Follow-up G14b: it draws like 3 stages. **Answered 11-29 (opens; G14b stages cut at Boosters only); edit / save checked 12-02: every dialog saves, fins OK enabled.** |
| G15b | `samples/TEST_G15_flare_between_boosters.CDX1` | Does the flare drop with booster 1 in a flight sim? The headless host cannot run that config. **Answered 11-29 in the geometry table (user's check: stages cut just before each Booster, so the flare drops with booster 1); 12-02 GUI pass: opens, every dialog saves.** |
| C2 FinCan merge | any fixture with a fin can, e.g. AIRMAIL | **Answered 12-02 (G18): opens, draws the sleeve, every dialog saves.** |
| `gui_rules` additions | | Transition rear = fore diameter (#64); NoseCone length or diameter ≤ 0; half-filled lug or rail entries. **Answered 12-02 (G19): the first two raise unhandled exceptions on open, the third greys the tube dialog's Save; all stay violations.** |

Also: `samples/two_boosters.CDX1` should open. `samples/three_boosters_CRASHES_RAS_GUI.CDX1` is the known crash.
**Never write 3 Boosters.**

For each item, record the answer in the `RAS_GEOMETRY_QUESTIONS.md` table. Then act on it per the geometry-first
rule, and add a test.

### 5d. OpenRocket 26.11 (DONE 12-01/12-02 with the user's 26.11 beta install)

26.11.beta.01 is the installed OpenRocket now (jar in `C:\Program Files\OpenRocket\jar`), so no second
install is needed; steps 1-4 below are kept as the record (`OR_26.11_UPDATE.md`).

Follow `logs/or_update/OR_26.11_UPDATE.md` "Still to do":
1. The user installs 26.11.beta.01 side by side (e.g. `C:\Program Files\OpenRocket-26.11`).
2. Recompile `tools/orexport`, `orprobe` and `orfigure` against the new jar:
   `javac -cp <jar> -d tools/<tool>/build tools/<tool>/<Tool>.java`.
3. Re-run, with `OR2RAS_OR_JAR` / `OR2RAS_JAVA` pointing at 26.11:
   - pytest;
   - `or_export_compare.py`, saved as `or_export_compare_26.11.txt`, then diffed against the 24.12 file;
   - `or_export_warnings.py`.
4. Update `OR_EXPORT_ISSUES.md` with what 26.11 actually does. **Done 12-02**: section "OpenRocket 26.11" there; the one gap it showed (no motor-cluster warning) is fixed.

### 6. Smaller leftovers (lower priority)

- (a) DONE 12-03: a booster wider than the stage ahead, with no OpenRocket transition and fins at its front.
  The RAS shoulder overlapped the fins (G5). Now decision `booster-shoulder:<stage>` (user 12-03: no 'keep'):
  cut the cone from the end of the tube in front (recommended when possible), move the fins back, or a shorter
  cone. Probe numbers in `stages.py` `_booster_front_fins`.
- (b) Sweep axis for the blunt-fin drag table (#39): only if long swept blunt fins show up.
- (c) DONE (checked 12-02): `RAS_QUESTIONS` #65 holds the partial-guide probe facts and matches `tools/probes/ras_guide_partial_out.txt`.
  - Lug drag uses only the OD.
  - A zero-length lug still adds full drag; a zero-diameter lug adds nothing.
  - A rail needs both diameter and height.
  - A 0.5 in² shoe adds about 0.36 CD.

  Check whether it was already added; add it if not.
- (d) Known limit, checked 12-02: a sleeve sticking out of a booster tube IS detected (`stages.py`), left inside as
  OpenRocket does and warned (test `tests/test_convert_edge.py` 'sticks out of booster tube'); it is not modelled,
  because a Booster has one diameter and a FinCan after a Booster is a gui_rules violation (never probed). No
  fixture or OR example hits it. Model it only if a real design needs it (probe Booster -> BodyTube -> FinCan first).

---

## 7. Gotchas

- A Windows NUL device counts as a TTY. Tests that need "no terminal" must pass `input=b""`, not DEVNULL.
- `gui_rules`: don't shadow the design variable `d`. A past bug broke 346 tests that way.
- `pyproject.toml` pytest `pythonpath = [".", "tools"]`, so tests import `verify.oracles` / `verify.ras2or`. The
  probes add `tools` to `sys.path` themselves.
- Stage cuts in RAS happen only at Booster parts. A Transition or finned BodyTube after Booster k belongs to booster
  k's stage (G14b/G15b). The default is `booster-fins = tube`.
- RAS: one BoatTail, last part only. One fin set, one lug entry and one rail entry per part. Every part's fore
  diameter equals the aft diameter of the part in front.
- A BoatTail to exactly 0 is written as 0.01 in (#30). A Transition whose rear equals its fore diameter fails in RAS
  (#64), so 0.0001 in is used.
- `ModifiedBarrowman` is recommended **on** (user, `docs/PLAN_11-30.md`). Tests that compare with OpenRocket pin it
  off on purpose.

---

## 8. Session automation (optional)

Earlier sessions ran two session-only cron jobs, which die with their session. Recreate them only if the user wants.

**30-min loop** (`7,37 * * * *`), prompt:

> or2ras 30-min improvement loop (C:\Users\Senai\or2ras). First read HANDOFF_FINAL.md and PROGRESS.md Next. Top
> priority (user 11-29): simplicity - one way only (.ork in, ALWAYS ask the choices, write .CDX1 + .log), make the
> code modular and easy to review with no loss in quality, no overcomplication or scope creep. Pick ONE small item
> from HANDOFF_FINAL section 5 in order, do it, keep pytest and ruff green, rerun e2e_bases after converter changes
> (must be 0 problems), then add a Done line to PROGRESS.md. Standing rules: HANDOFF_FINAL section 2. End with a
> 3-line status.

**2-hour checkup** (`13 */2 * * *`):
1. Run CronList, and recreate the loop if it is missing.
2. Run pytest and ruff, and fix the root cause of any failure.
3. Continue section 5.
4. Add a Done line to `PROGRESS.md`.
5. End with a 3-line status.
