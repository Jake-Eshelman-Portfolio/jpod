#!/usr/bin/env python3
"""Snapshot the schematic as 'after', then diff it against the latest 'before'.

Usage:
    python check_refactor.py              # generate-netlist --label after, then dif-netlists
    python check_refactor.py --archive    # extra flags are passed to dif-netlists.py

Exit code is dif-netlists.py's: 0 = PASS, 1 = FAIL.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__)
        return
    gen = subprocess.run([sys.executable, str(HERE / "generate-netlist.py"), "--label", "after"])
    if gen.returncode != 0:
        sys.exit(gen.returncode)
    print()
    diff = subprocess.run([sys.executable, str(HERE / "dif-netlists.py"), *sys.argv[1:]])
    sys.exit(diff.returncode)


if __name__ == "__main__":
    main()
