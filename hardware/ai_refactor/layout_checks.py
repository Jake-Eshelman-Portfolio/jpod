#!/usr/bin/env python3
"""Readability/geometry report for a sheet. Not a correctness check (that's the
netlist diff + ERC); these are the things that make a schematic hard to read.

    python layout_checks.py ../KiCAD/jpod-v1.0/input.kicad_sch [--json]

Reports:
  off_page        parts outside the sheet's paper size
  off_grid        parts, pins, wire ends, labels not on the 1.27 mm grid
  pin_mid_wire    a pin end sitting on the middle of a wire (connected, but easy to misread)
  dangling        wire ends touching nothing (no pin, wire, label or junction)
  overlaps        part bodies whose bounding boxes overlap
  crossings       wire segments crossing each other (count; fewer is cleaner)
  diagonal        wires that aren't horizontal/vertical
  missing_junction 3+ wire ends/pins meeting at a point without a junction dot
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from sch_model import GRID_MM, Sheet, on_segment


def on_grid(p, g=GRID_MM):
    return all(abs(v / g - round(v / g)) < 1e-3 for v in p)


def check(sheet):
    rep = {k: [] for k in ("off_page", "off_grid", "pin_mid_wire", "dangling", "overlaps",
                           "diagonal", "missing_junction")}
    paper = sheet.root.first("paper")
    size = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594)}.get(
        paper.arg(0) if paper else "", None)
    if size:
        for p in sheet.parts:
            bb = sheet.body_bbox(p)
            if bb[0] < 0 or bb[1] < 0 or bb[2] > size[0] or bb[3] > size[1]:
                rep["off_page"].append(f"{p.ref} {bb}")
    pins = sheet.pins()
    wires = [w for w in sheet.wires if w.kind == "wire"]

    for p in sheet.parts:
        if not on_grid((p.x, p.y)):
            rep["off_grid"].append(f"part {p.ref} at {p.x},{p.y}")
    for pp in pins:
        if not on_grid(pp.at):
            rep["off_grid"].append(f"pin {pp.key} at {pp.at[0]},{pp.at[1]}")
    for l in sheet.labels:
        if not on_grid(l.at):
            rep["off_grid"].append(f"{l.kind} {l.name} at {l.at[0]},{l.at[1]}")
    for w in wires:
        for e in (w.a, w.b):
            if not on_grid(e):
                rep["off_grid"].append(f"wire end at {e[0]},{e[1]}")
        if w.a[0] != w.b[0] and w.a[1] != w.b[1]:
            rep["diagonal"].append(f"wire {w.a} -> {w.b}")

    for pp in pins:
        for w in wires:
            if pp.at not in (w.a, w.b) and on_segment(pp.at, w.a, w.b):
                rep["pin_mid_wire"].append(f"{pp.key} on wire {w.a} -> {w.b}")

    anchors = Counter()
    for pp in pins:
        anchors[pp.at] += 1
    for w in wires:
        anchors[w.a] += 1
        anchors[w.b] += 1
    label_pts = {l.at for l in sheet.labels}
    junctions = set(sheet.junctions)
    for w in wires:
        for e in (w.a, w.b):
            touches = anchors[e] > 1 or e in label_pts or e in junctions or \
                any(on_segment(e, o.a, o.b) for o in wires if o is not w)
            if not touches:
                rep["dangling"].append(f"wire end at {e[0]},{e[1]}")
    for p, n in anchors.items():
        mids = sum(1 for w in wires if p not in (w.a, w.b) and on_segment(p, w.a, w.b))
        if n + 2 * mids >= 3 and p not in junctions:
            rep["missing_junction"].append(f"at {p[0]},{p[1]}")

    real = [p for p in sheet.parts if not p.is_power]
    boxes = {p.ref: sheet.body_bbox(p) for p in real}
    refs = sorted(boxes)
    for i, a in enumerate(refs):
        for b in refs[i + 1:]:
            if _overlap(boxes[a], boxes[b]):
                rep["overlaps"].append(f"{a} / {b}")

    crossings = 0
    for i, a in enumerate(wires):
        for b in wires[i + 1:]:
            if _cross(a, b):
                crossings += 1
    rep["crossings"] = crossings
    return rep


def _overlap(a, b, margin=0.01):
    return a[0] < b[2] - margin and b[0] < a[2] - margin and a[1] < b[3] - margin and b[1] < a[3] - margin


def _cross(a, b):
    """Proper crossing of one horizontal and one vertical segment (not at ends)."""
    for h, v in ((a, b), (b, a)):
        if h.a[1] == h.b[1] and v.a[0] == v.b[0]:
            x, y = v.a[0], h.a[1]
            if min(h.a[0], h.b[0]) < x < max(h.a[0], h.b[0]) and min(v.a[1], v.b[1]) < y < max(v.a[1], v.b[1]):
                return True
    return False


def summary(rep):
    lines = []
    for k, v in rep.items():
        n = v if isinstance(v, int) else len(v)
        lines.append(f"{k:17} {n}")
        if not isinstance(v, int):
            lines += [f"    {x}" for x in v[:10]] + ([f"    ... {len(v) - 10} more"] if len(v) > 10 else [])
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("schematic")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rep = check(Sheet(a.schematic))
    print(json.dumps(rep, indent=1) if a.json else summary(rep))


if __name__ == "__main__":
    main()
