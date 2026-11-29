"""Optional oracles: run OpenRocket's and RASAero II's own aerodynamics on a design (Windows, CPU only).

- ``or_probe(ork)``: OpenRocket 24.12 itself via tools/orprobe (Java). Resolved geometry + Barrowman CP/CNa/CD.
- ``RasHost``: RASAero II's own solver, headless (RASAeroEngine.dll via tools/rashost/rasaero-host.exe).

Used by tests and by ``--compare`` to show an engineer how far apart the two programs are on the converted
design. They are different methods, so they are NOT expected to agree (closest below Mach ~0.8).
Paths can be overridden with OR2RAS_OR_JAR, OR2RAS_JAVA, OR2RAS_RAS_HOST.
"""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OR_JAR = Path(os.environ.get("OR2RAS_OR_JAR", r"C:\Program Files\OpenRocket\jar\OpenRocket-24.12.jar"))
JAVA = Path(os.environ.get("OR2RAS_JAVA", r"C:\Program Files\OpenRocket\jre\bin\java.exe"))
PROBE_DIR = ROOT / "tools" / "orprobe" / "build"
RAS_HOST = Path(os.environ.get("OR2RAS_RAS_HOST", str(ROOT / "tools" / "rashost" / "rasaero-host.exe")))
IN = 0.0254


class OracleError(RuntimeError):
    pass


def or_available() -> bool:
    return OR_JAR.is_file() and JAVA.is_file() and (PROBE_DIR / "ORProbe.class").is_file()


def ras_available() -> bool:
    return RAS_HOST.is_file()


def or_probe(ork: str | Path, machs=(0.1, 0.3, 0.5, 0.8, 0.95, 1.2, 2.0), timeout: float = 120.0) -> dict:
    """OpenRocket's own view of the design. Lengths in m; cp_x from nose tip [m]; CNa per rad."""
    if not or_available():
        raise OracleError(f"OpenRocket probe not available (jar {OR_JAR}, java {JAVA}, {PROBE_DIR})")
    cmd = [str(JAVA), "-Xmx512m", "-cp", f"{OR_JAR}{os.pathsep}{PROBE_DIR}", "ORProbe", str(Path(ork).resolve()),
           ",".join(str(m) for m in machs)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0 or not p.stdout.strip():
        raise OracleError(f"ORProbe failed ({p.returncode}): {p.stderr.strip()[-600:]}")
    return json.loads(p.stdout)


class RasHost:
    """One persistent rasaero-host.exe speaking JSON lines. Use as a context manager."""

    def __init__(self, exe: str | Path | None = None, timeout: float = 60.0):
        self.exe = Path(exe or RAS_HOST)
        if not self.exe.is_file():
            raise OracleError(f"RASAero host not found: {self.exe}")
        self.timeout = timeout
        self.p: subprocess.Popen | None = None

    def __enter__(self) -> RasHost:
        env = {**os.environ, "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1"}
        self.p = subprocess.Popen([str(self.exe)], cwd=str(self.exe.parent), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
        return self

    def __exit__(self, *exc) -> None:
        if self.p is not None:
            try:
                self.p.stdin.close()
                self.p.wait(timeout=5)
            except Exception:  # noqa: BLE001
                self.p.kill()
            self.p = None

    def aero(self, cdx1_xml: str, machs, alpha_deg: float = 0.0, config: str = "sustainer",
             nozzle_exit_in: float | None = None) -> list[dict]:
        """RAS power-off aero rows at each Mach (cp_in from nose tip [in], cn_alpha_0_4_per_rad, cd...)."""
        if self.p is None:
            raise OracleError("RasHost used outside 'with'")
        rows = []
        for m in machs:
            rid = uuid.uuid4().hex
            req = {"request_id": rid, "cdx1_xml": cdx1_xml, "alpha_deg": alpha_deg, "mach_min": float(m),
                   "mach_max": float(m), "mach_step": 0.01, "include_components": True,
                   "nozzle_exit_diameter_in": nozzle_exit_in, "config": config}
            self.p.stdin.write(json.dumps(req) + "\n")
            self.p.stdin.flush()
            line = self.p.stdout.readline()  # shortcut: no read timeout; the host answers in ~0.1 s or dies
            if not line:
                raise OracleError("RASAero host exited")
            resp = json.loads(line)
            if not resp.get("ok"):
                raise OracleError(f"RASAero: {resp.get('error') or resp}")
            rows.append(resp["rows"][0])
        return rows


def compare(ork: str | Path, cdx1_xml: str, machs=(0.1, 0.3, 0.5, 0.7, 0.8, 0.95, 1.2, 2.0),
            config: str = "sustainer") -> list[dict]:
    """OR vs RAS on the same design: CD, CNa, CP [in from tip]. Shows understanding, not a pass/fail."""
    o = or_probe(ork, machs)
    with RasHost() as h:
        r = h.aero(cdx1_xml, machs, config=config)
    out = []
    for a, b in zip(o["aero"], r):
        out.append({"mach": a["mach"], "or_cd": a["cd"], "ras_cd": b["cd"], "or_cna": a["cna"],
                    "ras_cna": b["cn_alpha_0_4_per_rad"], "or_cp_in": (a["cp_x"] or 0.0) / IN, "ras_cp_in": b["cp_in"],
                    "or_cd_friction": a["cd_friction"],
                    # RAS gives no component split inside its transonic fairing (M0.95 -> None)
                    "ras_cd_friction": None if None in (b["cd_body_frict"], b["cd_fin_frict"])
                    else b["cd_body_frict"] + b["cd_fin_frict"],
                    "or_cd_base": a["cd_base"], "ras_cd_base": b["cd_base"]})
    return out
