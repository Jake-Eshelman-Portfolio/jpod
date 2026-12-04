#!/usr/bin/env python3
"""Snapshot the schematic as 'after', diff it against the latest 'before', then run ERC.

Usage:
    python check_refactor.py              # generate --label after, dif-netlists, ERC
    python check_refactor.py --archive    # extra flags are passed to dif-netlists.py
    python check_refactor.py --no-erc     # skip ERC
    python check_refactor.py --erc-errors-only   # ERC ignores warnings

Exit code: 0 only if the netlist diff PASSES and ERC finds no violations.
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


def main():
    args = sys.argv[1:]
    if any(a in ("-h", "--help") for a in args):
        print(__doc__)
        return
    skip_erc = "--no-erc" in args
    errors_only = "--erc-errors-only" in args
    args = [a for a in args if a not in ("--no-erc", "--erc-errors-only")]

    gen = subprocess.run([sys.executable, str(HERE / "generate-netlist.py"), "--label", "after"])
    if gen.returncode != 0:
        sys.exit(gen.returncode)
    print()
    diff_rc = subprocess.run([sys.executable, str(HERE / "dif-netlists.py"), *args]).returncode

    erc_rc = 0
    if not skip_erc:
        print("\n--- ERC ---")
        erc_rc = run_erc(errors_only)

    sys.exit(1 if (diff_rc or erc_rc) else 0)


if __name__ == "__main__":
    main()
