#!/usr/bin/env python3
"""Compare two netlist snapshots and report connectivity changes.

Usage:
    python dif-netlists.py                    # newest *_before vs newest snapshot
    python dif-netlists.py --archive          # same, then move snapshots to invariants/archive/
    python dif-netlists.py before.xml after.xml
    python dif-netlists.py --strict-names     # also fail on net renames

Exit code 0 = PASS (connectivity and parts unchanged), 1 = FAIL, 2 = usage error.

What counts as a FAIL (one line per moved pin):
  * a pin that ended up on a different net than the rest of its old net
  * a part added/removed, or its value/footprint changed
  * a part's DNP / exclude-from-BOM / exclude-from-board flags changed
  * a labelled net renamed (label text changed), even with the same pins
What is only a warning (unless --strict-names):
  * an auto-named net renamed, e.g. Net-(R5-Pad1) -> Net-(D1-A); KiCad picks
    these names itself and they can shift when wires move
"""
import argparse
import re
from datetime import datetime
import sys
from pathlib import Path

from netlist_common import INVARIANTS_DIR


def load(path):
    """Parse a compact snapshot from generate-netlist.py.

    Returns (nets, parts). nets: {name: frozenset('REF.PIN')}, parts: {ref: (value, fp)}
    """
    nets, parts, section = {}, {}, None
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line in ("[parts]", "[nets]"):
            section = line
        elif section == "[parts]":
            ref, value, fp, fl = (raw.split("\t") + ["", "", ""])[:4]
            parts[ref.strip()] = (value.strip(), fp.strip(), fl.strip() or None)
        elif section == "[nets]":
            # Net names can contain ':' (rare), so split on the last ': '
            name, _, pins = raw.rpartition(": ") if ": " in raw else (raw.rstrip(":"), "", "")
            nets[name.strip()] = frozenset(pins.split())
    return nets, parts


def match_nets(a_nets, b_nets):
    """Pair each old net with the new net it most likely became (greedy, one-to-one,
    by number of shared pins). Returns {old_name: new_name}."""
    pairs = []
    for an, ap in a_nets.items():
        for bn, bp in b_nets.items():
            shared = len(ap & bp)
            if shared:
                # prefer more shared pins, then same name, then smaller nets
                pairs.append((shared, an == bn, -len(ap | bp), an, bn))
    pairs.sort(reverse=True)
    match, used = {}, set()
    for _, _, _, an, bn in pairs:
        if an not in match and bn not in used:
            match[an] = bn
            used.add(bn)
    return match


def is_auto_name(name):
    """Net names KiCad generates itself (no label on the net)."""
    base = name.rsplit("/", 1)[-1]
    return base.startswith(("Net-(", "unconnected-("))


def natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def diff(a_path, b_path, strict_names=False):
    a_nets, a_parts = load(a_path)
    b_nets, b_parts = load(b_path)
    errors, warnings = [], []

    # Parts
    for ref in sorted(a_parts.keys() - b_parts.keys(), key=natural):
        errors.append(f"part removed: {ref}")
    for ref in sorted(b_parts.keys() - a_parts.keys(), key=natural):
        errors.append(f"part added: {ref}")
    for ref in sorted(a_parts.keys() & b_parts.keys(), key=natural):
        (av, af, afl), (bv, bf, bfl) = a_parts[ref], b_parts[ref]
        if afl is not None and bfl is not None and afl != bfl:   # older snapshots have no flags column
            errors.append(f"flags changed: {ref}  {afl} -> {bfl}  (dnp / exclude_from_bom / exclude_from_board)")
        if av != bv:
            errors.append(f"value changed: {ref}  {av!r} -> {bv!r}")
        if af != bf:
            errors.append(f"footprint changed: {ref}  {af!r} -> {bf!r}")

    # Connectivity: report only the pins that moved, not whole nets
    match = match_nets(a_nets, b_nets)
    pin_to_b = {p: name for name, pins in b_nets.items() for p in pins}
    moved = []
    for an, apins in a_nets.items():
        target = match.get(an)
        for p in apins:
            now = pin_to_b.get(p, "<missing>")
            if now != target:
                moved.append((p, an, now))
    # Pins that joined an existing net from nowhere (e.g. new part) show up
    # via 'part added'; everything else is covered from the old side above.
    for p, an, now in sorted(moved, key=lambda m: natural(m[0])):
        errors.append(f"{p}: {an} -> {now}")

    for an, bn in sorted(match.items(), key=lambda m: natural(m[0])):
        if an != bn and a_nets[an] == b_nets[bn]:
            msg = f"net renamed: {an} -> {bn}"
            auto = is_auto_name(an) and is_auto_name(bn)
            (warnings if auto and not strict_names else errors).append(msg)

    return errors, warnings


def snapshots(directory):
    return sorted(directory.glob("netlist_*.txt"), key=lambda p: p.name)


def default_pair(directory):
    """Newest *_before snapshot (or the oldest one) vs the newest other snapshot."""
    files = snapshots(directory)
    befores = [f for f in files if f.stem.endswith("_before")]
    before = befores[-1] if befores else (files[0] if files else None)
    others = [f for f in files if f != before]
    if not before or not others:
        sys.exit(f"Need a 'before' snapshot and a later one in {directory} "
                 f"(found {len(files)}).")
    return before, others[-1]


def archive(directory):
    dest = directory / "archive" / datetime.now().strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True, exist_ok=True)
    for f in snapshots(directory):
        f.rename(dest / f.name)
    print(f"Snapshots moved to {dest}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before", nargs="?", type=Path)
    ap.add_argument("after", nargs="?", type=Path)
    ap.add_argument("--strict-names", action="store_true")
    ap.add_argument("--archive", action="store_true",
                    help="after a PASS, move snapshots into invariants/archive/<timestamp>/")
    args = ap.parse_args()

    if bool(args.before) != bool(args.after):
        ap.error("give both files, or neither")
    a, b = (args.before, args.after) if args.before else default_pair(INVARIANTS_DIR)

    print(f"before: {a}\nafter:  {b}\n")
    errors, warnings = diff(a, b, args.strict_names)
    for w in warnings:
        print(f"WARN  {w}")
    for i, e in enumerate(errors, 1):
        print(f"FAIL{i}  {e}")
    if errors:
        print(f"\nFAIL: {len(errors)} change(s)")
        if args.archive:
            print("Not archiving because the diff failed.")
        sys.exit(1)
    print("\nPASS: connectivity and parts unchanged")
    if args.archive:
        archive(INVARIANTS_DIR)


if __name__ == "__main__":
    main()
