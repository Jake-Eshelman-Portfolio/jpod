"""Tests for sch_audit.py (rules + ratchet) and for the declared-change model in
kicad_netcheck.py (resolve_expect / apply_expect), which circuit batches rely on.

Unit tests use small hand-written netlists. The integration test builds a split
net on a copy of the real project and fixes it with sch_edit.py, so it does not
depend on which findings the real project currently has. kicad-cli is required
(never skipped).
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from _support import PROJECT, copy_project, nc, require_kicad_cli, si
import sch_audit as sa  # noqa: E402  (path set up by _support)
import sch_edit as se   # noqa: E402


def mk_nl(nets: dict[str, list[tuple[str, str]]], sheets=("/", "/power/", "/input/"), pintypes=None) -> dict:
    pins = {}
    for nodes in nets.values():
        for k in nodes:
            pins[k] = ("", (pintypes or {}).get(k, "passive"))
    return {"components": {r: {"ref": r} for nodes in nets.values() for r, _ in nodes},
            "nets": [{"name": n, "nodes": sorted(v)} for n, v in nets.items()],
            "pins": pins, "sheets": [{"name": s, "source": None} for s in sheets]}


def write_erc(tmp: Path, violations: list[tuple[str, str, list[str]]], path="/") -> Path:
    p = tmp / f"erc-{len(list(tmp.iterdir()))}.json"
    p.write_text(json.dumps({"sheets": [{"path": path, "violations": [
        {"severity": sev, "type": typ, "items": [{"description": d} for d in items]}
        for sev, typ, items in violations]}]}), encoding="utf-8")
    return p


class RuleTests(unittest.TestCase):
    def test_base_name_uses_real_sheet_paths(self):
        prefixes = ["/usb_uart/", "/power/"]
        self.assertEqual(sa.base_name("/usb_uart/I/01", prefixes), "I/01")   # '/' inside a label survives
        self.assertEqual(sa.base_name("/power/VSYS", prefixes), "VSYS")
        self.assertEqual(sa.base_name("VSYS", prefixes), "VSYS")             # global
        self.assertEqual(sa.base_name("/ROOTNET", prefixes), "ROOTNET")      # local on the root sheet

    def test_split_name_found_and_auto_names_ignored(self):
        nl = mk_nl({"/input/BTN_UP": [("SW1", "1")], "BTN_UP": [("U1", "6")],
                    "Net-(U1-X)": [("U1", "7"), ("R1", "1")], "Net-(U2-X)": [("U2", "1"), ("R2", "1")],
                    "SCL": [("U1", "36"), ("R3", "1")]})
        ids = [f.id for f in sa.rule_split_name(nl)]
        self.assertEqual(ids, ["split-name:BTN_UP"])

    def test_isolated_net(self):
        nl = mk_nl({"/usb_uart/ESP_IO0": [("Q16", "3")], "unconnected-(U1-Pad25)": [("U1", "25")],
                    "SCL": [("U1", "36"), ("R3", "1")]}, sheets=("/", "/usb_uart/"))
        self.assertEqual([f.id for f in sa.rule_isolated_net(nl)], ["isolated-net:/usb_uart/ESP_IO0"])

    def test_erc_ids_are_stable_and_duplicates_numbered(self):
        with tempfile.TemporaryDirectory() as t:
            v = [("warning", "lib_symbol_mismatch", ["Symbol R1"]),
                 ("warning", "lib_symbol_mismatch", ["Symbol R1"]),
                 ("error", "pin_not_connected", ["Pin 3 of U1"])]
            a = [f.id for f in sa.rule_erc(write_erc(Path(t), v))]
            b = [f.id for f in sa.rule_erc(write_erc(Path(t), list(v)))]
        self.assertEqual(a, b)
        self.assertEqual(len(set(a)), 3)
        self.assertEqual(sum(i.endswith("#2") for i in a), 1)


class RatchetTests(unittest.TestCase):
    F = [sa.Finding("split-name", "A", "m"), sa.Finding("isolated-net", "/x/B", "m")]

    def base(self, *ids):
        return {"format": sa.BASELINE_FORMAT, "accepted": {i: {"reason": "r"} for i in ids}}

    def test_all_known_passes(self):
        r = sa.compare(self.F, self.base("split-name:A", "isolated-net:/x/B"))
        self.assertEqual((r["status"], r["known"], r["new"], r["resolved"]), (nc.PASS, 2, [], []))

    def test_new_finding_fails(self):
        r = sa.compare(self.F, self.base("split-name:A"))
        self.assertEqual(r["status"], nc.FAIL)
        self.assertEqual([f.id for f in r["new"]], ["isolated-net:/x/B"])

    def test_resolved_finding_fails_until_pruned(self):
        r = sa.compare(self.F[:1], self.base("split-name:A", "isolated-net:/x/B"))
        self.assertEqual(r["status"], nc.FAIL)
        self.assertEqual(r["resolved"], ["isolated-net:/x/B"])

    def test_baseline_round_trip_and_format_check(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "b.json"
            sa.save_baseline(p, self.base("z", "a"))
            self.assertEqual(list(sa.load_baseline(p)["accepted"]), ["a", "z"])      # sorted on save
            p.write_text('{"format": 99, "accepted": {}}', encoding="utf-8")
            with self.assertRaises(nc.ToolError):
                sa.load_baseline(p)


class ExpectTests(unittest.TestCase):
    NL = mk_nl({"/input/BTN_UP": [("SW1", "1"), ("R1", "1")], "BTN_UP": [("U1", "6")],
                "unconnected-(U1-Pad25)": [("U1", "25")], "/usb_uart/ESP_IO0": [("Q16", "3")],
                "GND": [("SW1", "2"), ("U1", "1")]},
               pintypes={("U1", "25"): "bidirectional+no_connect"})

    def spec(self, merges, **kw):
        return {"description": "test", "merges": merges, **kw}

    def test_valid_merge_produces_expected_netlist(self):
        e = nc.resolve_expect(self.NL, self.spec([{"name": "BTN_UP", "pins": ["SW1.1", "U1.6"]}]))
        self.assertEqual(e["merges"][0]["nets_before"], ["/input/BTN_UP", "BTN_UP"])
        after = nc.apply_expect(self.NL, e)
        nets = {n["name"]: n["nodes"] for n in after["nets"]}
        self.assertEqual(nets["BTN_UP"], [("R1", "1"), ("SW1", "1"), ("U1", "6")])
        self.assertNotIn("/input/BTN_UP", nets)
        self.assertEqual(nets["GND"], [("SW1", "2"), ("U1", "1")])      # untouched

    def test_expected_vs_actual_diff(self):
        e = nc.resolve_expect(self.NL, self.spec([{"name": "BTN_UP", "pins": ["SW1.1", "U1.6"]}]))
        good = mk_nl({"BTN_UP": [("SW1", "1"), ("R1", "1"), ("U1", "6")],
                      "unconnected-(U1-Pad25)": [("U1", "25")], "/usb_uart/ESP_IO0": [("Q16", "3")],
                      "GND": [("SW1", "2"), ("U1", "1")]}, pintypes={("U1", "25"): "bidirectional+no_connect"})
        self.assertEqual(nc.diff_netlists(nc.apply_expect(self.NL, e), good)["status"], nc.PASS)
        # one extra, undeclared merge must fail
        bad = mk_nl({"BTN_UP": [("SW1", "1"), ("R1", "1"), ("U1", "6"), ("Q16", "3")],
                     "unconnected-(U1-Pad25)": [("U1", "25")],
                     "GND": [("SW1", "2"), ("U1", "1")]}, pintypes={("U1", "25"): "bidirectional+no_connect"})
        self.assertEqual(nc.diff_netlists(nc.apply_expect(self.NL, e), bad)["status"], nc.FAIL)
        # and a declared merge that did not happen must fail too
        self.assertEqual(nc.diff_netlists(nc.apply_expect(self.NL, e), self.NL)["status"], nc.FAIL)

    def test_no_connect_removal(self):
        e = nc.resolve_expect(self.NL, self.spec([{"name": "ESP_IO0", "pins": ["Q16.3", "U1.25"]}],
                                                 no_connect_removed=["U1.25"]))
        after = nc.apply_expect(self.NL, e)
        self.assertEqual(after["pins"][("U1", "25")][1], "bidirectional")
        self.assertEqual(self.NL["pins"][("U1", "25")][1], "bidirectional+no_connect")   # input not mutated

    def test_invalid_specs_are_refused(self):
        bad = [
            ({"merges": [{"name": "X", "pins": ["SW1.1", "U1.6"]}]}, "description"),
            (self.spec([]), "non-empty"),
            (self.spec([{"name": "X", "pins": ["SW1.1"]}]), "at least two"),
            (self.spec([{"name": "X", "pins": ["SW1.1", "NOPE.1"]}]), "does not exist"),
            (self.spec([{"name": "X", "pins": ["SW1.1", "R1.1"]}]), "already on one net"),
            (self.spec([{"name": "X", "pins": ["SW1.1", "U1.6"]}, {"name": "Y", "pins": ["U1.6", "Q16.3"]}]),
             "two merges"),
            (self.spec([{"name": "GND", "pins": ["SW1.1", "U1.6"]}]), "unrelated net"),
            (self.spec([{"name": "X", "pins": ["SW1.1", "U1.6"]}], no_connect_removed=["SW1.1"]),
             "no no-connect flag"),
            (self.spec([{"name": "X", "pins": ["SW1.1", "U1.6"]}], no_connect_removed=["U1.25"]),
             "also be listed"),
            (self.spec([{"name": "X", "pins": ["SW1.1", "U1.6"]}], extra=1), "unknown keys"),
        ]
        for spec, needle in bad:
            with self.subTest(needle=needle):
                with self.assertRaises(nc.ToolError) as cm:
                    nc.resolve_expect(self.NL, spec)
                self.assertIn(needle, str(cm.exception))


class AuditIntegrationTests(unittest.TestCase):
    """Real KiCad: build a split net on a copy, see the audit catch it, fix it, see it resolve."""

    @classmethod
    def setUpClass(cls):
        cls.cli = require_kicad_cli()

    def audit(self, proj: Path, tag: str) -> tuple[list[sa.Finding], dict]:
        xml, erc = proj.parent / f"{tag}.xml", proj.parent / f"{tag}_erc.json"
        nc.export_netlist(self.cli, proj / nc.ROOT_SHEET_NAME, xml)
        nc.export_erc(self.cli, proj / nc.ROOT_SHEET_NAME, erc)
        nl = nc.load_netlist(xml)
        return sa.audit(nl, erc), nl

    def test_audit_is_deterministic(self):
        with tempfile.TemporaryDirectory() as t:
            proj = copy_project(Path(t))
            a, _ = self.audit(proj, "a")
            b, _ = self.audit(proj, "b")
        self.assertEqual([f.id for f in a], [f.id for f in b])
        self.assertGreater(len(a), 0)

    def test_split_net_is_found_then_resolved_by_label_to_global(self):
        with tempfile.TemporaryDirectory() as t:
            proj = copy_project(Path(t))
            power, mcu = proj / "power.kicad_sch", proj / "mcu.kicad_sch"
            ptext, crlf = se.read_sheet(power)
            local = sorted({se.label_text(ptext[s:e]) for s, e in se.top_level_blocks(ptext, "label")})
            mtext, _ = se.read_sheet(mcu)
            glob = sorted({se.label_text(mtext[s:e]) for s, e in se.top_level_blocks(mtext, "global_label")})
            self.assertTrue(local and glob, "need a local label on power and a global label on mcu")
            f0, nl0 = self.audit(proj, "s0")
            already_split = {f.key for f in f0 if f.rule == "split-name"}
            net_names = {n["name"] for n in nl0["nets"]}
            # a global name that is not split today and is a real net (has pins)
            g = next(x for x in glob if x not in local and si._unescape(x) not in already_split
                     and si._unescape(x) in net_names)
            victim = local[0]

            # 1. rename the power-sheet local label onto the global's name: a split appears
            new, _log = se.op_rename(ptext, "label", victim, g)
            se.write_sheet(power, new, crlf)
            f1, nl1 = self.audit(proj, "s1")
            ids1 = {f.id for f in f1}
            self.assertIn(f"split-name:{si._unescape(g)}", ids1)
            self.assertEqual(nc.diff_netlists(nl0, nl1)["failures"], [], "a pure rename changes no connections")

            # 2. convert it to a global label: the split is resolved, and the netlist equals
            #    the before netlist with exactly the one declared merge
            text1, crlf = se.read_sheet(power)
            new, log = se.op_label_to_global(text1, g, None, "bidirectional")
            self.assertTrue(log)
            se.write_sheet(power, new, crlf)
            f2, nl2 = self.audit(proj, "s2")
            self.assertNotIn(f"split-name:{si._unescape(g)}", {f.id for f in f2})

            net_of = {node: n["name"] for n in nl1["nets"] for node in n["nodes"]}
            local_net = f"/power/{si._unescape(g)}"
            pin_a = next(k for k, v in net_of.items() if v == local_net)
            pin_b = next(k for k, v in net_of.items() if v == si._unescape(g))
            spec = {"description": "test", "merges": [{"name": si._unescape(g),
                                                       "pins": [f"{pin_a[0]}.{pin_a[1]}", f"{pin_b[0]}.{pin_b[1]}"]}]}
            expected = nc.apply_expect(nl1, nc.resolve_expect(nl1, spec))
            d = nc.diff_netlists(expected, nl2)
            self.assertEqual(d["failures"], [], d)
            self.assertEqual(d["hash_a"], d["hash_b"])


if __name__ == "__main__":
    unittest.main()
