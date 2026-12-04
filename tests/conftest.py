"""Synthetic OpenRocket designs for edge cases: write only the components that matter, in metres."""

from __future__ import annotations

import inspect
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from or2ras.convert import convert_tree
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog
from or2ras.ork import parse

FIX = Path(__file__).parent / "fixtures"
# OpenRocket's own example designs (GPL, shipped in OpenRocket's jar under datafiles/examples); not redistributed in
# the public repo: point OR2RAS_EXAMPLES at a folder of them, or tests that need them are skipped
EXAMPLES = sorted(Path(os.environ.get("OR2RAS_EXAMPLES", FIX / "or_examples")).glob("*.ork"))


def pytest_collection_modifyitems(config, items):
    if EXAMPLES:
        return
    skip = pytest.mark.skip(reason="OpenRocket example .ork files not found (set OR2RAS_EXAMPLES)")
    for item in items:
        fn = getattr(item, "function", None)
        if fn is not None and ("example" in item.fixturenames or "EXAMPLES" in inspect.getsource(fn)):
            item.add_marker(skip)
IN = 0.0254


def nose(L=0.3, R=0.05, shape="ogive", p=1.0, finish="normal", children="", extra=""):
    return (f"<nosecone><name>Nose</name><finish>{finish}</finish><length>{L}</length><shape>{shape}</shape>"
            f"<shapeparameter>{p}</shapeparameter><aftradius>{R}</aftradius>{extra}"
            f"<subcomponents>{children}</subcomponents></nosecone>")


def tube(L=1.0, R=0.05, name="Body", finish="normal", children=""):
    return (f"<bodytube><name>{name}</name><finish>{finish}</finish><length>{L}</length><radius>{R}</radius>"
            f"<subcomponents>{children}</subcomponents></bodytube>")


def transition(L=0.1, R0=0.05, R1=0.04, name="Tr", extra=""):
    return (f"<transition><name>{name}</name><finish>normal</finish><length>{L}</length><shape>conical</shape>"
            f"<foreradius>{R0}</foreradius><aftradius>{R1}</aftradius>{extra}</transition>")


def trap(n=4, cr=0.2, ct=0.1, s=0.1, sw=0.05, t=0.004, name="Fins", method="bottom", off=0.0, cs="square", extra=""):
    return (f"<trapezoidfinset><name>{name}</name><finish>normal</finish>"
            f"<axialoffset method=\"{method}\">{off}</axialoffset><fincount>{n}</fincount><thickness>{t}</thickness>"
            f"<crosssection>{cs}</crosssection><rootchord>{cr}</rootchord><tipchord>{ct}</tipchord>"
            f"<sweeplength>{sw}</sweeplength><height>{s}</height>{extra}</trapezoidfinset>")


def freeform(pts, n=3, name="FF", method="bottom", off=0.0):
    p = "".join(f'<point x="{x}" y="{y}"/>' for x, y in pts)
    return (f"<freeformfinset><name>{name}</name><finish>normal</finish>"
            f"<axialoffset method=\"{method}\">{off}</axialoffset><fincount>{n}</fincount>"
            f"<thickness>0.003</thickness><crosssection>square</crosssection><finpoints>{p}</finpoints>"
            f"</freeformfinset>")


def rail(D=0.01, H=0.008, name="Rail", off=0.3, n=2):
    return (f"<railbutton><name>{name}</name><finish>normal</finish><axialoffset method=\"top\">{off}</axialoffset>"
            f"<outerdiameter>{D}</outerdiameter><innerdiameter>{D * 0.6}</innerdiameter><height>{H}</height>"
            f"<instancecount>{n}</instancecount><instanceseparation>0.3</instanceseparation></railbutton>")


def lug(R=0.004, L=0.05, name="Lug", off=0.1, n=1):
    return (f"<launchlug><name>{name}</name><finish>normal</finish><axialoffset method=\"top\">{off}</axialoffset>"
            f"<radius>{R}</radius><length>{L}</length><instancecount>{n}</instancecount></launchlug>")


def stage(body, name="Stage"):
    return f"<stage><name>{name}</name><subcomponents>{body}</subcomponents></stage>"


def doc(*stages, sim="", extra_rocket=""):
    return (f'<openrocket version="1.10" creator="OpenRocket 24.12"><rocket><name>T</name>'
            f"<referencetype>maximum</referencetype>{extra_rocket}<subcomponents>{''.join(stages)}</subcomponents>"
            f"</rocket>{sim}</openrocket>")


def conv(xml: str, choices: dict[str, str] | None = None, nozzle_in: float | None = 1.0):
    """Convert a synthetic design with recommended answers; `choices` = {decision id: key} overrides.

    nozzle_in answers the sustainer's nozzle question (None leaves it unknown). Modified Barrowman is answered
    Off unless `choices` says otherwise: the physics checks compare RAS with OpenRocket's standard Barrowman."""
    log = IssueLog(echo=False)
    rk = parse(ET.fromstring(xml), log)
    ch = dict(choices or {})
    if nozzle_in is not None:
        ch.setdefault("nozzle:sustainer", str(nozzle_in))
    ch.setdefault("modified-barrowman", "off")
    return convert_tree(rk, Resolver("recommended", ch), log, source="test.ork")


def decided(res) -> dict[str, str]:
    return {d.id: d.chosen for d in res.decisions}


def body(res):
    return [p for p in res.design.parts if p.kind != "Booster"]


def msgs(res, level=None):
    return [i.message for i in res.issues.issues if level is None or i.level == level]


@pytest.fixture(params=EXAMPLES, ids=[p.stem for p in EXAMPLES])
def example(request):
    return request.param


@pytest.fixture(scope="session")
def _tk_session():
    """One Tk for the whole run: a second Tk() in the same process under pytest's output capture sometimes cannot
    read Tcl's own library files ('couldn't read file .../auto.tcl'), which skipped the later window test."""
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as e:
        pytest.skip(f"Tk cannot start here: {e}")
    root.attributes("-alpha", 0.0)
    root.geometry("1150x900+-20000+-20000")
    yield root
    root.destroy()


@pytest.fixture
def tk_root(_tk_session):
    """The shared Tk window, emptied (widgets and key bindings) after each test."""
    yield _tk_session
    for w in _tk_session.winfo_children():
        w.destroy()
    for seq in _tk_session.bind():
        _tk_session.unbind(seq)
