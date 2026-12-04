# UI build log

**Goal (user 11-30 21:06):** a plain engineering-tool UI (OpenRocket-like, not a designed app). Open an .ork, see it
drawn the way OpenRocket draws it, then step through every choice: the original OR view plus a RAS-style preview of
each option (RAS Fins-dialog planform for fin choices, RAS rocket drawing for the rest, text only where nothing
changes on paper). Last step "Convert?" shows OR vs final RAS side by side and writes the .CDX1 + .log. All drawing
code in one folder (`or2ras/ui/`, with subfolders). Self-testable off screen. `python -m or2ras` with no file opens it.

## Rules

- Plain UI check ("PLAIN"): stock ttk widgets, default theme and font, no colours except the drawings, no icons,
  images, animations, rounded/card layouts or custom styling. Checked at UI-6, UI-9 and UI-12.
- One way only: the UI walks the same converter and Resolver as the CLI; the files it writes are the CLI's.
- Stdlib only at run time (tkinter). PIL only for tests / screenshots.
- Gates after each step: pytest, ruff F,E9, fixture hash 534e4dc0..., e2e 0 problems when the converter is touched.

## Rows

| ID | Work | Why | State |
|---|---|---|---|
| UI-1 | Research: OR source (RocketFigure, *Shapes, colours), RAS manual figures (main drawing p11/p21/p96, Fins dialog p12, Nose p10) | look like both tools | DONE 21:40 |
| UI-2 | `ui/draw/`: Scene (world prims, fit, grid) + Tk and PIL backends | one drawing, two outputs (screen, test) | DONE |
| UI-3 | `ui/orview/`: OR side view from OrkRocket (closed outlines, fin projection by cos(theta), OR colours) | "exact same as OR shows" | DONE |
| UI-4 | `ui/rasview/`: RAS rocket drawing (grid, inch labels, centre line, fins above + below, guides) and dialog views (Fins planform, nose) | RAS look for previews | DONE |
| UI-5 | `ui/app/session.py`: step resolver (stops at the first unanswered choice, re-runs with answers; Back) + per-option previews | choices without a second converter | DONE |
| UI-6 | `ui/app/wizard.py`: Tk window: Open, choice pages, Convert? page, write files. PLAIN check 1 | the UI | DONE |
| UI-7 | Launch: `python -m or2ras` with no file opens the UI; CLI unchanged otherwise; `cli.write_outputs` shared | one way | DONE |
| UI-8 | `ui/app/shot.py`: off-screen screenshots of every page (PrintWindow) for self-checking | test without the user's screen | DONE |
| UI-9 | Look at screenshots of 4+ example rockets; fix; PLAIN check 2 | | DONE |
| UI-10 | Tests: scenes, session stepping, previews, wizard pages off screen | gates | DONE |
| UI-11 | Gates: pytest, ruff, hash, e2e | don't break anything | DONE |
| UI-12 | Final screenshot pass, PLAIN check 3, PROGRESS Done line, README usage | | DONE |

## Results (newest last)

- UI-1: OR RocketFigure colours / outline approach and RAS manual figures noted; drawing rules in the module docstrings.
- UI-2..4: `ui/draw` (Scene, Tk + PIL backends), `ui/orview/side.py` (OR side view), `ui/rasview` (rocket drawing, Fins / Nose dialog views, field tables).
- UI-5: `Session` + `StepResolver`: re-runs the converter per answer, `Pending` at the first unanswered question; Back; per-option previews. Numeric nozzle questions are an Entry with the limit.
- UI-6/7: `ui/app/wizard.py`; `python -m or2ras` with no arguments opens the window; the CLI path is unchanged; `cli.write_outputs` writes the files for both.
- UI-8: `python -m or2ras.ui.app.shot ORK OUT [--all-options]` (PrintWindow, off screen, dev only).
- UI-9: all 17 examples walked off screen. Fixes: fin questions now light up their host tube (`target_parts`: fin -> tube by name + axial range, same-named tubes told apart, fin-carrying host preferred); a '#' inside a component name is not the decision counter (`decision_target`, regex `(.*\S)#(\d+)`); RAS drawing right margin 26 px so the last inch label is not cut. PLAIN check 2 passed.
- UI-10: `tests/test_ui.py`, 43 tests (drawings for every example, recommended session == CLI xml byte for byte for every example, Back, previews, numeric question, target parts, write_outputs, the real wizard off screen to save).
- UI-11: pytest 545 passed (502 + 43), ruff F,E9 clean, fixture hash 534e4dc0... unchanged, e2e problems 0.
- UI-12: final screenshots (Two stage high power rocket: overview, 5 choices, nozzle, ready, compare); PLAIN check 3 passed (stock ttk, default font, colour only in the drawings). Docs: README usage, PROGRESS Done line, WORKLOG.
- Not done: Biconvex vs NACA airfoil is not drawn (RAS's Fins dialog does not draw the section either); nozzle questions have no highlight (no part to point at).
