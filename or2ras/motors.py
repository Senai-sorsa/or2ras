"""RASAero's motor list (rasp.eng) and matching OpenRocket motors to it.

RAS reads rasp.eng from Documents/RASAero II (f.cs: header = name, diameter, length, delays, propellant kg,
total kg, maker; thrust rows until t > 0 with thrust 0) and names an engine "<name>  (<maker>)" (two spaces).
A CDX1 refers to an engine by that name only, so it must exist in the user's rasp.eng."""

from __future__ import annotations

import os
from pathlib import Path

# OpenRocket manufacturer (lower-case prefix) -> rasp.eng maker
MAKERS = (("aerotech", "AT"), ("cesaroni", "CTI"), ("estes", "ES"), ("apogee", "AP"), ("quest", "QU"),
          ("loki", "LR"), ("hypertek", "HT"), ("contrail", "Contrail"), ("animal motor works", "AMW"),
          ("amw", "AMW"), ("gorilla", "GM"), ("klima", "KBA"), ("ellis", "EM"), ("rattworks", "RTW"),
          ("public missiles", "PML"), ("sky ripper", "SRS"), ("roadrunner", "RR"), ("west coast hybrids", "WCH"))


def ras_maker(or_manufacturer: str) -> str | None:
    m = or_manufacturer.strip().lower()
    return next((ab for pre, ab in MAKERS if m.startswith(pre)), None)


def ras_name(name: str, maker: str) -> str:
    return f"{name}  ({maker})"


def default_path() -> Path | None:
    """Where RAS looks (Environment.SpecialFolder.Personal, which OneDrive may redirect)."""
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    for docs in (home / "Documents", home / "OneDrive" / "Documents"):
        p = docs / "RASAero II" / "rasp.eng"
        if p.is_file():
            return p
    return None


def load(path: str | Path) -> list[tuple[str, str, float]]:
    """(name, maker, total kg) of every engine, parsed the way RASAero's own reader does."""
    out: list[tuple[str, str]] = []
    lines = Path(path).read_text(encoding="latin-1").splitlines()
    i = 0
    while i < len(lines):
        t = lines[i].split()
        i += 1
        if not t or lines[i - 1].startswith(";"):
            continue
        try:
            kg = float(t[5])
        except (IndexError, ValueError):
            kg = 0.0
        out.append((t[0], t[6] if len(t) > 6 else "", kg))
        while i < len(lines):  # thrust rows end with thrust 0 at t > 0
            row = lines[i].split()
            i += 1
            try:
                if len(row) >= 2 and float(row[1]) == 0 and float(row[0]) > 0:
                    break
            except ValueError:
                break
    return out


def candidates(designation: str, maker: str | None, db: list[tuple[str, str, float]]) -> list[str]:
    """RAS engine names for an OpenRocket motor: exact name first, else the same motor with a suffix
    (I59WN -> I59WN-P) or a hybrid's '-'-part (HyperTEK 2800CC172L-L540 -> L540). Same maker only."""
    if not maker:
        return []
    mine = [n for n, mk, _ in db if mk == maker]
    d = designation.strip()
    if d in mine:
        return [ras_name(d, maker)]
    parts = [p for p in d.split("-") if p]
    hits = [n for n in mine if n.startswith(d + "-") or (len(parts) > 1 and n in parts)]
    return [ras_name(n, maker) for n in dict.fromkeys(hits)]
