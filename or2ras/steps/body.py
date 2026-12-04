"""Body sections: tubes, transitions, boattails; tubes are cut so each RAS part holds one fin set/lug/rail.

The work happens in three passes:

1. _pieces turns the OpenRocket body components into _Pieces (tube,
   transition or boattail), splitting curved tapers into cones on the way;
2. _attach (attach.py) hands every fin set, lug and rail to its piece;
3. _emit writes each piece as RAS parts, modelling any diameter step that
   RAS cannot show directly (steps up go to fincan.py).

RAS rules this module works around:

- every part's fore diameter is the aft diameter of the part in front;
- transitions and boattails are plain cones (no curved shapes);
- one fin set, one lug entry and one rail entry per part, so a tube with
  more is cut into several BodyTubes;
- only one BoatTail, and it must be the last part.

RAS User's Manual: body tube + fins + guide inputs p.11, Transition p.22, BoatTail p.26 ("added to the bottom of
the rocket": one, at the end; the GUI enforces it, RAS_QUESTIONS #50)."""

from __future__ import annotations

import math

from .. import fins as finsmod
from .. import nose as nosemod
from ..cdx1 import MIN_TAIL_D_IN, RasPart
from ..decisions import Choice
from ..ork import FIN_TAGS, Comp
from .common import IN, STEP_RAMP_DEG, TOL_IN, ConversionError, _d, _in, _Piece, _place, _ramp_clear_of_fins


def _guided(p: RasPart) -> bool:
    """Return whether a RAS part already carries a launch guide (lug, rail or shoe)."""
    return bool(p.lug_diameter or p.rail_diameter or p.shoe_area)


def _merge_under_tubes(parts: list[RasPart]) -> None:
    """Fold the tube under a FinCan into an equal-diameter finless tube right in front of it: the same outline as
    one tube, and the can's length + shoulder then fits inside it (guide §6.7: no negative exposed tube). Probed
    11-29: headless CD / CNa / CP identical merged or split. Kept split when both carry a launch guide (one guide
    entry per part, guide §3.8)."""
    # Walk backwards so popping a part never shifts the ones still to check
    for i in range(len(parts) - 1, 1, -1):
        can, under, prev = parts[i], parts[i - 1], parts[i - 2]
        # Merge only a plain tube of the same diameter right in front of the
        # tube under the can, and never two launch guides into one part
        if (
            can.kind == "FinCan"
            and under.source.endswith("(tube under FinCan)")
            and prev.kind == "BodyTube"
            and prev.fin is None
            and abs(prev.diameter - under.diameter) < TOL_IN
            and not (_guided(prev) and _guided(under))
        ):
            prev.length += under.length
            # At most one of the two has a guide; make sure it survives
            if not _guided(prev):
                prev.lug_diameter, prev.lug_length = under.lug_diameter, under.lug_length
                prev.rail_diameter, prev.rail_height = under.rail_diameter, under.rail_height
            prev.source += f" + {under.source}"
            parts.pop(i - 1)



def _merge_overhung_tubes(parts: list[RasPart]) -> None:
    """Fold equal-diameter finless tubes into the finned tube ahead of them while its fin root overhangs onto them:
    the same outline, and the whole root is then on its part. 12-03: Nimitz part 5 (5 in root on a 2.625 in tube)
    saves, but RAS's GUI locks OK in its Fins dialog; every GUI-logged root overhang locks it, a tip past the end
    does not. Headless RAS CD / CNa / CP identical merged or split (offtube/nimitz/merge_aero.log)."""
    for i in range(len(parts) - 2, -1, -1):
        tube = parts[i]
        while i + 1 < len(parts) and tube.kind == "BodyTube" and tube.fin is not None:
            nxt = parts[i + 1]
            if not (
                tube.fin.chord - tube.fin.location > TOL_IN
                and nxt.kind == "BodyTube"
                and nxt.fin is None
                and abs(nxt.diameter - tube.diameter) < TOL_IN
                and not nxt.source.endswith("(tube under FinCan)")
                and not (_guided(tube) and _guided(nxt))
            ):
                break
            tube.length += nxt.length
            tube.fin.location += nxt.length
            if not _guided(tube):
                tube.lug_diameter, tube.lug_length = nxt.lug_diameter, nxt.lug_length
                tube.rail_diameter, tube.rail_height = nxt.rail_diameter, nxt.rail_height
            tube.source += f" + {nxt.source}"
            parts.pop(i + 1)

# Inner parts that can stick out of their tube in an OpenRocket design (outer radius set by hand)
SLEEVE_TAGS = ("tubecoupler", "innertube", "centeringring", "bulkhead", "engineblock")


def _cut_sleeve(pieces: list[_Piece], tube: Comp, part: Comp, outer_d: float) -> list[_Piece]:
    """Cut the pieces of tube so part's span (clipped to the tube) becomes a piece of diameter outer_d.

    The cut pieces keep the tube's name first, so fins and guides still find their parent tube (_cut_from_parent);
    the sleeve's own name is added to the wider piece for the questions and the log."""
    out = []
    for pc in pieces:
        s0, s1 = max(pc.x0, part.x), min(pc.x1, part.aft_x)
        if pc.kind != "tube" or tube.name not in pc.names or s1 - s0 <= 1e-9:
            out.append(pc)
            continue
        for x0, x1, d, names in ((pc.x0, s0, pc.fore_d, pc.names), (s0, s1, outer_d, pc.names + [part.name]),
                                 (s1, pc.x1, pc.fore_d, pc.names)):
            if x1 - x0 > 1e-9:
                out.append(_Piece("tube", x0, x1, d, d, list(names)))
    return out


class BodyMixin:
    """Part of the converter in or2ras/convert.py (uses self.ask, self.log, self.rk)."""

    def _body(self, comps: list[Comp]) -> tuple[list[RasPart], float]:
        """Convert the top stage's body, nose first, into placed RAS parts.

        Args:
            comps (list[Comp]): The stage's body components, front to back.

        Returns:
            tuple[list[RasPart], float]: The RAS parts and the aft diameter of
                the last one, in inches.

        Raises:
            ConversionError: If the stage does not start with a nose cone
                pointing forward.
        """
        # RAS always starts a rocket with its NoseCone, so a flipped nose (an
        # OpenRocket tail cone) or a body with no nose cannot be written
        if comps and comps[0].tag == "nosecone" and comps[0].el.findtext("isflipped", "").strip() == "true":
            raise ConversionError(  # OpenRocket's export says the same (RASAeroExport.warning1)
                f"'{comps[0].name}' is flipped (a tail cone); RASAero needs a nose cone pointing forward "
                "as the first part of the top stage: un-flip it in OpenRocket"
            )
        if not comps or comps[0].tag != "nosecone":
            raise ConversionError("RASAero needs a nose cone as the first part of the top stage")
        nose_c = comps[0]
        nose, cur_d = self._nose(nose_c)
        parts = [nose]
        # The nose's wetted area and roughness, for the RAS surface roughness
        # (settings.effective_ks). It uses OpenRocket's own shape, not the RAS
        # one, since the real surface is what is rough.
        nose_wet = nosemod.wet_area(*self._nose_or_shape(nose_c), nose_c.length, nose_c.aft_r)
        self.wet.append((nose_wet, nose_c.roughness))
        # Cut the body into pieces, then hand each fin set and guide to one
        pieces = self._sleeves(comps[1:], self._pieces(comps[1:]))
        self._attach(comps, pieces)
        self._fins_onto_cans(pieces)
        # The largest diameter is the reference diameter; the step notes use it
        self.dref = max([cur_d] + [max(pc.fore_d, pc.aft_d) for pc in pieces])  # this body's; for the step note
        # cur_d is the aft diameter of the last part written, which RAS uses as
        # the fore diameter of the next one
        for i, pc in enumerate(pieces):
            # "last": no fins behind this piece, so it may become the FinCan (RAS: the can holds the last fin set).
            # Unfinned parts may follow the can: RAS starts them at the can's OD and a step-down ramp behind it
            # comes back down correctly (RAS_QUESTIONS #43, #44). Was "only a boattail follows" until 11-30, which
            # missed a can ending short of the tail (AIRMAIL).
            self.ahead = parts[-1]
            new, cur_d = self._emit(pc, cur_d, last=not any(q.fins for q in pieces[i + 1:]))
            parts += new
        # Tidy up, then give every part its position along the rocket
        _merge_under_tubes(parts)
        _merge_overhung_tubes(parts)
        self._hold_fincan_shoulders(parts)
        _place(parts)
        return parts, cur_d

    def _sleeves(self, comps: list[Comp], pieces: list[_Piece]) -> list[_Piece]:
        """Ask about inner parts (couplers, inner tubes, rings) that stick out of their body tube.

        OpenRocket counts every inner part as inside the rocket: it draws it but gives it no drag or lift, even when
        its outer diameter is bigger than the tube's. A fin-can sleeve modelled as a tube coupler (AIRMAIL, user
        11-30) is then invisible to the aerodynamics. When the engineer says it is on the outside, the tube piece is
        cut so the sleeve's span becomes a wider piece; _emit then asks how to write that step (FinCan / ramp /
        ignore), as for a wider body tube.

        Returns:
            list[_Piece]: The pieces, with the outside sleeves cut in.
        """
        for tube in comps:
            if tube.tag != "bodytube":
                continue
            for part in tube.walk():
                if part is tube or part.tag not in SLEEVE_TAGS:
                    continue
                # 'auto' (None here) means it fits inside the tube, so it cannot stick out
                outer_d = _d(part.num("outerradius") or 0.0)
                tube_d = _d(tube.aft_r)
                if outer_d <= tube_d + TOL_IN or part.length <= 1e-9:
                    continue
                # A coupler / inner tube sticking out is usually a real sleeve (fin can, band); a ring or bulkhead
                # sticking out is usually a radius typed by hand. Either way the engineer decides.
                tube_like = part.tag in ("tubecoupler", "innertube")
                pick = self.ask(
                    "sleeve",
                    part.name,
                    f"'{part.name}' sticks out of '{tube.name}' ({outer_d:.3f} in over a {tube_d:.3f} in tube)",
                    "OpenRocket treats it as an inside part: drawn, but with no drag or lift. If it is really on "
                    "the outside (a fin can or a band), RASAero needs it as part of the body.",
                    [
                        Choice("outside",
                               f"Outside: part of the body ({outer_d:.3f} in, {_in(part.length):.2f} in long)",
                               "the real outline; how to write the step is asked next"),
                        Choice("inside", f"Inside, as OpenRocket treats it (tube stays {tube_d:.3f} in)",
                               "matches OpenRocket's numbers"),
                    ],
                    "outside" if tube_like else "inside",
                )
                if pick == "inside":
                    self.log.add("warn", part.name, f"sticks out of '{tube.name}' ({outer_d:.3f} in over "
                                 f"{tube_d:.3f} in) but left out, as OpenRocket does", impact="drag+stability")
                    continue
                pieces = _cut_sleeve(pieces, tube, part, outer_d)
        return pieces

    def _fins_onto_cans(self, pieces: list[_Piece]) -> None:
        """Ask about a fin root that starts just ahead of a wider part and mostly lies over it.

        user 12-03: a can that covers most of the root but starts a little behind the leading edge (SolPostSET1:
        the sleeve starts 2 in behind it, 88 % of the root) put the fins on the narrow tube in front, so no FinCan
        was offered and the fins overhung a step ramp (locked Edit dialog in RAS). Widening the can forward to the
        leading edge puts the fins on it; _emit then asks how to write the step (FinCan / ramp / ignore) as usual.
        """
        for piece, nxt in zip(pieces, pieces[1:]):
            wider = nxt.kind == "tube" and piece.kind == "tube" and nxt.fore_d > piece.aft_d + TOL_IN
            if not wider or nxt.fins or len(piece.fins) != 1:
                continue
            group = piece.fins[0]
            le, te = group.root_span()
            over = min(te, nxt.x1) - max(le, nxt.x0)
            # "mostly": at least half the root over the wider part, and some tube left in front of the fins
            if te <= le or over < 0.5 * (te - le) or le - piece.x0 <= 1e-4 or le >= nxt.x0:
                continue
            gap = _in(nxt.x0 - le)
            name = nxt.names[-1]
            pick = self.ask(
                "can-overlap",
                group.name,
                f"'{group.name}': {over / (te - le):.0%} of the fin root is on the wider '{name}' "
                f"({nxt.fore_d:.3f} in), which starts {gap:.2f} in behind the leading edge",
                "RASAero puts a fin set on one part. On the narrow tube in front, the fins overhang the wider part, "
                "so no FinCan can hold them; on the wider part, it must reach the leading edge.",
                [
                    Choice("extend",
                           f"Widen '{name}' {gap:.2f} in forward to the fins' leading edge (FinCan / ramp asked next)",
                           f"the fins sit on the wider part, as the design means; {gap:.2f} in of body is "
                           f"{nxt.fore_d - piece.aft_d:.3f} in wider than drawn"),
                    Choice("asdrawn",
                           f"As drawn: fins on the {piece.aft_d:.3f} in tube, overhanging the wider part",
                           "the outline as drawn; RAS takes the overhang's body diameter from the narrow tube, and a "
                           "step ramp under the fins locks their Edit dialog in the RAS GUI"),
                ],
                "extend",
            )
            if pick != "extend":
                continue
            piece.x1 = nxt.x0 = le
            nxt.fins.append(piece.fins.pop())
            self.log.add("warn", name, f"widened {gap:.2f} in forward to the leading edge of '{group.name}' "
                         f"({piece.aft_d:.3f} -> {nxt.fore_d:.3f} in), so the fins sit on it", impact="drag")

    def _pieces(self, comps: list[Comp]) -> list[_Piece]:
        """Turn the body components behind the nose into tube / taper pieces.

        Each piece keeps its OpenRocket span (x0..x1, metres) and its fore and
        aft diameters (inches). A curved taper becomes one or several conical
        pieces (see _taper). The last piece becomes a boattail if it narrows,
        since RAS only allows a BoatTail at the very end.
        """
        out: list[_Piece] = []
        for i, c in enumerate(comps):
            # A zero-length part has no surface; a zero-length transition is
            # just a diameter step, which _emit handles on the next piece
            if c.length <= 1e-9:
                if c.tag != "bodytube" and abs(c.fore_r - c.aft_r) > 1e-6:
                    self.log.add("info", c.name, "zero-length transition = a plain step; handled as a step")
                continue
            fd, ad = _d(c.fore_r), _d(c.aft_r)
            self.wet.append((self._lateral_area(c), c.roughness))
            # A transition with equal ends is a tube in all but name
            if c.tag == "bodytube" or abs(fd - ad) < TOL_IN:
                out.append(_Piece("tube", c.x, c.aft_x, ad, ad, [c.name]))
                continue
            # last: only zero-length parts follow, which leave no surface (audit M7)
            last = all(q.length <= 1e-9 for q in comps[i + 1:])
            if self._is_base_drag_hack(c) and 0 < i and last:
                # geometry-first audit 11-29: a cone hanging from the base by its tip is not a buildable shape, so the
                # closest outline of the real rocket ends at the base; keeping it adds a neck + flare RAS body.
                # Dropping is recommended for that reason. Only the last component can be one.
                pick = self.ask(
                    "cd-override",
                    c.name,
                    f"'{c.name}': OpenRocket 'base drag hack' cone",
                    # RASAero takes every part's fore diameter from the part in front, so a part
                    # cannot hang from a point; "keep" needs a neck down to the tip first.
                    f"A cone hanging behind the base by its {_d(c.fore_r):.3f} in tip: an OpenRocket "
                    "drag trick, not part of the airframe.",
                    [Choice("drop", "Drop it: the rocket ends at its base", "the real airframe's outline"),
                     Choice("keep", f"Keep it ({_in(c.length):.2f} in long, {_d(c.aft_r):.3f} in aft)",
                            "adds a neck and cone that are not on the rocket")],
                    "drop",
                )
                if pick == "drop":
                    self.log.add("info", c.name, "base-drag-hack cone dropped: not airframe geometry (a cone hanging "
                                                 "from the base by its tip)")
                    # Not on the rocket, so not part of its wetted area either
                    self.wet.pop()
                    continue
                self.log.add("warn", c.name, "base-drag-hack cone kept: RAS gets a neck + flare body that is not on "
                                             "the rocket (an OpenRocket modelling device, not geometry)",
                             impact="drag+stability")
            # A real taper. OpenRocket "clips" a curved transition by default
            # (the curve is cut off at the smaller end rather than scaled), and
            # the cone stations must follow the same curve.
            clipped = c.tag != "nosecone" and c.text("shapeclipped", "true").lower() != "false"
            # Diameters at equally spaced stations; one conical piece per gap
            ds = self._taper(c, fd, ad, clipped)
            xs = [c.x + c.length * j / (len(ds) - 1) for j in range(len(ds))]
            out += [_Piece("transition", a, b, d0, d1, [c.name]) for a, b, d0, d1 in zip(xs, xs[1:], ds, ds[1:])]
        # RAS allows one BoatTail, at the very end: only a narrowing last
        # piece qualifies. A narrowing taper anywhere else stays a Transition.
        if out and out[-1].kind == "transition" and out[-1].aft_d < out[-1].fore_d:
            out[-1].kind = "boattail"
        return out

    def _taper(self, c: Comp, fd: float, ad: float, clipped: bool) -> list[float]:
        """Diameters [in] at equally spaced stations along a taper: [fd, ad] for one cone. RAS transitions and
        boattails are cones only (#27), so a curved OpenRocket taper is asked: one cone with the same ends, or
        chained cones whose joints sit on OpenRocket's curve (geometrically closer; recommended, 11-29)."""
        shape = (c.text("shape") or "conical").lower()
        # A cone is already what RAS draws, so it maps exactly
        if shape == "conical":
            return [fd, ad]
        # OpenRocket's defaults when the file leaves the parameter out (the
        # same as for nose cones): ogive 1, power / parabolic 0.5, else 0
        p = c.num("shapeparameter", 1.0 if shape == "ogive" else 0.5 if shape in ("power", "parabolic") else 0.0)
        label = f"flipped {shape} nose cone" if c.tag == "nosecone" else shape
        # Length in inches, like the diameters
        L = c.length / IN
        try:
            # v: the true curved volume (for the CP note in _shape_notes);
            # nodes / gap: radii of the chained cones' joints and their max
            # radius gap; gap1: the max radius gap of a single cone
            v = nosemod.transition_volume(shape, p, L, fd / 2, ad / 2, clipped)
            nodes, gap = nosemod.cone_chain(shape, p, L, fd / 2, ad / 2, clipped)
            gap1 = nosemod.chain_gap_single(shape, p, L, fd / 2, ad / 2, clipped)
        except ValueError:
            # A shape the profile code does not know: fall back to one cone
            # with the same ends, and note no volume change
            self.shape_dv.append((c.name, label, "conical", 0.0, ""))
            return [fd, ad]
        hosts_fins = any(a.tag in FIN_TAGS or a.tag == "tubefinset" for a in c.walk() if a is not c)
        # k cones; the end diameters are kept exactly and the inner joints are
        # taken from the curve (radii -> diameters)
        k = len(nodes) - 1
        ds = [fd] + [2 * r for r in nodes[1:-1]] + [ad]
        pick = "cone"
        if hosts_fins:  # a RAS BoatTail carries the fins as one part; chaining would split them off it
            self.log.add("info", c.name, f"{label} taper carries fins: kept as one cone (a RAS fin set sits on one "
                                         "part)")
        else:
            # The chain is recommended because its outline is closer to the
            # real curve (geometry first); one cone keeps the part count down
            pick = self.ask(
                "taper-shape",
                c.name,
                f"'{c.name}': {label} taper ({fd:.3f} -> {ad:.3f} in)",
                "RASAero transitions and boattails are cones only; a curve becomes one cone or a chain of "
                "cones, each starting at the end diameter of the one in front.",
                [Choice(f"cones{k}", f"{k} chained cones with their joints on OpenRocket's curve",
                        f"closest outline: max radius gap {100 * gap:.1f}% of R; {k} RAS parts"),
                 Choice("cone", "one cone with the same ends and length",
                        f"max radius gap {100 * gap1:.1f}% of R; one RAS part")],
                f"cones{k}",
            )
        chain = pick != "cone"
        if not chain:
            ds = [fd, ad]
        # Volume of the written cones (frustum: pi h / 12 (d0^2 + d0 d1 + d1^2))
        # against the real curve's; _shape_notes turns the difference into a CP
        # shift. The fix hint is only offered when the closer chain was not used.
        h = L / (len(ds) - 1)
        frusta = sum(math.pi * h / 12 * (d0 * d0 + d0 * d1 + d1 * d1) for d0, d1 in zip(ds, ds[1:]))
        what = f"{k} chained cones" if chain else "conical"
        fix = "" if chain or hosts_fins else f"re-run and pick 'cones{k}' at taper-shape:{c.name}"
        self.shape_dv.append((c.name, label, what, frusta - v, fix))
        return ds

    def _shape_notes(self, parts: list[RasPart]) -> None:
        """Probed 11-28 (#27): RAS transitions and boattails are cones only (no shape input). OpenRocket's CP for a
        curved taper is the slender-body one, so the written outline moves the rocket CP by -2 dV / (Aref CNa),
        dV = V_RAS - V_OR (matches OpenRocket within 0.01 in for every shape). Info only: it does not pick the
        geometry (geometry-first rule)."""
        if not self.shape_dv:
            return
        # aft too: a flare at the tail is the widest point (audit M6)
        dref = max(max(p.diameter, p.aft_diameter) for p in parts)
        aref = math.pi * dref * dref / 4
        cna = self._cna_estimate(parts, dref)
        for name, shape, what, dv, fix in self.shape_dv:
            # Positive d: RAS's CP is aft of OpenRocket's
            d = -2 * dv / (aref * cna) if cna > 0 else 0.0
            where = (f"{abs(d):.2f} in ({abs(d) / dref:.2f} cal) {'aft' if d > 0 else 'forward'}"
                     if abs(d) >= 0.005 else "less than 0.01 in")
            # A tenth of a calibre or more is worth a warning; less is a note
            self.log.add(
                "warn" if abs(d) >= 0.1 * dref else "info",
                name,
                f"{shape} taper -> {what} (RASAero transitions and boattails are cones only): "
                f"volume {-dv:+.2f} in^3 vs OpenRocket's curve moves the subsonic CP about {where} "
                f"(rocket CNa est. {cna:.1f}/rad); ends and length are kept",
                impact="stability",
                fix=fix,
            )

    @staticmethod
    def _cna_estimate(parts: list[RasPart], dref: float) -> float:
        """Slender-body nose and tapers plus Barrowman fins (RAS count factor), per the max-diameter Aref."""
        cna = 0.0
        for p in parts:
            # Slender-body theory: a body's CNa is 2 x its change in area over
            # the reference area. A nose grows from 0; a taper's can be negative.
            if p.kind == "NoseCone":
                cna += 2 * (p.diameter / dref) ** 2
            elif p.kind in ("Transition", "BoatTail"):
                cna += 2 * (p.rear_diameter**2 - p.diameter**2) / dref**2
            # Fins: Barrowman on the part's own diameter, scaled the way RAS
            # scales for the fin count, then rescaled to the rocket's Aref
            if p.fin is not None and p.fin.span > 0:
                f = p.fin
                t = finsmod.Trap(f.chord, f.tip_chord, f.span, f.sweep)
                r = p.diameter / 2
                cna += (finsmod.barrowman_cna(t, f.count, r) * finsmod.ras_count_factor(f.count, f.span, r)
                        * (p.diameter / dref) ** 2)
        return cna

    def _lateral_area(self, c: Comp) -> float:
        """Return a tube's or cone's side area in m^2: pi (r0 + r1) x slant length."""
        r0, r1 = c.fore_r, c.aft_r
        return math.pi * (r0 + r1) * math.hypot(c.length, r1 - r0)

    @staticmethod
    def _is_base_drag_hack(c: Comp) -> bool:
        # the CD override is not required: the hack's mass / CG / CP / CD overrides vary between recipes, the shape
        # (an expanding cone from a point, behind the base) is what makes it non-airframe.
        # "From a point" here means a fore radius under 5 % of the aft radius.
        return c.tag == "transition" and c.aft_r > 0 and c.fore_r < 0.05 * c.aft_r

    def _emit(self, pc: _Piece, cur_d: float, last: bool) -> tuple[list[RasPart], float]:
        """Write one piece as RAS parts, starting from the diameter in front.

        Args:
            pc (_Piece): The piece to write.
            cur_d (float): Aft diameter of the part in front, in inches; RAS
                uses it as this piece's fore diameter.
            last (bool): Whether only tail pieces follow this one.

        Returns:
            tuple[list[RasPart], float]: The RAS parts and their aft diameter in
                inches.

        Raises:
            ConversionError: If the part in front ends in a point.
        """
        src = "+".join(pc.names)
        # Every RAS part takes its fore diameter from the part in front, so nothing
        # can follow a point (audit M4: a taper here used to divide by zero)
        if cur_d <= TOL_IN:
            raise ConversionError(
                f"'{pc.names[0]}' follows a part that ends in a point (0 in); RASAero cannot "
                "continue a body past a point - end the rocket there or give the tail a base"
            )
        if pc.kind in ("transition", "boattail"):
            # The taper does not start where the part in front ends: a bare
            # step first. Differences under TOL_IN or 0.2 % are rounding.
            if abs(pc.fore_d - cur_d) > TOL_IN and abs(pc.fore_d - cur_d) / cur_d >= 0.002:
                return self._transition_step(pc, cur_d, last)
            # Starting and ending at the same diameter: it is a tube to RAS
            if abs(pc.aft_d - cur_d) < TOL_IN:
                self.log.add("info", src, "transition ends at the upstream diameter -> BodyTube")
                return self._tube_parts(pc, cur_d), cur_d
            # Only a narrowing last piece is a BoatTail; everything else
            # (including a flare at the end) is a Transition
            kind = "BoatTail" if pc.kind == "boattail" and pc.aft_d < cur_d else "Transition"
            p = RasPart(kind, _in(pc.length), cur_d, rear_diameter=pc.aft_d, source=src)
            # A BoatTail ending at exactly 0 moves RAS's CP about 12 in aft, so
            # cdx1 writes a tiny MIN_TAIL_D_IN base instead; this just notes it
            if kind == "BoatTail" and pc.aft_d < MIN_TAIL_D_IN:
                self.log.add("info", src, f"tail cone to a point: written with a {MIN_TAIL_D_IN} in aft diameter "
                                          "(RAS moves the CP about 12 in aft at exactly 0; no other effect)",
                             impact="stability")
            if pc.fins:
                if kind == "BoatTail":
                    p.fin = self._fin(pc.fins[0], pc.x1)
                else:  # should not happen: _attach moves fins off transitions, and a finned tail never widens (C10)
                    self.log.add("major", src, "fins on a transition dropped", impact="drag+stability")
            return [p], pc.aft_d
        # A tube: the same diameter as the part in front (to within rounding)
        # is a plain BodyTube; anything else is a step for fincan.py
        d = pc.fore_d
        if abs(d - cur_d) <= TOL_IN or abs(d - cur_d) / max(cur_d, 1e-9) < 0.002:
            return self._tube_parts(pc, cur_d), cur_d
        return self._step(pc, cur_d, last)

    def _transition_step(self, pc: _Piece, cur_d: float, last: bool) -> tuple[list[RasPart], float]:
        """A transition / tail whose fore diameter is not the diameter of the part in front (a bare step, e.g. a
        fin-can sleeve ending at the tail, or a gap tube under a can). probed 11-28 (RAS_QUESTIONS #44): RAS starts
        every part at the diameter in front (after a FinCan: its OD) and ignores the part's own fore diameter; a
        conical step Transition in front keeps the rest of the cone exact (FinCan + step + BoatTail = its twin)."""
        src, L_in = "+".join(pc.names), _in(pc.length)
        what = "tail" if pc.kind == "boattail" else "transition"
        # The step ramp is a STEP_RAMP_DEG cone over the diameter change, but
        # never more than half the taper, so some of the real cone is left
        ramp = min(abs(pc.fore_d - cur_d) / 2 / math.tan(math.radians(STEP_RAMP_DEG)), L_in / 2)
        ramp = _ramp_clear_of_fins(pc, ramp)
        d_mid = pc.fore_d + (pc.aft_d - pc.fore_d) * ramp / L_in  # the OR cone's diameter where the step ends
        choices = [
            Choice("step", f"insert a {STEP_RAMP_DEG:.0f} deg conical step ({cur_d:.3f} -> {d_mid:.3f} in over "
                           f"{ramp:.2f} in, taken from the front of the {what})",
                   f"keeps the {what}'s own cone from there on; the step's pressure drag becomes a short cone"),
            Choice("start", f"start the {what} at {cur_d:.3f} in (RAS's default)",
                   f"same length and aft diameter, but a {'steeper' if cur_d > pc.fore_d else 'shallower'} cone "
                   "than OpenRocket's"),
        ]
        rec = "step"  # geometry-first (11-29): keeps the rest of OpenRocket's cone
        # A finned tail behind a narrower part: "start" would make it widen,
        # and RAS only puts fins on a BoatTail (one that narrows), so the fins
        # would be lost. Only "step" keeps them, so there is nothing to ask
        # (audit C10).
        if pc.kind == "boattail" and pc.fins and cur_d < pc.aft_d + TOL_IN:
            pick = "step"
            self.log.add("info", src, f"finned tail behind a narrower part ({cur_d:.3f} in): written with a "
                                      "conical step, since starting it there would make it widen and RAS "
                                      "only puts fins on a narrowing BoatTail")
        elif abs(d_mid - cur_d) <= TOL_IN:
            pick = "start"  # the ramp would end where it starts: nothing to ask
        else:
            pick = self.ask(
                "tail-start",
                pc.names[0],
                f"'{pc.names[0]}' starts at {pc.fore_d:.3f} in, the part in front ends at {cur_d:.3f} in",
                "RASAero starts every part at the diameter of the part in front (after a FinCan: the "
                f"can's OD) and ignores the {what}'s own fore diameter.",
                choices,
                rec,
            )
        if pick == "start":
            self.log.add("warn", src, f"{what} starts at {pc.fore_d:.3f} in but the part in front ends at "
                                      f"{cur_d:.3f} in; RAS starts it at {cur_d:.3f} in (its cone angle changes)",
                         impact="drag+stability", fix=f"re-run and pick 'step' at tail-start:{pc.names[0]}")
            # The same piece, now starting at the diameter in front; _emit
            # then writes it as a normal taper
            rest = _Piece(pc.kind, pc.x0, pc.x1, cur_d, pc.aft_d, pc.names, pc.fins, pc.lugs, pc.rails)
            return self._emit(rest, cur_d, last)
        # "step": a short ramp Transition, then the rest of the taper from the
        # point on OpenRocket's cone where the ramp ends (ramp is in inches,
        # x in metres)
        tr = RasPart("Transition", ramp, cur_d, rear_diameter=d_mid, source=f"{src} (step ramp)")
        rest = _Piece(pc.kind, pc.x0 + ramp * IN, pc.x1, d_mid, pc.aft_d, pc.names, pc.fins, pc.lugs, pc.rails)
        self.log.add("warn", src, f"bare step {cur_d:.3f} -> {pc.fore_d:.3f} in in front of the {what} written as a "
                                  f"{ramp:.2f} in conical step (RAS has no bare steps); the {what} keeps its cone "
                                  "from there", impact="drag")
        new, d = self._emit(rest, d_mid, last)
        return [tr] + new, d

    def _tube_parts(self, pc: _Piece, d: float) -> list[RasPart]:
        """Cut a tube so that each RAS BodyTube carries at most one fin set, one lug and one rail guide."""
        src = "+".join(pc.names)
        # Fin sets front to back
        fins_ = sorted(pc.fins, key=lambda g: g.le_x)
        # RAS allows one launch-guide type per part (guide §3.8, Manual p.17),
        # so a lug and a rail guide get separate segments; their drag ignores
        # position (RAS_QUESTIONS #15). k = how many BodyTubes are needed: one
        # per fin set or per guide entry
        k = max(1, len(fins_), len(pc.lugs) + len(pc.rails))
        # Cut between neighbouring fin sets: halfway along the gap between one
        # set's trailing edge and the next one's leading edge, or between their
        # leading edges if they overlap
        cuts = [pc.x0]
        for a, b in zip(fins_, fins_[1:]):
            te = a.root_span()[1]  # the combined root when sets were merged, as seg[] below uses
            c = (te + b.le_x) / 2 if te <= b.le_x else (a.le_x + b.le_x) / 2
            cuts.append(c)
        cuts.append(pc.x1)
        # Cuts that land on top of each other (overlapping sets, or a set
        # past the tube end) would leave an empty tube: use equal lengths
        if any(b - a < 1e-4 for a, b in zip(cuts, cuts[1:])):
            cuts = [pc.x0 + pc.length * i / len(fins_) for i in range(len(fins_) + 1)] if fins_ else [pc.x0, pc.x1]
        # More lugs / rails than fin sets: halve the longest section
        while len(cuts) - 1 < k:
            i = max(range(len(cuts) - 1), key=lambda j: cuts[j + 1] - cuts[j])
            cuts.insert(i + 1, (cuts[i] + cuts[i + 1]) / 2)
        seg = []  # each fin set goes on the segment holding its root-chord midpoint
        for g in fins_:
            mid = sum(g.root_span()) / 2
            seg.append(next((j for j in range(len(cuts) - 1) if mid < cuts[j + 1]), len(cuts) - 2))
        # Two would share a segment: one per segment, in order
        if len(set(seg)) < len(seg):
            seg = list(range(len(fins_)))
        # Write the BodyTubes. Lugs go on the first segments, then the rails
        # on the ones after, so no segment holds two guide entries.
        out = []
        for j in range(len(cuts) - 1):
            p = RasPart("BodyTube", _in(cuts[j + 1] - cuts[j]), d, source=src if k == 1 else f"{src} [{j + 1}/{k}]")
            if j in seg:
                p.fin = self._fin(fins_[seg.index(j)], cuts[j + 1])
            if j < len(pc.lugs):
                p.lug_diameter, p.lug_length = pc.lugs[j][:2]
            elif j - len(pc.lugs) < len(pc.rails):
                p.rail_diameter, p.rail_height = pc.rails[j - len(pc.lugs)][:2]
            out.append(p)
        return out
