#!/usr/bin/env python3
"""Detect signal groups ("buses") from net names, and which part pins carry them.

    python buses.py                 # uses newest netlist snapshot in hardware/invariants
    python buses.py --json
    python buses.py snapshot.txt

Rules, in order:
  numbered  nets that differ only by a trailing number: A0..A15 -> A[0..15], LCD_D0..7
  prefix    nets sharing a prefix before '_' (2+ nets): I2C_SDA, I2C_SCL -> I2C_*
Power nets (from power symbols) and auto-named nets (Net-(...), unconnected-(...)) are skipped.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "helper_scripts"))
from netlist_common import DEFAULT_SCHEMATIC, INVARIANTS_DIR  # noqa: E402
from sch_model import load_project  # noqa: E402


def read_snapshot(path):
    nets, section = {}, None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line in ("[parts]", "[nets]"):
            section = line
        elif section == "[nets]" and line.strip():
            name, _, pins = line.rpartition(": ")
            nets[name] = pins.split()
    return nets


def power_names(top=DEFAULT_SCHEMATIC):
    names = set()
    for sh in load_project(top).values():
        for p in sh.parts:
            if p.is_power:
                names.add(p.value)
    return names


def short(name):
    return name.rsplit("/", 1)[-1]


def detect(nets, skip=()):
    """Return list of groups: {name, kind, nets: [...], parts: {ref: [pins]}}."""
    cand = {n: pins for n, pins in nets.items()
            if short(n) not in skip and not short(n).startswith(("Net-(", "unconnected-("))}
    used, groups = set(), []

    numbered = defaultdict(list)
    for n in cand:
        m = re.match(r"^(.*?)(\d+)$", short(n))
        if m and m.group(1):
            numbered[m.group(1)].append((int(m.group(2)), n))
    for prefix, items in sorted(numbered.items()):
        if len(items) < 2:
            continue
        items.sort()
        lo, hi = items[0][0], items[-1][0]
        groups.append(_group(f"{prefix}[{lo}..{hi}]", "numbered", [n for _, n in items], cand))
        used.update(n for _, n in items)

    prefixed = defaultdict(list)
    for n in cand:
        if n in used or "_" not in short(n):
            continue
        prefixed[short(n).split("_")[0]].append(n)
    for prefix, items in sorted(prefixed.items()):
        if len(items) >= 2:
            groups.append(_group(f"{prefix}_*", "prefix", sorted(items), cand))
    return groups


def _group(name, kind, members, nets):
    parts = defaultdict(set)
    for n in members:
        for p in nets[n]:
            ref, _, pin = p.rpartition(".")
            parts[ref].add(pin)
    return {"name": name, "kind": kind, "nets": members,
            "parts": {r: sorted(v, key=_natural) for r, v in sorted(parts.items(), key=lambda kv: _natural(kv[0]))}}


def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def split_names(nets):
    """Names used by more than one separate net, e.g. /input/BTN_DOWN and BTN_DOWN.
    Usually a local label in a sub-sheet that was meant to be global."""
    by_short = defaultdict(list)
    for n in nets:
        if not short(n).startswith(("Net-(", "unconnected-(")):
            by_short[short(n)].append(n)
    return {k: sorted(v) for k, v in sorted(by_short.items()) if len(v) > 1}


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot", nargs="?", type=Path)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    snap = a.snapshot or sorted(INVARIANTS_DIR.glob("netlist_*.txt"))[-1]
    nets = read_snapshot(snap)
    groups = detect(nets, skip=power_names())
    split = split_names(nets)
    if a.json:
        print(json.dumps({"groups": groups, "split_names": split}, indent=1))
        return
    print(f"snapshot: {snap}\n")
    for g in groups:
        print(f"{g['name']}  ({g['kind']}, {len(g['nets'])} nets)")
        print(f"    nets:  {' '.join(dict.fromkeys(short(n) for n in g['nets']))}")
        for ref, pins in g["parts"].items():
            print(f"    {ref:8} pins {' '.join(pins)}")
    _print_split(split)


def _print_split(split):
    if not split:
        return
    print("\nSAME NAME, SEPARATE NETS (not connected to each other):")
    for name, full in split.items():
        print(f"    {name:12} {'  |  '.join(full)}")


if __name__ == "__main__":
    main()

