#!/usr/bin/env python3
"""Compare two netlist snapshots and report connectivity changes.

Usage:
    python dif-netlists.py                    # two newest files in hardware/invariants/
    python dif-netlists.py before.xml after.xml
    python dif-netlists.py --strict-names     # also fail on net renames

Exit code 0 = PASS (connectivity and parts unchanged), 1 = FAIL, 2 = usage error.

What counts as a FAIL:
  * any pin that is on a different set of pins than before (connection broken/added)
  * a part added/removed, or its value/footprint changed
What is only a warning (unless --strict-names):
  * a net with exactly the same pins but a new name (e.g. auto-named Net-(R5-Pad1))
"""
import argparse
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
            ref, value, fp = (raw.split("\t") + ["", ""])[:3]
            parts[ref.strip()] = (value.strip(), fp.strip())
        elif section == "[nets]":
            # Net names can contain ':' (rare), so split on the last ': '
            name, _, pins = raw.rpartition(": ") if ": " in raw else (raw.rstrip(":"), "", "")
            nets[name.strip()] = frozenset(pins.split())
    return nets, parts


def diff(a_path, b_path, strict_names=False):
    a_nets, a_parts = load(a_path)
    b_nets, b_parts = load(b_path)
    errors, warnings = [], []

    # Parts
    for ref in sorted(a_parts.keys() - b_parts.keys()):
        errors.append(f"part removed: {ref}")
    for ref in sorted(b_parts.keys() - a_parts.keys()):
        errors.append(f"part added: {ref}")
    for ref in sorted(a_parts.keys() & b_parts.keys()):
        (av, af), (bv, bf) = a_parts[ref], b_parts[ref]
        if av != bv:
            errors.append(f"value changed: {ref}  {av!r} -> {bv!r}")
        if af != bf:
            errors.append(f"footprint changed: {ref}  {af!r} -> {bf!r}")

    # Connectivity, compared by pin groups so net names don't matter
    a_groups = {pins: name for name, pins in a_nets.items()}
    b_groups = {pins: name for name, pins in b_nets.items()}
    pin_to_b = {p: name for name, pins in b_nets.items() for p in pins}

    for pins in a_groups.keys() - b_groups.keys():
        name = a_groups[pins]
        # Explain where each pin of the old net ended up
        landed = {}
        for p in sorted(pins):
            landed.setdefault(pin_to_b.get(p, "<missing>"), []).append(p)
        detail = "; ".join(f"{', '.join(ps)} -> {n}" for n, ps in landed.items())
        errors.append(f"net changed: {name}  ({detail})")
    for pins in b_groups.keys() - a_groups.keys():
        if not any(pins <= old or old <= pins for old in a_groups):
            errors.append(f"new net: {b_groups[pins]}  {sorted(pins)}")

    for pins in a_groups.keys() & b_groups.keys():
        if a_groups[pins] != b_groups[pins]:
            msg = f"net renamed: {a_groups[pins]} -> {b_groups[pins]}"
            (errors if strict_names else warnings).append(msg)

    return errors, warnings


def newest_two(directory):
    files = sorted(directory.glob("netlist_*.txt"), key=lambda p: p.name)
    if len(files) < 2:
        sys.exit(f"Need at least two snapshots in {directory} (found {len(files)}).")
    return files[-2], files[-1]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before", nargs="?", type=Path)
    ap.add_argument("after", nargs="?", type=Path)
    ap.add_argument("--strict-names", action="store_true")
    args = ap.parse_args()

    if bool(args.before) != bool(args.after):
        ap.error("give both files, or neither")
    a, b = (args.before, args.after) if args.before else newest_two(INVARIANTS_DIR)

    print(f"before: {a}\nafter:  {b}\n")
    errors, warnings = diff(a, b, args.strict_names)
    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"FAIL  {e}")
    if errors:
        print(f"\nFAIL: {len(errors)} connectivity/part change(s)")
        sys.exit(1)
    print("\nPASS: connectivity and parts unchanged")


if __name__ == "__main__":
    main()
