"""Tests for sch_inspect.py.

The geometry is verified against KiCad itself (kicad-cli), not against our own
assumptions:
  * ground truth: an asymmetric symbol is placed in all 12 rotation/mirror
    combinations, a uniquely named label is put on every *computed* pin end,
    and KiCad's netlist must put each pin on exactly the expected label's net;
  * a negative control proves the ground-truth test can fail;
  * coincidence: on the real jPod project every pin KiCad reports as connected
    has something at its computed end, and every pin KiCad reports as
    unconnected has nothing there (except a no-connect flag).
"""
from __future__ import annotations

import tempfile
import unittest
import uuid
from pathlib import Path

from _support import PROJECT, ROOT_NAME, balanced_end, export_netlist, nc, require_kicad_cli, si


class ParserTests(unittest.TestCase):
    def test_strings_atoms_and_escapes(self):
        t = si.parse_sexpr('(a "x \\"q\\" y" 1.27 (b yes) "")')
        self.assertEqual(t[0], "a")
        self.assertIsInstance(t[0], si.Sym)
        self.assertEqual(t[1], 'x "q" y')
        self.assertNotIsInstance(t[1], si.Sym)
        self.assertEqual(t[2], "1.27")
        self.assertEqual(t[3], ["b", "yes"])
        self.assertEqual(t[4], "")

    def test_parens_inside_strings(self):
        t = si.parse_sexpr('(label "A(B)" (at 1 2 0))')
        self.assertEqual(t[1], "A(B)")

    def test_unbalanced_is_an_error(self):
        with self.assertRaises(ValueError):
            si.parse_sexpr("(a (b)")
        with self.assertRaises(ValueError):
            si.parse_sexpr("(a))")

    def test_all_project_sheets_parse(self):
        files = sorted(PROJECT.glob("*.kicad_sch"))
        self.assertGreaterEqual(len(files), 8)
        for f in files:
            with self.subTest(sheet=f.name):
                sh = si.load_sheet(f)
                self.assertIsInstance(sh.symbols, list)


class UnitTests(unittest.TestCase):
    def test_grid_math(self):
        self.assertTrue(si.on_grid(si.to_iu("254")))          # 200 * 1.27
        self.assertFalse(si.on_grid(si.to_iu("254.889")))
        self.assertEqual(si.snap_iu(si.to_iu("254.889")), si.to_iu("255.27"))   # 0.889 past 254 > half step
        self.assertEqual(si.snap_iu(si.to_iu("254.5")), si.to_iu("254"))
        self.assertEqual(si.snap_iu(si.to_iu("1.905")), si.to_iu("2.54"))   # exact tie -> away from zero
        self.assertEqual(si.snap_iu(si.to_iu("-0.6")), 0)
        self.assertEqual(si.mm_str(si.to_iu("12.70")), "12.7")
        self.assertEqual(si.mm_str(0), "0")

    def test_transform_matches_screen_directions(self):
        up = (0, si.to_iu("5.08"))              # library pin pointing up (library Y is up)
        right = (si.to_iu("2.54"), 0)
        d = si.to_iu("5.08")
        self.assertEqual(si.transform_pin(*up, 0, None), (0, -d))     # above origin on screen
        self.assertEqual(si.transform_pin(*up, 90, None), (-d, 0))    # CCW: up -> left
        self.assertEqual(si.transform_pin(*up, 180, None), (0, d))    # down
        self.assertEqual(si.transform_pin(*up, 270, None), (d, 0))    # right
        self.assertEqual(si.transform_pin(*up, 0, "x"), (0, d))       # mirror x flips vertically
        self.assertEqual(si.transform_pin(*right, 0, "y"), (-si.to_iu("2.54"), 0))  # mirror y flips horizontally
        with self.assertRaises(ValueError):
            si.transform_pin(1, 1, 45, None)


# --------------------------------------------------------------------------- #
# Ground truth from KiCad
# --------------------------------------------------------------------------- #
GT_SYMBOLS = [("display.kicad_sch", "Transistor_FET:AO3400A"), ("power.kicad_sch", "jpod:BQ24075RGTR")]
GT_CASES = [(r, m) for r in (0, 90, 180, 270) for m in (None, "x", "y")]


def _lib_block(sheet_file: str, key: str) -> str:
    text = (PROJECT / sheet_file).read_text(encoding="utf-8")
    opener = f'(symbol "{key}"'
    assert text.count(opener) == 1, f"{opener} must occur exactly once in {sheet_file}"
    s = text.index(opener)
    return text[s:balanced_end(text, s)]


def build_ground_truth(out_dir: Path, transform) -> tuple[Path, dict]:
    """Write a standalone schematic with labels on transform-computed pin ends."""
    root_uuid = str(uuid.uuid4())
    libs, body, expect, n = [], [], {}, 0
    for sheet_file, key in GT_SYMBOLS:
        lib = _lib_block(sheet_file, key)
        libs.append(lib)
        pins = si._lib_pins(si.parse_sexpr(f"(lib_symbols {lib})"), key)
        assert len({(p.x, p.y) for p in pins}) == len(pins), "ground-truth symbol needs distinct pin positions"
        for rot, mir in GT_CASES:
            n += 1
            ref = f"U{n}"
            x, y = si.to_iu("50.8") * (1 + (n - 1) % 6), si.to_iu("50.8") * (1 + (n - 1) // 6)
            X, Y = si.mm_str(x), si.mm_str(y)
            mirror = f"(mirror {mir})" if mir else ""
            body.append(
                f'(symbol (lib_id "{key}") (at {X} {Y} {rot}) {mirror} (unit 1) (exclude_from_sim no) '
                f'(in_bom yes) (on_board yes) (dnp no) (uuid "{uuid.uuid4()}")'
                f' (property "Reference" "{ref}" (at {X} {Y} 0) (effects (font (size 1.27 1.27))))'
                f' (property "Value" "v" (at {X} {Y} 0) (effects (font (size 1.27 1.27))))'
                f' (property "Footprint" "" (at {X} {Y} 0) (effects (font (size 1.27 1.27)) (hide yes)))'
                f' (instances (project "gt" (path "/{root_uuid}" (reference "{ref}") (unit 1)))))')
            for p in pins:
                dx, dy = transform(p.x, p.y, rot, mir)
                name = f"{ref}_P{p.number}"
                expect[(ref, p.number)] = name
                body.append(f'(label "{name}" (at {si.mm_str(x + dx)} {si.mm_str(y + dy)} 0) '
                            f'(effects (font (size 1.27 1.27)) (justify left bottom)) (uuid "{uuid.uuid4()}"))')
    doc = (f'(kicad_sch (version 20260306) (generator "eeschema") (generator_version "10.0") '
           f'(uuid "{root_uuid}") (paper "A2")\n(lib_symbols {" ".join(libs)})\n'
           + "\n".join(body) + '\n(sheet_instances (path "/" (page "1")))\n)\n')
    sch = out_dir / "gt.kicad_sch"
    sch.write_text(doc, encoding="utf-8")
    return sch, expect


def ground_truth_mismatches(transform) -> tuple[int, list]:
    cli = require_kicad_cli()
    with tempfile.TemporaryDirectory() as t:
        sch, expect = build_ground_truth(Path(t), transform)
        out = Path(t) / "gt.xml"
        nc.export_netlist(cli, sch, out)
        nl = nc.load_netlist(out)
    got = {node: net["name"].lstrip("/") for net in nl["nets"] for node in net["nodes"]}
    bad = [(k, v, got.get(k)) for k, v in expect.items() if got.get(k) != v]
    return len(expect), bad


class KiCadGroundTruthTests(unittest.TestCase):
    def test_transform_agrees_with_kicad_for_all_rotations_and_mirrors(self):
        total, bad = ground_truth_mismatches(si.transform_pin)
        self.assertEqual(total, sum(len(si._lib_pins(si.parse_sexpr(f"(lib_symbols {_lib_block(f, k)})"), k))
                                    for f, k in GT_SYMBOLS) * len(GT_CASES))
        self.assertEqual(bad, [], f"{len(bad)} of {total} pins disagree with KiCad")

    def test_negative_control_wrong_mirror_order_is_detected(self):
        def mirror_then_rotate(px, py, rot, mirror):
            x, y = px, -py
            if mirror == "x":
                y = -y
            elif mirror == "y":
                x = -x
            return si.transform_pin(x, -y, rot, None)
        _, bad = ground_truth_mismatches(mirror_then_rotate)
        self.assertGreater(len(bad), 0, "ground-truth test failed to detect a wrong transform")

    def test_negative_control_wrong_rotation_direction_is_detected(self):
        def clockwise(px, py, rot, mirror):
            return si.transform_pin(px, py, (360 - rot) % 360, mirror)
        _, bad = ground_truth_mismatches(clockwise)
        self.assertGreater(len(bad), 0, "ground-truth test failed to detect a wrong transform")


class ProjectCoincidenceTests(unittest.TestCase):
    """Every pin's computed end agrees with KiCad's connectivity on the real project."""

    @classmethod
    def setUpClass(cls):
        require_kicad_cli()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.nl = nc.load_netlist(cls._export(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @staticmethod
    def _export(tmp: Path) -> Path:
        out = tmp / "project.xml"
        nc.export_netlist(require_kicad_cli(), PROJECT / ROOT_NAME, out)
        return out

    def test_every_pin_end_matches_kicad_connectivity(self):
        import xml.etree.ElementTree as ET
        root = ET.parse(str(Path(self.tmp.name) / "project.xml")).getroot()
        sheet_of = {c.get("ref"): c.find("property[@name='Sheetfile']").get("value") for c in root.iter("comp")}
        sheets = {f: si.load_sheet(PROJECT / f) for f in set(sheet_of.values())}
        per_sheet: dict[str, int] = {}
        misses = []
        checked = 0
        for net in self.nl["nets"]:
            unconnected = net["name"].startswith("unconnected-(")
            for ref, pin in net["nodes"]:
                sh = sheets[sheet_of[ref]]
                insts = si.find_symbol(sh, ref)
                found = [(s, pos) for s in insts for (num, _n, pos) in s.pins if num == pin]
                if len(found) != 1:
                    misses.append(f"{ref}.{pin}: located {len(found)} times on {sh.path.name}")
                    continue
                s, pos = found[0]
                things = [t for t in si.things_at(sh, pos, exclude=("pin", s.uuid, pin)) if t["kind"] != "no_connect"]
                ok = (not things) if unconnected else bool(things)
                checked += 1
                per_sheet[sh.path.name] = per_sheet.get(sh.path.name, 0) + 1
                if not ok:
                    misses.append(f"{ref}.{pin} net {net['name']} at {si.fmt_pt(pos)} on {sh.path.name}: "
                                  f"{[t['kind'] for t in things]}")
        self.assertEqual(misses, [], f"{len(misses)} pin(s) disagree with KiCad")
        self.assertEqual(checked, len(self.nl["pins"]))
        sheets_with_parts = {f for f in sheet_of.values()}
        self.assertEqual(set(per_sheet), sheets_with_parts)
        print(f"\n    coincidence: {checked}/{checked} pins on {len(per_sheet)} sheets agree with KiCad")


if __name__ == "__main__":
    unittest.main()
