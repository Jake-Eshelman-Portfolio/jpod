"""Sandbox tests for symbol_pins / router / apply_plan (copies of JPod sheets only).

    python -m unittest discover hardware/ai_refactor/tests
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import apply_plan as A  # noqa: E402
import symbol_pins as sp  # noqa: E402
from layout_checks import check  # noqa: E402
from sch_model import Sheet, partition  # noqa: E402

FIX = HERE / "fixtures"


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(FIX / "sandbox.kicad_sch", self.tmp / "input.kicad_sch")
        shutil.copytree(FIX / "project", self.tmp / "project")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_identity_plan_reroutes_and_cleans_grid(self):
        path = self.tmp / "input.kicad_sch"
        before = partition(Sheet(path))
        report, _ = A.apply({}, {}, path)
        self.assertTrue(report["connectivity_ok"])
        self.assertEqual(report["unrouted"], [])
        fresh = Sheet(path)
        self.assertEqual(partition(fresh), before)
        rep = check(fresh)
        self.assertEqual(rep["off_grid"], [])
        self.assertEqual(rep["dangling"], [])

    def test_style_colors_wires(self):
        path = self.tmp / "input.kicad_sch"
        style = {"colors": {"btn": "#e08000"}, "classes": {"btn": ["BTN_.*"]}}
        A.apply({}, style, path)
        colored = [w for w in Sheet(path).wires if w.node.first("stroke").first("color") is not None]
        self.assertGreater(len(colored), 0)

    def _u3_plan(self, path):
        s = Sheet(path)
        u = next(p for p in s.parts if "TLV320" in p.lib_id)
        cur = sp.current_layout(s._lib_node(u.lib_key))
        return u, {"pin_sides": {u.ref: {"left": cur["left"][::-1],
                                         "right": cur["right"][::2] + [None] + cur["right"][1::2]}},
                   "parts": {u.ref: {"at": [u.x + 25.4, u.y]}}}

    def test_regroup_and_move_keeps_connectivity_and_updates_library(self):
        path = self.tmp / "project" / "audio.kicad_sch"
        lib = self.tmp / "project" / "library" / "jpod.kicad_sym"
        lib_before = lib.read_bytes()
        before = partition(Sheet(path))
        u, plan = self._u3_plan(path)
        report, _ = A.apply(plan, {}, path)
        self.assertTrue(report["connectivity_ok"], report["changed_nets"])
        self.assertEqual(report["unrouted"], [])
        self.assertEqual(partition(Sheet(path)), before)
        self.assertNotEqual(lib.read_bytes(), lib_before)
        # same pin numbers, embedded copy and library agree
        emb = Sheet(path)._lib_node(u.lib_key)
        from sexpr import parse
        libsym = next(x for x in parse(lib.read_text(encoding="utf-8")).items[0].children("symbol")
                      if x.arg(0) == u.lib_key.split(":")[1])
        self.assertEqual(sp.current_layout(emb), sp.current_layout(libsym))
        self.assertEqual(sp.current_layout(emb)["left"], plan["pin_sides"][u.ref]["left"])

    def test_two_symbols_same_library_both_saved(self):
        path = self.tmp / "project" / "audio.kicad_sch"
        lib = self.tmp / "project" / "library" / "jpod.kicad_sym"
        u, plan = self._u3_plan(path)
        plan["pin_sides"]["U2"] = {"left": ["1", "3"], "right": ["5"], "bottom": ["2"]}
        report, _ = A.apply(plan, {}, path)
        self.assertTrue(report["connectivity_ok"], report["changed_nets"])
        from sexpr import parse
        libroot = parse(lib.read_text(encoding="utf-8")).items[0]
        emb_sheet = Sheet(path)
        for key in (u.lib_key, emb_sheet.part("U2").lib_key):
            ls = next(x for x in libroot.children("symbol") if x.arg(0) == key.split(":")[1])
            self.assertEqual(sp.current_layout(emb_sheet._lib_node(key)), sp.current_layout(ls), key)

    def test_dry_run_writes_nothing(self):
        path = self.tmp / "project" / "audio.kicad_sch"
        lib = self.tmp / "project" / "library" / "jpod.kicad_sym"
        sch_before, lib_before = path.read_bytes(), lib.read_bytes()
        _, plan = self._u3_plan(path)
        A.apply(plan, {}, path, dry_run=True)
        self.assertEqual(path.read_bytes(), sch_before)
        self.assertEqual(lib.read_bytes(), lib_before)

    def test_regroup_refuses_symbol_shared_with_other_sheets(self):
        proj = self.tmp / "project"
        other = (proj / "audio.kicad_sch").read_text(encoding="utf-8")
        (proj / "other.kicad_sch").write_text(other, encoding="utf-8")      # same symbols used elsewhere
        u, plan = self._u3_plan(proj / "audio.kicad_sch")
        with self.assertRaises(ValueError):
            A.apply(plan, {}, proj / "audio.kicad_sch")
        plan["allow_shared_symbols"] = True
        report, _ = A.apply(plan, {}, proj / "audio.kicad_sch", dry_run=True)
        self.assertTrue(report["connectivity_ok"])

    def test_regroup_rejects_unknown_pin(self):
        s = Sheet(self.tmp / "project" / "audio.kicad_sch")
        u = next(p for p in s.parts if "TLV320" in p.lib_id)
        with self.assertRaises(KeyError):
            sp.regroup(s._lib_node(u.lib_key), {"left": ["999"]})


if __name__ == "__main__":
    unittest.main()
