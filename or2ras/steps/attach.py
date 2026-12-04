"""Fins, launch lugs and rail buttons: find the body section each one sits on.

In OpenRocket these are children of a body tube. By this point the tubes have
been cut into RAS-sized pieces (_Piece), so each child has to be handed to the
piece its leading edge sits on. RAS only puts fins on tubes and boattails, and
lugs and rails on tubes, so anything else is moved to the nearest piece that
can carry it, with a log entry.
"""

from __future__ import annotations

from ..ork import FIN_TAGS, GUIDE_TAGS, Comp
from ..decisions import Choice
from .common import _d, _in, _Piece, _FinGroup


def _cut_from_parent(comp: Comp, piece: _Piece) -> bool:
    """Return whether a piece was cut from a component's parent tube.

    Matched by name and span, since the tubes of different stages often share a
    name.
    """
    parent = comp.parent
    return (parent is not None and parent.name in piece.names
            and parent.x - 1e-9 <= piece.x0 and piece.x1 <= parent.aft_x + 1e-9)


class AttachMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _attach(self, comps: list[Comp], pieces: list[_Piece]) -> None:
        """Put every fin set, launch lug and rail button on the piece it sits on.

        Args:
            comps (list[Comp]): OpenRocket body components, front to back.
            pieces (list[_Piece]): The RAS body pieces cut from them; their fins,
                lugs and rails are filled in place.
        """
        # Fin groups per piece, keyed by id() since _Piece is not hashable
        groups_by_piece: dict[int, list[_FinGroup]] = {}
        # Every component nested under a body part (the parts themselves have
        # no parent here and are skipped)
        children = (child for comp in comps for child in comp.walk() if child.parent is not None)
        for comp in children:
            if comp.tag == "tubefinset":
                self._attach_tube_fins(comp, pieces, groups_by_piece)
            elif comp.tag in FIN_TAGS:
                self._attach_fin_set(comp, pieces, groups_by_piece)
            elif comp.tag in GUIDE_TAGS:
                self._attach_guide(comp, pieces)

        # Then tidy each piece up for RAS: offer to combine unlike fin sets at
        # one station, and turn the lugs and rails into RAS pair entries
        for piece in pieces:
            piece.fins = self._combine(piece.fins)
        self._pair_guides(pieces)
        # Every fin group on the rocket; _fin_count compares sizes against it
        self._groups_cache = [group for piece in pieces for group in piece.fins]
        for piece in pieces:
            for group in piece.fins:
                if len(group.comps) > 1 and group.trap is None:
                    self.log.add("info", group.name, f"{len(group.comps)} identical fin sets at the same station "
                                                     f"merged into one set of {group.count} fins")
                self._check_spacing(group)
        self._move_extra_boattail_fins(pieces)

    def _attach_tube_fins(self, comp: Comp, pieces: list[_Piece], groups_by_piece: dict[int, list[_FinGroup]]) -> None:
        """Attach a tube fin set, converted to planar fins, to its piece."""
        group = self._tube_fins(comp)
        if group is None:
            return
        host = self._host(comp, pieces, allow_boattail=True)
        if host is None:
            self.log.add("major", comp.name, "tube fins dropped: no body tube to carry them", "drag+stability")
            return
        groups_by_piece.setdefault(id(host), []).append(group)
        host.fins.append(group)

    def _attach_fin_set(self, comp: Comp, pieces: list[_Piece], groups_by_piece: dict[int, list[_FinGroup]]) -> None:
        """Attach a fin set, merging it with an identical set on the same piece."""
        count = int(comp.num("fincount", comp.num("instancecount", 1))) or 1
        host = self._host(comp, pieces, allow_boattail=True)
        if host is None:
            self.log.add("major", comp.name, "fin set dropped: no body tube to carry it", "drag+stability")
            return
        # Two identical sets at one station (e.g. 2 + 2 rotated) become one
        # set with the combined count, since RAS takes one set per part
        groups = groups_by_piece.setdefault(id(host), [])
        same = next((g for g in groups if self._same_fins(g.lead, comp)), None)
        if same and self._on_top_of(same, comp):
            return
        if same:
            same.comps.append(comp)
            same.count += count
        else:
            groups.append(_FinGroup([comp], count, self._onto_host(comp, host)))
            host.fins.append(groups[-1])

    def _onto_host(self, comp: Comp, host: _Piece) -> float:
        """Return the root LE station of a fin set moved to a tube its LE is not on (on a nose cone, a flare,
        behind the body), asking whether to slide the fins onto that tube.

        As drawn, RAS runs it with the fins where OpenRocket has them, but the RAS GUI blocks Save in the part's
        Edit dialog (G5: the LE must lie on its part). Offtube probe 12-03: sliding them 0.8-3.9 in moves RAS's
        CP 0.3-1.0 in, so OpenRocket's position stays recommended (geometry first). Slid forward, the whole root
        goes onto the tube: with only the LE on it, the root overhangs the next part and RAS's GUI locks OK in the
        Fins dialog (G4, RAS GUI check 12-03, offtube_flare_shift).
        """
        x = comp.x
        if host.x0 - 1e-9 <= x <= host.x1 + 1e-9:
            return x
        # forward: the trailing edge on the tube's aft end (the LE alone if the root is longer than the tube)
        to = host.x0 if x < host.x0 else max(host.x0, host.x1 - comp.length)
        onto = "the leading edge" if x < to else "the whole root"
        off, way = _in(abs(to - x)), "aft" if x < to else "forward"
        where = "ahead of" if x < to else "behind"
        choices = [
            Choice("asdrawn", f"keep OpenRocket's position (leading edge {off:.2f} in {where} '{host.names[0]}')",
                   "the real fin position; RAS runs it, but the RAS GUI blocks Save in this part's Edit dialog"),
            Choice("shift", f"slide the fins {off:.2f} in {way} so {onto} is on '{host.names[0]}'",
                   f"editable in the RAS GUI; the fins' lift moves {off:.2f} in {way}, and the CP with it"),
        ]
        pick = self.ask("fin-onto-tube", comp.name, f"fins '{comp.name}' start off '{host.names[0]}'",
                        "RAS puts fins only on a body tube or boattail, with the root leading edge on that part.",
                        choices, "asdrawn")
        if pick == "asdrawn":
            return x
        self.log.add("warn", comp.name, f"fins slid {off:.2f} in {way} onto '{host.names[0]}' ({onto} on the "
                                        "tube)", impact="stability",
                     fix=f"re-run and pick 'asdrawn' at fin-onto-tube:{comp.name} to keep OpenRocket's position")
        return to

    def _on_top_of(self, group: _FinGroup, comp: Comp) -> bool:
        """Ask about an identical fin set whose every fin lies on a fin of the group (same station and angle).

        Merging it gave n + n fins evenly spaced in RAS (3 + 3 at 0 deg became 6 fins 60 deg apart), but the
        real outline has only the group's fins: the second set is most likely a duplicate in the design.
        Returns True if the set is dropped.
        """
        have = [a for c in group.comps for a in self._fin_angles(c)]
        # within 1 deg, wrapping round 360 (the _check_spacing tolerance)
        if not all(any(abs((a - b + 180.0) % 360.0 - 180.0) < 1.0 for b in have) for a in self._fin_angles(comp)):
            return False
        count = int(comp.num("fincount", comp.num("instancecount", 1))) or 1
        choices = [
            Choice("once", f"keep the fins once ({group.count} fins; '{comp.name}' dropped)",
                   "the real outline: each of its fins lies exactly on a fin of the other set, so no fin is added"),
            Choice("count", f"count both ({group.count + count} fins, evenly spaced in RAS)",
                   "OpenRocket adds the lift of both sets; RAS moves the extra fins to new angles"),
        ]
        pick = self.ask("fin-duplicate", comp.name, f"fin set '{comp.name}' lies on top of '{group.name}'",
                        "Both sets are identical, at the same station and roll angle, so their fins overlap.",
                        choices, "once")
        if pick == "once":
            self.log.add("warn", comp.name, f"dropped: identical to '{group.name}' and on top of its fins "
                                            "(same station and angle)", impact="stability")
        return pick == "once"

    def _attach_guide(self, comp: Comp, pieces: list[_Piece]) -> None:
        """Attach every instance of a launch lug or rail button to its tube."""
        host = self._host(comp, pieces, allow_boattail=False)
        if host is None:
            self.log.add("warn", comp.name, "dropped: no body tube to carry it", "drag")
            return
        # One entry per instance for now; _pair_guides halves them later
        count = int(comp.num("instancecount", 1)) or 1
        size = self._guide_size(comp)
        if size is not None:
            guides = host.lugs if comp.tag == "launchlug" else host.rails
            guides.extend([(*size, comp.name)] * count)

    def _pair_guides(self, pieces: list[_Piece]) -> None:
        """Turn the body's lugs and rails into RAS entries, one entry per pair.

        One RAS lug or rail entry is a pair, sized by one of them (manual
        pp. 17-19, RAS_QUESTIONS #2 and #8). Pairs are counted over the whole
        body, not per tube: one rail button on the upper tube and one on the
        lower tube are one RAS pair, not two (audit H6). RAS's guide drag does
        not depend on where the entry sits (RAS_QUESTIONS #15), so the pair
        stays on the tube of its first guide.
        """
        for kind, attr in (("launch lug", "lugs"), ("rail guide", "rails")):
            held = [(piece, item) for piece in pieces for item in getattr(piece, attr)]
            if not held:
                continue
            # Keep every second one: 4 buttons -> 2 RAS entries. An odd count
            # rounds up, since RAS cannot hold half a pair.
            count = len(held)
            kept = held[::2]
            for piece in pieces:
                getattr(piece, attr)[:] = [item for host, item in kept if host is piece]
            if count % 2:
                self.log.add("warn", kept[-1][1][2],
                             f"{count} {kind}(s) on this body: one RASAero entry is a pair, so RAS counts {count + 1}",
                             impact="drag")
            else:
                self.log.add("info", kept[0][1][2], f"{count} {kind}s -> {len(kept)} RAS entr"
                                                    f"{'y' if len(kept) == 1 else 'ies'} (each entry is a pair)")

    def _move_extra_boattail_fins(self, pieces: list[_Piece]) -> None:
        """Keep a BoatTail's largest fin set and move the others to the tube in front.

        A RAS BoatTail holds one fin set. A fin Location may overhang the end of
        the tube in front, so the moved sets keep their stations.
        """
        for index, piece in enumerate(pieces):
            if piece.kind != "boattail" or len(piece.fins) <= 1:
                continue
            tube_in_front = next((p for p in reversed(pieces[:index]) if p.kind == "tube"), None)
            # Largest total fin area first: that set stays on the BoatTail
            piece.fins.sort(key=lambda group: -group.count * group.planform_area())
            for group in piece.fins[1:]:
                if tube_in_front is not None:
                    tube_in_front.fins.append(group)
                else:
                    self.log.add("major", group.name, "fin set dropped: boattail can hold one", "drag+stability")
            piece.fins = piece.fins[:1]

    def _host(self, comp: Comp, pieces: list[_Piece], allow_boattail: bool) -> _Piece | None:
        """Return the piece a component's leading edge sits on, or None.

        The piece must be cut from the component's parent tube. A leading edge
        exactly on the boundary between two pieces belongs to the one behind it
        (in RAS the distance from base runs from 0 to the tube length, guide
        §3.3). Failing that, the nearest tube is used with a warning; for fins
        behind their tube over a tail cone, the user is asked.
        """
        x = comp.x
        allowed = ("tube", "boattail") if allow_boattail else ("tube",)
        # First choice: the piece of its own parent tube under the leading
        # edge. Sorting on "x is at the piece's aft end" puts the piece behind
        # a shared boundary first (False sorts before True).
        own = min((p for p in pieces if _cut_from_parent(comp, p) and p.x0 - 1e-9 <= x <= p.x1 + 1e-9),
                  key=lambda p: x >= p.x1 - 1e-9, default=None)
        if own is not None and own.kind in allowed:
            return own
        # Otherwise the nearest piece that can carry it: distance 0 if the
        # leading edge is over the piece, else the distance to its nearer end
        candidates = [p for p in pieces if p.kind in allowed]
        if not candidates:
            return None
        nearest = min(candidates, key=lambda p: 0.0 if p.x0 <= x <= p.x1 else min(abs(x - p.x0), abs(x - p.x1)))
        # Fins hanging off the back of their tube over a tail cone are a
        # special case with two fair answers, so the user is asked
        parent_tube = max((p for p in pieces if p.kind == "tube" and _cut_from_parent(comp, p)),
                          key=lambda p: p.x1, default=None)
        if nearest.kind == "boattail" and parent_tube is not None:
            return self._fins_over_tail(comp, parent_tube, nearest)
        where = comp.parent.tag if comp.parent is not None else "?"
        self.log.add("warn", comp.name, f"on a {where} in OpenRocket; RASAero only takes it on a tube, moved to "
                                         f"'{nearest.names[0]}' (same axial position)", impact="minor")
        return nearest

    def _guide_size(self, comp: Comp) -> tuple[float, float] | None:
        """Return one lug's or rail guide's size, or None if a size is zero.

        RAS needs both sizes above zero (guide §3.8; manual pp. 17-19: a rail's
        OD and its height to the screw top, a lug's OD and length).
        OpenRocket's button <height> stops at the flange and its <screwheight>
        is the screw head standing above it, so RAS gets the sum (manual p. 17:
        "rail guide height measured to the top of the retaining screw").

        Returns:
            tuple[float, float] | None: Diameter and length (lug) or height
                (rail) in inches, or None after a warning.
        """
        if comp.tag == "launchlug":
            size = (_d(comp.num("radius", 0.0) or 0.0), _in(comp.num("length", 0.0) or 0.0))
        else:
            height = (comp.num("height", 0.0) or 0.0) + (comp.num("screwheight", 0.0) or 0.0)
            size = (_in(comp.num("outerdiameter", 0.0) or 0.0), _in(height))
        if min(size) > 0:
            return size
        what = "launch lug" if comp.tag == "launchlug" else "rail guide"
        self.log.add("warn", comp.name, f"dropped: {what} {size[0]:.4f} x {size[1]:.4f} in has a zero size "
                                         "(RAS needs both > 0, guide §3.8)", impact="drag")
        return None

    def _fins_over_tail(self, comp: Comp, tube: _Piece, tail: _Piece) -> _Piece:
        """Ask where to host fins that sit behind their tube, over the tail cone.

        OpenRocket keeps their root line at the tube radius (it does not put fins
        on a transition). On the RAS tube with a negative Location that outline is
        kept exactly; on the BoatTail RAS measures the fin from the local cone
        radius (RAS_QUESTIONS #30), so the root and tip follow the cone down.
        The tube is recommended because it keeps OpenRocket's outline exactly
        (geometry first, 11-29), even though RAS's GUI then blocks saving an edit
        of the fin set (G5, logged major); the choice text says so (audit H5).
        """
        choices = [
            Choice("tube", f"on '{tube.names[0]}', overhanging aft (negative Location)",
                   "same outline as OpenRocket: root at the tube radius, over the cone; the aero is right, but RAS's "
                   "GUI will not save an edit of these fins (negative distance from base, G5)"),
            Choice("boattail", "on the BoatTail", "root on the cone surface, span from the local cone radius: "
                                                  "the tip follows the cone down, unlike OpenRocket's outline"),
        ]
        pick = self.ask("fin-host", comp.name, f"fins '{comp.name}' sit behind '{tube.names[0]}' over the tail cone",
                        "OpenRocket keeps their root at the tube radius; RASAero can keep that, or attach the root "
                        "to the cone surface.", choices, "tube")
        if pick == "boattail":
            self.log.add("warn", comp.name, "fins over the tail hosted on the BoatTail: RASAero measures them from "
                                             "the local cone radius, so the root follows the cone "
                                             "(OpenRocket: tube radius)",
                         impact="stability",
                         fix=f"re-run and pick 'tube' at fin-host:{comp.name} to keep OpenRocket's outline")
            return tail
        self.log.add("info", comp.name, f"fins kept on '{tube.names[0]}' with the root LE {_in(comp.x - tube.x1):.2f} "
                                         "in behind its end, over the tail cone: root at the tube radius as in "
                                         "OpenRocket (exact outline)")
        return tube
