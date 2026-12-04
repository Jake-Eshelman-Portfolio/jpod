#!/usr/bin/env python3
"""Throw away uncommitted changes to KiCad files and go back to the last commit.

Usage:
    python revert_kicad_refactor.py            # shows what will be reverted, asks y/N
    python revert_kicad_refactor.py --dry-run  # only show
    python revert_kicad_refactor.py --yes      # no prompt

Before restoring, the current (bad) versions are copied to
hardware/invariants/reverted/<timestamp>/ so nothing is lost for good.
Close KiCad first, or it may write its open copy back over the restored files.
"""
import argparse
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from netlist_common import HARDWARE_DIR, INVARIANTS_DIR

KICAD_DIR = HARDWARE_DIR / "KiCAD"
KICAD_SUFFIXES = {".kicad_sch", ".kicad_pro", ".kicad_pcb", ".kicad_prl",
                  ".kicad_sym", ".kicad_mod", ".kicad_dru", ".kicad_wks"}
KICAD_NAMES = {"sym-lib-table", "fp-lib-table"}


def is_kicad_file(path):
    p = Path(path)
    return p.suffix in KICAD_SUFFIXES or p.name in KICAD_NAMES


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    args = ap.parse_args()

    try:
        root = Path(git("rev-parse", "--show-toplevel", cwd=KICAD_DIR).strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        sys.exit("Not a git repo (or git not installed).")

    rel_kicad = KICAD_DIR.relative_to(root).as_posix()
    changed = [f for f in git("diff", "--name-only", "HEAD", "--", rel_kicad, cwd=root).splitlines()
               if is_kicad_file(f)]
    untracked = [f for f in git("ls-files", "--others", "--exclude-standard", "--", rel_kicad,
                                cwd=root).splitlines() if is_kicad_file(f)]

    if not changed and not untracked:
        print("No uncommitted KiCad changes. Nothing to revert.")
        return

    commit = git("log", "-1", "--format=%h %s", cwd=root).strip()
    print(f"Revert to: {commit}\n")
    for f in changed:
        print(f"  revert   {f}")
    for f in untracked:
        print(f"  NEW      {f}   (not in git, left as-is)")

    if args.dry_run or not changed:
        return
    if not args.yes and input(f"\nRevert {len(changed)} file(s)? [y/N] ").strip().lower() != "y":
        print("Cancelled.")
        return

    backup = INVARIANTS_DIR / "reverted" / datetime.now().strftime("%Y%m%d-%H%M%S")
    for f in changed:
        src = root / f
        if src.exists():
            dst = backup / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    subprocess.run(["git", "restore", "--source=HEAD", "--staged", "--worktree", "--", *changed],
                   cwd=root, check=True)
    print(f"\nReverted {len(changed)} file(s). Previous versions saved in {backup}")
    if untracked:
        print("New files listed above were not touched; delete them yourself if they're junk.")


if __name__ == "__main__":
    main()
