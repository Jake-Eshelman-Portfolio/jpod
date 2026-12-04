#!/usr/bin/env python3
"""Check/install what the netlist invariant scripts need.

Needs: Python 3.8+, git, and kicad-cli (ships with KiCad 8+). No pip packages.

    python ai_refactor_setup.py            # check, offer to install missing pieces
    python ai_refactor_setup.py --check    # check only, never install
"""
import argparse
import shutil
import subprocess
import sys

from netlist_common import find_kicad_cli


def ok(msg):
    print(f"  [ok]      {msg}")


def missing(msg):
    print(f"  [missing] {msg}")


def ask(question):
    return input(f"{question} [y/N] ").strip().lower() == "y"


def check_common():
    good = True
    if sys.version_info >= (3, 8):
        ok(f"Python {sys.version.split()[0]}")
    else:
        missing(f"Python 3.8+ (have {sys.version.split()[0]})")
        good = False
    if shutil.which("git"):
        ok("git")
    else:
        missing("git (used to tag snapshots with the commit; scripts still run without it)")
    return good


def setup_windows(check_only):
    cli = find_kicad_cli()
    if cli:
        ok(f"kicad-cli: {cli}")
        out = subprocess.run([cli, "--version"], capture_output=True, text=True)
        print(f"            version {out.stdout.strip()}")
        return True

    missing("kicad-cli (installed with KiCad)")
    if check_only:
        return False
    if not shutil.which("winget"):
        print("  winget not available. Install KiCad from https://www.kicad.org/download/windows/")
        return False
    if ask("Install KiCad with winget now?"):
        r = subprocess.run(["winget", "install", "--id", "KiCad.KiCad", "-e",
                            "--accept-package-agreements"])
        if r.returncode == 0 and find_kicad_cli():
            ok(f"kicad-cli: {find_kicad_cli()}")
            return True
        print("  Install finished but kicad-cli still not found; open a new terminal "
              "or set KICAD_CLI to the full path of kicad-cli.exe.")
    return False


def setup_linux(check_only):
    # Placeholder: not tested yet.
    cli = find_kicad_cli()
    if cli:
        ok(f"kicad-cli: {cli}")
        return True
    missing("kicad-cli")
    print("  Linux setup not implemented yet. On Ubuntu/Debian, roughly:\n"
          "    sudo add-apt-repository ppa:kicad/kicad-10.0-releases\n"
          "    sudo apt update && sudo apt install kicad")
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="check only, don't install")
    args = ap.parse_args()

    print("Netlist invariant setup\n")
    good = check_common()
    if sys.platform == "win32":
        good = setup_windows(args.check) and good
    elif sys.platform.startswith("linux"):
        good = setup_linux(args.check) and good
    else:
        print(f"  Unsupported platform: {sys.platform}")
        good = False

    print("\nReady." if good else "\nNot ready, see above.")
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    main()
