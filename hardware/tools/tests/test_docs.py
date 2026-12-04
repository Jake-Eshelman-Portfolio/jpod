"""Keeps the hardware documentation from going stale silently.

* every Python file under hardware/tools/ is described in hardware/tools/README.md;
* every top-level item in hardware/ appears in the hardware/README.md index;
* every relative link in both READMEs points at something that exists;
* the tool paths named in the skill and the git hook exist.
No kicad-cli needed.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from _support import REPO, TOOLS

HARDWARE = REPO / "hardware"
TOOLS_README = TOOLS / "README.md"
HW_README = HARDWARE / "README.md"
SKILL = REPO / ".claude" / "skills" / "kicad-schematic-refactor" / "SKILL.md"
HOOK = REPO / ".githooks" / "commit-msg"
LINK = re.compile(r"\]\(([^)\s]+)\)")


def relative_links(md: Path) -> list[str]:
    return [t for t in LINK.findall(md.read_text(encoding="utf-8"))
            if not re.match(r"^[a-z]+:", t) and not t.startswith("#")]


class DocsTests(unittest.TestCase):
    def test_every_tool_file_is_documented(self):
        text = TOOLS_README.read_text(encoding="utf-8")
        files = sorted(p.relative_to(TOOLS).as_posix() for p in TOOLS.rglob("*.py")
                       if "__pycache__" not in p.parts)
        self.assertGreaterEqual(len(files), 7)
        missing = [f for f in files if f"({f})" not in text]
        self.assertEqual(missing, [], "add a section (with a link) to hardware/tools/README.md for these files")

    def test_every_hardware_item_is_in_the_index(self):
        text = HW_README.read_text(encoding="utf-8")
        items = sorted(p.name for p in HARDWARE.iterdir()
                       if not p.name.startswith(".") and p.name != "README.md")
        missing = [i for i in items if f"({i}" not in text]
        self.assertEqual(missing, [], "add a line for these items to hardware/README.md")

    def test_relative_links_resolve(self):
        for md in (HW_README, TOOLS_README):
            for target in relative_links(md):
                with self.subTest(doc=md.relative_to(REPO).as_posix(), link=target):
                    self.assertTrue((md.parent / target.split("#")[0]).exists())

    def test_hook_is_always_checked_out_with_lf(self):
        # With core.autocrlf=true a hook would otherwise get CRLF and fail under Linux/WSL
        # ("/bin/sh\r: not found"). .gitattributes must force LF regardless of local config.
        import subprocess
        out = subprocess.run(["git", "check-attr", "eol", "--", ".githooks/commit-msg"], cwd=str(REPO),
                             capture_output=True, text=True, check=True).stdout
        self.assertTrue(out.strip().endswith("eol: lf"), out)
        self.assertNotIn(b"\r\n", HOOK.read_bytes())

    def test_shell_scripts_are_always_checked_out_with_lf(self):
        import subprocess
        scripts = subprocess.run(["git", "ls-files", "*.sh"], cwd=str(REPO), capture_output=True,
                                 text=True, check=True).stdout.split()
        self.assertGreaterEqual(len(scripts), 1)
        for s in scripts:
            with self.subTest(script=s):
                attr = subprocess.run(["git", "check-attr", "eol", "--", s], cwd=str(REPO),
                                      capture_output=True, text=True, check=True).stdout
                self.assertTrue(attr.strip().endswith("eol: lf"), attr)
                self.assertNotIn(b"\r\n", (REPO / s).read_bytes())

    def test_skill_and_hook_name_existing_tools(self):
        for doc in (SKILL, HOOK):
            refs = set(re.findall(r"hardware/tools/[\w./-]+?\.(?:py|md)\b", doc.read_text(encoding="utf-8")))
            tests_dir = "hardware/tools/tests" in doc.read_text(encoding="utf-8")
            with self.subTest(doc=doc.name):
                self.assertTrue(refs or tests_dir, f"{doc} names no hardware/tools paths")
                for r in refs:
                    self.assertTrue((REPO / r).exists(), f"{doc.name} refers to missing {r}")


if __name__ == "__main__":
    unittest.main()
