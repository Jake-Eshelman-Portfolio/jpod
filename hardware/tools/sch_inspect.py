#!/usr/bin/env python3
"""
Read-only geometry inspector for KiCad 10 schematic sheets (.kicad_sch).

Why this exists: in KiCad a wire is connected to a pin only when one of its
endpoints lands *exactly* on the pin's connection point. When a symbol is moved
(e.g. snapped onto the 1.27 mm grid) every attached wire end must move with it.
Working those coordinates out by hand (with rotation, mirroring and the library's
Y-up coordinate system) is error-prone, so this tool computes them instead.

This tool never writes to any file.

Usage:
  python sch_inspect.py pins    <sheet.kicad_sch> <REF> [--json]
  python sch_inspect.py offgrid <sheet.kicad_sch> [--json] [--summary]
  python sch_inspect.py at      <sheet.kicad_sch> <x_mm> <y_mm> [--json]
  python sch_inspect.py symbols <sheet.kicad_sch> [--json]

All coordinates are millimetres in the schematic's frame (Y grows downward).
Internally coordinates are integers in KiCad's schematic unit (1 IU = 100 nm =
0.0001 mm), so comparisons are exact.

The pin transform (rotate in the schematic frame, then mirror) is verified against
KiCad's own netlist by hardware/tools/tests/test_sch_inspect.py; do not change it
without re-running that test.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

IU_PER_MM = 10000          # KiCad schematic internal unit: 100 nm
GRID_IU = 12700            # 1.27 mm (50 mil) connection grid


# --------------------------------------------------------------------------- #
# S-expression parsing
# --------------------------------------------------------------------------- #
class Sym(str):
    """An unquoted atom (e.g. `wire`, `yes`, `1.27`)."""


_TOKEN_RE = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}


def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), s)


def parse_sexpr(text: str):
    """Parse one S-expression document into nested lists of str/Sym."""
    stack: list[list] = [[]]
    pos = 0
    n = len(text)
    while pos < n:
        m = _TOKEN_RE.match(text, pos)
        if not m:
            if text[pos:].strip() == "":
                break
            raise ValueError(f"S-expression parse error at offset {pos}: {text[pos:pos+40]!r}")
        pos = m.end()
        lp, rp, qstr, atom = m.groups()
        if lp:
            stack.append([])
        elif rp:
            if len(stack) < 2:
                raise ValueError(f"unbalanced ')' at offset {pos}")
            done = stack.pop()
            stack[-1].append(done)
        elif qstr is not None:
            stack[-1].append(_unescape(qstr))
        elif atom is not None:
            stack[-1].append(Sym(atom))
    if len(stack) != 1:
        raise ValueError("unbalanced '(' (unexpected end of file)")
    if len(stack[0]) != 1:
        raise ValueError(f"expected exactly one top-level expression, found {len(stack[0])}")
    return stack[0][0]


def head(node) -> str | None:
    return node[0] if isinstance(node, list) and node and isinstance(node[0], Sym) else None


def children(node, name: str):
    return [c for c in node[1:] if isinstance(c, list) and head(c) == name]


def child(node, name: str):
    found = children(node, name)
    return found[0] if found else None


# --------------------------------------------------------------------------- #
# Units
# --------------------------------------------------------------------------- #
def to_iu(v) -> int:
    return int(round(float(v) * IU_PER_MM))


def iu_to_mm(v: int) -> float:
    return round(v / IU_PER_MM, 4)


def mm_str(v: int) -> str:
    """Format an IU value as a millimetre string the way it should be written into a .kicad_sch."""
    s = f"{v / IU_PER_MM:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def snap_iu(v: int) -> int:
    """Nearest point on the 1.27 mm grid (ties away from zero, deterministic)."""
    q, r = divmod(abs(v), GRID_IU)
    snapped = (q + (1 if 2 * r >= GRID_IU else 0)) * GRID_IU
    return snapped if v >= 0 else -snapped


def on_grid(v: int) -> bool:
    return v % GRID_IU == 0


def pt_on_grid(p: tuple[int, int]) -> bool:
    return on_grid(p[0]) and on_grid(p[1])


def fmt_pt(p: tuple[int, int]) -> str:
    return f"({iu_to_mm(p[0])}, {iu_to_mm(p[1])})"


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
@dataclass
class LibPin:
    number: str
    name: str
    unit: int          # 0 = common to all units
    body_style: int    # 0 = common to all body styles
    x: int             # library frame (Y up), IU
    y: int
    angle: int = 0     # direction from the connection point towards the body, library frame



@dataclass
class PinPos:
    number: str
    name: str
    x: float
    y: float
    on_grid: bool


@dataclass
class SymbolInst:
    ref: str
    lib_id: str
    lib_key: str
    uuid: str
    at: tuple[int, int]
    rot: int
    mirror: str | None
    unit: int
    body_style: int
    is_power: bool
    pins: list[tuple[str, str, tuple[int, int]]] = field(default_factory=list)  # (num, name, abs pos)
    # pin number -> unit vector (schematic frame, Y down) pointing from the pin end into the body
    pin_dirs: dict[str, tuple[int, int]] = field(default_factory=dict)


@dataclass
class Item:
    kind: str                # wire, junction, no_connect, label, global_label, ...
    uuid: str
    points: list[tuple[int, int]]   # connection points
    text: str = ""


@dataclass
class Sheet:
    path: Path
    symbols: list[SymbolInst]
    items: list[Item]
    wires: list[tuple[tuple[int, int], tuple[int, int], str]]   # (a, b, uuid)
    nongrid_lib_symbols: dict[str, list[str]]  # lib_key -> pins whose lib offset is off-grid


def transform_pin(px: int, py: int, rot: int, mirror: str | None) -> tuple[int, int]:
    """Map a library-frame pin offset (Y up) to a schematic-frame offset (Y down).

    Convention (verified against KiCad netlists by test_sch_inspect.py):
      1. flip Y (library Y-up -> schematic Y-down)
      2. rotate counter-clockwise *as seen on screen* by `rot` degrees
      3. mirror: `x` flips vertically (y -> -y), `y` flips horizontally (x -> -x)
    """
    x, y = px, -py
    r = rot % 360
    if r == 0:
        rx, ry = x, y
    elif r == 90:
        rx, ry = y, -x
    elif r == 180:
        rx, ry = -x, -y
    elif r == 270:
        rx, ry = -y, x
    else:
        raise ValueError(f"unsupported symbol rotation {rot} (only multiples of 90 occur in KiCad schematics)")
    if mirror == "x":
        ry = -ry
    elif mirror == "y":
        rx = -rx
    elif mirror is not None:
        raise ValueError(f"unknown mirror axis {mirror!r}")
    return rx, ry


def _xy(node) -> tuple[int, int]:
    return to_iu(node[1]), to_iu(node[2])


def _prop(node, key: str) -> str | None:
    for p in children(node, "property"):
        if len(p) > 2 and p[1] == key:
            return p[2]
    return None


def _int_child(node, name: str, default: int) -> int:
    c = child(node, name)
    return int(c[1]) if c is not None else default


def _lib_pins(lib_symbols, lib_key: str) -> list[LibPin]:
    entry = None
    for s in children(lib_symbols, "symbol"):
        if s[1] == lib_key:
            entry = s
            break
    if entry is None:
        raise KeyError(f"lib_symbols has no entry {lib_key!r}")
    if child(entry, "extends") is not None:
        raise NotImplementedError(f"lib symbol {lib_key!r} uses (extends ...); not supported, refusing to guess")
    pins: list[LibPin] = []

    def collect(node, unit: int, style: int):
        for p in children(node, "pin"):
            at = child(p, "at")
            num = child(p, "number")
            nm = child(p, "name")
            pins.append(LibPin(number=str(num[1]) if num else "", name=str(nm[1]) if nm else "",
                               unit=unit, body_style=style, x=to_iu(at[1]), y=to_iu(at[2]),
                               angle=int(round(float(at[3]))) % 360 if len(at) > 3 else 0))

    collect(entry, 0, 0)
    for sub in children(entry, "symbol"):
        m = re.search(r"_(\d+)_(\d+)$", sub[1])
        if not m:
            raise ValueError(f"unexpected sub-symbol name {sub[1]!r} in {lib_key!r}")
        collect(sub, int(m.group(1)), int(m.group(2)))
    return pins


def load_sheet(path: str | Path) -> Sheet:
    path = Path(path)
    root = parse_sexpr(path.read_text(encoding="utf-8"))
    if head(root) != "kicad_sch":
        raise ValueError(f"{path} is not a kicad_sch file")
    lib_symbols = child(root, "lib_symbols")
    pin_cache: dict[str, list[LibPin]] = {}
    nongrid: dict[str, list[str]] = {}

    symbols: list[SymbolInst] = []
    items: list[Item] = []
    wires = []

    for node in root[1:]:
        h = head(node)
        if h == "symbol":
            lib_id = child(node, "lib_id")[1]
            ln = child(node, "lib_name")
            lib_key = ln[1] if ln is not None else lib_id
            at = child(node, "at")
            mir = child(node, "mirror")
            unit = _int_child(node, "unit", 1)
            style = _int_child(node, "body_style", _int_child(node, "convert", 1))
            ref = _prop(node, "Reference") or "?"
            if lib_key not in pin_cache:
                pin_cache[lib_key] = _lib_pins(lib_symbols, lib_key)
                bad = [p.number for p in pin_cache[lib_key] if not (on_grid(p.x) and on_grid(p.y))]
                if bad:
                    nongrid[lib_key] = bad
            ax, ay = _xy(at)
            rot = int(round(float(at[3]))) if len(at) > 3 else 0
            inst = SymbolInst(ref=ref, lib_id=lib_id, lib_key=lib_key, uuid=str(child(node, "uuid")[1]),
                              at=(ax, ay), rot=rot, mirror=str(mir[1]) if mir is not None else None,
                              unit=unit, body_style=style, is_power=ref.startswith("#"))
            for lp in pin_cache[lib_key]:
                if lp.unit not in (0, unit) or lp.body_style not in (0, style):
                    continue
                dx, dy = transform_pin(lp.x, lp.y, inst.rot, inst.mirror)
                inst.pins.append((lp.number, lp.name, (ax + dx, ay + dy)))
                ux, uy = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[lp.angle]   # library frame, Y up
                inst.pin_dirs[lp.number] = transform_pin(ux, uy, inst.rot, inst.mirror)
            symbols.append(inst)
        elif h in ("wire", "bus"):
            pts = [_xy(p) for p in child(node, "pts")[1:] if head(p) == "xy"]
            uid = str(child(node, "uuid")[1])
            items.append(Item(kind=h, uuid=uid, points=pts))
            if h == "wire":
                wires.append((pts[0], pts[-1], uid))
        elif h in ("junction", "no_connect"):
            items.append(Item(kind=h, uuid=str(child(node, "uuid")[1]), points=[_xy(child(node, "at"))]))
        elif h in ("label", "global_label", "hierarchical_label", "directive_label", "netclass_flag"):
            items.append(Item(kind=h, uuid=str(child(node, "uuid")[1]), points=[_xy(child(node, "at"))],
                              text=str(node[1])))
        elif h == "bus_entry":
            x, y = _xy(child(node, "at"))
            size = child(node, "size")
            items.append(Item(kind=h, uuid=str(child(node, "uuid")[1]),
                              points=[(x, y), (x + to_iu(size[1]), y + to_iu(size[2]))]))
        elif h == "sheet":
            sheet_name = _prop(node, "Sheetname") or ""
            for p in children(node, "pin"):
                items.append(Item(kind="sheet_pin", uuid=str(child(p, "uuid")[1]),
                                  points=[_xy(child(p, "at"))], text=f"{sheet_name}/{p[1]}"))
    return Sheet(path=path, symbols=symbols, items=items, wires=wires, nongrid_lib_symbols=nongrid)


# --------------------------------------------------------------------------- #
# Queries
# --------------------------------------------------------------------------- #
def _on_segment_interior(p, a, b) -> bool:
    (px, py), (ax, ay), (bx, by) = p, a, b
    if p == a or p == b:
        return False
    if (bx - ax) * (py - ay) - (by - ay) * (px - ax) != 0:
        return False
    return min(ax, bx) <= px <= max(ax, bx) and min(ay, by) <= py <= max(ay, by)


def find_symbol(sheet: Sheet, ref: str) -> list[SymbolInst]:
    return [s for s in sheet.symbols if s.ref == ref]


def things_at(sheet: Sheet, p: tuple[int, int], exclude: tuple | None = None) -> list[dict]:
    """Everything whose connection point is exactly p, plus wires passing through p."""
    out = []
    for s in sheet.symbols:
        for num, name, pos in s.pins:
            if pos == p and exclude != ("pin", s.uuid, num):
                out.append({"kind": "power_pin" if s.is_power else "pin", "ref": s.ref, "pin": num,
                            "name": name, "uuid": s.uuid})
    for it in sheet.items:
        if it.kind in ("wire", "bus"):
            a, b = it.points[0], it.points[-1]
            if p in (a, b):
                out.append({"kind": f"{it.kind}_end", "uuid": it.uuid,
                            "from": fmt_pt(a), "to": fmt_pt(b)})
            elif _on_segment_interior(p, a, b):
                out.append({"kind": f"{it.kind}_through", "uuid": it.uuid,
                            "from": fmt_pt(a), "to": fmt_pt(b)})
        elif p in it.points:
            d = {"kind": it.kind, "uuid": it.uuid}
            if it.text:
                d["text"] = it.text
            out.append(d)
    return out


def offgrid(sheet: Sheet) -> dict:
    """List every connection-relevant coordinate that is not on the 1.27 mm grid."""
    entries = []
    for s in sheet.symbols:
        if not pt_on_grid(s.at):
            entries.append({"kind": "symbol_origin", "ref": s.ref, "uuid": s.uuid, "at": fmt_pt(s.at)})
        for num, _name, pos in s.pins:
            if not pt_on_grid(pos):
                entries.append({"kind": "pin_end", "ref": s.ref, "pin": num, "uuid": s.uuid, "at": fmt_pt(pos)})
    for it in sheet.items:
        for p in (it.points if it.kind not in ("wire", "bus") else [it.points[0], it.points[-1]]):
            if not pt_on_grid(p):
                d = {"kind": it.kind if it.kind not in ("wire", "bus") else f"{it.kind}_end",
                     "uuid": it.uuid, "at": fmt_pt(p)}
                if it.text:
                    d["text"] = it.text
                entries.append(d)
    counts: dict[str, int] = {}
    for e in entries:
        counts[e["kind"]] = counts.get(e["kind"], 0) + 1
    return {
        "sheet": sheet.path.name,
        "total": len(entries),
        "counts": dict(sorted(counts.items())),
        "nongrid_lib_symbols": sheet.nongrid_lib_symbols,
        "entries": entries,
    }


def symbol_pins(sheet: Sheet, ref: str, attached: bool = False) -> list[dict]:
    insts = find_symbol(sheet, ref)
    if not insts:
        raise KeyError(f"no symbol with reference {ref!r} in {sheet.path.name}")
    out = []
    for s in insts:
        pins = []
        for n, nm, p in s.pins:
            d = asdict(PinPos(number=n, name=nm, x=iu_to_mm(p[0]), y=iu_to_mm(p[1]), on_grid=pt_on_grid(p)))
            if attached:
                d["attached"] = things_at(sheet, p, exclude=("pin", s.uuid, n))
            pins.append(d)
        snapped = (snap_iu(s.at[0]), snap_iu(s.at[1]))
        out.append({"ref": s.ref, "lib_id": s.lib_id, "uuid": s.uuid, "unit": s.unit,
                    "at": [iu_to_mm(s.at[0]), iu_to_mm(s.at[1])], "rot": s.rot, "mirror": s.mirror,
                    "origin_on_grid": pt_on_grid(s.at),
                    "snap_to": [mm_str(snapped[0]), mm_str(snapped[1])],
                    "snap_delta": [mm_str(snapped[0] - s.at[0]), mm_str(snapped[1] - s.at[1])],
                    "lib_pins_on_grid": s.lib_key not in sheet.nongrid_lib_symbols,
                    "pins": pins})
    return out


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pins", help="absolute pin endpoints of one symbol")
    p.add_argument("sheet"); p.add_argument("ref"); p.add_argument("--json", action="store_true")
    p.add_argument("--attached", action="store_true",
                   help="also list everything touching each pin end (wire ends with uuid, labels, other pins)")
    p = sub.add_parser("offgrid", help="connection points that are off the 1.27 mm grid")
    p.add_argument("sheet"); p.add_argument("--json", action="store_true")
    p.add_argument("--summary", action="store_true", help="counts only")
    p = sub.add_parser("at", help="everything at an exact point")
    p.add_argument("sheet"); p.add_argument("x", type=float); p.add_argument("y", type=float)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("symbols", help="all symbol instances with origin/rotation/mirror")
    p.add_argument("sheet"); p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    sheet = load_sheet(a.sheet)
    if a.cmd == "pins":
        data = symbol_pins(sheet, a.ref, attached=a.attached)
        if a.json:
            print(json.dumps(data, indent=2))
        else:
            for s in data:
                print(f"{s['ref']} ({s['lib_id']}) unit {s['unit']} at {tuple(s['at'])} rot {s['rot']} "
                      f"mirror {s['mirror']}  origin_on_grid={s['origin_on_grid']} "
                      f"lib_pins_on_grid={s['lib_pins_on_grid']}  uuid={s['uuid']}")
                if not s["origin_on_grid"]:
                    print(f"  snap origin to ({s['snap_to'][0]}, {s['snap_to'][1]}): "
                          f"move by dx={s['snap_delta'][0]} dy={s['snap_delta'][1]}")
                for pin in s["pins"]:
                    flag = "" if pin["on_grid"] else "   OFF-GRID"
                    print(f"  pin {pin['number']:>4} {pin['name'][:16]:<16} ({pin['x']}, {pin['y']}){flag}")
                    for t in pin.get("attached", []):
                        print("        - " + " ".join(f"{k}={v}" for k, v in t.items()))
                    if a.attached and not pin.get("attached"):
                        print("        - (nothing attached)")
    elif a.cmd == "offgrid":
        data = offgrid(sheet)
        if a.summary:
            data = {k: v for k, v in data.items() if k != "entries"}
        if a.json:
            print(json.dumps(data, indent=2))
        else:
            print(f"{data['sheet']}: {data['total']} off-grid connection points")
            for k, v in data["counts"].items():
                print(f"  {k:<16} {v}")
            if data["nongrid_lib_symbols"]:
                print("  library symbols with off-grid pin offsets (origin snapping cannot fix):")
                for k, v in data["nongrid_lib_symbols"].items():
                    print(f"    {k}: pins {', '.join(v)}")
            for e in data.get("entries", []):
                extra = " ".join(f"{k}={e[k]}" for k in ("ref", "pin", "text") if k in e)
                print(f"  {e['kind']:<16} {e['at']:<24} {extra} uuid={e['uuid']}")
    elif a.cmd == "at":
        p = (to_iu(a.x), to_iu(a.y))
        data = things_at(sheet, p)
        if a.json:
            print(json.dumps(data, indent=2))
        else:
            print(f"at {fmt_pt(p)} (on_grid={pt_on_grid(p)}): {len(data)} item(s)")
            for d in data:
                print("  " + " ".join(f"{k}={v}" for k, v in d.items()))
    elif a.cmd == "symbols":
        data = [{"ref": s.ref, "lib_id": s.lib_id, "uuid": s.uuid, "unit": s.unit,
                 "at": [iu_to_mm(s.at[0]), iu_to_mm(s.at[1])], "rot": s.rot, "mirror": s.mirror,
                 "origin_on_grid": pt_on_grid(s.at)} for s in sheet.symbols]
        if a.json:
            print(json.dumps(data, indent=2))
        else:
            for s in data:
                print(f"{s['ref']:<10} {s['lib_id']:<40} at {tuple(s['at'])} rot {s['rot']} mirror {s['mirror']}"
                      f"{'' if s['origin_on_grid'] else '   OFF-GRID'}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(_main())
    except KeyError as e:
        print(f"sch_inspect ERROR: {e.args[0]}", file=sys.stderr)
        sys.exit(2)
