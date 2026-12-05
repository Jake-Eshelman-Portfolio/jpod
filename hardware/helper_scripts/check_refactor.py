#!/usr/bin/env python3
"""Snapshot the schematic as 'after', diff it against the latest 'before', then run ERC.

Usage:
    python check_refactor.py              # generate --label after, dif-netlists, ERC
    python check_refactor.py --archive    # extra flags are passed to dif-netlists.py
    python check_refactor.py --no-erc     # skip ERC
    python check_refactor.py --erc-errors-only   # escape hatch only: baseline is ZERO ERC warnings
    python check_refactor.py --parity     # also check the PCB still matches the schematic (once layout has started)

Exit code: 0 only if the netlist diff PASSES, ERC finds no violations (errors or
warnings; accepted warnings must be excluded in KiCad's ERC dialog, which saves
them in the project), and, with --parity, the PCB still matches the schematic.
ERC reports are saved to hardware/invariants/erc_<timestamp>.rpt.
"""
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from netlist_common import DEFAULT_SCHEMATIC, INVARIANTS_DIR, find_kicad_cli

HERE = Path(__file__).resolve().parent


def run_erc(errors_only=False):
    cli = find_kicad_cli()
    INVARIANTS_DIR.mkdir(parents=True, exist_ok=True)
    report = INVARIANTS_DIR / f"erc_{datetime.now().strftime('%Y%m%d-%H%M%S')}.rpt"
    severity = ["--severity-error"] if errors_only else []
    r = subprocess.run([cli, "sch", "erc", "--exit-code-violations", *severity,
                        "--output", str(report), str(DEFAULT_SCHEMATIC)],
                       capture_output=True, text=True)
    print((r.stdout + r.stderr).strip())
    print(f"ERC report: {report}")
    print("ERC: PASS" if r.returncode == 0 else "ERC: FAIL (see report)")
    return r.returncode


def run_parity():
    """kicad-cli pcb drc --schematic-parity: does the PCB still match the schematic
    part for part, net for net? Only the parity section of the report is judged
    (an unfinished board has plenty of ordinary DRC errors)."""
    import json
    cli = find_kicad_cli()
    pcb = DEFAULT_SCHEMATIC.with_suffix(".kicad_pcb")
    if not pcb.is_file():
        print("No .kicad_pcb next to the schematic; skipping parity.")
        return 0
    report = INVARIANTS_DIR / f"parity_{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    subprocess.run([cli, "pcb", "drc", "--schematic-parity", "--format", "json",
                    "--output", str(report), str(pcb)], capture_output=True, text=True)
    try:
        issues = json.loads(report.read_text(encoding="utf-8")).get("schematic_parity", [])
    except (OSError, ValueError):
        print(f"Could not read {report}")
        return 1
    for i in issues[:20]:
        print(f"  {i.get('description', i)}")
    print(f"Parity report: {report}")
    print("PARITY: PASS" if not issues else f"PARITY: FAIL ({len(issues)} issue(s))")
    return 1 if issues else 0


def main():
    args = sys.argv[1:]
    if any(a in ("-h", "--help") for a in args):
        print(__doc__)
        return
    skip_erc = "--no-erc" in args
    run_par = "--parity" in args          # opt-in: only useful once the PCB is kept in sync
    errors_only = "--erc-errors-only" in args
    args = [a for a in args if a not in ("--no-erc", "--erc-errors-only", "--parity", "--no-parity")]

    gen = subprocess.run([sys.executable, str(HERE / "generate-netlist.py"), "--label", "after"])
    if gen.returncode != 0:
        sys.exit(gen.returncode)
    print()
    diff_rc = subprocess.run([sys.executable, str(HERE / "dif-netlists.py"), *args]).returncode

    erc_rc = 0
    if not skip_erc:
        print("\n--- ERC ---")
        erc_rc = run_erc(errors_only)

    parity_rc = 0
    if run_par:
        print("\n--- PCB vs schematic ---")
        parity_rc = run_parity()

    sys.exit(1 if (diff_rc or erc_rc or parity_rc) else 0)


if __name__ == "__main__":
    main()
