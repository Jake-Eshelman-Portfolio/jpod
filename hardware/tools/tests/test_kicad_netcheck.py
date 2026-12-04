"""Tests for the netlist comparison in kicad_netcheck.py.

Unit tests use small hand-written XML netlists. Integration tests copy the real
jPod project to a temporary folder, make ONE targeted text edit to
power.kicad_sch, export with kicad-cli and compare against the untouched copy.
Integration tests require kicad-cli and fail (never skip) without it.
"""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from _support import (PROJECT, append_top_level, block_by_uuid, block_containing, copy_project,
                      export_netlist, nc, replace_once, require_kicad_cli, set_wire_points, si,
                      text_note, top_level_blocks, wire_item)

# --------------------------------------------------------------------------- #
# Unit tests on hand-written netlists
# --------------------------------------------------------------------------- #
COMPS = {
    "R1": dict(value="10k", footprint="R_0603", tstamp="aaaa-1"),
    "R2": dict(value="10k", footprint="R_0603", tstamp="aaaa-2"),
    "C1": dict(value="100nF", footprint="C_0603", tstamp="aaaa-3"),
    "U1": dict(value="MCU", footprint="QFN", tstamp="aaaa-4"),
}
NETS = [
    ("/SDA", [("R1", "1", "passive"), ("U1", "3", "bidirectional")]),
    ("/SCL", [("R2", "1", "passive"), ("U1", "4", "bidirectional")]),
    ("+3V3", [("R1", "2", "passive"), ("R2", "2", "passive"), ("C1", "1", "passive"), ("U1", "1", "power_in")]),
    ("GND", [("C1", "2", "passive"), ("U1", "2", "power_in")]),
    ("unconnected-(U1-Pad5)", [("U1", "5", "input+no_connect")]),
]


def mk_xml(comps=None, nets=None, comp_order=None) -> str:
    comps = COMPS if comps is None else comps
    nets = NETS if nets is None else nets
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<export version="E">', "  <design>",
           "    <source>x.kicad_sch</source><date>2026-01-01T00:00:00</date><tool>Eeschema 10.0.6</tool>",
           '    <sheet number="1" name="/" tstamps="/"><title_block><source>x.kicad_sch</source></title_block></sheet>',
           "  </design>", "  <components>"]
    for ref in (comp_order or comps):
        c = comps[ref]
        out.append(f'    <comp ref="{ref}"><value>{c["value"]}</value><footprint>{c["footprint"]}</footprint>'
                   f'<libsource lib="Device" part="X" description=""/>'
                   f'<property name="Sheetfile" value="x.kicad_sch"/>'
                   f'<sheetpath names="/" tstamps="/"/><tstamps>{c["tstamp"]}</tstamps></comp>')
    out.append("  </components>")
    out.append("  <nets>")
    for code, (name, nodes) in enumerate(nets, 1):
        out.append(f'    <net code="{code}" name="{name}" class="Default">')
        for ref, pin, ptype in nodes:
            out.append(f'      <node ref="{ref}" pin="{pin}" pintype="{ptype}"/>')
        out.append("    </net>")
    out.append("  </nets>")
    out.append("</export>")
    return "\n".join(out)


class UnitDiffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def load(self, xml: str) -> dict:
        self.n += 1
        p = Path(self.tmp.name) / f"{self.n}.xml"
        p.write_text(xml, encoding="utf-8")
        return nc.load_netlist(p)

    def diff(self, a_xml: str, b_xml: str) -> dict:
        return nc.diff_netlists(self.load(a_xml), self.load(b_xml))

    def assertFailMentions(self, d, *needles):
        self.assertEqual(d["status"], nc.FAIL, d)
        self.assertNotEqual(d["hash_a"], d["hash_b"])
        text = "\n".join(d["failures"])
        for n in needles:
            self.assertIn(n, text)

    def test_identical(self):
        d = self.diff(mk_xml(), mk_xml())
        self.assertEqual((d["status"], d["failures"], d["warnings"]), (nc.PASS, [], []))
        self.assertEqual(d["hash_a"], d["hash_b"])

    def test_order_and_net_codes_and_header_ignored(self):
        shuffled = [(n, list(reversed(nodes))) for n, nodes in reversed(NETS)]
        b = mk_xml(nets=shuffled, comp_order=list(reversed(COMPS))).replace("2026-01-01", "2030-12-31")
        d = self.diff(mk_xml(), b)
        self.assertEqual(d["status"], nc.PASS, d)
        self.assertEqual(d["hash_a"], d["hash_b"])

    def test_user_net_rename_is_warning_and_hash_unchanged(self):
        nets = [("/I2C_SDA" if n == "/SDA" else n, nodes) for n, nodes in NETS]
        d = self.diff(mk_xml(), mk_xml(nets=nets))
        self.assertEqual(d["status"], nc.WARN, d)
        self.assertEqual(d["hash_a"], d["hash_b"])
        self.assertIn("'/SDA' -> '/I2C_SDA'", d["warnings"][0])

    def test_auto_net_rename_is_ignored(self):
        a = NETS + [("Net-(R9-Pad1)", [("R9", "1", "passive"), ("C9", "1", "passive")])]
        b = NETS + [("Net-(C9-Pad1)", [("R9", "1", "passive"), ("C9", "1", "passive")])]
        comps = {**COMPS, "R9": dict(value="1k", footprint="R", tstamp="b1"),
                 "C9": dict(value="1u", footprint="C", tstamp="b2")}
        d = self.diff(mk_xml(comps, a), mk_xml(comps, b))
        self.assertEqual(d["status"], nc.PASS, d)

    def test_pin_moved_to_other_net(self):
        nets = [("/SDA", [("U1", "3", "bidirectional")]),
                ("/SCL", [("R1", "1", "passive"), ("R2", "1", "passive"), ("U1", "4", "bidirectional")]),
                *NETS[2:]]
        d = self.diff(mk_xml(), mk_xml(nets=nets))
        # one line per changed net, each naming the moved pin and where it went / came from
        self.assertEqual([f for f in d["failures"] if f.startswith("connectivity:")], [
            "connectivity: net /SCL {R2.1, U1.4} is now /SCL {R1.1, R2.1, U1.4}; joined: R1.1 (from /SDA)",
            "connectivity: net /SDA {R1.1, U1.3} is now /SDA {U1.3}; moved away: R1.1 (to /SCL)",
        ])

    def test_nets_merged(self):
        merged = [("/SDA", NETS[0][1] + NETS[1][1]), *NETS[2:]]
        d = self.diff(mk_xml(), mk_xml(nets=merged))
        # a plain merge is one line: the absorbed net is listed under "joined"
        self.assertEqual([f for f in d["failures"] if f.startswith("connectivity:")], [
            "connectivity: net /SCL {R2.1, U1.4} is now /SDA {R1.1, R2.1, U1.3, U1.4}; "
            "joined: R1.1, U1.3 (from /SDA)",
        ])

    def test_pin_disconnected(self):
        nets = [("/SDA", [("U1", "3", "bidirectional")]), ("unconnected-(R1-Pad1)", [("R1", "1", "passive")]),
                *NETS[1:]]
        d = self.diff(mk_xml(), mk_xml(nets=nets))
        self.assertFailMentions(d, "connectivity: net /SDA {R1.1, U1.3} is now /SDA {U1.3}; "
                                   "moved away: R1.1 (to unconnected-(R1-Pad1))")

    def test_large_net_is_summarised_but_moved_pins_are_named(self):
        big = [("C1", "1", "passive")] + [(f"C{i}", "1", "passive") for i in range(10, 22)]
        comps = {**COMPS, **{f"C{i}": dict(value="1u", footprint="C", tstamp=f"c{i}") for i in range(10, 22)}}
        a = [n for n in NETS if n[0] != "+3V3"] + [("+3V3", NETS[2][1] + big[1:])]
        b = [n for n in NETS if n[0] != "+3V3"] + [("+3V3", [x for x in a[-1][1] if x[0] != "C15"]),
                                                    ("Net-(C15-Pad1)", [("C15", "1", "passive")])]
        d = self.diff(mk_xml(comps, a), mk_xml(comps, b))
        self.assertFailMentions(d, "connectivity: net +3V3 (16 pins) is now +3V3 (15 pins); "
                                   "moved away: C15.1 (to Net-(C15-Pad1))")
        self.assertEqual(len(d["failures"]), 1, d["failures"])

    def test_value_changed(self):
        comps = {**COMPS, "C1": {**COMPS["C1"], "value": "1uF"}}
        d = self.diff(mk_xml(), mk_xml(comps=comps))
        self.assertFailMentions(d, "component C1 changed value: '100nF' -> '1uF'")

    def test_footprint_changed(self):
        comps = {**COMPS, "R1": {**COMPS["R1"], "footprint": "R_0402"}}
        d = self.diff(mk_xml(), mk_xml(comps=comps))
        self.assertFailMentions(d, "component R1 changed footprint")

    def test_component_deleted(self):
        comps = {k: v for k, v in COMPS.items() if k != "R2"}
        nets = [("/SDA", NETS[0][1]), ("/SCL", [("U1", "4", "bidirectional")]),
                ("+3V3", [n for n in NETS[2][1] if n[0] != "R2"]), *NETS[3:]]
        d = self.diff(mk_xml(), mk_xml(comps=comps, nets=nets))
        self.assertFailMentions(d, "component removed: R2")

    def test_symbol_uuid_changed(self):
        comps = {**COMPS, "U1": {**COMPS["U1"], "tstamp": "ffff-9"}}
        d = self.diff(mk_xml(), mk_xml(comps=comps))
        self.assertFailMentions(d, "component U1 changed tstamps")

    def test_no_connect_flag_change_is_a_failure(self):
        nets = NETS[:4] + [("unconnected-(U1-Pad5)", [("U1", "5", "input")])]
        d = self.diff(mk_xml(), mk_xml(nets=nets))
        self.assertFailMentions(d, "pin U1.5 attributes changed")

    def test_duplicate_pin_in_two_nets_is_rejected(self):
        nets = NETS + [("/X", [("R1", "1", "passive")])]
        with self.assertRaises(nc.ToolError):
            self.load(mk_xml(nets=nets))


class UnitErcTests(unittest.TestCase):
    def erc(self, violations) -> dict:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump({"kicad_version": "10.0.6", "sheets": [{"path": "/", "violations": violations}]}, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return nc.load_erc(Path(tmp.name))

    V1 = {"severity": "warning", "type": "pin_to_pin", "items": [{"description": "Pin 1 of U1"}]}
    V2 = {"severity": "error", "type": "pin_not_connected", "items": [{"description": "Pin 2 of R1"}]}

    def test_same_is_ok_and_resolved_is_info(self):
        d = nc.diff_erc(self.erc([self.V1, self.V2]), self.erc([self.V1]))
        self.assertEqual(d["failures"], [])
        self.assertEqual(len(d["info"]), 1)

    def test_new_violation_fails_even_if_count_is_equal(self):
        d = nc.diff_erc(self.erc([self.V1]), self.erc([self.V2]))
        self.assertEqual(len(d["failures"]), 1)
        self.assertIn("pin_not_connected", d["failures"][0])


# --------------------------------------------------------------------------- #
# Integration tests on the real project (kicad-cli required)
# --------------------------------------------------------------------------- #
POWER = "power.kicad_sch"


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        require_kicad_cli()
        cls._tmp = tempfile.TemporaryDirectory()
        base = copy_project(Path(cls._tmp.name) / "base")
        cls.baseline = export_netlist(base)
        cls.baseline_hash = nc.netlist_hash(cls.baseline)
        cls.sheet = si.load_sheet(PROJECT / POWER)
        cls.text = (PROJECT / POWER).read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    # -- helpers --
    def mutate(self, new_power_text: str) -> tuple[dict, Path]:
        self.assertNotEqual(new_power_text, self.text, "mutation did not change the file")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        proj = copy_project(Path(tmp.name))
        (proj / POWER).write_text(new_power_text, encoding="utf-8")
        nl = export_netlist(proj)
        return nc.diff_netlists(self.baseline, nl), proj

    def assertPass(self, d):
        self.assertEqual(d["failures"], [], d)
        self.assertEqual(d["status"], nc.PASS, d)
        self.assertEqual(d["hash_b"], self.baseline_hash)

    def assertFail(self, d, *needles):
        self.assertEqual(d["status"], nc.FAIL, d)
        self.assertNotEqual(d["hash_b"], self.baseline_hash)
        text = "\n".join(d["failures"])
        for n in needles:
            self.assertIn(n, text, text)

    def assertConnectivityLineNames(self, d, *needles):
        """FAIL, and one single connectivity line mentions every needle (as a whole token)."""
        self.assertFail(d)
        pats = [re.compile(r"(?<![\w.])" + re.escape(n) + r"(?![\w])") for n in needles]
        lines = [f for f in d["failures"] if f.startswith("connectivity: ")]
        self.assertTrue(any(all(p.search(f) for p in pats) for f in lines),
                        f"no connectivity line names all of {needles}:\n" + "\n".join(lines))

    def power_nets(self) -> dict[str, list]:
        return {n["name"]: n["nodes"] for n in self.baseline["nets"]}

    def power_refs(self, prefix: str) -> list[str]:
        refs = [s.ref for s in self.sheet.symbols if s.ref.startswith(prefix) and not s.is_power]
        return sorted(set(refs), key=lambda r: (len(r), r))

    def wires(self):
        return sorted((it for it in self.sheet.items if it.kind == "wire"), key=lambda w: w.uuid)

    # -- determinism --
    def test_export_is_deterministic(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        proj = copy_project(Path(tmp.name))
        self.assertEqual(nc.netlist_hash(export_netlist(proj, "a.xml")), self.baseline_hash)
        self.assertEqual(nc.netlist_hash(export_netlist(proj, "b.xml")), self.baseline_hash)

    # -- changes that must PASS --
    def test_pass_add_text_note(self):
        d, _ = self.mutate(append_top_level(self.text, text_note(25.4, 25.4, "netcheck test note")))
        self.assertPass(d)

    def test_pass_change_wire_stroke(self):
        w = self.wires()[0]
        s, e = block_by_uuid(self.text, "wire", w.uuid)
        d, _ = self.mutate(replace_once(self.text, "(type default)", "(type dash)", s, e))
        self.assertPass(d)

    def test_pass_split_wire_into_two_collinear_segments(self):
        for w in self.wires():
            a, b = w.points[0], w.points[-1]
            if (a[0] != b[0] and a[1] != b[1]) or (a[0] + b[0]) % 2 or (a[1] + b[1]) % 2:
                continue
            mid = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
            at = si.things_at(self.sheet, mid)
            if at == [{"kind": "wire_through", "uuid": w.uuid, "from": si.fmt_pt(a), "to": si.fmt_pt(b)}]:
                break
        else:
            self.fail("no splittable wire found on the power sheet")
        new = set_wire_points(self.text, w.uuid, a, mid)
        d, _ = self.mutate(append_top_level(new, wire_item(mid, b)))
        self.assertPass(d)

    # -- changes that must FAIL --
    def test_fail_wire_end_moved_off_pin(self):
        nets = self.power_nets()
        node_net = {node: name for name, nodes in nets.items() for node in nodes}
        choice = None
        for w in self.wires():
            a, b = w.points[0], w.points[-1]
            for end, other in ((a, b), (b, a)):
                things = si.things_at(self.sheet, end)
                pins = [t for t in things if t["kind"] == "pin"]
                rest = [t for t in things if t["kind"] != "pin" and t.get("uuid") != w.uuid]
                if len(pins) != 1 or rest or len([t for t in things if t["kind"] == "wire_end"]) != 1:
                    continue
                key = (pins[0]["ref"], pins[0]["pin"])
                if len(nets.get(node_net.get(key, ""), [])) < 2:
                    continue
                if end[0] == other[0] and abs(other[1] - end[1]) > si.GRID_IU:
                    new_end = (end[0], end[1] + (si.GRID_IU if other[1] > end[1] else -si.GRID_IU))
                elif end[1] == other[1] and abs(other[0] - end[0]) > si.GRID_IU:
                    new_end = (end[0] + (si.GRID_IU if other[0] > end[0] else -si.GRID_IU), end[1])
                else:
                    continue
                if [t for t in si.things_at(self.sheet, new_end) if t.get("uuid") != w.uuid]:
                    continue
                choice = (w, end, other, new_end, key)
                break
            if choice:
                break
        self.assertIsNotNone(choice, "no suitable wire end found")
        w, end, other, new_end, (ref, pin) = choice
        pts = (new_end, other) if end == w.points[0] else (other, new_end)
        d, _ = self.mutate(set_wire_points(self.text, w.uuid, *pts))
        self.assertConnectivityLineNames(d, f"{ref}.{pin}")

    def test_fail_label_renamed_to_another_net(self):
        nets = self.power_nets()
        names = sorted({it.text for it in self.sheet.items if it.kind == "label"
                        if len(nets.get(f"/power/{it.text}", [])) >= 1})
        self.assertGreaterEqual(len(names), 2)
        a, b = names[0], names[1]
        n = self.text.count(f'(label "{a}"\n')
        self.assertGreaterEqual(n, 1)
        d, _ = self.mutate(self.text.replace(f'(label "{a}"\n', f'(label "{b}"\n'))
        moved = nets[f"/power/{a}"][0]
        self.assertConnectivityLineNames(d, f"/power/{a}", f"{moved[0]}.{moved[1]}")

    def test_fail_capacitor_value_changed(self):
        ref = self.power_refs("C")[0]
        s, e = block_containing(self.text, "symbol", f'(property "Reference" "{ref}"\n')
        m = re.search(r'\(property "Value" "([^"]*)"', self.text[s:e])
        old = m.group(0)
        d, _ = self.mutate(replace_once(self.text, old, old[:-1] + '_changed"', s, e))
        self.assertFail(d, f"component {ref} changed value")

    def test_fail_symbol_deleted(self):
        ref = self.power_refs("R")[0]
        s, e = block_containing(self.text, "symbol", f'(property "Reference" "{ref}"\n')
        d, _ = self.mutate(self.text[:s] + self.text[e:])
        self.assertFail(d, f"component removed: {ref}")

    # -- corrupted files: kicad-cli is lenient through the hierarchy, validation must not be --
    def _corrupt(self, broken: str):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        proj = copy_project(Path(tmp.name))
        (proj / POWER).write_text(broken, encoding="utf-8")
        nl = export_netlist(proj)                 # NOTE: succeeds (exit 0) in KiCad 10.0.6
        invalid = nc.validate_sheets(require_kicad_cli(), proj, nc.hierarchy_sheet_files(nl))
        return nc.diff_netlists(self.baseline, nl), invalid

    def test_validation_catches_missing_final_paren(self):
        d, invalid = self._corrupt(self.text.rstrip()[:-1])
        # Fact recorded by this test: the hierarchy export still yields the identical netlist ...
        self.assertEqual(d["status"], nc.PASS)
        # ... so only the explicit validation catches it.
        self.assertTrue(any(v.startswith(POWER) and "strict S-expression parse failed" in v for v in invalid), invalid)
        self.assertTrue(any(v.startswith(POWER) and "cannot load this sheet on its own" in v for v in invalid), invalid)

    def test_validation_catches_broken_item_mid_file(self):
        i = self.text.index("\t(wire\n")
        d, invalid = self._corrupt(self.text[:i] + "\t(wire (pts (xy 1 2)\n" + self.text[i:])
        # Fact: kicad-cli silently drops the whole sheet's components here.
        self.assertFail(d, "component removed:")
        self.assertTrue(any(v.startswith(POWER) for v in invalid), invalid)

    def test_validation_passes_on_the_real_project(self):
        self.assertEqual(nc.validate_sheets(require_kicad_cli(), PROJECT, nc.hierarchy_sheet_files(self.baseline)), [])

    # -- grid snap: the technique the skill uses --
    def _grid_snap_candidate(self):
        moving_wire_uuids: set[str]
        for ref in self.power_refs(""):
            insts = si.find_symbol(self.sheet, ref)
            if len(insts) != 1:
                continue
            s = insts[0]
            if si.pt_on_grid(s.at):
                continue
            delta = (si.snap_iu(s.at[0]) - s.at[0], si.snap_iu(s.at[1]) - s.at[1])
            ok, ends = True, {}        # wire uuid -> list of (index, old point)
            for num, _n, pos in s.pins:
                things = si.things_at(self.sheet, pos, exclude=("pin", s.uuid, num))
                if not things or any(t["kind"] != "wire_end" for t in things):
                    ok = False
                    break
                for t in things:
                    w = next(i for i in self.sheet.items if i.uuid == t["uuid"])
                    idx = 0 if w.points[0] == pos else 1
                    ends.setdefault(w.uuid, []).append((idx, pos))
            if not ok:
                continue
            moving = set(ends)
            for num, _n, pos in s.pins:
                newpos = (pos[0] + delta[0], pos[1] + delta[1])
                clash = [t for t in si.things_at(self.sheet, newpos)
                         if t.get("uuid") not in moving and t.get("uuid") != s.uuid]
                if clash:
                    ok = False
                    break
            if ok:
                return s, delta, ends
        return None

    def _apply_symbol_move(self, text: str, s, delta) -> str:
        blk_s, blk_e = block_containing(text, "symbol", f'(property "Reference" "{s.ref}"\n')
        old = f"\n\t\t(at {si.mm_str(s.at[0])} {si.mm_str(s.at[1])} {s.rot})"
        new = f"\n\t\t(at {si.mm_str(s.at[0] + delta[0])} {si.mm_str(s.at[1] + delta[1])} {s.rot})"
        return replace_once(text, old, new, blk_s, blk_e)

    def test_pass_grid_snap_symbol_with_its_wire_ends(self):
        cand = self._grid_snap_candidate()
        self.assertIsNotNone(cand, "no grid-snap candidate on the power sheet")
        s, delta, ends = cand
        text = self._apply_symbol_move(self.text, s, delta)
        for uid, moved in ends.items():
            w = next(i for i in self.sheet.items if i.uuid == uid)
            pts = list((w.points[0], w.points[-1]))
            for idx, old in moved:
                pts[idx] = (old[0] + delta[0], old[1] + delta[1])
            text = set_wire_points(text, uid, pts[0], pts[1])
        d, proj = self.mutate(text)
        self.assertPass(d)
        before = si.offgrid(self.sheet)["total"]
        after = si.offgrid(si.load_sheet(proj / POWER))["total"]
        self.assertLess(after, before)
        sym = si.find_symbol(si.load_sheet(proj / POWER), s.ref)[0]
        self.assertTrue(si.pt_on_grid(sym.at))

    def test_fail_grid_snap_symbol_without_its_wires(self):
        cand = self._grid_snap_candidate()
        self.assertIsNotNone(cand)
        s, delta, _ = cand
        d, _ = self.mutate(self._apply_symbol_move(self.text, s, delta))
        self.assertFail(d)
        # the symbol's pins are reported as having moved away from their nets
        pat = re.compile(r"moved away: [^;]*(?<![\w.])" + re.escape(s.ref) + r"\.\w+")
        self.assertTrue(any(pat.search(f) for f in d["failures"] if f.startswith("connectivity: ")),
                        "\n".join(d["failures"]))


if __name__ == "__main__":
    unittest.main()
