#!/usr/bin/env python3
"""Render a schematic to PDF for visual review (the agent views the PDF page).

    python render.py                          # whole project -> hardware/invariants/render/
    python render.py ../KiCAD/jpod-v1.0/mcu.kicad_sch --out mcu.pdf

kicad-cli exports the full hierarchy from the top sheet; pass a sub-sheet file to
render only that sheet.
"""
import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "helper_scripts"))
from netlist_common import DEFAULT_SCHEMATIC, INVARIANTS_DIR, find_kicad_cli  # noqa: E402


def render(sch, out=None):
    cli = find_kicad_cli()
    if not cli:
        sys.exit("kicad-cli not found (see helper_scripts/ai_refactor_setup.py)")
    sch = Path(sch).resolve()
    if out is None:
        d = INVARIANTS_DIR / "render"
        d.mkdir(parents=True, exist_ok=True)
        out = d / f"{sch.stem}_{datetime.now().strftime('%Y%m%d-%H%M%S')}.pdf"
    r = subprocess.run([cli, "sch", "export", "pdf", "--output", str(out), str(sch)],
                       capture_output=True, text=True)
    if r.returncode != 0 or not Path(out).is_file():
        sys.stderr.write(r.stdout + r.stderr)
        sys.exit(f"kicad-cli pdf export failed (exit {r.returncode})")
    return Path(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("schematic", nargs="?", default=DEFAULT_SCHEMATIC)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    print(render(a.schematic, a.out))


if __name__ == "__main__":
    main()
