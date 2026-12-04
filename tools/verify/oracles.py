"""Optional oracles: run OpenRocket's and RASAero II's own aerodynamics on a design (Windows, CPU only).

- ``or_probe(ork)``: the installed OpenRocket itself (24.12 or 26.11) via tools/orprobe (Java). Resolved geometry + Barrowman CP/CNa/CD.
- ``RasHost``: RASAero II's own solver, headless (RASAeroEngine.dll via tools/rashost/rasaero-host.exe).

Used by tests and by ``--compare`` to show an engineer how far apart the two programs are on the converted
design. They are different methods, so they are NOT expected to agree (closest below Mach ~0.8).
Paths can be overridden with OR2RAS_OR_JAR, OR2RAS_JAVA, OR2RAS_RAS_HOST.

OpenRocket releases differ in the Java API the tools call (26.11 returns CoordinateIF where 24.12 returned Coordinate,
so a class compiled against one release fails to link on the other). Each tool's source compiles against either, and
``build_dir`` picks the build made for the release of OR_JAR, read from the jar's own manifest:
tools/<tool>/build for 24.12, tools/<tool>/build-<version> for any other. To build for a new release:
javac --release 17 -cp <OpenRocket jar> -d tools/<tool>/build-<version> tools/<tool>/<Tool>.java
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import tempfile
import threading
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # the or2ras folder
OR_HOME = Path(r"C:\Program Files\OpenRocket")


def _installed_jar() -> Path:
    """The OpenRocket jar the installer put in OR_HOME, whatever its version (the file is named after it)."""
    # An update renames the jar (OpenRocket-24.12.jar -> OpenRocket-26.11.jar); a fixed name would make
    # or_available() quietly False and skip every OpenRocket check
    jars = sorted((OR_HOME / "jar").glob("OpenRocket-*.jar"))
    return jars[-1] if jars else OR_HOME / "jar" / "OpenRocket.jar"


OR_JAR = Path(os.environ.get("OR2RAS_OR_JAR") or _installed_jar())
JAVA = Path(os.environ.get("OR2RAS_JAVA", r"C:\Program Files\OpenRocket\jre\bin\java.exe"))


def or_jar_version(jar: Path) -> str:
    """The OpenRocket release a jar is (its manifest's Implementation-Version, e.g. 24.12 or 26.11.beta.01)."""
    try:
        with zipfile.ZipFile(jar) as z:
            for line in z.read("META-INF/MANIFEST.MF").decode("utf-8", "replace").splitlines():
                if line.startswith("Implementation-Version:"):
                    return line.split(":", 1)[1].strip()
    except (OSError, KeyError, zipfile.BadZipFile):
        pass
    # no readable manifest: the installer names the jar after its version (OpenRocket-24.12.jar)
    return jar.stem.removeprefix("OpenRocket-").removesuffix("-windows-x64")


OR_VERSION = or_jar_version(OR_JAR)


def build_dir(tool: str) -> Path:
    """tools/<tool>'s classes compiled against OR_JAR's release (the plain build/ is the 24.12 one)."""
    return ROOT / "tools" / tool / ("build" if OR_VERSION == "24.12" else f"build-{OR_VERSION}")


PROBE_DIR = build_dir("orprobe")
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
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:  # callers catch OracleError, not this
        raise OracleError(f"ORProbe gave no answer in {timeout:.0f} s ({Path(ork).name})") from None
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
        self._lines: queue.Queue[str] | None = None
        self._err = None  # the host's stderr, kept so a crash shows its .NET trace

    def __enter__(self) -> RasHost:
        env = {**os.environ, "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1"}
        self._lines = queue.Queue()  # fresh per run, so an old exit marker is never read
        self._err = tempfile.TemporaryFile(mode="w+")
        self.p = subprocess.Popen([str(self.exe)], cwd=str(self.exe.parent), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self._err, text=True, env=env)
        # A pipe read cannot time out on Windows, so a thread reads the answers
        # and aero() waits on the queue with the timeout ('' = the host exited)
        threading.Thread(target=self._read_answers, args=(self.p.stdout,), daemon=True).start()
        return self

    def _read_answers(self, out) -> None:
        for line in out:
            self._lines.put(line)
        self._lines.put("")

    def __exit__(self, *exc) -> None:
        if self.p is not None:
            try:
                self.p.stdin.close()
                self.p.wait(timeout=5)
            except Exception:  # noqa: BLE001
                self.p.kill()
            self.p = None
        if self._err is not None:
            self._err.close()
            self._err = None

    def _stderr_tail(self) -> str:
        """The last lines the host wrote to stderr, for an error message."""
        self._err.flush()
        self._err.seek(0)
        tail = self._err.read()[-1500:].strip()
        return f"; stderr: {tail}" if tail else ""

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
            try:
                line = self._lines.get(timeout=self.timeout)  # the host answers in ~0.1 s
            except queue.Empty:
                self.p.kill()
                raise OracleError(f"RASAero host gave no answer in {self.timeout:.0f} s{self._stderr_tail()}") from None
            if not line:
                self.p.wait(timeout=5)
                raise OracleError(f"RASAero host exited{self._stderr_tail()}")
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
                    "ras_cna": b["cn_alpha_0_4_per_rad"], "ras_cp_in": b["cp_in"],
                    # OpenRocket gives no CP when nothing lifts: keep None, 0 in would read as a CP at the tip
                    "or_cp_in": None if a["cp_x"] is None else a["cp_x"] / IN,
                    "or_cd_friction": a["cd_friction"],
                    # RAS gives no component split inside its transonic fairing (M0.95 -> None)
                    "ras_cd_friction": None if None in (b["cd_body_frict"], b["cd_fin_frict"])
                    else b["cd_body_frict"] + b["cd_fin_frict"],
                    "or_cd_base": a["cd_base"], "ras_cd_base": b["cd_base"]})
    return out
