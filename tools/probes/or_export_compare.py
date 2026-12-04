"""OpenRocket's own RASAero export vs or2ras on every base rocket (12-01, user: "log all issues with OR's export").

For each base: run OpenRocket 24.12's exporter (tools/orexport, Java), keep its warnings/errors, read its CDX1,
convert the same .ork with or2ras (recommended answers), then put three numbers side by side at Mach 0.3:
OpenRocket's own aero (ORProbe), RAS on OpenRocket's CDX1, RAS on ours. This is a comparison to find what
OpenRocket's export loses or gets wrong without saying so; it is never used to tune or2ras.
Results are written up in OR_EXPORT_ISSUES.md. Run:
  PYTHONPATH=".;tools" .venv/Scripts/python tools/probes/or_export_compare.py [name filter...]
  ... or_export_compare.py --synthetic   (small designs that hit what OpenRocket's export does not warn about)
"""
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify
# ruff: noqa: E402
from or2ras.cdx1 import read_string
from or2ras.ork import read_xml_bytes
from probes.e2e_bases import BASES, conv
from tests.conftest import doc, nose, stage, transition, trap, tube
from verify.oracles import JAVA, OR_JAR, RasHost, build_dir, or_probe

EXPORT_DIR = build_dir("orexport")  # the build for the installed OpenRocket release
M = 0.3


def or_export(ork: str) -> tuple[str | None, str, str]:
    """OpenRocket's CDX1 text (None when it wrote nothing) and its warning / error sets as printed."""
    with tempfile.TemporaryDirectory() as t:
        out = Path(t) / "or.CDX1"
        p = subprocess.run([str(JAVA), "-cp", f"{OR_JAR}{os.pathsep}{EXPORT_DIR}", "ORExport", ork, str(out)],
                           capture_output=True, text=True, timeout=120)
        lines = {ln.split(" ", 1)[0]: ln.split(" ", 1)[1] if " " in ln else "" for ln in p.stderr.splitlines()}
        xml = out.read_text(encoding="utf-8") if out.is_file() else None
    return xml, lines.get("OREXPORT_WARNINGS", "?"), lines.get("OREXPORT_ERRORS", "?")


def shape(d) -> str:
    """Parts with what differs most often, e.g. NoseCone[Tangent Ogive] BodyTube(4f Rounded) | end 15.75 in."""
    out = []
    for p in d.parts:
        f = p.fin
        out.append(p.kind + (f"[{p.shape}]" if p.kind == "NoseCone" else "")
                   + (f"({f.count}f c{f.chord:.2f} s{f.span:.2f} {f.airfoil})" if f else ""))
    end = max((p.location + p.length for p in d.parts if p.kind != "Booster"), default=0.0)
    return " ".join(out) + f" | end {end:.2f} in"


def aero(h, xml):
    try:
        a = h.aero(xml, (M,))[0]
        return f"cd {a['cd']:.3f} cna {a['cn_alpha_0_4_per_rad']:5.2f} cp {a['cp_in']:6.2f}"
    except Exception as e:  # noqa: BLE001
        return f"RAS-ERROR {str(e)[:60]}"


def report(h, name: str, ork: str) -> None:
    oxml, warns, errs = or_export(ork)
    # OpenRocket's settings (Turbulence False, standard Barrowman, no nozzle), so the numbers differ by geometry only
    try:
        r = conv(ET.fromstring(read_xml_bytes(ork)), {"turbulence": "off", "modified-barrowman": "off",
                                                      "nozzle:sustainer": "unknown"})
    except Exception as e:  # noqa: BLE001  (a refusal is a finding too)
        r = e
    try:
        o = or_probe(ork, (M,))["aero"][0]
        orv = f"cd {o['cd']:.3f} cna {o['cna']:5.2f} cp " + ("-" if o["cp_x"] is None else f"{o['cp_x'] / 0.0254:6.2f}")
    except Exception as e:  # noqa: BLE001
        orv = f"probe failed {str(e)[:50]}"
    print(f"== {name}\n  OR warnings: {warns}\n  OR errors:   {errs}")
    print(f"  OR aero         {orv}")
    if oxml is None:
        print("  OR export  wrote no file")
    else:
        try:
            print(f"  OR export  RAS  {aero(h, oxml)}   {shape(read_string(oxml))}")
        except Exception as e:  # noqa: BLE001
            print(f"  OR export unreadable: {str(e)[:100]}")
    if isinstance(r, Exception) or not r.ok:
        print(f"  or2ras     refused: {str(r)[:120]}")
    else:
        said = [f"{i.level}: {i.message[:110]}" for i in r.issues.issues if i.level in ("warn", "major", "error")
                and i.component not in ("nozzle", "launch site")]
        print(f"  or2ras     RAS  {aero(h, r.xml)}   {shape(read_string(r.xml))}")
        for t in said:
            print(f"             {t}")
    print(flush=True)


F = trap()
# Things OpenRocket's exporter has no message for; each is the smallest design that shows one (12-01)
SYNTHETIC = {
    "fin cant 3 deg": doc(stage(nose() + tube(children=trap(extra="<cant>3.0</cant>")))),
    "fin fillets r 10 mm": doc(stage(nose() + tube(children=trap(extra="<filletradius>0.01</filletradius>")))),
    "two fin sets on one tube": doc(stage(nose() + tube(children=F + trap(n=3, name="Canards", method="top")))),
    "fins hang past the tube end": doc(stage(nose() + tube(children=trap(off=0.1)))),
    "airfoil fins": doc(stage(nose() + tube(children=trap(cs="airfoil")))),
    "delta fins (tip 0)": doc(stage(nose() + tube(children=trap(ct=0.0, sw=0.2)))),
    "nose secant ogive p 0.5": doc(stage(nose(p=0.5) + tube(children=F))),
    "nose parabolic p 0.5": doc(stage(nose(shape="parabolic", p=0.5) + tube(children=F))),
    "nose power p 0.5": doc(stage(nose(shape="power", p=0.5) + tube(children=F))),
    "nose ellipsoid": doc(stage(nose(shape="ellipsoid") + tube(children=F))),
    "nose LV-Haack p 1/3": doc(stage(nose(shape="haack", p=1 / 3) + tube(children=F))),
    "nose Von Karman p 0": doc(stage(nose(shape="haack", p=0.0) + tube(children=F))),
    "body CD override 0.9": doc(stage(nose() + tube(children=F).replace(
        "<finish>", "<overridecd>0.9</overridecd><overridesubcomponentscd>false</overridesubcomponentscd><finish>", 1))),
    "nose then transition": doc(stage(nose() + transition(L=0.1, R0=0.05, R1=0.06) + tube(R=0.06, children=F))),
    "fins on a transition": doc(stage(nose() + tube(L=0.5) + transition(
        L=0.2, R0=0.05, R1=0.07, extra=f"<subcomponents>{trap(cr=0.15, ct=0.08)}</subcomponents>"))),
    "zero-length tube": doc(stage(nose() + tube(L=0.0) + tube(children=F))),
}


if __name__ == "__main__":
    with RasHost() as h:
        if sys.argv[1:] == ["--synthetic"]:
            with tempfile.TemporaryDirectory() as t:
                for name, xml in SYNTHETIC.items():
                    ork = Path(t) / "case.ork"
                    ork.write_text(xml, encoding="utf-8")
                    report(h, name, str(ork))
        else:
            for b in BASES:
                if len(sys.argv) < 2 or any(a in b for a in sys.argv[1:]):
                    report(h, Path(b).stem, b)
