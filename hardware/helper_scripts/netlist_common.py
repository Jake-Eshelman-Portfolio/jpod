"""Shared helpers for the netlist invariant scripts (stdlib only)."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
HARDWARE_DIR = SCRIPT_DIR.parent
INVARIANTS_DIR = HARDWARE_DIR / "invariants"
DEFAULT_SCHEMATIC = HARDWARE_DIR / "KiCAD" / "jpod-v1.0" / "jpod-v1.0.kicad_sch"

# Newest first; checked when kicad-cli isn't on PATH.
WINDOWS_KICAD_VERSIONS = ["10.0", "9.0", "8.0"]


def find_kicad_cli():
    """Return the path to kicad-cli, or None if it can't be found."""
    env = os.environ.get("KICAD_CLI")
    if env and Path(env).is_file():
        return env
    found = shutil.which("kicad-cli")
    if found:
        return found
    if sys.platform == "win32":
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("LOCALAPPDATA", "") + r"\Programs"]
        for root in roots:
            for ver in WINDOWS_KICAD_VERSIONS:
                p = Path(root) / "KiCad" / ver / "bin" / "kicad-cli.exe"
                if p.is_file():
                    return str(p)
    return None


def git_commit_tag(cwd):
    """Short commit hash, with '-dirty' if there are uncommitted changes."""
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=cwd,
            stderr=subprocess.DEVNULL, text=True).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--", "."], cwd=cwd,
            stderr=subprocess.DEVNULL, text=True).strip()
        return sha + ("-dirty" if dirty else "")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "nogit"
