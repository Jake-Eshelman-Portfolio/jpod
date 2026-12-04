"""Tests for sch_edit.py.

Unit tests run each operation on small hand-written sheet text. Integration tests
run them on a copy of the real project and ask KiCad (kicad-cli, never skipped)
whether the result is connected the way the operation claims.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _support import PROJECT, REPO, TOOLS, copy_project, git, nc, require_kicad_cli, si
import sch_edit as se  # noqa: E402

SHEET = """(kicad_sch
\t(version 20260306)
\t(generator "eeschema")
\t(label "SDA"
\t\t(at 10.16 20.32 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left bottom)
\t\t)
\t\t(uuid "11111111-1111-1111-1111-111111111111")
\t)
\t(label "SDA"
\t\t(at 30.48 20.32 180)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify right bottom)
\t\t)
\t\t(uuid "22222222-2222-2222-2222-222222222222")
\t)
\t(label "I{slash}01"
\t\t(at 40.64 20.32 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left bottom)
\t\t)
\t\t(uuid "33333333-3333-3333-3333-333333333333")
\t)
\t(global_label "EN"
\t\t(shape input)
\t\t(at 50.8 20.32 0)
\t\t(fields_autoplaced yes)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left)
\t\t)
\t\t(uuid "44444444-4444-4444-4444-444444444444")
\t)
\t(sheet_instances
\t\t(path "/"
\t\t\t(page "1")
\t\t)
\t)
)
"""


class UnitTests(unittest.TestCase):
    def test_label_to_global_keeps_position_rotation_uuid(self):
        new, log = se.op_label_to_global(SHEET, "SDA", None, "bidirectional")
        self.assertEqual(len(log), 2)
        self.assertEqual(len(re.findall(r'\(label "SDA"', new)), 0)
        blocks = [new[s:e] for s, e in se.top_level_blocks(new, "global_label")]
        sda = [b for b in blocks if b.startswith('(global_label "SDA"')]
        self.assertEqual(len(sda), 2)
        self.assertIn("(at 10.16 20.32 0)", sda[0])
        self.assertIn('(uuid "11111111-1111-1111-1111-111111111111")', sda[0])
        self.assertIn("(justify left)", sda[0])
        self.assertIn("(at 30.48 20.32 180)", sda[1])
        self.assertIn("(justify right)", sda[1])
        self.assertIn("(shape bidirectional)", sda[1])
        si.parse_sexpr(new)
        # every other block is byte-identical, and the result is in KiCad's save order
        # (the new global labels sit in the global_label group, sorted by uuid)
        for kind in ("label", "global_label"):
            for s, e in se.top_level_blocks(SHEET, kind):
                if '"SDA"' not in SHEET[s:e]:
                    self.assertIn("\t" + SHEET[s:e] + "\n", new)
        self.assertEqual(se.kicad_order_problems(new), [])
        self.assertEqual([k for _p, k, _u in se.top_items(new)],
                         ["version", "generator", "label", "global_label", "global_label", "global_label",
                          "sheet_instances"])

    def test_label_to_global_with_rename(self):
        new, _ = se.op_label_to_global(SHEET, "I{slash}01", "USB_DP", "bidirectional")
        self.assertIn('(global_label "USB_DP"', new)
        self.assertNotIn("I{slash}01", new)
        self.assertIn('(uuid "33333333-3333-3333-3333-333333333333")', new)

    def test_rename_global_only_touches_globals(self):
        new, log = se.op_rename(SHEET, "global_label", "EN", "ESP_EN")
        self.assertEqual(log, ["global_label 'EN' -> 'ESP_EN' uuid 44444444-4444-4444-4444-444444444444"])
        self.assertEqual(new.replace('(global_label "ESP_EN"', '(global_label "EN"'), SHEET)

    def test_missing_targets_are_errors(self):
        with self.assertRaises(se.EditError):
            se.op_label_to_global(SHEET, "SCL", None, "passive")
        with self.assertRaises(se.EditError):
            se.op_rename(SHEET, "label", "EN", "X")          # EN is global, not local
        with self.assertRaises(se.EditError):
            se.op_label_to_global(SHEET, "SDA", None, "round")

    def test_write_keeps_crlf_and_refuses_unparsable_text(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "x.kicad_sch"
            p.write_bytes(SHEET.replace("\n", "\r\n").encode())
            text, crlf = se.read_sheet(p)
            self.assertTrue(crlf)
            self.assertNotIn("\r", text)
            new, _ = se.op_rename(text, "label", "SDA", "SDA2")
            se.write_sheet(p, new, crlf)
            raw = p.read_bytes()
            self.assertEqual(raw.count(b"\r\n"), raw.count(b"\n"))
            with self.assertRaises(ValueError):
                se.write_sheet(p, new[:-3], crlf)
            self.assertEqual(p.read_bytes(), raw, "a refused write must leave the file untouched")
            self.assertEqual(sorted(x.name for x in Path(t).iterdir()), ["x.kicad_sch"], "no temp files left")

    def test_insert_refuses_unverified_kind_and_unordered_sheet(self):
        bus = '(bus\n\t\t(pts\n\t\t\t(xy 0 0) (xy 2.54 0)\n\t\t)\n\t\t(uuid "99999999-9999-9999-9999-999999999999")\n\t)'
        with self.assertRaises(se.EditError) as cm:
            se.insert_sorted(SHEET, bus)
        self.assertIn("not verified", str(cm.exception))
        # swap the first two labels: no longer uuid-sorted, so there is no well-defined place
        blocks = se.top_level_blocks(SHEET, "label")
        (s1, e1), (s2, e2) = blocks[0], blocks[1]
        swapped = SHEET[:s1] + SHEET[s2:e2] + SHEET[e1:s2] + SHEET[s1:e1] + SHEET[e2:]
        self.assertNotEqual(se.kicad_order_problems(swapped), [])
        with self.assertRaises(se.EditError) as cm:
            se.op_label_to_global(swapped, "I{slash}01", None, "passive")
        self.assertIn("not in KiCad's save order", str(cm.exception))

    def test_cli_dry_run_writes_nothing_and_accepts_slash(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "x.kicad_sch"
            p.write_text(SHEET, encoding="utf-8")
            r = subprocess.run([sys.executable, str(TOOLS / "sch_edit.py"), "--dry-run", "label-to-global",
                                str(p), "--name", "I/01", "--new-name", "USB_DP"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("USB_DP", r.stdout)
            self.assertEqual(p.read_text(encoding="utf-8"), SHEET)
            r = subprocess.run([sys.executable, str(TOOLS / "sch_edit.py"), "rename-label", str(p),
                                "--name", "NOPE", "--new-name", "X"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 3)
            self.assertIn("nothing written", r.stderr)


class KiCadOrderTests(unittest.TestCase):
    """The insertion rule is checked against files KiCad itself wrote: taking any item
    out of a KiCad-saved sheet and inserting it again must reproduce the file exactly."""

    SUB_SHEETS = sorted(p for p in PROJECT.glob("*.kicad_sch") if p.name != nc.ROOT_SHEET_NAME)

    @staticmethod
    def body_items(text: str):
        """(item text with its tab and newline, block text) for each body item."""
        items = se.top_items(text)
        out = []
        for pos, kind, _uid in items:
            if kind in se.BODY_ORDER:
                end = se.balanced_end(text, pos + 1)
                assert text[end] == "\n"
                out.append((pos, end + 1, text[pos + 1:end]))
        return out

    def test_project_sheets_are_in_kicad_order(self):
        self.assertGreaterEqual(len(self.SUB_SHEETS), 7)
        for p in self.SUB_SHEETS:
            text, _ = se.read_sheet(p)
            self.assertEqual(se.kicad_order_problems(text), [], p.name)

    def test_reinserting_any_item_reproduces_the_kicad_file(self):
        naive_differs = 0
        n = 0
        for p in self.SUB_SHEETS:
            text, _ = se.read_sheet(p)
            for start, end, block in self.body_items(text):
                without = text[:start] + text[end:]
                self.assertEqual(se.insert_sorted(without, block), text, f"{p.name}: {block[:60]!r}")
                n += 1
                # the old rule (append before the end) would not reproduce most of them
                naive = without.rstrip()[:-1] + "\t" + block + "\n)\n"
                naive_differs += naive != text
        self.assertGreater(n, 300)
        self.assertGreater(naive_differs, n // 2, "test has no teeth: appending would also pass")

    def test_rebuilding_whole_groups_in_any_order_reproduces_the_file(self):
        import random
        rng = random.Random(1234)
        text, _ = se.read_sheet(PROJECT / "power.kicad_sch")
        for kind in ("label", "wire", "junction", "global_label"):
            items = [it for it in self.body_items(text) if it[2].startswith(f"({kind}")]
            self.assertGreater(len(items), 3, kind)
            stripped = text
            for start, end, _b in reversed(items):        # remove the whole group
                stripped = stripped[:start] + stripped[end:]
            blocks = [b for _s, _e, b in items]
            rng.shuffle(blocks)
            rebuilt = stripped
            for b in blocks:                              # first insert lands with no group present
                rebuilt = se.insert_sorted(rebuilt, b)
            self.assertEqual(rebuilt, text, kind)


class PinDirectionTests(unittest.TestCase):
    def test_two_pin_passive_pins_point_into_their_body(self):
        """For every R/C on every sheet: the direction from each pin end towards the body
        must point at the other pin (they face each other across the body)."""
        checked = 0
        for sheet_path in sorted(PROJECT.glob("*.kicad_sch")):
            sheet = si.load_sheet(sheet_path)
            for s in sheet.symbols:
                if s.is_power or not re.match(r"^[RC]\d+$", s.ref) or len(s.pins) != 2:
                    continue
                (n1, _, p1), (n2, _, p2) = s.pins
                d1, d2 = s.pin_dirs[n1], s.pin_dirs[n2]
                v = (p2[0] - p1[0], p2[1] - p1[1])
                with self.subTest(sheet=sheet_path.name, ref=s.ref, rot=s.rot, mirror=s.mirror):
                    self.assertGreater(d1[0] * v[0] + d1[1] * v[1], 0)
                    self.assertLess(d2[0] * v[0] + d2[1] * v[1], 0)
                checked += 1
        self.assertGreater(checked, 50)


class LabelOrientationTests(unittest.TestCase):
    # Sheets as committed before any tool-made label existed: every global label in them
    # was placed by a person in KiCad.
    GROUND_TRUTH_COMMIT = "63c7f23"

    def test_away_rotation_reproduces_every_global_label_placed_in_kicad(self):
        """Ground truth: the global labels people placed in KiCad all point away from their
        wire or pin. away_rotation must reproduce each one's rotation."""
        checked = exact = 0
        with tempfile.TemporaryDirectory() as t:
            for sheet_path in sorted(PROJECT.glob("*.kicad_sch")):
                rel = sheet_path.relative_to(REPO).as_posix()
                blob = git(REPO, "show", f"{self.GROUND_TRUTH_COMMIT}:{rel}").stdout
                gt = Path(t) / sheet_path.name
                gt.write_text(blob, encoding="utf-8")
                sheet = si.load_sheet(gt)
                text, _ = se.read_sheet(gt)
                for s, e in se.top_level_blocks(text, "global_label"):
                    at = se._field(text[s:e], "at").group(1).split()
                    p = (si.to_iu(at[0]), si.to_iu(at[1]))
                    rot, why = se.away_rotation(sheet, p)
                    human = int(float(at[2])) % 360
                    with self.subTest(sheet=sheet_path.name, label=se.label_text(text[s:e]), at=at):
                        self.assertIsNotNone(rot, why)
                        # a person may turn a label sideways, but never into its own wire/pin
                        self.assertNotEqual(human, (rot + 180) % 360, why)
                    checked += 1
                    exact += rot == human
        self.assertGreaterEqual(checked, 20)
        self.assertGreaterEqual(exact, 20, "away_rotation should match most human placements exactly")

    def test_ambiguous_attachment_keeps_rotation_and_says_so(self):
        new, log = se.op_label_to_global(SHEET, "SDA", None, "passive",
                                         sheet=si.Sheet(path=Path("x"), symbols=[], items=[], wires=[],
                                                        nongrid_lib_symbols=[]))
        self.assertTrue(all("REVIEW" in line for line in log), log)
        self.assertIn("(at 30.48 20.32 180)", new)


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cli = require_kicad_cli()

    def export(self, proj: Path, tag: str) -> dict:
        out = proj.parent / f"{tag}.xml"
        nc.export_netlist(self.cli, proj / nc.ROOT_SHEET_NAME, out)
        return nc.load_netlist(out)

    def test_remove_no_connect_then_add_global_connects_the_pin(self):
        with tempfile.TemporaryDirectory() as t:
            proj = copy_project(Path(t))
            sheet_path = proj / "power.kicad_sch"
            sheet = si.load_sheet(sheet_path)
            # find a pin that carries a no-connect flag
            target = None
            for s in sheet.symbols:
                for num, _n, pos in s.pins:
                    if any(x["kind"] == "no_connect" for x in si.things_at(sheet, pos)):
                        target = (s.ref, num)
                        break
                if target:
                    break
            self.assertIsNotNone(target, "power.kicad_sch has no no-connect flag to test with")
            ref, pin = target
            before = self.export(proj, "before")
            self.assertTrue(before["pins"][(ref, pin)][1].endswith("+no_connect"))

            text, crlf = se.read_sheet(sheet_path)
            with self.assertRaises(se.EditError):                  # the flag occupies the pin end
                se.op_add_global_at_pin(text, sheet, ref, pin, "EDIT_TEST", "passive")
            text, log = se.op_remove_no_connect(text, sheet, ref, pin)
            self.assertEqual(len(log), 1)
            se.write_sheet(sheet_path, text, crlf)
            sheet = si.load_sheet(sheet_path)
            text, _ = se.read_sheet(sheet_path)
            text, log = se.op_add_global_at_pin(text, sheet, ref, pin, "EDIT_TEST", "passive")
            self.assertEqual(se.kicad_order_problems(text), [], "the new label must sit where KiCad puts it")
            se.write_sheet(sheet_path, text, crlf)
            # the new label sits exactly on the pin end
            sheet = si.load_sheet(sheet_path)
            pos = next(p for s in si.find_symbol(sheet, ref) for (n, _x, p) in s.pins if n == pin)
            self.assertEqual([x.get("text") for x in si.things_at(sheet, pos) if x["kind"] == "global_label"],
                             ["EDIT_TEST"])

            after = self.export(proj, "after")
            net_of = {node: n["name"] for n in after["nets"] for node in n["nodes"]}
            self.assertEqual(net_of[(ref, pin)], "EDIT_TEST")
            self.assertFalse(after["pins"][(ref, pin)][1].endswith("+no_connect"))
            # nothing else changed: before with the flag removed and the pin's net renamed
            old_net = next(n["name"] for n in before["nets"] if (ref, pin) in n["nodes"])
            expected = {**before,
                        "pins": {**before["pins"], (ref, pin): (before["pins"][(ref, pin)][0],
                                                                before["pins"][(ref, pin)][1][:-len("+no_connect")])}}
            d = nc.diff_netlists(expected, after)
            self.assertEqual(d["failures"], [], d)
            self.assertTrue(old_net.startswith("unconnected-("), old_net)

    def test_stub_wire_and_label_connect_and_refuse_touching_points(self):
        with tempfile.TemporaryDirectory() as t:
            proj = copy_project(Path(t))
            sheet_path = proj / "power.kicad_sch"
            sheet = si.load_sheet(sheet_path)
            target = next((s.ref, num) for s in sheet.symbols for num, _n, pos in s.pins
                          if any(x["kind"] == "no_connect" for x in si.things_at(sheet, pos)))
            ref, pin = target
            text, crlf = se.read_sheet(sheet_path)
            text, _ = se.op_remove_no_connect(text, sheet, ref, pin)
            se.write_sheet(sheet_path, text, crlf)
            sheet = si.load_sheet(sheet_path)
            inst = next(s for s in si.find_symbol(sheet, ref) if pin in s.pin_dirs)
            pos = next(p for n, _x, p in inst.pins if n == pin)
            bx, by = inst.pin_dirs[pin]

            # a junction on the would-be stub must be refused (a wire end there would connect)
            mid = (pos[0] - bx * si.GRID_IU, pos[1] - by * si.GRID_IU)
            junction = (f'(junction\n\t\t(at {si.mm_str(mid[0])} {si.mm_str(mid[1])})\n\t\t(diameter 0)\n'
                        f'\t\t(color 0 0 0 0)\n\t\t(uuid "{"5" * 8}-5555-5555-5555-{"5" * 12}")\n\t)')
            with_j = se._insert_items(text, [junction])
            sheet_j = si.load_sheet(self._write(proj, "j.kicad_sch", with_j))
            with self.assertRaises(se.EditError) as cm:
                se.op_add_global_at_pin(with_j, sheet_j, ref, pin, "EDIT_TEST", "passive", "2.54")
            self.assertIn("would touch connection points", str(cm.exception))
            with self.assertRaises(se.EditError):
                se.op_add_global_at_pin(text, sheet, ref, pin, "EDIT_TEST", "passive", "1.0")   # off-grid

            # the shortest free stub (searched, not assumed) connects the pin through the new wire
            for k in range(1, 11):
                try:
                    new, log = se.op_add_global_at_pin(text, sheet, ref, pin, "EDIT_TEST", "passive",
                                                       si.mm_str(k * si.GRID_IU))
                    break
                except se.EditError:
                    continue
            else:
                self.fail(f"no free stub of 1.27..12.7 mm from {ref}.{pin}")
            self.assertEqual(len(log), 2)
            se.write_sheet(sheet_path, new, crlf)
            out = proj.parent / "stub.xml"
            nc.export_netlist(self.cli, proj / nc.ROOT_SHEET_NAME, out)
            after = nc.load_netlist(out)
            self.assertEqual(next(n["name"] for n in after["nets"] if (ref, pin) in n["nodes"]), "EDIT_TEST")

    @staticmethod
    def _write(proj: Path, name: str, text: str) -> Path:
        p = proj.parent / name
        p.write_text(text, encoding="utf-8")
        return p


if __name__ == "__main__":
    unittest.main()
