import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "gui_log_check", Path(__file__).resolve().parents[1] / "tools" / "probes" / "gui_log_check.py")
glc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(glc)


def test_gui_log_check_flags_blocked_dialogs_per_file():
    # the 12-02 team log shape: a blocked Save was summed up as 'every part saved' by eye
    log = """22:47:15 FILE Lumina.CDX1
22:49:14   part 2 95.4 in Body Tube save True closed True fins [['Open', True], ['Cancel', True], ['OK', False]]
22:50:05   part 3 13.434 in Body Tube save False closed False fins [['Open', True], ['Cancel', True], ['OK', True]]
22:51:12 FILE fins_2.CDX1
15:16:03   POPUP open RASAero II  ['Fin Count not handled!']
22:52:00 FILE ok.CDX1
22:52:36   part 1 170.69 in Body Tube save True closed True fins None""".splitlines()
    got = glc.problems(log)
    assert [f for f, _ in got] == ["Lumina.CDX1", "fins_2.CDX1"]
    assert "part 3" in got[0][1]


def test_greyed_fins_ok_is_flagged_only_on_finned_parts():
    # finless tubes always show Fins OK greyed; on a finned part it is a lock (12-02 Nimitz part 5)
    log = """22:40:00 FILE Nimitz.CDX1
  part 4 0.25 in Transition save True closed True fins [['Open', True], ['Cancel', True], ['OK', False]]
  part 5 2.625 in Body Tube save True closed True fins [['Open', True], ['Cancel', True], ['OK', False]]
22:43:00 FILE other.CDX1
  part 5 2.0 in Body Tube save True closed True fins [['Open', True], ['Cancel', True], ['OK', False]]""".splitlines()
    assert glc.problems(log) == []
    got = glc.problems(log, {"Nimitz.CDX1": {5, 7}})
    assert [(f, "part 5" in line) for f, line in got] == [("Nimitz.CDX1", True)]


def test_file_names_with_spaces_are_kept_whole():
    log = """15:48:55 FILE A simple model rocket.CDX1
  part 2 9 in Body Tube save True closed True fins [['Open', True], ['Cancel', True], ['OK', False]]""".splitlines()
    got = glc.problems(log, {"A simple model rocket.CDX1": {2}})
    assert [f for f, _ in got] == ["A simple model rocket.CDX1"]


def test_open_errors_and_hangs_are_flagged():
    log = """15:49:10 FILE Base drag hack (short-wide).CDX1
  ERROR RuntimeError: STEP open-dialog: no Open dialog after File > Open
15:50:00 FILE b.CDX1
  RAS NOT ANSWERING before part 3""".splitlines()
    assert [f for f, _ in glc.problems(log, {})] == ["Base drag hack (short-wide).CDX1", "b.CDX1"]
