# Newbie review (2026-12-04)

I walked through or2ras as someone new to the team. I started with the README, then the command line, the v2
window (screenshots of every page from `tools.uicheck.check`, on the simple rocket, Tube fin, Pods, two-stage and
AIRMAIL), the log and warnings, and the repo layout.

## Fixed in this pass

1. **The detail line sat under the wrong option.** The window shows only the chosen option's detail, but always
   under the *last* option.
   - On Turbulence, "same as OpenRocket" (said of On) appeared under Off, so the page seemed to say both were like
     OpenRocket.
   - It now moves to sit under the option it belongs to (`wizard.py`, `update_preview`).
2. **`python -m or2ras --help` was an error** ("the window takes only a .ork", exit 2). It now prints the two
   commands (window and typed) and exits 0.
3. **No "where do I start" in the README.** The README opened with the run commands and then went straight into
   exit codes and a 40-row rules table.
   - A new "Start here" section covers setup, running, testing, the screenshot checker, and which of the nine
     top-level `.md` files to read.
   - The Layout table now lists `type.py`.
4. **The installed `or2ras` script and `python -m or2ras` do different things** (the typed command line vs the
   window). This is now said in the README. I did not change the script, because someone may rely on it.

## Confusing, left as is (worth a decision)

- **Nine `.md` files at the top level.** `HANDOFF.md`, `HANDOFF_FINAL.md` and `DEMO.md` are old session briefs.
  Moving them to `docs/` would tidy the top level, but tests and code comments cite "HANDOFF 5b.2" and similar. I
  only labelled them in the README.
- **Two windows.** `python -m or2ras.ui` (v1) and `python -m or2ras` (v2) share the wizard. v1 could be retired, but
  it is still tested and documented.
- **A simple rocket still asks five questions, none of them geometry:** surface, turbulence, Modified Barrowman,
  which simulation, nozzle exit. Turbulence and Modified Barrowman have fixed recommendations and could be decided
  automatically and logged (ISSUES #56-57). That would change the conversion record, so I left it.
- **Inconsistent option thumbnails.** On the Tube fin page, one thumbnail is the RAS fin dialog and the other is
  the whole rocket.
- **Wasted space in the RAS preview.** The preview keeps a fixed aspect ratio, so a small rocket fills a band
  across the middle with a ±6 in grid above and below.
- **README depth.** The rules table is accurate, but it is written for someone who already knows RAS internals (CNa,
  Ackeret, "#32" references). A newcomer needs only the first column and the "or2ras" column.

## What was clear

- The four-step bar (Design > Choices > Review > Save), the "(recommended)" tags, and "Use recommended for the
  rest".
- The Save page's yellow and red boxes: one short line each.
- The close-up plus red "where" box on small changes (fin-can ramps, step ramps).
- `python -m or2ras.type --help` is short and complete.
