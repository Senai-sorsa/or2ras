# User-experience review (2026-12-01)

Asked: can users choose where the files go, turn the log off, start an "accept all recommended" mode, and what else
would help, without cluttering the UI.

| Question | Before | Now |
|---|---|---|
| Choose where files go | CLI `-o file.CDX1`; window: Save dialog | also `-o <folder>`; a missing folder fails at once, not after every question |
| Turn the log off | no | CLI `--no-log`; window: "Also write the .log" checkbox on the save page (on by default) |
| Accept all recommended | no (removed 11-29 for "always ask") | CLI `-y`; type `all` at any prompt; window: "Use recommended for the rest" button (overview and choice pages) |
| Know how to answer | prompt showed `[Enter = N]` only | one intro line (Enter / all / Ctrl-C); prompt shows `all = recommended for the rest` |
| See what was taken for you | ready page listed only answered choices | lists every choice, recommended ones marked "(recommended)"; status counts them |

Still true: every pick, recommended or not, is in the .log with its reason and alternatives.

Frustrations considered and left out (more options than they are worth): batch conversion of a folder, a config file
of saved answers, a units option on the CLI (ui2 has it), colour in the terminal.
