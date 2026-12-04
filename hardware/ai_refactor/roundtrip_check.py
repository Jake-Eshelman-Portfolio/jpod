#!/usr/bin/env python3
"""M1 gate: parse and re-write every KiCad file under hardware/KiCAD in memory
and confirm the output is byte-identical. Writes nothing."""
import sys
from pathlib import Path

from sexpr import dump, parse

HARDWARE = Path(__file__).resolve().parent.parent


def main(paths):
    files = [Path(p) for p in paths] or sorted(
        p for ext in ("*.kicad_sch", "*.kicad_sym") for p in (HARDWARE / "KiCAD").rglob(ext)
        if "-backups" not in str(p) and ".history" not in str(p))
    bad = 0
    for f in files:
        text = f.read_bytes().decode("utf-8")
        ok = dump(parse(text)) == text
        bad += not ok
        print(f"{'ok  ' if ok else 'DIFF'}  {f.relative_to(HARDWARE) if HARDWARE in f.parents else f}")
    print(f"\n{len(files) - bad}/{len(files)} files round-trip exactly")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
