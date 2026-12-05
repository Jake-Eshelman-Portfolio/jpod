#!/usr/bin/env python3
"""Export a netlist snapshot of the schematic into hardware/invariants/.

Usage:
    python generate-netlist.py                 # default top-level schematic
    python generate-netlist.py --label before  # adds a label to the filename
    python generate-netlist.py --schematic path/to/top.kicad_sch

Output: hardware/invariants/netlist_<YYYYmmdd-HHMMSS>_<commit>[-dirty][_<label>].txt
'-dirty' means the schematic folder had uncommitted changes when exported.

The file is a compact, sorted summary (one part per line, tab-separated: ref, value, footprint, flags; one net per line), so it can
also be read or diffed by hand:

    [parts]
    C16    100n    Capacitor_SMD:C_0603_1608Metric
    [nets]
    +3V3: C16.1 U1.1 U2.4
"""
import argparse
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from netlist_common import (DEFAULT_SCHEMATIC, INVARIANTS_DIR,
                            find_kicad_cli, git_commit_tag)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--schematic", type=Path, default=DEFAULT_SCHEMATIC,
                    help="top-level .kicad_sch (default: %(default)s)")
    ap.add_argument("--out-dir", type=Path, default=INVARIANTS_DIR)
    ap.add_argument("--label", default="", help="optional tag, e.g. 'before'")
    args = ap.parse_args()

    sch = args.schematic.resolve()
    if not sch.is_file():
        sys.exit(f"Schematic not found: {sch}")

    cli = find_kicad_cli()
    if not cli:
        sys.exit("kicad-cli not found. Run ai_refactor_setup.py, add KiCad's bin "
                 "folder to PATH, or set KICAD_CLI to the full path.")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    commit = git_commit_tag(sch.parent)
    label = f"_{args.label}" if args.label else ""
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / f"netlist_{stamp}_{commit}{label}.txt"

    # Full KiCad netlist goes to a temp folder; only the compact summary is kept.
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "netlist.xml"
        cmd = [cli, "sch", "export", "netlist", "--format", "kicadxml",
               "--output", str(raw), str(sch)]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0 or not raw.is_file():
            sys.stderr.write(result.stdout + result.stderr)
            sys.exit(f"kicad-cli failed (exit {result.returncode})")
        out.write_text(compact(raw), encoding="utf-8")

    print(out)


def natural(s):
    """Sort key so C2 comes before C10."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


FLAG_PROPS = ("dnp", "exclude_from_bom", "exclude_from_board", "exclude_from_sim")


def flags(comp):
    """Part attributes KiCad exports as <property name="dnp"/> etc. ('-' = none set)."""
    names = {p.get("name") for p in comp.iter("property")}
    set_ = [f for f in FLAG_PROPS if f in names]
    return ",".join(set_) or "-"


def compact(xml_path):
    """Reduce KiCad's XML netlist to parts + nets, sorted, one per line."""
    root = ET.parse(xml_path).getroot()
    lines = ["[parts]"]
    comps = [(c.get("ref"), c.findtext("value", ""), c.findtext("footprint", ""), flags(c))
             for c in root.iter("comp")]
    for ref, value, fp, fl in sorted(comps, key=lambda c: natural(c[0])):
        lines.append(f"{ref}\t{value}\t{fp}\t{fl}")
    lines.append("[nets]")
    nets = []
    for net in root.iter("net"):
        pins = sorted((f"{n.get('ref')}.{n.get('pin')}" for n in net.iter("node")),
                      key=natural)
        nets.append((net.get("name"), pins))
    for name, pins in sorted(nets, key=lambda n: natural(n[0])):
        lines.append(f"{name}: {' '.join(pins)}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
