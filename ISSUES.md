# or2ras: open issues (list only, nothing fixed yet)

Started 2026-12-03 from the user's run of the v2 window on AIRMAIL.ork (screenshots in
`Downloads/or2ras_GUI_tool_findings/screenshots_of_or2ras_window/`).

## A. Launch conditions

1. **Pressure: station vs sea level.** RAS wants sea-level pressure.
   - **ISA atmosphere in OR:** we write `Pressure 0`, which is RAS standard. This is fine.
   - **Custom atmosphere in OR (extended ISA):** we convert `launchpressure` to a sea-level equivalent in `steps/settings.py` `_site()`.
     - The formula is `p / (1 - 6.87535e-6*alt_ft)^5.2561`.
     - **Approximate:** it uses the standard lapse rate, not the launch temperature.
     - **Unverified:** that OR's `<basepressure>` really is station pressure (at the launch altitude) and not a sea-level base. Check against the OR source before relying on it.
2. **Altitude and pressure disagree, with no warning.** On AIRMAIL's "worst" sim the site is altitude 0 ft with 27.11 inHg (screenshot 225218).
   - At 0 ft no correction happens, so RAS gets 27.11 inHg at sea level. That is a very low-pressure day.
   - Most likely the OR sim kept a station pressure from a high site while altitude stayed 0.
   - We should flag this (for example, |pressure − ISA at that altitude| > ~5 %) instead of passing it through quietly.
3. **Wind.** Only the headwind component is kept. Crosswind, turbulence and multi-level wind are warn-only.
   - The note "15.5 mph (+ = headwind)" is unclear: is it the OR value or the projected value?
4. **The "worst" sim was picked automatically.** The window never asks which OR simulation to take the launch site from; it is only mentioned in a note.

## B. Previews do not match the option being chosen (biggest UI problem)

5. **The blue highlight marks parts the option does not change.**
   - Choice 1 "Inside" highlights a 102 in BodyTube @62.83 in (224910/224917).
   - "ignore the step" highlights an 83 in BodyTube (224955).
6. **The wrong part is shown.** Choice 3 asks about the fin can's **front** face. The preview and dialog panel show the **aft** 0.2874 in Transition @164 in (225038/225045).
7. **Different options show the same dialog panel.** "Transition 0.2874 @164" appears for Choice 1 "Outside", Choice 2 "FinCan", Choice 3 and Choice 5.
8. **Previews change in unexplained ways between options.** The tube is split into several BodyTubes in one option and one long tube in the other.
9. **The thing being decided cannot be seen.**
   - The previews use a ±42–70 in grid for a 6 in rocket. The y-axis scale also jumps between pages (±42, ±56, ±70).
   - A 0.154 in step and a 0.29 in ramp are invisible.
   - The 18 in fin-can sleeve is never drawn as its own part.
10. **The option thumbnails for choices 1–2 are near-identical tiny full-rocket pictures.** Choices 3 and 5 use zoomed cutouts, which work. Use cutouts everywhere.
11. **Choice 10 (nozzle exit diameter) highlights the BoatTail** and shows the BoatTail dialog. The nozzle itself is not drawn.

## C. Too many questions, asked in a confusing order

12. **One fin can turns into 3–4 questions:**
    - inside or outside (Choice 1);
    - FinCan, 15° ramp or ignore (Choice 2);
    - front-face angle (Choice 3);
    - the aft step 6.154 → 6.000 (Choice 5).
    - Choice 2 re-asks what Choice 1 already decided.
    - Ask "fin can?" once, then show one picture of the result.
13. **"Choice N of about 10".** The total is a guess, which reads as if the tool doesn't know.
14. **The ramp-angle combobox shows the internal value "fincan"** (Choice 2). It is empty on Choice 5.
15. **Two ways to choose:** a radio list and clickable cards for the same options. The selected state looks different in each.

## D. Too much text and jargon

16. **Option and help text is written for us, not the user.** Examples:
    - "the real outline; how to write the step is asked next"
    - "RAS's FinCan Shoulder Length"
    - "RASAero takes a tube's diameter from the part in front, so a plain step does not exist there"
    - "closest outline: the real diameter everywhere except the short ramp (RAS has no flat face)"
    - "supersonic drag becomes meaningless"
17. **Save page yellow box:**
    - The jargon ("ramp adds CNa -0.10 at the step that OpenRocket does not count", "half of Ackeret theory") needs aero background to read.
    - The header says 7 items but about 5 are visible without scrolling.
18. **Notes rows are cut off** ("A differe…") until a note is clicked.
19. **Choice 10 contradicts itself.** It says "mount inside 5.843 in" but also "at most 3.6 in" with no explanation that 3.6 is the boattail aft diameter.
20. **The "RASAero II settings" panel repeats on every choice page.** It also shows "Sustainer Nozzle Exit: (not set)" even while that is the question being asked.

## E. Drawings

21. **The OR header says "max. diameter 6 in"** while the fin can is 6.154 in.
22. **The OR drawing shows internal parts** (red/dashed tanks, bulkheads). They clutter the comparison and are irrelevant to RAS.
23. **There is no visual cue linking a question to a spot on the rocket.** There is no arrow or zoom box, and the OR side does not highlight the part being asked about.

## F. Repo

24. `tests/test_rasgui_plan.py` tests the GUI runner, which is kept out of the repo (and paused). It lives only locally and in `Downloads/or2ras_GUI_tool_findings/tool/`.
