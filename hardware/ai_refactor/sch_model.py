"""Read-side model of a KiCad schematic sheet: parts, absolute pin positions,
wires, labels, junctions, and per-sheet connectivity. Stdlib only.

Coordinates are in mm, schematic space (y down), rounded to 1e-4.
"""
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from sexpr import Node, dump, parse

GRID_MM = 1.27


def r4(v):
    return round(v + 0.0, 4)


def pt(x, y):
    return (r4(x), r4(y))


# ---------------------------------------------------------------- data types
@dataclass
class LibPin:
    number: str
    name: str
    etype: str          # power_in, passive, bidirectional ...
    x: float            # library coords (y up), connection end of the pin
    y: float
    angle: float        # direction the pin points from its end toward the body
    length: float
    hidden: bool
    unit: int           # 0 = all units
    style: int          # 0 = all body styles
    node: Node = field(repr=False, default=None)


@dataclass
class Part:
    ref: str
    lib_id: str
    value: str
    x: float
    y: float
    rot: float
    mirror: str         # '', 'x' or 'y'
    unit: int
    lib_key: str = ""   # key into lib_symbols (lib_name if set, else lib_id)
    node: Node = field(repr=False, default=None)

    @property
    def is_power(self):
        return self.ref.startswith("#")


@dataclass
class PartPin:
    part: Part
    pin: LibPin
    at: tuple            # schematic coords of the connection point

    @property
    def key(self):
        return f"{self.part.ref}.{self.pin.number}"


@dataclass
class Wire:
    a: tuple
    b: tuple
    kind: str            # 'wire' or 'bus'
    node: Node = field(repr=False, default=None)


@dataclass
class Label:
    name: str
    kind: str            # label, global_label, hierarchical_label
    at: tuple
    rot: float
    node: Node = field(repr=False, default=None)


# ---------------------------------------------------------------- transforms
def lib_to_sch(lx, ly, part):
    """Library point (y up) -> schematic point, applying the part's rotation/mirror.

    KiCad: flip y, rotate by `rot` (counter-clockwise on screen), then mirror.
    """
    x, y = lx, -ly
    a = math.radians(part.rot)
    c, s = round(math.cos(a)), round(math.sin(a))
    x, y = x * c + y * s, -x * s + y * c
    if part.mirror == "x":
        y = -y
    elif part.mirror == "y":
        x = -x
    return pt(part.x + x, part.y + y)


# ---------------------------------------------------------------- sheet model
class Sheet:
    def __init__(self, path):
        self.path = Path(path)
        with open(self.path, encoding="utf-8", newline="") as f:   # keep CRLF/LF as-is
            self.text = f.read()
        self.tree = parse(self.text)
        self.root = self.tree.items[0]          # (kicad_sch ...)
        self._load()

    def reload(self):
        """Rebuild the model from the (edited) tree."""
        self._load()

    # .... loading
    def _load(self):
        self.lib = {}                            # lib_id -> list[LibPin]
        ls = self.root.first("lib_symbols")
        for sym in (ls.children("symbol") if ls else []):
            self.lib[sym.arg(0)] = list(lib_pins(sym))

        self.parts, self.wires, self.labels = [], [], []
        self.junctions, self.no_connects, self.bus_entries = [], [], []
        for n in self.root.children():
            h = n.head
            if h == "symbol":
                self.parts.append(part_from(n))
            elif h in ("wire", "bus"):
                xy = n.first("pts").children("xy")
                self.wires.append(Wire(pt(*xy[0].nums()), pt(*xy[-1].nums()), h, n))
            elif h in ("label", "global_label", "hierarchical_label"):
                at = n.first("at").nums()
                self.labels.append(Label(n.arg(0), h, pt(at[0], at[1]), at[2] if len(at) > 2 else 0, n))
            elif h == "junction":
                self.junctions.append(pt(*n.first("at").nums()[:2]))
            elif h == "no_connect":
                self.no_connects.append(pt(*n.first("at").nums()[:2]))
            elif h == "bus_entry":
                at = n.first("at").nums()
                sz = n.first("size").nums()
                self.bus_entries.append((pt(at[0], at[1]), pt(at[0] + sz[0], at[1] + sz[1]), n))

    def save(self, path=None):
        out = dump(self.tree)
        if "\r\n" in self.text:          # new items are written with \n; match the file
            out = re.sub(r"(?<!\r)\n", "\r\n", out)
        with open(path or self.path, "w", encoding="utf-8", newline="") as f:
            f.write(out)

    # .... queries
    def part(self, ref):
        for p in self.parts:
            if p.ref == ref:
                return p
        raise KeyError(ref)

    def pins(self, part=None):
        """All placed pins (or one part's) with schematic positions."""
        out = []
        for p in ([part] if part else self.parts):
            for lp in self.lib.get(p.lib_key, []):
                if lp.unit not in (0, p.unit) or lp.style not in (0, 1):
                    continue
                out.append(PartPin(p, lp, lib_to_sch(lp.x, lp.y, p)))
        return out

    def body_bbox(self, part):
        """Approximate bounding box of a part (graphics + pins) in schematic coords."""
        xs, ys = [], []
        sym = self._lib_node(part.lib_key)
        if sym is not None:
            for n in sym.walk():
                if n.head in ("xy", "start", "end", "center", "mid") and len(n.nums()) >= 2:
                    x, y = lib_to_sch(*n.nums()[:2], part)
                    xs.append(x)
                    ys.append(y)
        for pp in self.pins(part):
            xs.append(pp.at[0])
            ys.append(pp.at[1])
        if not xs:
            return (part.x, part.y, part.x, part.y)
        return (min(xs), min(ys), max(xs), max(ys))

    def _lib_node(self, lib_id):
        ls = self.root.first("lib_symbols")
        for sym in (ls.children("symbol") if ls else []):
            if sym.arg(0) == lib_id:
                return sym
        return None

    # .... connectivity
    def connectivity(self, merge_labels=True):
        """Group this sheet's connection points into nets.

        Returns list of dicts: {'pins': set('REF.PIN'), 'labels': set(names),
        'power': set(net names from power symbols), 'points': set(xy)}.
        Local labels with the same name are merged (unless merge_labels=False, which
        gives the purely wired "islands"); global/power names are kept for
        cross-sheet merging by the caller.
        """
        uf = _UF()
        points = set()
        pins = self.pins()
        segs = [w for w in self.wires if w.kind == "wire"]
        for w in segs:
            uf.union(w.a, w.b)
            points.update((w.a, w.b))
        conn_pts = [pp.at for pp in pins] + [l.at for l in self.labels] + self.junctions
        conn_pts += [w.a for w in segs] + [w.b for w in segs]
        for p in conn_pts:
            uf.find(p)
            for w in segs:
                if on_segment(p, w.a, w.b):
                    uf.union(p, w.a)
        # local labels with same name connect within the sheet
        by_name = {}
        for l in self.labels:
            if l.kind == "label":
                by_name.setdefault(l.name, []).append(l.at)
        for pts_ in (by_name.values() if merge_labels else []):
            for p in pts_[1:]:
                uf.union(pts_[0], p)

        groups = {}
        def g(p):
            return groups.setdefault(uf.find(p), {"pins": set(), "labels": set(),
                                                 "globals": set(), "power": set(), "points": set(),
                                                 "label_points": set()})
        for pp in pins:
            grp = g(pp.at)
            grp["points"].add(pp.at)
            if pp.part.is_power:
                # Power symbols name a global net through their power_in pin.
                # PWR_FLAG (power_out pin) only marks a net as driven.
                if pp.pin.etype == "power_in":
                    grp["power"].add(pp.part.value)
            else:
                grp["pins"].add(pp.key)
        for l in self.labels:
            grp = g(l.at)
            grp["label_points"].add(l.at)
            (grp["labels"] if l.kind == "label" else grp["globals"]).add(l.name)
        return list(groups.values())


class _UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def on_segment(p, a, b, eps=1e-3):
    (px, py), (ax, ay), (bx, by) = p, a, b
    if min(ax, bx) - eps <= px <= max(ax, bx) + eps and min(ay, by) - eps <= py <= max(ay, by) + eps:
        return abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) < eps * max(1, abs(bx - ax) + abs(by - ay))
    return False


# ---------------------------------------------------------------- helpers
def lib_pins(sym):
    """Yield LibPins of a lib_symbols entry, from its NAME_unit_style sub-symbols."""
    name = sym.arg(0).split(":")[-1]
    for sub in [sym] + sym.children("symbol"):
        unit = style = 0
        if sub is not sym:
            tail = sub.arg(0)[len(name):].lstrip("_") if sub.arg(0).startswith(name) else sub.arg(0)
            bits = tail.rsplit("_", 2)[-2:]
            try:
                unit, style = int(bits[0]), int(bits[1])
            except (ValueError, IndexError):
                pass
        for pin in sub.children("pin"):
            at = pin.first("at").nums()
            yield LibPin(
                number=pin.first("number").arg(0),
                name=pin.first("name").arg(0),
                etype=pin.arg(0),
                x=at[0], y=at[1], angle=at[2] if len(at) > 2 else 0,
                length=(pin.first("length").nums() or [0])[0],
                hidden=any(a.raw == "hide" for a in pin.atoms()) or
                       (pin.first("hide") is not None and pin.first("hide").arg(0) != "no"),
                unit=unit, style=style, node=pin)


def part_from(n):
    at = n.first("at").nums()
    m = n.first("mirror")
    unit = n.first("unit")
    lib_name = n.first("lib_name")
    lib_id = n.first("lib_id").arg(0)
    return Part(lib_key=lib_name.arg(0) if lib_name else lib_id, ref=n.prop("Reference") or "", lib_id=n.first("lib_id").arg(0),
                value=n.prop("Value") or "", x=at[0], y=at[1],
                rot=at[2] if len(at) > 2 else 0, mirror=m.arg(0) if m else "",
                unit=int(unit.nums()[0]) if unit else 1, node=n)


def load_project(top):
    """Return {sheet_file_name: Sheet} for the top sheet and every sub-sheet it references."""
    top = Path(top)
    sheets = {top.name: Sheet(top)}
    for s in sheets[top.name].root.children("sheet"):
        f = s.prop("Sheetfile")
        if f and f not in sheets:
            sheets[f] = Sheet(top.parent / f)
    return sheets


def partition(sheet):
    """Comparable connectivity of one sheet: set of frozensets of 'REF.PIN',
    'label:NAME', 'global:NAME' and 'power:NAME' members (wires/points ignored).

    Groups sharing a global label or power name are merged: they are one net
    whether or not a wire joins them, so wiring two +3V3 islands together (or
    splitting them) doesn't count as a change."""
    groups = []
    for g in sheet.connectivity():
        members = set(g["pins"]) | {f"label:{n}" for n in g["labels"]} \
            | {f"global:{n}" for n in g["globals"]} | {f"power:{n}" for n in g["power"]}
        if members:
            groups.append(members)
    uf = _UF()
    for i, m in enumerate(groups):
        uf.find(("G", i))
        for x in m:
            if x.startswith(("global:", "power:")):
                uf.union(("G", i), ("N", x))
    merged = {}
    for i, m in enumerate(groups):
        merged.setdefault(uf.find(("G", i)), set()).update(m)
    return {frozenset(m) for m in merged.values()}
