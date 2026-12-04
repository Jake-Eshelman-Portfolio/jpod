"""Sandbox tests for sexpr / sch_model / edit_ops. The fixture is a copy of one
JPod sheet; nothing here touches the real project.

    python -m unittest discover hardware/ai_refactor/tests
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import edit_ops as ops  # noqa: E402
from sch_model import Sheet, partition  # noqa: E402
from sexpr import dump, parse  # noqa: E402

FIXTURE = HERE / "fixtures" / "sandbox.kicad_sch"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "sandbox.kicad_sch"
        shutil.copy(FIXTURE, self.path)
        self.sheet = Sheet(self.path)
        self.before = partition(self.sheet)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def saved(self):
        """Save, re-read from disk, return the fresh Sheet."""
        self.sheet.save()
        return Sheet(self.path)


class RoundTrip(Base):
    def test_exact_roundtrip(self):
        text = FIXTURE.read_text(encoding="utf-8")
        self.assertEqual(dump(parse(text)), text)

    def test_save_without_edits_is_identical(self):
        self.sheet.save()
        self.assertEqual(self.path.read_bytes(), FIXTURE.read_bytes())


class Edits(Base):
    def test_translate_everything_keeps_connectivity(self):
        for n in self.sheet.root.children():
            if n.head in ("symbol", "wire", "label", "global_label", "junction", "no_connect", "text"):
                ops.translate(n, 2.54, 5.08)
        self.assertEqual(partition(self.saved()), self.before)

    def test_moving_one_part_breaks_connectivity(self):
        ref = next(p.ref for p in self.sheet.parts if not p.is_power)
        ops.move_part(self.sheet, ref, 25.4, 0)
        self.assertNotEqual(partition(self.saved()), self.before)

    def test_ripup_and_rewire_same_segments_keeps_connectivity(self):
        segs = [(w.a, w.b) for w in self.sheet.wires]
        juncs = list(self.sheet.junctions)
        self.assertGreater(ops.delete_items(self.sheet), 0)
        self.sheet.reload()
        self.assertNotEqual(partition(self.sheet), self.before)
        for a, b in segs:
            ops.add_wire(self.sheet, a, b, color="#2040ff")
        for j in juncs:
            ops.add_junction(self.sheet, j)
        fresh = self.saved()
        self.assertEqual(partition(fresh), self.before)
        # new items re-parse to the same text (stable formatting)
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(dump(parse(text)), text)
        self.assertIn("(color 32 64 255 1)", text)

    def test_rotate_and_back_restores_part(self):
        ref = next(p.ref for p in self.sheet.parts if not p.is_power)
        before_text = dump(self.sheet.part(ref).node)
        orig = self.sheet.part(ref).rot
        ops.place_part(self.sheet, ref, rot=orig + 90)
        self.assertNotEqual(dump(self.sheet.part(ref).node), before_text)
        ops.place_part(self.sheet, ref, rot=orig)
        self.assertEqual(dump(self.sheet.part(ref).node), before_text)

    def test_set_wire_color(self):
        w = self.sheet.wires[0].node
        ops.set_wire_color(w, "#e08000")
        self.assertIn("(color 224 128 0 1)", dump(w))
        ops.set_wire_color(w, None)
        self.assertNotIn("(color 224", dump(w))

    def test_snap_parts_puts_pins_on_grid(self):
        self.assertGreater(ops.snap_parts(self.sheet), 0)   # sandbox has off-grid parts
        fresh = self.saved()
        off = [pp.key for pp in fresh.pins() if ops.snap_pt(pp.at) != pp.at]
        self.assertEqual(off, [])

    def test_saved_file_keeps_its_line_endings(self):
        ops.add_junction(self.sheet, (0, 0))
        self.sheet.save()
        raw = self.path.read_bytes()
        if b"\r\n" in FIXTURE.read_bytes():
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))


if __name__ == "__main__":
    unittest.main()
