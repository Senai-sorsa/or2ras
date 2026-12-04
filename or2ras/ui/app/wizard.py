"""The or2ras window: open an .ork, see it as OpenRocket draws it, answer each choice with a RASAero II preview of
every option, then "Convert?" to compare the OpenRocket original with the final RASAero II design and save.

Deliberately plain, like OpenRocket / RASAero II themselves: stock ttk widgets in the default theme and font, no
icons, images or animation outside the drawings. The layout borrows CAD tools (user 12-01): a step bar on top, a
SolidWorks-style property panel on the left of each choice (question, options, settings) with the drawings beside
it, little text, and one large action button always at the bottom right (Next -> Convert -> Save). Pages:

    start -> overview (OpenRocket view) -> one page per choice -> ready (Convert) -> compare (OR vs RAS, save)

Every page is rebuilt from the Session, so Back is just "forget the last answer and ask again".
"""

from __future__ import annotations

import dataclasses
import math
import re
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from tkinter import font as tkfont

from ... import cli
from ...convert import ConversionError, ConversionResult
from ...ork import OrkError
from ..draw.backends import to_canvas
from ..draw.scene import Poly
from ..orview import or_scene
from ..orview.side import FIN_TAGS, IN
from ..rasview import close_up, diff_box, fin_dialog_scene, fin_fields, nose_dialog_scene, part_fields, ras_scene, zoom
from .session import Pending, Session

TITLE = "or2ras - OpenRocket to RASAero II"
WRAP = 1000  # px, long explanation text
PANEL = 340  # px, text width in the left property panel of a choice page
# the step bar: page -> its step (start and overview are both "Design")
# choices about a fin set (their pictures are RAS's 2D fin view); "fin-", so fincan-shoulder is not one
FIN_IDS = ("fin-", "tube", "booster-fins")
STEPS = (("Design", ("start", "overview")), ("Choices", ("choice",)), ("Review", ("ready",)), ("Save", ("compare",)))


def drawing(parent, scene_fn, height: int, width: int = 0) -> tk.Canvas:
    """A canvas that redraws scene_fn() whenever it is resized."""
    sc = scene_fn()
    cv = tk.Canvas(parent, height=height, background=sc.background, highlightthickness=1,
                   highlightbackground="#808080")
    if width:
        cv.configure(width=width)
    cv.bind("<Configure>", lambda e: to_canvas(sc, cv))
    return cv


def field_rows(parent, rows: list[tuple[str, str]], changed: set[str] = frozenset()) -> ttk.Frame:
    """Label / value rows like a RAS dialog; a changed value gets a '*'."""
    f = ttk.Frame(parent)
    for i, (k, v) in enumerate(rows):
        ttk.Label(f, text=k + ":").grid(row=i, column=0, sticky="w", padx=(0, 8))
        ttk.Label(f, text=v + ("  *" if k in changed else "")).grid(row=i, column=1, sticky="w")
    return f


def design_settings(res: ConversionResult) -> list[tuple[str, str]]:
    """Rocket-wide RAS settings (choices without a drawing change these)."""
    d = res.design
    return [
        ("Surface Finish", d.surface),
        ("Turbulence", "On" if d.turbulence else "Off"),
        ("Modified Barrowman", "On" if d.modified_barrowman else "Off"),
        ("Sustainer Nozzle Exit (in)", f"{d.sustainer_nozzle:.4g}" if d.sustainer_nozzle else "(not set)"),
        ("Parts", " / ".join(p.kind for p in d.parts)),
        ("Analyse As", res.config),
    ]


def decision_target(decision_id: str) -> tuple[str, int]:
    """The OpenRocket component a decision is about and which one of that name: 'fin-count:Fins#2' -> ('Fins', 2).

    Only a trailing '#n' is the counter (steps.common._Ids); a '#' inside a component name stays.
    """
    if ":" not in decision_id:
        return "", 1
    m = re.fullmatch(r"(.*\S)#(\d+)", decision_id.split(":", 1)[1])
    return (m.group(1), int(m.group(2))) if m else (decision_id.split(":", 1)[1], 1)


def _named(source: str, name: str) -> bool:
    # 'Airframe [2/2]' and 'Body tube (step ramp)' came from 'Airframe' / 'Body tube'; 'Body tube 2' did not
    return source == name or source.startswith((name + " [", name + " ("))


def _span(p) -> tuple[float, float]:
    """Fore and aft x of a RAS part as drawn [in]. A Booster's Length leaves out its shoulder and boattail;
    shortcut: the shoulder is always counted (it is drawn only when the booster is wider than the part ahead),
    which only matters if a part of the same stage ended within a shoulder length of the tube; fine so far."""
    extra = p.shoulder_length + p.boattail_length if p.kind == "Booster" else 0.0
    return p.location, p.location + p.length + extra


def _stage_parts(rocket, parts, decision_id: str) -> set[int] | None:
    """Parts of the questions about a whole stage or a base, which name no component; None for the others.

    'stages': everything from the second OpenRocket stage down (Boosters, or the tubes a merge stacks on).
    'nozzle:<slot>': the part whose aft end is that slot's base (gui_rules.base_diameters): the sustainer's
    last part before the first Booster, or the nth Booster.
    """
    if decision_id == "stages":
        if len(rocket.stages) < 2:
            return set()
        x1 = rocket.stages[1].x / IN
        return {i for i, p in enumerate(parts) if sum(_span(p)) / 2 > x1}
    if not decision_id.startswith("nozzle:"):
        return None
    slot = decision_id.split(":", 1)[1]
    boosters = [i for i, p in enumerate(parts) if p.kind == "Booster"]
    if slot == "sustainer":
        last = (boosters[0] if boosters else len(parts)) - 1
        return {last} if last >= 0 else set()
    k = int(slot[len("booster"):]) if slot[len("booster"):].isdecimal() else 0
    return {boosters[k - 1]} if 1 <= k <= len(boosters) else set()


def or_comps(rocket, parts, hl: set[int]) -> list:
    """The OpenRocket components (with everything inside them, like the motor) under the highlighted RAS parts,
    by axial position: for the OR view of a choice whose target has no component name (a stage, a base)."""
    spans = [_span(parts[i]) for i in hl]
    out = []
    for st in rocket.stages:
        for c in st.body:
            x0, x1 = c.x / IN, c.aft_x / IN
            if any(a < x1 - 1e-6 and z > x0 + 1e-6 for a, z in spans):
                out.extend(c.walk())
    return out


def changed_parts(parts, others) -> set[int]:
    """Indexes of `parts` that some other option does not have, the same part at the same place: what picking
    this option really changes (12-03: the blue used to mark whole tubes the option left alone)."""
    def sig(p):
        return repr(dataclasses.replace(p, source=""))
    alts = [{sig(q) for q in o} for o in others]
    return {i for i, p in enumerate(parts) if any(sig(p) not in a for a in alts)}


def target_parts(rocket, parts, decision_id: str) -> set[int]:
    """Indexes of the RAS parts a decision is about (drawn in blue).

    Parts carry the name of the OpenRocket body part they came from. A fin set, lug or button has no part of its
    own: RAS puts it on the part its body tube became, so find the nth component of that name, take its tube, and
    match that tube's parts inside the tube's axial range (two tubes can share a name; a split tube gives several
    parts). RasPart.location is inches from the nose tip, the same frame as Comp.x. A booster stage's parts are
    named after the stage. Last resort: any part whose source mentions the name.
    """
    whole = _stage_parts(rocket, parts, decision_id)
    if whole is not None:
        return whole
    target, nth = decision_target(decision_id)
    if not target:
        return set()
    if any(st.name == target for st in rocket.stages):
        return {i for i, p in enumerate(parts) if f"stage '{target}'" in p.source}
    hosts = []  # (tube, its stage) for every component with this name, in file order
    for st in rocket.stages:
        for c in st.body:
            if c.name == target or any(d.name == target for ch in c.children for d in ch.walk()):
                hosts.append((c, st))
    if decision_id.startswith("fin"):
        # a fin question about a tube ('fin-overhang:Body tube') means the tube that carries fins
        hosts = [h for h in hosts if any(ch.tag in FIN_TAGS for ch in h[0].children)] or hosts
    if hosts:
        tube, st = hosts[min(nth, len(hosts)) - 1]
        x0, x1 = tube.x / IN, tube.aft_x / IN

        def inside(p) -> bool:
            # the drawn span: a Booster whose fins sit on its shoulder or boattail must still count (Nimitz)
            a, z = _span(p)
            return a < x1 - 1e-6 and z > x0 + 1e-6

        for named in (lambda src: _named(src, tube.name), lambda src: f"stage '{st.name}'" in src):
            hit = {i for i, p in enumerate(parts) if named(p.source) and inside(p)}
            if hit:
                return hit
    hit = {i for i, p in enumerate(parts) if target in p.source}
    if not hit and hosts:
        # the part was dropped ('cd-override ... drop'): show where it was, the part ending at its fore end
        hit = {i for i, p in enumerate(parts) if abs(_span(p)[1] - x0) < 1e-3}
    return hit


class App:
    # display unit (name, units per inch). RASAero II itself and the saved .CDX1 are inches; or2ras.ui2 lets the
    # user pick another one for what the window shows and for typed-in numbers.
    unit = ("in", 1.0)

    def __init__(self, root: tk.Tk, path: str | Path | None = None):
        self.root = root
        root.title(TITLE)
        root.geometry("1150x900")
        root.minsize(800, 600)
        self.session: Session | None = None
        self.pending: Pending | None = None
        self.page = ""
        self.prefill: dict[str, str] = {}
        self.final: ConversionResult | None = None

        self._styles(root)
        top = ttk.Frame(root, padding=4)
        top.pack(fill="x")
        ttk.Button(top, text="Open .ork...", command=self.open_dialog).pack(side="left")
        self.file_var = tk.StringVar(value="No file open")
        ttk.Label(top, textvariable=self.file_var).pack(side="left", padx=8)
        # step bar, like a CAD command tab row: the current step is bold and boxed
        self.step_labels = {}
        steps = ttk.Frame(root, padding=(4, 0))
        steps.pack(fill="x")
        for i, (name, _) in enumerate(STEPS, 1):
            if i > 1:
                ttk.Label(steps, text="  >  ", style="Step.TLabel").pack(side="left")
            self.step_labels[name] = ttk.Label(steps, text=f"{i}  {name}", style="Step.TLabel", padding=(8, 3))
            self.step_labels[name].pack(side="left")
        ttk.Separator(root).pack(fill="x", pady=(4, 0))
        # bottom bar first (side=bottom), so the body takes what is left and never hides the buttons
        bottom = ttk.Frame(root, padding=6)
        bottom.pack(side="bottom", fill="x")
        ttk.Separator(root).pack(side="bottom", fill="x")
        self.status = tk.StringVar()
        ttk.Label(bottom, textvariable=self.status).pack(side="left")
        self.next_btn = ttk.Button(bottom, text="Next >", command=self.on_next, style="Go.TButton")
        self.next_btn.pack(side="right")
        self.back_btn = ttk.Button(bottom, text="< Back", command=self.on_back, style="Back.TButton")
        self.back_btn.pack(side="right", padx=8)
        # for a long design: skip the remaining questions, every one still listed on the next page and in the log
        self.rest_btn = ttk.Button(bottom, text="Use recommended for the rest", command=self.on_rest)
        self.rest_btn.pack(side="right")
        self.body = self._scroll_body(root)

        if path:
            self.open(path)
        else:
            self.show_start()

    @staticmethod
    def _styles(root) -> None:
        """Bigger, bold action buttons and the step-bar looks; everything else stays the stock theme."""
        fam = tkfont.nametofont("TkDefaultFont").actual("family")
        st = ttk.Style(root)
        st.configure("Go.TButton", font=(fam, 11, "bold"), padding=(22, 8))
        st.configure("Back.TButton", font=(fam, 10), padding=(12, 6))
        st.configure("Step.TLabel", foreground="#808080")
        st.configure("StepOn.TLabel", font=(fam, 9, "bold"), relief="groove")
        st.configure("Head.TLabel", font=(fam, 10, "bold"))
        st.configure("Dim.TLabel", foreground="#505050")

    def _scroll_body(self, root) -> ttk.Frame:
        """The page area: fills the window when the page fits, and scrolls (bar + mouse wheel) when it does not,
        so a small window or a long page (20 warnings, a long question) never hides anything (user 12-01)."""
        holder = ttk.Frame(root)
        holder.pack(fill="both", expand=True)
        cv = tk.Canvas(holder, highlightthickness=0, borderwidth=0)
        bar = ttk.Scrollbar(holder, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=bar.set)
        cv.pack(side="left", fill="both", expand=True)
        body = ttk.Frame(cv, padding=6)
        win = cv.create_window(0, 0, window=body, anchor="nw")

        def fit(_e=None) -> None:
            # at least the visible area tall (so expand=True still fills it), taller only when the page needs it
            h = max(cv.winfo_height(), body.winfo_reqheight())
            cv.itemconfigure(win, width=cv.winfo_width(), height=h)
            cv.configure(scrollregion=(0, 0, cv.winfo_width(), h))
            if h > cv.winfo_height() + 1:
                bar.pack(side="right", fill="y", before=cv)
            else:
                bar.pack_forget()
                cv.yview_moveto(0)

        cv.bind("<Configure>", fit)
        body.bind("<Configure>",
                  lambda e: fit() if e.height != max(cv.winfo_height(), body.winfo_reqheight()) else None)

        def wheel(e) -> None:
            # tables and text boxes scroll themselves; everything else scrolls the page when it overflows
            if bar.winfo_ismapped() and not isinstance(e.widget, (tk.Text, ttk.Treeview)):
                cv.yview_scroll(-1 if e.delta > 0 else 1, "units")

        root.bind_all("<MouseWheel>", wheel, add="+")
        self._fit_body = fit
        return body

    # ---------------------------------------------------------- hooks (or2ras.ui2 overrides these)

    def drawing(self, parent, scene_fn, height: int, width: int = 0) -> tk.Canvas:
        return drawing(parent, scene_fn, height, width)

    def field_rows(self, parent, rows: list[tuple[str, str]], changed: set[str] = frozenset()) -> ttk.Frame:
        return field_rows(parent, rows, changed)

    # ---------------------------------------------------------- page plumbing

    def _clear(self, page: str, back: bool, nxt: bool, next_text: str = "Next >") -> None:
        """Empty the page area for a new page: light its step in the step bar and set which buttons work."""
        for w in self.body.winfo_children():
            w.destroy()
        self.page = page
        for name, pages in STEPS:
            self.step_labels[name].configure(style="StepOn.TLabel" if page in pages else "Step.TLabel")
        self.back_btn.state(["!disabled"] if back else ["disabled"])
        self.next_btn.state(["!disabled"] if nxt else ["disabled"])
        self.next_btn.configure(text=next_text)
        self.rest_btn.state(["!disabled"] if page in ("overview", "choice") else ["disabled"])

    def open_dialog(self) -> None:
        """Ask for an .ork with the file dialog and open it (Cancel does nothing)."""
        p = filedialog.askopenfilename(title="Open OpenRocket design",
                                       filetypes=[("OpenRocket design", "*.ork"), ("All files", "*.*")])
        if p:
            self.open(p)

    def open(self, path: str | Path) -> None:
        """Load an .ork and show it; a file that cannot be read stays on the start page with the reason."""
        path = Path(path)
        if path.suffix.lower() == ".cdx1":
            self.show_start(f"{path.name}: or2ras converts OpenRocket .ork -> RASAero .CDX1 only.")
            return
        try:
            self.session = Session(path)
        except (OrkError, ConversionError, OSError, ValueError) as e:
            self.session = None
            self.show_start(f"Cannot read {path.name}: {e}")
            return
        self.file_var.set(str(path))
        self.prefill = {}
        self.show_overview()

    def advance(self) -> None:
        """Re-run the conversion with the answers so far and show whatever comes next."""
        self.root.configure(cursor="watch")
        self.root.update_idletasks()
        try:
            self.pending = self.session.next()
        except (ConversionError, OSError, ValueError) as e:
            self.root.configure(cursor="")
            self.show_start(f"Conversion stopped: {e}")
            return
        self.root.configure(cursor="")
        if self.pending is not None:
            self.show_choice(self.pending)
        else:
            self.show_ready()

    def on_next(self) -> None:
        """The Next button: answer the shown choice, or go overview -> choices -> ready -> compare -> save."""
        if self.page == "overview":
            self.advance()
        elif self.page == "choice":
            key = self._chosen_key()
            if key is None:
                return
            self.session.answer(self.pending.decision.id, key)
            self.advance()
        elif self.page == "ready":
            self.show_compare()
        elif self.page == "compare":
            self.save()

    def on_rest(self) -> None:
        """The "Use recommended for the rest" button: take every remaining recommendation and jump to the answers."""
        if self.page not in ("overview", "choice"):  # also reached from a keyboard shortcut in ui2
            return
        self.root.configure(cursor="watch")
        self.root.update_idletasks()
        try:
            self.session.take_recommended()
        except (ConversionError, OSError, ValueError) as e:
            self.show_start(f"Conversion stopped: {e}")
            return
        finally:
            self.root.configure(cursor="")
        self.show_ready()

    def on_back(self) -> None:
        """The Back button: undo the last answer (kept selected when its choice comes back), or leave compare."""
        if self.page in ("choice", "ready"):
            last = self.session.back()
            if last is None:
                self.show_overview()
                return
            self.prefill[last[0]] = last[1]
            self.advance()
        elif self.page == "compare":
            self.show_ready()

    # ---------------------------------------------------------- pages

    def show_start(self, message: str = "") -> None:
        """The first page: an Open button, and the reason when a file could not be opened or converted."""
        self._clear("start", back=False, nxt=False)
        self.status.set(message)
        ttk.Label(self.body, text="Open an OpenRocket design (.ork) to convert it to RASAero II (.CDX1).").pack(
            anchor="w", pady=(0, 6))
        ttk.Button(self.body, text="Open .ork...", command=self.open_dialog).pack(anchor="w")
        if message:
            ttk.Label(self.body, text=message, wraplength=WRAP).pack(anchor="w", pady=8)

    def show_overview(self) -> None:
        """The design as OpenRocket draws it plus a short summary, so the user can check it is the right file."""
        s = self.session
        self._clear("overview", back=False, nxt=True, next_text="Start choices >")
        self.status.set("Check this is the design you meant to open.")
        lf = ttk.LabelFrame(self.body, text="OpenRocket design", padding=4)
        lf.pack(fill="both", expand=True)
        self.drawing(lf, lambda: or_scene(s.rocket), 360).pack(fill="both", expand=True)
        r = s.rocket
        rows = [
            ("File", s.path.name),
            ("Rocket", r.name),
            ("Stages", f"{len(r.stages)} ({', '.join(st.name for st in r.stages)})"),
            ("Body parts", str(sum(len(st.body) for st in r.stages))),
            ("Pods / parallel stages",
             str(len(r.parallel)) + ("  (RASAero II has none: dropped)" if r.parallel else "")),
            ("Saved by", f"{r.creator or 'OpenRocket'} (file format {r.or_version})"),
        ]
        info = ttk.LabelFrame(self.body, text="Design", padding=4)
        info.pack(fill="x", pady=(6, 0))
        self.field_rows(info, rows).pack(anchor="w")

    def show_choice(self, p: Pending) -> None:
        """One choice: question and options on the left; the OpenRocket part and RASAero II preview right."""
        d = p.decision
        s = self.session
        n = s.asked() + 1
        self._clear("choice", back=True, nxt=True)
        self.status.set(f"Choice {n}")
        target, _ = decision_target(d.id)

        # left: the property panel (question, options, settings); right: the drawings
        panel = ttk.Frame(self.body, width=PANEL + 24)
        panel.pack(side="left", fill="y")
        panel.pack_propagate(False)
        view = ttk.Frame(self.body)
        view.pack(side="left", fill="both", expand=True, padx=(8, 0))
        self.panel = panel

        q = ttk.LabelFrame(panel, text=f"Choice {n}", padding=6)
        q.pack(fill="x")
        ttk.Label(q, text=d.title, style="Head.TLabel", wraplength=PANEL).pack(anchor="w")
        ttk.Label(q, text=d.why, style="Dim.TLabel", wraplength=PANEL).pack(anchor="w", pady=(2, 6))
        back = d.id in self.prefill  # an answer given before Back, kept as it was
        self.choice_var = tk.StringVar(value=self.prefill.pop(d.id, d.recommended))
        self.number_var = tk.StringVar()
        self.previews: dict[str, ConversionResult | str] = {}
        self.radios: dict[str, tk.Radiobutton] = {}
        if d.numeric:
            # a number question: unknown (its only listed choice) or a value up to the limit
            given = self.choice_var.get()
            u, k = self.unit
            if d.suggested and not back:
                given = d.suggested  # OpenRocket 26.11 saved it: the file's value starts selected
            if given != d.recommended:
                self.number_var.set(f"{float(given) * k:g}")
                self.choice_var.set("#number")
            ttk.Radiobutton(q, text=d.choice(d.recommended).label, value=d.recommended,
                            variable=self.choice_var, command=self.update_preview).pack(anchor="w")
            row = ttk.Frame(q)
            row.pack(anchor="w")
            ttk.Radiobutton(row, text=f"Diameter ({u}):", value="#number", variable=self.choice_var,
                            command=self.update_preview).pack(side="left")
            e = ttk.Entry(row, textvariable=self.number_var, width=10)
            e.pack(side="left", padx=4)
            e.bind("<FocusIn>", lambda _e: self.choice_var.set("#number"))
            e.bind("<Return>", lambda _e: self.update_preview())
            lim = f"more than 0, at most {p.limit * k:g} {u}" if p.limit else "more than 0"
            ttk.Label(row, text=f"({lim})").pack(side="left")
        else:
            for c in d.choices:
                text = c.label + ("  (recommended)" if c.key == d.recommended else "")
                # classic tk radio: ttk's cannot wrap, and a long fin label was cut off at the panel edge
                rb = tk.Radiobutton(q, text=text, value=c.key, variable=self.choice_var, command=self.update_preview,
                                    wraplength=PANEL - 24, justify="left", anchor="w")
                rb.pack(anchor="w", fill="x", pady=1)
                self.radios[c.key] = rb
            if d.custom:
                self._custom_row(q, d)
        # only the selected option's detail is shown (less text per page, user 12-01)
        self.detail_var = tk.StringVar()
        self.detail_label = ttk.Label(q, textvariable=self.detail_var, style="Dim.TLabel", wraplength=PANEL - 20)
        self.detail_label.pack(anchor="w", padx=(20, 0), pady=(0, 4))
        self.settings_box = ttk.LabelFrame(panel, text="RASAero II settings", padding=6)
        self.settings_box.pack(fill="x", pady=(8, 0))

        lf = ttk.LabelFrame(view, text="OpenRocket (original)" + (f" - {target}" if target else ""), padding=4)
        lf.pack(fill="x")
        self.drawing(lf, lambda: self._or_view(target), 170).pack(fill="x")
        self.options_box = ttk.LabelFrame(view, text="Options (click one to pick it)", padding=4)
        self.options_box.pack(fill="x", pady=(6, 0))
        self.preview_box = ttk.LabelFrame(view, text="RASAero II preview", padding=4)
        self.preview_box.pack(fill="both", expand=True, pady=(6, 0))
        self.update_preview()

    def _custom_row(self, q, d) -> None:
        """A dropdown of preset values that also takes any typed one, and for a cone angle the cone length it
        gives (typing either updates the other and the drawings, user 12-02)."""
        cu, (u, k) = d.custom, self.unit
        now = self.choice_var.get()
        if now not in [c.key for c in d.choices]:
            self.choice_var.set("#custom")  # a typed value answered before Back
        first = f"{cu.presets[0]:g}" if cu.presets else ""
        self.custom_var = tk.StringVar(value=now.removeprefix(cu.prefix) if cu.key(now) else first)
        self.length_var = tk.StringVar()

        length_of = cu.length  # the length the converter writes (a long tube or fins hold a shallow cone back)

        def typed(_e=None) -> None:
            self.choice_var.set("#custom")
            self.update_preview()

        row = ttk.Frame(q)
        row.pack(anchor="w", pady=(4, 0))
        tk.Radiobutton(row, text=f"{cu.label} ({cu.unit}):", value="#custom", variable=self.choice_var,
                       command=self.update_preview).pack(side="left")
        vals = [f"{v:g}" + (f"   ({length_of(v) * k:.3g} {u} long)" if cu.rise > 0 else "") for v in cu.presets]
        cb = ttk.Combobox(row, textvariable=self.custom_var, values=vals, width=18)
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", typed)
        cb.bind("<Return>", typed)
        cb.bind("<FocusIn>", lambda _e: self.choice_var.set("#custom"))
        self.custom_box = cb
        if cu.rise <= 0:
            return

        def length_typed(_e=None) -> None:
            try:
                length = float(self.length_var.get()) / k
            except ValueError:
                length = float("nan")
            self.custom_var.set(f"{math.degrees(math.atan(cu.rise / length)):.4g}" if length > 0 else "")
            typed()

        row2 = ttk.Frame(q)
        row2.pack(anchor="w", padx=(22, 0))
        # user 12-03: the length along the rocket (RAS's own field), not the cone's slanted side
        ras = "FinCan Shoulder Length" if d.id.startswith("fincan-shoulder") else "Transition Length"
        ttk.Label(row2, text=f"or length along the body ({u}, RAS's {ras}):").pack(side="left")
        e = ttk.Entry(row2, textvariable=self.length_var, width=10)
        e.pack(side="left", padx=4)
        e.bind("<Return>", length_typed)
        e.bind("<FocusIn>", lambda _e: self.choice_var.set("#custom"))
        self.length_entry, self.length_typed = e, length_typed
        ttk.Label(row2, text=f"({length_of(cu.hi) * k:.3g}-{length_of(cu.lo) * k:.3g})").pack(side="left")

    @staticmethod
    def _dialog_part(d, res: ConversionResult, hl: set[int]):
        """The part whose RAS dialog shows this choice: a fin choice the part carrying the fins (a split tube has
        two parts), a nose choice the nose cone, else the first changed part; None if there is none."""
        fin_choice = d.id.startswith(FIN_IDS)
        part = next((res.design.parts[i] for i in sorted(hl) if not fin_choice or res.design.parts[i].fin), None)
        if part is None and d.id.startswith("nose"):
            part = res.design.parts[0]
        return part

    def _pick(self, key: str) -> None:
        d = self.pending.decision
        self.choice_var.set(key if key in [c.key for c in d.choices] else "#custom")
        self.update_preview()

    def _options(self, d, key: str) -> None:
        """Every option side by side, each a cut-out of only what it changes (a fin choice: RAS's 2D fin view),
        all at the same zoom so they compare; the picked one is boxed in blue. Click one to pick it (user 12-02)."""
        box = self.options_box
        for w in box.winfo_children():
            w.destroy()
        listed = [c.key for c in d.choices]
        keys = listed + ([key] if key not in listed else [])
        # shortcut: more than 6 options get no row of pictures (none do today); scroll them if one ever does
        if d.numeric or not 2 <= len(keys) <= 6:
            box.pack_forget()
            return
        fin_choice = d.id.startswith(FIN_IDS)
        for k in keys:
            self._preview(k)  # all first: the blue of each compares it with the others
        res_all = [self.previews[k] for k in keys if not isinstance(self.previews[k], str)]
        if len(res_all) == len(keys) and all(r.design.parts == res_all[0].design.parts for r in res_all):
            box.pack_forget()  # same rocket for every option (a settings-only question): pictures would be equal
            return
        shown: dict = {}
        for k in keys:
            res = self._preview(k)
            if isinstance(res, str):
                shown[k] = None
                continue
            hl = self._blue(d, k, res)
            part = self._dialog_part(d, res, hl)
            shown[k] = part if fin_choice and part is not None and part.fin is not None else (res.design, hl)
        common = self._close_box([ras_scene(*v) for v in shown.values() if isinstance(v, tuple)])

        def cut(sc, zoomed: bool):
            sc.grid = None  # a cut-out: grid labels do not fit a thumbnail
            return zoom(sc, common, pad=0.15) if zoomed and common else sc
        w = max(100, min(170, 720 // len(keys) - 12))
        for i, k in enumerate(keys):
            v = shown[k]
            fr = tk.Frame(box, highlightthickness=2, cursor="hand2",
                          highlightbackground="#0000ff" if k == key else "#d0d0d0")
            fr.grid(row=0, column=i, padx=3, sticky="n")
            if v is None:
                pic = ttk.Label(fr, text="cannot be converted", width=w // 8)
            elif isinstance(v, tuple):
                pic = self.drawing(fr, lambda v=v: cut(ras_scene(*v), True), 95, w)
            else:
                pic = self.drawing(fr, lambda v=v: cut(fin_dialog_scene(v), False), 95, w)
            pic.pack()
            c = next((c for c in d.choices if c.key == k), None)
            text = c.label if c else d.custom.label_of(float(k.removeprefix(d.custom.prefix)))
            lab = ttk.Label(fr, text=text + ("  (recommended)" if k == d.recommended else ""), wraplength=w,
                            style="Dim.TLabel" if k != key else "TLabel")
            lab.pack(anchor="w")
            for x in (fr, pic, lab):
                x.bind("<Button-1>", lambda _e, k=k: self._pick(k))
        box.pack(fill="x", pady=(6, 0), before=self.preview_box)

    def _or_view(self, target: str):
        """The OpenRocket drawing with the choice's component thick; a stage or a base has no component of
        that name, so then the components under the recommended preview's blue parts are."""
        s, d = self.session, self.pending.decision
        sc = or_scene(s.rocket, target)
        if any(getattr(it, "width", 1) == 2 for it in sc.items):
            return sc
        rec = self._preview(d.recommended)
        if isinstance(rec, str):
            return sc
        parts = rec.design.parts
        return or_scene(s.rocket, "", or_comps(s.rocket, parts, target_parts(s.rocket, parts, d.id)))

    def _chosen_key(self) -> str | None:
        """The selected answer, or None (with the reason in the status line) for a bad number."""
        key = self.choice_var.get()
        if key == "#custom":
            cu = self.pending.decision.custom
            key = cu.key((self.custom_var.get().split() or [""])[0])  # a preset reads "20   (0.27 in long)"
            if key is None:
                self.status.set(f"Give a {cu.label.lower()} from {cu.lo:g} to {cu.hi:g} {cu.unit}.")
            return key
        if key != "#number":
            return key
        u, k = self.unit
        try:
            v = float(self.number_var.get()) / k  # the answer is always inches, like the .CDX1
        except ValueError:
            v = float("nan")
        lim = self.pending.limit
        if not (v > 0 and (lim is None or v <= lim)):
            self.status.set(f"Give a diameter more than 0{f' and at most {lim * k:g}' if lim else ''} {u}, "
                            "or pick unknown.")
            return None
        return f"{v:g}"

    def _blue(self, d, key: str, res: ConversionResult) -> set[int]:
        """The parts drawn blue for option `key`: those that differ from the other options. None for a question
        that only changes settings (12-03: the nozzle question turned the BoatTail blue)."""
        others = [r.design.parts for k, r in self.previews.items() if k != key and not isinstance(r, str)]
        return changed_parts(res.design.parts, others)

    @staticmethod
    def _close_box(scenes: list) -> tuple[float, float, float, float] | None:
        """Close-up box of the upper edge where the scenes differ, with a little of the parts
        around it (half the local radius); None when the difference already spans much of the rocket (the whole view shows it)."""
        box = diff_box(scenes)
        if not box:
            return None
        x0, _, x1, _ = scenes[0].bounds()
        if box[2] - box[0] > 0.4 * (x1 - x0) or box[3] - box[1] > 0.03 * (x1 - x0):
            return None  # 12-04: a change this tall (tube fins added) is seen whole; a close-up only cuts it
        size = 0.5 * box[3]  # half the radius there: the edge and a little either side
        if box[2] - box[0] > 4 * size:
            # a long run (the whole can 0.08 in narrower) would be a thin line: show where it starts
            box = (box[0], box[1], box[0] + 2 * size, box[3])
        return close_up(box, size)

    def _preview(self, key: str) -> ConversionResult | str:
        """The conversion with this option picked (or why it fails), worked out once per option and kept."""
        if key not in self.previews:
            self.previews[key] = self.session.preview(self.pending.decision.id, key)
        return self.previews[key]

    def update_preview(self) -> None:
        """Show the RASAero II design the selected option gives."""
        for box in (self.preview_box, self.settings_box):
            for w in box.winfo_children():
                w.destroy()
        d = self.pending.decision
        key = self._chosen_key()
        if key is None:
            return
        self.status.set(f"Choice {self.session.asked() + 1}")
        if d.custom and d.custom.key(key):
            # the dropdown and the length follow whichever answer is picked
            angle = float(d.custom.key(key).removeprefix(d.custom.prefix))
            self.custom_var.set(f"{angle:g}")
            if d.custom.rise > 0:
                self.length_var.set(f"{d.custom.length(angle) * self.unit[1]:.4g}")
        self._options(d, key)
        picked = next((c for c in d.choices if c.key == key), None)
        self.detail_var.set(picked.detail if picked else "")
        if key in self.radios:  # newbie review 12-04: under its own option, not under the last one
            self.detail_label.pack_configure(after=self.radios[key])
        res = self._preview(key)
        if isinstance(res, str):
            ttk.Label(self.preview_box, text=res, wraplength=WRAP).pack(anchor="w")
            return
        rec = self._preview(d.recommended)
        hl = self._blue(d, key, res)

        left = ttk.Frame(self.preview_box)  # packed after the dialog below, so a narrow window shrinks the drawing

        zoomed = []

        def main():
            # a small change (a 0.15 in ramp) on a long rocket: a close-up of where the options differ (12-04)
            sc = ras_scene(res.design, hl)
            alts = [ras_scene(r.design) for r in self.previews.values() if not isinstance(r, str)]
            box = self._close_box(alts if len(alts) > 1 else [sc])
            if box:
                zoomed.append(zoom(sc, box, pad=0.15).view)
            return sc
        self.drawing(left, main, 230).pack(fill="both", expand=True)
        if zoomed:
            x0, _, x1, y1 = zoomed[0]

            def where():
                # the whole rocket, with the close-up's place boxed in red: where on the rocket this is
                sc = ras_scene(res.design, hl)
                sc.grid, sc.margin = None, (4, 6, 4, 6)
                sc.add(Poly([(x0, 0), (x1, 0), (x1, y1), (x0, y1)], "#d00000", width=2))
                return sc
            self.drawing(left, where, 44).pack(fill="x", pady=(2, 0))
        others = [r.design.parts for r in self.previews.values() if not isinstance(r, str)]
        if hl:
            note = "Blue = what this choice changes" + (" (close-up; red box = where)." if zoomed else ".")
        elif any(o != res.design.parts for o in others):
            note = "This choice leaves out what the other options draw in blue."  # 12-04: 'drop' said "same rocket"
        else:
            note = "Same rocket for every option: only the settings change."
        if note:
            ttk.Label(left, text=note, style="Dim.TLabel").pack(anchor="w")
        settings = design_settings(res)
        alts = [design_settings(r) for r in self.previews.values() if not isinstance(r, str)]
        # only the settings the options change (12-03: the same full list on every page was noise)
        differ = {name for i, (name, v) in enumerate(settings)
                  if name != "Parts" and any(i < len(a) and a[i][1] != v for a in alts)}
        changed = set()
        if not isinstance(rec, str):
            changed = {k for (k, v), (_, v0) in zip(settings, design_settings(rec)) if v != v0}
        if differ:
            self.field_rows(self.settings_box, [r for r in settings if r[0] in differ], changed).pack(anchor="w")
            self.settings_box.pack(fill="x", pady=(8, 0))
        else:
            self.settings_box.pack_forget()

        # the RAS dialog of the part this choice is about, like opening it in RASAero II
        fin_choice = d.id.startswith(FIN_IDS)
        part = self._dialog_part(d, res, hl)
        if part is None:
            left.pack(side="left", fill="both", expand=True)
            return
        right = ttk.LabelFrame(self.preview_box, text=f"RASAero II {part.kind} dialog", padding=4)
        right.pack(side="right", fill="y", padx=(6, 0))
        left.pack(side="left", fill="both", expand=True)
        if part.fin is not None and fin_choice:
            ttk.Label(right, text="Fins").pack(anchor="w")
            self.field_rows(right, fin_fields(part)).pack(anchor="w")
            self.drawing(right, lambda: fin_dialog_scene(part), 200, 220).pack(pady=(4, 0))
        else:
            self.field_rows(right, part_fields(part)).pack(anchor="w")
            if part.kind == "NoseCone":
                self.drawing(right, lambda: nose_dialog_scene(part), 120, 260).pack(pady=(4, 0))

    def show_ready(self) -> None:
        """Every choice and its answer in one table, before converting."""
        s = self.session
        self.final = s.result
        self._clear("ready", back=True, nxt=True, next_text="Convert >")
        took = sum(1 for d in self.final.decisions if (d.asked or d.numeric) and d.id not in s.answers)
        self.status.set(f"{s.asked()} choices answered" + (f", {took} took the recommendation" if took else "")
                        + ". Convert shows OpenRocket next to RASAero II.")
        lf = ttk.LabelFrame(self.body, text="Your answers", padding=4)
        lf.pack(fill="both", expand=True)
        tv = ttk.Treeview(lf, columns=("choice", "answer"), show="headings", height=12)
        tv.heading("choice", text="Choice")
        tv.heading("answer", text="Answer")
        tv.column("choice", width=520)
        tv.column("answer", width=520)
        for dec in self.final.decisions:
            if dec.id in s.answers or dec.asked or dec.numeric:  # one-choice questions are never asked
                ans = dec.choice(dec.chosen).label if dec.chosen in [c.key for c in dec.choices] else dec.chosen
                tv.insert("", "end", values=(dec.title, ans if dec.id in s.answers else f"{ans}  (recommended)"))
        sb = ttk.Scrollbar(lf, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")

    def show_compare(self) -> None:
        """The warnings and notes, OpenRocket next to RASAero II, and the log checkbox; Next saves."""
        s, res = self.session, self.final
        self._clear("compare", back=True, nxt=True, next_text="Save...")
        self.status.set("Compare, then save. Nothing is written yet.")
        self._not_transferred(res.issues)
        a = ttk.LabelFrame(self.body, text="OpenRocket (original)", padding=4)
        a.pack(fill="both", expand=True)
        self.drawing(a, lambda: or_scene(s.rocket), 200).pack(fill="both", expand=True)
        b = ttk.LabelFrame(self.body, text="RASAero II (converted)", padding=4)
        b.pack(fill="both", expand=True, pady=(6, 0))
        self.drawing(b, lambda: ras_scene(res.design), 220).pack(fill="both", expand=True)

        # the save button is the big one at the bottom right; this row shows what was written (and ui2's extras)
        row = ttk.Frame(self.body)
        row.pack(anchor="w", pady=6)
        self.saved_var = tk.StringVar()
        # kept across pages and files: whoever turns the log off once usually wants it off
        if not hasattr(self, "log_var"):
            self.log_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Also write the .log (every choice and what changed)",
                        variable=self.log_var).pack(side="left")
        ttk.Label(row, textvariable=self.saved_var, wraplength=850).pack(side="left", padx=8)

    # user 12-03: one rectangle per item like OpenRocket's warning list: red = major / error, yellow = warning,
    # grey = note. (fill, border, tag)
    BOX = {"error": ("#f8d0d0", "#c0392b", "ERROR"), "major": ("#f8d0d0", "#c0392b", "MAJOR"),
           "warn": ("#fff4c2", "#d9a400", "WARNING"), "info": ("#f2f2f2", "#b0b0b0", "NOTE")}

    def _not_transferred(self, issues) -> None:
        """Every warning and note, worst first, each in its own coloured box, in a short scrolling list."""
        rank = {"error": 0, "major": 1, "warn": 2, "info": 3}
        items = sorted(issues.issues, key=lambda i: rank[i.level])
        self.issue_boxes = []  # (level, label) per box, for the tests and the screenshot checker
        if not items:
            return
        n = {lv: sum(i.level == lv for i in items) for lv in rank}
        head = ", ".join(f"{c} {w}" for c, w in ((n["error"] + n["major"], "major"), (n["warn"], "warnings"),
                                                  (n["info"], "notes")) if c)
        lf = ttk.LabelFrame(self.body, text=f"Warnings ({head})", padding=2)
        lf.pack(fill="x", pady=(0, 6))
        cv = tk.Canvas(lf, height=min(len(items), 6) * 27, highlightthickness=0)
        inner = tk.Frame(cv)
        win = cv.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        if len(items) > 6:
            sb = ttk.Scrollbar(lf, orient="vertical", command=cv.yview)
            cv.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            # the wheel scrolls the list while the pointer is over it
            wheel = lambda e: cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
            for w in (cv, inner):
                w.bind("<MouseWheel>", wheel)
        cv.pack(side="left", fill="x", expand=True)
        for i in items:
            fill, edge, tag = self.BOX[i.level]
            box = tk.Frame(inner, bg=fill, highlightbackground=edge, highlightthickness=1)
            box.pack(fill="x", pady=1, padx=1)
            tk.Label(box, text=tag, bg=fill, fg=edge, width=8, anchor="w",
                     font=("TkDefaultFont", 8, "bold")).pack(side="left", padx=(4, 0))
            lab = tk.Label(box, text=f"{i.component}: {i.message}", bg=fill, anchor="w", justify="left",
                           font=("TkDefaultFont", 9))
            lab.pack(side="left", fill="x", expand=True, padx=(2, 4), pady=2)
            box.bind("<Configure>", lambda e, l=lab: l.configure(wraplength=max(e.width - 90, 200)))
            if len(items) > 6:
                for w in (box, lab):
                    w.bind("<MouseWheel>", wheel)
            self.issue_boxes.append((i.level, lab))

    def save(self, out: str | Path | None = None) -> None:
        """Write the .CDX1 and its .log (same files as the command line)."""
        src = self.session.path
        if out is None:
            out = filedialog.asksaveasfilename(
                title="Save RASAero II design", defaultextension=".CDX1", initialdir=str(src.parent),
                initialfile=src.stem + ".CDX1", filetypes=[("RASAero II design", "*.CDX1")],
            )  # the Tk dialog asks before overwriting
            if not out:
                return
        out = Path(out)
        if out.resolve() == src.resolve():
            self.saved_var.set("That would overwrite the .ork; pick another name.")
            return
        try:
            msg = cli.write_outputs(self.final, src, out, log=self.log_var.get())
        except OSError as e:
            self.saved_var.set(f"Could not write: {e}")
            return
        self.saved_var.set(msg.removeprefix("or2ras: "))
        self.saved_out = out  # the path written, also when it was picked in the dialog (version 2's Open folder)
