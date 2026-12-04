"""End-to-end tests of the batch workflow and the commit-msg hook.

A throw-away git repository is built in a temporary folder with a copy of the
KiCad project, the two helper scripts and .githooks/commit-msg. Every test
clones it, so tests are independent. Requires kicad-cli (never skipped).
The test repositories use a fixed placeholder identity, not the user's.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _support import (REPO, TOOLS, TOOLS_REL, append_top_level, change_first_cap_value, copy_project_to, git, nc,
                      require_kicad_cli, text_note)

PROJ_REL = nc.PROJECT_DIR_REL
POWER_REL = f"{PROJ_REL}/power.kicad_sch"
INPUT_REL = f"{PROJ_REL}/input.kicad_sch"
GITIGNORE = """hardware/KiCAD/.netcheck/
__pycache__/
hardware/KiCAD/**/fp-info-cache
hardware/KiCAD/**/*-backups/
hardware/KiCAD/**/*.kicad_prl
hardware/KiCAD/**/*.lck
"""


def configure(repo: Path, env) -> None:
    git(repo, "config", "user.name", "netcheck-test", env=env)
    git(repo, "config", "user.email", "netcheck-test@example.invalid", env=env)
    git(repo, "config", "commit.gpgsign", "false", env=env)
    git(repo, "config", "core.hooksPath", ".githooks", env=env)
    git(repo, "config", "core.autocrlf", "false", env=env)


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cli = require_kicad_cli()
        cls.env = {**os.environ, "KICAD_CLI": cli}
        cls._tmp = tempfile.TemporaryDirectory()
        t = Path(cls._tmp.name) / "template"
        (t / TOOLS_REL).mkdir(parents=True)          # same layout as the real repo
        for f in ("kicad_netcheck.py", "sch_inspect.py"):
            shutil.copy2(TOOLS / f, t / TOOLS_REL / f)
        (t / ".githooks").mkdir()
        shutil.copy2(REPO / ".githooks" / "commit-msg", t / ".githooks" / "commit-msg")
        copy_project_to(t / PROJ_REL)
        (t / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
        (t / "notes.txt").write_text("not a schematic\n", encoding="utf-8")
        git(t, "-c", "core.autocrlf=false", "init", "-q", "-b", "main", env=cls.env)
        configure(t, cls.env)
        git(t, "add", "-A", env=cls.env)
        git(t, "update-index", "--chmod=+x", ".githooks/commit-msg", env=cls.env)
        cls.init_commit = git(t, "commit", "-q", "-m", "initial import", env=cls.env)
        cls.template = t
        cls.project_hash = nc.netlist_hash(nc.load_netlist(cls._export(t)))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    @classmethod
    def _export(cls, repo: Path) -> Path:
        out = Path(cls._tmp.name) / f"export-{os.getpid()}-{len(os.listdir(cls._tmp.name))}.xml"
        nc.export_netlist(cls.env["KICAD_CLI"], repo / PROJ_REL / nc.ROOT_SHEET_NAME, out)
        return out

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        # autocrlf must be off *during* checkout, otherwise a global autocrlf=true rewrites line endings
        git(Path(tmp.name), "-c", "core.autocrlf=false", "clone", "-q", str(self.template), str(self.repo),
            env=self.env)
        configure(self.repo, self.env)
        self.assertEqual(git(self.repo, "status", "--porcelain", env=self.env).stdout.strip(), "",
                         "fresh clone must be clean")

    # -- helpers --
    def netcheck(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.repo / TOOLS_REL / "kicad_netcheck.py"), *args],
                              cwd=str(self.repo), env=self.env, capture_output=True, text=True)

    def commit(self, message: str) -> subprocess.CompletedProcess:
        return git(self.repo, "commit", "-q", "-m", message, check=False, env=self.env)

    def head(self) -> str:
        return git(self.repo, "rev-parse", "HEAD", env=self.env).stdout.strip()

    def last_message(self) -> str:
        return git(self.repo, "log", "-1", "--format=%B", env=self.env).stdout

    def read(self, rel: str) -> str:
        return (self.repo / rel).read_text(encoding="utf-8")

    def write(self, rel: str, text: str) -> None:
        (self.repo / rel).write_text(text, encoding="utf-8")

    def add_note(self, rel: str = POWER_REL, msg: str = "cosmetic note") -> None:
        self.write(rel, append_top_level(self.read(rel), text_note(30.48, 30.48, msg)))

    def change_cap(self) -> str:
        new, ref = change_first_cap_value(self.read(POWER_REL), self.repo / POWER_REL)
        self.write(POWER_REL, new)
        return ref

    def worktree_hash(self) -> str:
        return nc.netlist_hash(nc.load_netlist(self._export(self.repo)))

    # -- hook on the initial commit --
    def test_initial_commit_got_netlist_trailer(self):
        msg = git(self.template, "log", "-1", "--format=%B", env=self.env).stdout
        self.assertIn(f"Netlist-SHA256: {self.project_hash}", msg)

    # -- snapshot / check / report --
    def test_snapshot_refuses_dirty_tree(self):
        self.add_note()
        r = self.netcheck("snapshot", "--batch", "t", "--sheets", "power.kicad_sch")
        self.assertEqual(r.returncode, nc.ERROR, r.stdout + r.stderr)
        self.assertIn("uncommitted changes", r.stderr)

    def test_snapshot_rejects_unknown_sheet(self):
        r = self.netcheck("snapshot", "--batch", "t", "--sheets", "nope.kicad_sch")
        self.assertEqual(r.returncode, nc.ERROR)
        self.assertIn("not part of the hierarchy", r.stderr)

    def test_noop_check_passes(self):
        self.assertEqual(self.netcheck("snapshot", "--batch", "t", "--sheets", "power.kicad_sch").returncode, 0)
        r = self.netcheck("check")
        self.assertEqual(r.returncode, nc.PASS, r.stdout + r.stderr)
        self.assertIn(f"before {self.project_hash}", r.stdout)
        self.assertIn(f"after  {self.project_hash}", r.stdout)

    def test_full_cosmetic_batch_is_reported_and_committed(self):
        start = self.head()
        self.assertEqual(self.netcheck("snapshot", "--batch", "note", "--sheets", "power.kicad_sch").returncode, 0)
        self.add_note()
        r = self.netcheck("check")
        self.assertEqual(r.returncode, nc.PASS, r.stdout + r.stderr)
        self.assertTrue((self.repo / nc.WORK_DIR_REL / "after.pdf").is_file())
        r = self.netcheck("report", "--decision", "approved", "--note", "test")
        self.assertEqual(r.returncode, nc.PASS, r.stdout + r.stderr)
        trailers = [l for l in r.stdout.splitlines() if l.startswith(("Netlist-SHA256:", "Netcheck-Report:"))]
        self.assertEqual(trailers[0], f"Netlist-SHA256: {self.project_hash}")
        report_rel = trailers[1].split(": ", 1)[1]
        rep = json.loads(self.read(report_rel))
        self.assertEqual(rep["netlist_sha256_before"], rep["netlist_sha256_after"])
        self.assertEqual(rep["batch"]["start_sha"], start)
        self.assertEqual(list(rep["changed_files"]), [POWER_REL])
        self.assertTrue((self.repo / report_rel.replace(".json", ".md")).is_file())
        git(self.repo, "add", POWER_REL, nc.REPORTS_DIR_REL, env=self.env)
        c = self.commit("schematic(power): add note\n\n" + "\n".join(trailers))
        self.assertEqual(c.returncode, 0, c.stderr)
        msg = self.last_message()
        self.assertEqual(msg.count("Netlist-SHA256:"), 1)
        self.assertIn(f"Netcheck-Report: {report_rel}", msg)
        self.assertEqual(git(self.repo, "status", "--porcelain", env=self.env).stdout.strip(), "")
        # the report's blob ids are verifiable against history
        self.assertEqual(rep["changed_files"][POWER_REL]["before_blob"],
                         git(self.repo, "rev-parse", f"{start}:{POWER_REL}", env=self.env).stdout.strip())
        self.assertEqual(rep["changed_files"][POWER_REL]["after_blob"],
                         git(self.repo, "rev-parse", f"HEAD:{POWER_REL}", env=self.env).stdout.strip())

    def test_scope_guard(self):
        self.netcheck("snapshot", "--batch", "t", "--sheets", "power.kicad_sch")
        self.add_note(INPUT_REL)
        r = self.netcheck("check", "--no-pdf")
        self.assertEqual(r.returncode, nc.FAIL, r.stdout)
        self.assertIn(f"scope: {INPUT_REL} changed but is not a declared sheet", r.stdout)

    def test_grid_batch_must_reduce_offgrid_points(self):
        self.netcheck("snapshot", "--batch", "t", "--sheets", "power.kicad_sch", "--kind", "grid")
        self.add_note()
        r = self.netcheck("check", "--no-pdf")
        self.assertEqual(r.returncode, nc.FAIL, r.stdout)
        self.assertIn("grid batch did not reduce off-grid points on power.kicad_sch", r.stdout)

    def test_circuit_change_fails_check_and_report_refuses(self):
        self.netcheck("snapshot", "--batch", "t", "--sheets", "power.kicad_sch")
        ref = self.change_cap()
        r = self.netcheck("check", "--no-pdf")
        self.assertEqual(r.returncode, nc.FAIL)
        self.assertIn(f"component {ref} changed value", r.stdout)
        r = self.netcheck("report", "--decision", "approved")
        self.assertEqual(r.returncode, nc.ERROR)
        self.assertIn("FAILED", r.stderr)

    def test_report_refuses_if_file_changed_after_check(self):
        self.netcheck("snapshot", "--batch", "t", "--sheets", "power.kicad_sch")
        self.add_note()
        self.assertEqual(self.netcheck("check", "--no-pdf").returncode, nc.PASS)
        self.add_note(msg="second note")
        r = self.netcheck("report", "--decision", "approved")
        self.assertEqual(r.returncode, nc.ERROR)
        self.assertIn("changed after the last check", r.stderr)

    def test_check_fails_if_head_moved(self):
        self.netcheck("snapshot", "--batch", "t", "--sheets", "power.kicad_sch")
        self.write("notes.txt", "edited\n")
        git(self.repo, "commit", "-q", "-am", "unrelated", env=self.env)
        r = self.netcheck("check", "--no-pdf")
        self.assertEqual(r.returncode, nc.FAIL)
        self.assertIn("HEAD moved since snapshot", r.stdout)

    def test_check_fails_on_corrupt_sheet(self):
        self.netcheck("snapshot", "--batch", "t", "--sheets", "power.kicad_sch")
        self.write(POWER_REL, self.read(POWER_REL).rstrip()[:-1])
        r = self.netcheck("check", "--no-pdf")
        self.assertEqual(r.returncode, nc.FAIL, r.stdout)
        self.assertIn("validation: power.kicad_sch: strict S-expression parse failed", r.stdout)

    # -- commit-msg hook --
    def test_hook_rejects_undeclared_circuit_change(self):
        before = self.head()
        ref = self.change_cap()
        git(self.repo, "add", POWER_REL, env=self.env)
        c = self.commit("tweak cap")
        self.assertNotEqual(c.returncode, 0)
        self.assertIn("changes the circuit", c.stderr)
        self.assertIn(f"component {ref} changed value", c.stderr)
        self.assertEqual(self.head(), before)

    def test_hook_accepts_declared_circuit_change_and_records_hash(self):
        self.change_cap()
        expected = self.worktree_hash()
        self.assertNotEqual(expected, self.project_hash)
        git(self.repo, "add", POWER_REL, env=self.env)
        c = self.commit("tweak cap\n\nIntentional-Circuit-Change: test of the hook")
        self.assertEqual(c.returncode, 0, c.stderr)
        self.assertIn(f"Netlist-SHA256: {expected}", self.last_message())

    def test_hook_adds_trailer_to_cosmetic_commit(self):
        self.add_note()
        git(self.repo, "add", POWER_REL, env=self.env)
        c = self.commit("cosmetic")
        self.assertEqual(c.returncode, 0, c.stderr)
        self.assertIn(f"Netlist-SHA256: {self.project_hash}", self.last_message())

    def test_hook_rejects_wrong_hash_trailer(self):
        self.add_note()
        git(self.repo, "add", POWER_REL, env=self.env)
        c = self.commit("cosmetic\n\nNetlist-SHA256: " + "0" * 64)
        self.assertNotEqual(c.returncode, 0)
        self.assertIn("does not match the staged schematic", c.stderr)

    def test_hook_ignores_commits_without_schematics(self):
        self.write("notes.txt", "edited\n")
        git(self.repo, "add", "notes.txt", env=self.env)
        c = self.commit("notes only")
        self.assertEqual(c.returncode, 0, c.stderr)
        self.assertNotIn("Netlist-SHA256", self.last_message())

    def test_hook_rejects_corrupt_staged_sheet(self):
        self.write(POWER_REL, self.read(POWER_REL).rstrip()[:-1])
        git(self.repo, "add", POWER_REL, env=self.env)
        c = self.commit("broken")
        self.assertNotEqual(c.returncode, 0)
        self.assertIn("do not validate", c.stderr)

    def test_hook_checks_staged_content_not_worktree(self):
        # staged: circuit change; working tree: restored -> must still be rejected
        self.change_cap()
        git(self.repo, "add", POWER_REL, env=self.env)
        git(self.repo, "restore", "--source=HEAD", "--worktree", "--", POWER_REL, env=self.env)
        self.assertEqual(self.read(POWER_REL), (self.template / POWER_REL).read_text(encoding="utf-8"))
        c = self.commit("sneaky")
        self.assertNotEqual(c.returncode, 0, "hook looked at the working tree instead of the index")
        self.assertIn("changes the circuit", c.stderr)
        git(self.repo, "reset", "-q", env=self.env)
        self.assertEqual(git(self.repo, "status", "--porcelain", env=self.env).stdout.strip(), "")
        # staged: cosmetic; working tree: circuit change -> must be accepted
        self.add_note()
        git(self.repo, "add", POWER_REL, env=self.env)
        self.change_cap()
        c = self.commit("cosmetic only staged")
        self.assertEqual(c.returncode, 0, c.stderr)
        self.assertIn(f"Netlist-SHA256: {self.project_hash}", self.last_message())


if __name__ == "__main__":
    unittest.main()
