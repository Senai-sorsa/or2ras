"""Every OpenRocket example converts to a CDX1 that obeys the probed RASAero rules."""

import pytest

from or2ras.cdx1 import FIN_COUNTS, NOSE_SHAPES, read_string, write_string
from or2ras.convert import convert_file
from or2ras.gui_rules import gui_violations

from .conftest import EXAMPLES


def _check_rules(res):
    d = res.design
    parts = d.parts
    assert parts[0].kind == "NoseCone" and parts[0].shape in NOSE_SHAPES
    assert sum(p.kind == "NoseCone" for p in parts) == 1
    kinds = [p.kind for p in parts]
    first_b = kinds.index("Booster") if "Booster" in kinds else len(kinds)
    tail = kinds[first_b:]
    if tail and tail[-1] == "BoatTail":  # probed: a BoatTail after the last Booster is its tail
        tail = tail[:-1]
    assert all(k == "Booster" for k in tail), kinds  # boosters close the stack
    assert len(d.boosters) <= 2
    assert res.config == ("stack" if d.boosters else "sustainer")
    for p in parts:
        assert p.length > 0 and p.diameter > 0, p
        if p.kind in ("Transition", "BoatTail"):
            assert p.rear_diameter > 0
        if p.kind == "FinCan":
            assert p.shoulder_length >= 1.0 - 1e-6  # RAS rejects shorter shoulders
        if p.fin is not None:
            f = p.fin
            assert p.kind in ("BodyTube", "FinCan", "Booster", "BoatTail"), p.kind  # never on nose/transition
            assert f.count in FIN_COUNTS
            assert f.chord > 0 and f.span > 0 and f.tip_chord >= 0 and f.thickness > 0
            # root LE measured forward from the part's aft end: the LE lies on the part (the chord may overhang
            # aft, as in OpenRocket's own designs)
            assert 0 < f.location <= p.length + 1e-3, (p.source, f.location, f.chord, p.length)
    for b in d.boosters:
        assert b.fin is not None  # a finless booster divides by zero in RAS
    for a, b in zip(parts, parts[1:]):  # no unannounced diameter steps (RAS ignores them)
        if b.kind in ("BodyTube", "FinCan") and a.kind != "Booster":
            assert abs(a.aft_diameter - b.diameter) < 2e-3 or b.kind == "FinCan", (a.source, b.source)


@pytest.mark.parametrize("path", EXAMPLES, ids=[p.stem for p in EXAMPLES])
def test_example_converts(path):
    res = convert_file(path)
    assert res.ok, [i.line() for i in res.issues.issues if i.level == "error"]
    _check_rules(res)
    back = read_string(res.xml)
    assert [p.kind for p in back.parts] == [p.kind for p in res.design.parts]
    # the file is a fixed point: reading it back and writing again gives the same bytes (nothing lost or
    # re-rounded), and what RAS will read still passes the GUI rules
    assert write_string(back) == res.xml
    assert gui_violations(back) == []
    assert all(d.chosen == d.recommended for d in res.decisions)  # default mode takes the recommendation
    assert len({d.id for d in res.decisions}) == len(res.decisions)


def test_examples_present():
    assert len(EXAMPLES) >= 15


def _ex(word):
    hit = next((p for p in EXAMPLES if word.lower() in p.stem.lower()), None)
    if hit is None:
        pytest.skip(f"OpenRocket example '{word}' not found (set OR2RAS_EXAMPLES)")
    return hit


def test_three_stage_keeps_two_boosters():
    res = convert_file(_ex("three"))
    assert len(res.design.boosters) == 2 and res.config == "stack"


def test_pods_are_reported_dropped():
    res = convert_file(_ex("pods"))
    assert any("pod" in i.message.lower() or "parallel" in i.message.lower()
               for i in res.issues.issues if i.level == "major")


def test_tube_fins_reported():
    tubes = [p for p in EXAMPLES if "tube fin" in p.stem.lower()]
    if not tubes:
        pytest.skip("no tube-fin example")
    res = convert_file(tubes[0])
    assert any("tube fins" in i.message for i in res.issues.issues)


def test_missing_nozzle_warns():
    res = convert_file(EXAMPLES[0])
    assert any("nozzle" in i.message.lower() for i in res.issues.issues)
