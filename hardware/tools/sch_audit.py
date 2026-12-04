#!/usr/bin/env python3
"""
Rule-based audit of the jPod schematic, with a ratchet baseline.

kicad_netcheck.py answers "did the circuit change?". This tool answers a different
question: "does the circuit break any rule we have written down?". It never edits the
schematic.

Every rule produces findings with a stable id. Known, accepted findings are listed in
the committed baseline (hardware/KiCAD/audit_baseline.json), each with a reason.
The ratchet:
  * a finding that is not in the baseline FAILS (nothing new can slip in);
  * a baseline entry that no longer occurs also FAILS until it is pruned
    (`prune`), so the baseline only ever shrinks as problems are fixed;
  * adding to the baseline is explicit: `accept --id ... --reason ...`.

Rules (each is a deterministic check over KiCad's own exports):
  split-name    A signal name that exists as two or more *different* nets, e.g. a
                local label `/input/BTN_UP` on one sheet and a global label `BTN_UP`
                on another. KiCad never joins those, so the signal is not connected.
  isolated-net  A net named by a label (not auto-named) that has exactly one pin:
                a label that connects to nothing else.
  erc           Every ERC violation (errors and warnings, as configured in the
                project), identified by type, sheet and the items involved.

Usage:
  python sch_audit.py run [--json]
  python sch_audit.py prune
  python sch_audit.py accept (--id ID ... | --all-current) --reason TEXT

Exit codes: 0 PASS, 1 FAIL, 3 could not run.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kicad_netcheck as nc  # noqa: E402

BASELINE_REL = nc.AUDIT_BASELINE_REL
BASELINE_FORMAT = 1


@dataclass(frozen=True)
class Finding:
    rule: str
    key: str
    message: str

    @property
    def id(self) -> str:
        return f"{self.rule}:{self.key}"


# --------------------------------------------------------------------------- #
# Rules
# --------------------------------------------------------------------------- #
def _sheet_prefixes(nl: dict) -> list[str]:
    names = {s["name"] for s in nl["sheets"] if s.get("name")}
    return sorted((n for n in names if n != "/"), key=len, reverse=True)


def base_name(net: str, prefixes: list[str]) -> str:
    """Signal name without its sheet path: '/power/VSYS' -> 'VSYS', 'VSYS' -> 'VSYS'.

    Uses the real sheet paths from the netlist (not a split on '/'), because label
    text may itself contain '/' (e.g. 'I/01').
    """
    for p in prefixes:
        if net.startswith(p):
            return net[len(p):]
    if net.startswith("/"):          # local label on the root sheet
        return net[1:]
    return net


def _nodes_text(nodes) -> str:
    return ", ".join(f"{r}.{p}" for r, p in sorted(nodes))


def rule_split_name(nl: dict) -> list[Finding]:
    prefixes = _sheet_prefixes(nl)
    groups: dict[str, list[dict]] = defaultdict(list)
    for n in nl["nets"]:
        if nc.is_auto_net_name(n["name"]):
            continue
        groups[base_name(n["name"], prefixes)].append(n)
    out = []
    for base, nets in sorted(groups.items()):
        if len(nets) < 2:
            continue
        parts = "; ".join(f"{n['name']} {{{_nodes_text(n['nodes'])}}}"
                          for n in sorted(nets, key=lambda n: n["name"]))
        out.append(Finding("split-name", base,
                           f"'{base}' exists as {len(nets)} separate nets (not connected to each other): {parts}"))
    return out


def rule_isolated_net(nl: dict) -> list[Finding]:
    out = []
    for n in sorted(nl["nets"], key=lambda n: n["name"]):
        if nc.is_auto_net_name(n["name"]) or len(n["nodes"]) != 1:
            continue
        out.append(Finding("isolated-net", n["name"],
                           f"net '{n['name']}' is named by a label but has only one pin: {_nodes_text(n['nodes'])}"))
    return out


def rule_erc(erc_json: Path) -> list[Finding]:
    d = json.loads(Path(erc_json).read_text(encoding="utf-8"))
    seen: dict[str, int] = defaultdict(int)
    out = []
    for sheet in d.get("sheets", []):
        for v in sheet.get("violations", []):
            items = sorted(i.get("description", "") for i in v.get("items", []))
            sig = json.dumps([sheet.get("path"), v.get("severity"), v.get("type"), items])
            digest = hashlib.sha1(sig.encode("utf-8")).hexdigest()[:12]
            seen[digest] += 1
            key = f"{v.get('type')}:{digest}" + (f"#{seen[digest]}" if seen[digest] > 1 else "")
            out.append(Finding("erc", key, f"{v.get('severity')} {v.get('type')} on {sheet.get('path')}: "
                                           + "; ".join(items)))
    return out


def audit(nl: dict, erc_json: Path) -> list[Finding]:
    findings = rule_split_name(nl) + rule_isolated_net(nl) + rule_erc(erc_json)
    ids = [f.id for f in findings]
    if len(ids) != len(set(ids)):
        raise nc.ToolError("internal error: duplicate finding ids")
    return sorted(findings, key=lambda f: f.id)


def audit_project(cli: str, root_sch: Path, tmp: Path) -> list[Finding]:
    xml_p, erc_p = tmp / "audit.xml", tmp / "audit_erc.json"
    nc.export_netlist(cli, root_sch, xml_p)
    nc.export_erc(cli, root_sch, erc_p)
    return audit(nc.load_netlist(xml_p), erc_p)


# --------------------------------------------------------------------------- #
# Baseline (ratchet)
# --------------------------------------------------------------------------- #
def load_baseline(path: Path) -> dict:
    if not path.is_file():
        return {"format": BASELINE_FORMAT, "accepted": {}}
    d = json.loads(path.read_text(encoding="utf-8"))
    if d.get("format") != BASELINE_FORMAT:
        raise nc.ToolError(f"{path}: unsupported baseline format {d.get('format')}")
    return d


def save_baseline(path: Path, d: dict) -> None:
    d["accepted"] = dict(sorted(d["accepted"].items()))
    path.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def compare(findings: list[Finding], baseline: dict) -> dict:
    current = {f.id: f for f in findings}
    accepted = baseline["accepted"]
    new = [current[i] for i in sorted(set(current) - set(accepted))]
    resolved = sorted(set(accepted) - set(current))
    return {"status": nc.FAIL if (new or resolved) else nc.PASS,
            "new": new, "resolved": resolved, "known": len(set(current) & set(accepted)),
            "total": len(current)}


def format_result(r: dict, baseline_rel: str = BASELINE_REL) -> list[str]:
    lines = [f"audit {'PASS' if r['status'] == nc.PASS else 'FAIL'}: {r['total']} finding(s), "
             f"{r['known']} known in baseline, {len(r['new'])} new, {len(r['resolved'])} resolved"]
    for f in r["new"]:
        lines.append(f"  NEW       {f.id}\n            {f.message}")
    for i in r["resolved"]:
        lines.append(f"  RESOLVED  {i}")
    if r["resolved"]:
        lines.append(f"  -> fixed findings must leave the baseline: run `sch_audit.py prune` and commit {baseline_rel}")
    if r["new"]:
        lines.append("  -> fix them, or (only if intended) `sch_audit.py accept --id <id> --reason <why>`")
    return lines


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _current(cli: str | None = None) -> list[Finding]:
    _proj, root, _work = nc.project_paths()
    with tempfile.TemporaryDirectory(prefix="sch-audit-") as t:
        return audit_project(cli or nc.find_kicad_cli(), root, Path(t))


def cmd_run(a) -> int:
    findings = _current()
    r = compare(findings, load_baseline(nc.REPO / BASELINE_REL))
    if a.json:
        print(json.dumps({**r, "new": [f.__dict__ | {"id": f.id} for f in r["new"]]}, indent=2))
    else:
        print("\n".join(format_result(r)))
    return r["status"]


def cmd_prune(a) -> int:
    path = nc.REPO / BASELINE_REL
    base = load_baseline(path)
    current = {f.id for f in _current()}
    gone = sorted(set(base["accepted"]) - current)
    for i in gone:
        del base["accepted"][i]
        print(f"pruned {i}")
    save_baseline(path, base)
    print(f"{len(gone)} resolved finding(s) removed; {len(base['accepted'])} remain in {BASELINE_REL}")
    return nc.PASS


def cmd_accept(a) -> int:
    if not a.reason.strip():
        raise nc.ToolError("--reason must say why the finding is acceptable")
    path = nc.REPO / BASELINE_REL
    base = load_baseline(path)
    current = {f.id: f for f in _current()}
    ids = sorted(current) if a.all_current else a.id
    unknown = [i for i in ids if i not in current]
    if unknown:
        raise nc.ToolError(f"not current findings (run `run` to see ids): {unknown}")
    sha = nc.git("rev-parse", "--short", "HEAD").stdout.strip()
    today = _dt.date.today().isoformat()
    for i in ids:
        base["accepted"][i] = {"reason": a.reason, "accepted": f"{today} at {sha}", "message": current[i].message}
        print(f"accepted {i}")
    save_baseline(path, base)
    return nc.PASS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run"); p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_run)
    p = sub.add_parser("prune"); p.set_defaults(fn=cmd_prune)
    p = sub.add_parser("accept")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--id", nargs="+")
    g.add_argument("--all-current", action="store_true")
    p.add_argument("--reason", required=True)
    p.set_defaults(fn=cmd_accept)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except nc.ToolError as e:
        print(f"sch_audit ERROR: {e}", file=sys.stderr)
        return nc.ERROR
    except Exception:
        import traceback
        traceback.print_exc()
        print("sch_audit ERROR: unexpected internal error (see traceback above)", file=sys.stderr)
        return nc.ERROR


if __name__ == "__main__":
    sys.exit(main())
