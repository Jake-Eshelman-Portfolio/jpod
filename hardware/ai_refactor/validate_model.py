#!/usr/bin/env python3
"""M2 check: rebuild project connectivity from the schematic geometry and compare
it with a netlist snapshot from kicad-cli. If they match, the model's pin positions,
wire handling and label rules agree with KiCad.

    python validate_model.py                       # newest snapshot in hardware/invariants
    python validate_model.py path/to/netlist.txt
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "helper_scripts"))

from netlist_common import DEFAULT_SCHEMATIC, INVARIANTS_DIR  # noqa: E402
from sch_model import _UF, load_project  # noqa: E402


def project_groups(top=DEFAULT_SCHEMATIC):
    """Pin partition of the whole project: list of frozenset('REF.PIN')."""
    sheets = load_project(top)
    uf = _UF()
    groups = []
    for fname, sh in sheets.items():
        for g in sh.connectivity():
            gid = (fname, len(groups))
            groups.append(g)
            uf.find(gid)
            for name in g["globals"] | g["power"]:
                uf.union(gid, ("NET", name))
            for p in g["pins"]:
                uf.union(gid, ("PIN", p))   # same part placed once; safety for multi-unit
    out = {}
    idx = 0
    for fname, sh in sheets.items():
        for g in sh.connectivity():
            root = uf.find((fname, idx))
            out.setdefault(root, set()).update(g["pins"])
            idx += 1
    return [frozenset(s) for s in out.values() if s]


def snapshot_groups(path):
    groups, section = [], None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line in ("[parts]", "[nets]"):
            section = line
        elif section == "[nets]" and line.strip():
            groups.append(frozenset(line.rpartition(": ")[2].split()))
    return groups


def main():
    snap = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted(INVARIANTS_DIR.glob("netlist_*.txt"))[-1]
    model = set(project_groups())
    net = set(snapshot_groups(snap))
    print(f"snapshot: {snap}\nmodel nets: {len(model)}   netlist nets: {len(net)}")
    only_model, only_net = model - net, net - model
    for g in sorted(only_net, key=sorted)[:20]:
        print("  netlist only:", sorted(g))
    for g in sorted(only_model, key=sorted)[:20]:
        print("  model only:  ", sorted(g))
    ok = not only_model and not only_net
    print("MATCH" if ok else f"MISMATCH ({len(only_net)} netlist-only, {len(only_model)} model-only)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
