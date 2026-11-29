"""Fins, launch lugs and rail buttons: find the body section each one sits on."""

from __future__ import annotations

from .. import fins as finsmod
from ..ork import FIN_TAGS, GUIDE_TAGS, Comp, fin_points
from ..decisions import Choice
from .common import _d, _in, _Piece, _FinGroup


class AttachMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _attach(self, comps: list[Comp], pieces: list[_Piece]) -> None:
        def mine(c: Comp, p: _Piece) -> bool:  # p was cut from c's parent: by name AND span (stage tubes share names)
            q = c.parent
            return q is not None and q.name in p.names and q.x - 1e-9 <= p.x0 and p.x1 <= q.aft_x + 1e-9

        def host(c: Comp, x: float, allow_boattail: bool) -> _Piece | None:
            # an LE exactly on a boundary between two pieces belongs to the one behind it (GUI: 0 <= distance from
            # base <= tube length, guide §3.3); before, Three's merged stages put every fin set one tube forward
            own = min((p for p in pieces if mine(c, p) and p.x0 - 1e-9 <= x <= p.x1 + 1e-9),
                      key=lambda p: x >= p.x1 - 1e-9, default=None)
            ok = ("tube", "boattail") if allow_boattail else ("tube",)
            if own is not None and own.kind in ok:
                return own
            tubes = [p for p in pieces if p.kind in ok]
            if not tubes:
                return None
            best = min(tubes, key=lambda p: 0.0 if p.x0 <= x <= p.x1 else min(abs(x - p.x0), abs(x - p.x1)))
            parent_tube = max((p for p in pieces if p.kind == "tube" and mine(c, p)), key=lambda p: p.x1, default=None)
            if best.kind == "boattail" and parent_tube is not None:
                return self._fins_over_tail(c, parent_tube, best)
            where = c.parent.tag if c.parent is not None else "?"
            self.log.add("warn", c.name, f"on a {where} in OpenRocket; RASAero only takes it on a tube, moved to "
                         f"'{best.names[0]}' (same axial position)", impact="minor")
            return best

        groups: dict[int, list[_FinGroup]] = {}
        for c in (a for b in comps for a in b.walk() if a.parent is not None):
            if c.tag == "tubefinset":
                g = self._tube_fins(c)
                h = host(c, c.x, True) if g is not None else None
                if g is not None and h is None:
                    self.log.add("major", c.name, "tube fins dropped: no body tube to carry them", "drag+stability")
                elif g is not None:
                    groups.setdefault(id(h), []).append(g)
                    h.fins.append(g)
                continue
            if c.tag in FIN_TAGS:
                n = int(c.num("fincount", c.num("instancecount", 1)) or 1)
                h = host(c, c.x, True)
                if h is None:
                    self.log.add("major", c.name, "fin set dropped: no body tube to carry it", "drag+stability")
                    continue
                self.wet.append((2 * n * finsmod.polygon_area_centroid(fin_points(c))[0], c.roughness))
                gl = groups.setdefault(id(h), [])
                same = next((g for g in gl if self._same_fins(g.lead, c)), None)
                if same:
                    same.comps.append(c)
                    same.count += n
                else:
                    gl.append(_FinGroup([c], n, c.x))
                    h.fins.append(gl[-1])
            elif c.tag in GUIDE_TAGS:
                h = host(c, c.x, False)
                if h is None:
                    self.log.add("warn", c.name, "dropped: no body tube to carry it", "drag")
                    continue
                n = int(c.num("instancecount", 1) or 1)
                if c.tag == "launchlug":
                    d, L = _d(c.num("radius", 0.0) or 0.0), _in(c.num("length", 0.0) or 0.0)
                    h.lugs += [(d, L, c.name)] * n
                else:
                    d, hgt = _in(c.num("outerdiameter", 0.0) or 0.0), _in(c.num("height", 0.0) or 0.0)
                    h.rails += [(d, hgt, c.name)] * n
        for h in pieces:
            h.fins = self._combine(h.fins)
            # RAS User's Manual pp. 17-19 (#2, #8): one lug / rail guide entry is a pair, given by one's dimensions
            for kind, items in (("launch lug", h.lugs), ("rail guide", h.rails)):
                if not items:
                    continue
                n = len(items)
                items[:] = items[::2]
                if n % 2:
                    self.log.add("warn", items[-1][2], f"{n} {kind}(s) on this tube: one RASAero entry is a pair, "
                                 f"so RAS counts {n + 1}", impact="drag")
                else:
                    self.log.add("info", items[0][2], f"{n} {kind}s -> {len(items)} RAS entr"
                                 f"{'y' if len(items) == 1 else 'ies'} (each entry is a pair)")
        self._groups_cache = [g for h in pieces for g in h.fins]
        for gl in [h.fins for h in pieces]:
            for g in gl:
                if len(g.comps) > 1 and g.trap is None:
                    self.log.add("info", g.name, f"{len(g.comps)} identical fin sets at the same station merged "
                                 f"into one set of {g.count} fins")
                self._check_spacing(g)
        # a boattail takes one fin set; extra ones go to the tube in front (fin Location may overhang)
        for i, p in enumerate(pieces):
            if p.kind == "boattail" and len(p.fins) > 1:
                prev = next((q for q in reversed(pieces[:i]) if q.kind == "tube"), None)
                p.fins.sort(key=lambda g: -g.count * g.planform_area())
                for g in p.fins[1:]:
                    if prev is not None:
                        prev.fins.append(g)
                    else:
                        self.log.add("major", g.name, "fin set dropped: boattail can hold one", "drag+stability")
                p.fins = p.fins[:1]

    def _fins_over_tail(self, c: Comp, tube: _Piece, tail: _Piece) -> _Piece:
        """An OpenRocket fin set on a tube, placed aft of the tube's end over the tail cone: its root line stays at
        the tube radius (OpenRocket 24.12 does not put fins on a Transition). Hosting it on the RAS tube with a
        negative Location keeps that outline exactly; on the BoatTail RAS measures the fin from the local cone
        radius (#30), so the root follows the cone and the tip drops with it (geometry-first, 11-29)."""
        pick = self.ask("fin-host", c.name, f"fins '{c.name}' sit behind '{tube.names[0]}' over the tail cone",
                        "OpenRocket keeps their root at the tube radius; RASAero can keep that, or attach the root "
                        "to the cone surface.", [
                            Choice("tube", f"on '{tube.names[0]}', overhanging aft (negative Location)",
                                   "same outline as OpenRocket: root at the tube radius, over the cone"),
                            Choice("boattail", "on the BoatTail", "root on the cone surface, span from the local "
                                   "cone radius: the tip follows the cone down, unlike OpenRocket's outline")], "tube")
        if pick == "boattail":
            self.log.add("warn", c.name, "fins over the tail hosted on the BoatTail: RASAero measures them from the "
                         "local cone radius, so the root follows the cone (OpenRocket: tube radius)", impact="stability",
                         fix=f"--choice fin-host:{c.name}=tube keeps OpenRocket's outline")
            return tail
        self.log.add("info", c.name, f"fins kept on '{tube.names[0]}' with the root LE {_in(c.x - tube.x1):.2f} in behind "
                     "its end, over the tail cone: root at the tube radius as in OpenRocket (exact outline)")
        return tube
