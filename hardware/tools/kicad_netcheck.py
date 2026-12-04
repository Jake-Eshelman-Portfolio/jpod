#!/usr/bin/env python3
"""
Netlist-equivalence guard for LLM-assisted (or any) KiCad schematic refactoring.

The idea: a cosmetic schematic change (moving things, snapping to the grid,
replacing a long wire with labels, adding notes) must not change the circuit.
KiCad itself is the oracle: `kicad-cli` exports the netlist and ERC report
before and after a batch of edits, and this script compares them canonically.

Subcommands:
  status
      Read-only: compare the working tree's schematic with HEAD's (netlist, sheet
      validation, audit ratchet). The quick answer to "what did my KiCad edit change?".
  snapshot --batch SLUG --sheets power.kicad_sch[,...] [--kind grid|layout|labels|annotate|other]
           [--from-head]
      Record the "before" state (netlist, ERC, PDF, off-grid counts, HEAD SHA) in
      hardware/KiCAD/.netcheck/. Refuses to run unless hardware/KiCAD is clean in git.
      With --from-head, "before" is HEAD's committed project instead, so edits already
      made (e.g. in KiCad) can be verified as a batch; only declared files may be dirty.
  check
      Export the "after" state and compare against the snapshot. See exit codes below.
      Refuses (exit 3) when HEAD is no longer the commit the snapshot was taken at.
  report --decision approved [--accept-warnings] [--note TEXT]
      Write the committed audit report (hardware/KiCAD/netcheck_reports/) for the
      last passing check, and print the commit trailers to use.
  diff A B          Compare two netlists (.xml exports, or .kicad_sch root sheets).
  hash PATH         Print the canonical netlist SHA-256 of a .xml export or a root .kicad_sch.
  hook-commit-msg MSGFILE
      Used by .githooks/commit-msg. For commits that stage .kicad_sch files: adds or
      verifies a `Netlist-SHA256:` trailer, and rejects connectivity changes relative
      to HEAD unless the message carries `Intentional-Circuit-Change: <reason>`.

What counts as "the circuit" (everything that goes into the hash, so: check passes
<=> hash unchanged):
  * connectivity: the partition of (ref, pin) pairs into nets, ignoring net names;
  * components: every field the netlist carries for each reference (value,
    footprint, fields, library source, sheet, symbol UUIDs, units/pins);
  * pin attributes: pin function and electrical type (incl. the "+no_connect"
    marker that a no-connect flag adds).
Net *names* are not hashed: renames of user-named nets are reported as warnings
that the user must accept; renames between auto-generated names are ignored.

Exit codes: 0 PASS, 1 FAIL, 2 PASS with warnings that need explicit acceptance,
            3 could not run (tool missing, export error, bad state).

kicad-cli is located through the KICAD_CLI environment variable, else PATH.
Install locations are never guessed.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sch_inspect  # noqa: E402

HASH_FORMAT = 1
REPO = Path(__file__).resolve().parents[2]          # this file lives in <repo>/hardware/tools/
KICAD_DIR_REL = "hardware/KiCAD"
PROJECT_DIR_REL = "hardware/KiCAD/jpod-v1.0"
ROOT_SHEET_NAME = "jpod-v1.0.kicad_sch"
WORK_DIR_REL = "hardware/KiCAD/.netcheck"
REPORTS_DIR_REL = "hardware/KiCAD/netcheck_reports"
AUDIT_BASELINE_REL = "hardware/KiCAD/audit_baseline.json"   # owned by sch_audit.py
BATCH_KINDS = ("grid", "layout", "labels", "annotate", "other", "circuit")

PASS, FAIL, WARN, ERROR = 0, 1, 2, 3


class ToolError(RuntimeError):
    """The check could not be performed (as opposed to: it ran and found a difference)."""


# --------------------------------------------------------------------------- #
# kicad-cli
# --------------------------------------------------------------------------- #
CLI_HELP = (
    "kicad-cli was not found.\n"
    "  Fix: add the KiCad *bin directory* (not the .exe itself) to PATH, e.g.\n"
    "         C:\\Program Files\\KiCad\\10.0\\bin\n"
    "       then restart the terminal / editor so the new PATH is picked up,\n"
    "  or:  set the KICAD_CLI environment variable to the full path of kicad-cli(.exe)."
)


def find_kicad_cli() -> str:
    env = os.environ.get("KICAD_CLI")
    if env:
        if not Path(env).is_file():
            raise ToolError(f"KICAD_CLI is set to {env!r}, but that file does not exist.\n{CLI_HELP}")
        return env
    found = shutil.which("kicad-cli")
    if not found:
        raise ToolError(CLI_HELP)
    return found


def run_cli(cli: str, args: list[str]) -> subprocess.CompletedProcess:
    r = subprocess.run([cli, *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise ToolError(f"kicad-cli {' '.join(args)} failed (exit {r.returncode}):\n{r.stdout}\n{r.stderr}")
    return r


def kicad_version(cli: str) -> str:
    return run_cli(cli, ["version"]).stdout.strip()


def export_netlist(cli: str, root_sch: Path, out_xml: Path) -> None:
    if out_xml.exists():
        out_xml.unlink()
    run_cli(cli, ["sch", "export", "netlist", "--format", "kicadxml", "-o", str(out_xml), str(root_sch)])
    if not out_xml.is_file() or out_xml.stat().st_size == 0:
        raise ToolError(f"netlist export produced no output at {out_xml}")


def validate_sheets(cli: str, proj_dir: Path, sheet_files: list[str]) -> list[str]:
    """Structural validation of every sheet file. Returns a list of failures.

    Needed because kicad-cli is lenient when it loads a sheet *through the
    hierarchy*: a sub-sheet missing its final ')' still loads, and a sub-sheet
    with a broken item in the middle is silently dropped (its components simply
    vanish from the netlist, exit code 0). Each sheet therefore has to pass
    (1) our strict S-expression parser and (2) kicad-cli loading it on its own.
    """
    failures = []
    with tempfile.TemporaryDirectory(prefix="netcheck-validate-") as t:
        for f in sheet_files:
            p = proj_dir / f
            if not p.is_file():
                failures.append(f"{f}: sheet file is missing")
                continue
            try:
                tree = sch_inspect.parse_sexpr(p.read_text(encoding="utf-8"))
                if sch_inspect.head(tree) != "kicad_sch":
                    failures.append(f"{f}: top-level expression is not (kicad_sch ...)")
            except (ValueError, UnicodeDecodeError) as e:
                failures.append(f"{f}: strict S-expression parse failed: {e}")
            out = Path(t) / "validate.xml"
            r = subprocess.run([cli, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(p)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                msg = (r.stdout + r.stderr).strip().replace("\n", " ")
                failures.append(f"{f}: kicad-cli cannot load this sheet on its own (exit {r.returncode}): {msg}")
    return failures


def export_erc(cli: str, root_sch: Path, out_json: Path) -> None:
    if out_json.exists():
        out_json.unlink()
    run_cli(cli, ["sch", "erc", "--format", "json", "-o", str(out_json), str(root_sch)])
    if not out_json.is_file():
        raise ToolError(f"ERC export produced no output at {out_json}")


def export_pdf(cli: str, root_sch: Path, out_pdf: Path) -> None:
    if out_pdf.exists():
        out_pdf.unlink()
    run_cli(cli, ["sch", "export", "pdf", "-o", str(out_pdf), str(root_sch)])


# --------------------------------------------------------------------------- #
# Canonical netlist model
# --------------------------------------------------------------------------- #
def _canon_elem(e: ET.Element):
    """Order-insensitive canonical form of an XML element (tag, attrs, text, children)."""
    kids = sorted(json.dumps(_canon_elem(c), sort_keys=True) for c in e)
    return [e.tag, sorted(e.attrib.items()), (e.text or "").strip(), kids]


def is_auto_net_name(name: str) -> bool:
    return name.startswith("Net-(") or name.startswith("unconnected-(")


def load_netlist(path: Path | str) -> dict:
    root = ET.parse(str(path)).getroot()
    if root.tag != "export":
        raise ToolError(f"{path} is not a KiCad XML netlist")
    comps = {}
    for c in root.iter("comp"):
        ref = c.get("ref")
        if ref in comps:
            raise ToolError(f"duplicate reference {ref} in {path}")
        comps[ref] = _canon_elem(c)
    nets = []
    pins = {}
    for net in root.iter("net"):
        nodes = []
        for n in net.iter("node"):
            key = (n.get("ref"), n.get("pin"))
            if key in pins:
                raise ToolError(f"pin {key} appears in more than one net in {path}")
            pins[key] = (n.get("pinfunction") or "", n.get("pintype") or "")
            nodes.append(key)
        nets.append({"name": net.get("name"), "nodes": sorted(nodes)})
    sheets = []
    design = root.find("design")
    if design is not None:
        for s in design.iter("sheet"):
            tb = s.find("title_block")
            src = tb.find("source").text if tb is not None and tb.find("source") is not None else None
            sheets.append({"name": s.get("name"), "source": src})
    return {"components": comps, "nets": nets, "pins": pins, "sheets": sheets,
            "tool": (design.findtext("tool") if design is not None else None)}


def canonical_payload(nl: dict) -> dict:
    return {
        "format": HASH_FORMAT,
        "nets": sorted([list(map(list, n["nodes"])) for n in nl["nets"]]),
        "components": {ref: nl["components"][ref] for ref in sorted(nl["components"])},
        "pins": sorted([[r, p, f, t] for (r, p), (f, t) in nl["pins"].items()]),
    }


def netlist_hash(nl: dict) -> str:
    blob = json.dumps(canonical_payload(nl), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


NET_MEMBERS_SHOWN = 10   # larger nets are shown as "NAME (N pins)"; the changed pins are always named


def _pins(nodes) -> str:
    return ", ".join(f"{r}.{p}" for r, p in sorted(nodes))


def _fmt_net(name: str, nodes) -> str:
    if len(nodes) > NET_MEMBERS_SHOWN:
        return f"{name} ({len(nodes)} pins)"
    return f"{name} {{{_pins(nodes)}}}"


def _connectivity_changes(a: dict, pa: dict, pb: dict, sets_b: dict) -> list[str]:
    """One line per changed *before* net: what it is now, which of its pins moved away
    (and where to), which pins joined it (and from where).

    The net "it is now" is the after-net holding most of its pins (ties: the one with
    the same name). A before-net that was simply absorbed whole into an after-net
    already described by an earlier line (a plain merge) gets no line of its own: that
    line lists its pins under "joined".
    """
    lines: list[str] = []
    described: set[frozenset] = set()
    nets = sorted(a["nets"], key=lambda n: (-len(n["nodes"]), n["name"]))
    for n in nets:
        sa = frozenset(n["nodes"])
        if sa in sets_b:
            continue                                  # unchanged (a rename is reported elsewhere)
        present = [node for node in sa if node in pb]
        if not present:
            continue                                  # its pins vanished: reported as removed pins/components
        groups: dict[frozenset, list] = {}
        for node in present:
            groups.setdefault(pb[node][1], []).append(node)
        main = max(groups, key=lambda fs: (len(groups[fs]), sets_b[fs] == n["name"], sorted(fs)))
        lost = sorted(node for node in present if node not in main)
        gained = sorted(main - sa)
        if not lost and main in described and len(present) == len(sa):
            continue
        described.add(main)
        line = f"connectivity: net {_fmt_net(n['name'], sa)} is now {_fmt_net(sets_b[main], main)}"
        if lost:
            by_dest: dict[str, list] = {}
            for node in lost:
                by_dest.setdefault(pb[node][0], []).append(node)
            line += "; moved away: " + "; ".join(f"{_pins(v)} (to {k})" for k, v in sorted(by_dest.items()))
        if gained:
            by_src: dict[str, list] = {}
            for node in gained:
                by_src.setdefault(pa[node][0] if node in pa else "(new pin)", []).append(node)
            line += "; joined: " + "; ".join(f"{_pins(v)} (from {k})" for k, v in sorted(by_src.items()))
        lines.append(line)
    return lines


def _comp_summary(canon) -> dict:
    """Flatten a canonical <comp> into {child-tag-or-field: value} for readable diffs."""
    out = {}
    for kid_json in canon[3]:
        tag, attrs, text, kids = json.loads(kid_json)
        if tag in ("fields",):
            for f_json in kids:
                ftag, fattrs, ftext, _ = json.loads(f_json)
                out[f"field:{dict(fattrs).get('name')}"] = ftext
        elif tag == "property":
            d = dict(attrs)
            out[f"property:{d.get('name')}"] = d.get("value", "")
        elif tag in ("libsource", "sheetpath"):
            out[tag] = " ".join(f"{k}={v}" for k, v in attrs)
        elif tag == "units":
            out[tag] = json.dumps(kids)[:200]
        else:
            out[tag] = text
    return out


def diff_netlists(a: dict, b: dict) -> dict:
    """Compare two loaded netlists. Returns {status, failures, warnings, info, hash_a, hash_b}."""
    failures: list[str] = []
    warnings: list[str] = []
    info: list[str] = []

    # ---- components ----
    ra, rb = set(a["components"]), set(b["components"])
    for ref in sorted(ra - rb):
        failures.append(f"component removed: {ref}")
    for ref in sorted(rb - ra):
        failures.append(f"component added: {ref}")
    for ref in sorted(ra & rb):
        ca, cb = a["components"][ref], b["components"][ref]
        if ca != cb:
            sa, sb = _comp_summary(ca), _comp_summary(cb)
            keys = sorted(set(sa) | set(sb))
            changed = [k for k in keys if sa.get(k) != sb.get(k)]
            if not changed:
                changed = ["(structure)"]
            for k in changed:
                failures.append(f"component {ref} changed {k}: {sa.get(k)!r} -> {sb.get(k)!r}")

    # ---- pin attributes ----
    for key in sorted(set(a["pins"]) & set(b["pins"])):
        if a["pins"][key] != b["pins"][key]:
            failures.append(f"pin {key[0]}.{key[1]} attributes changed (function, type): "
                            f"{a['pins'][key]} -> {b['pins'][key]}")
    for key in sorted(set(a["pins"]) - set(b["pins"])):
        if key[0] in b["components"]:
            failures.append(f"pin {key[0]}.{key[1]} no longer appears in the netlist")
    for key in sorted(set(b["pins"]) - set(a["pins"])):
        if key[0] in a["components"]:
            failures.append(f"pin {key[0]}.{key[1]} newly appears in the netlist")

    # ---- connectivity (name-independent) ----
    def by_pin(nl):
        m = {}
        for n in nl["nets"]:
            fs = frozenset(n["nodes"])
            for node in n["nodes"]:
                m[node] = (n["name"], fs)
        return m

    pa, pb = by_pin(a), by_pin(b)
    sets_a = {frozenset(n["nodes"]): n["name"] for n in a["nets"]}
    sets_b = {frozenset(n["nodes"]): n["name"] for n in b["nets"]}
    failures += _connectivity_changes(a, pa, pb, sets_b)

    # ---- net names (same pin set, different name) ----
    for fs in sorted(set(sets_a) & set(sets_b), key=lambda s: sorted(s)):
        na, nb = sets_a[fs], sets_b[fs]
        if na != nb:
            if is_auto_net_name(na) and is_auto_net_name(nb):
                info.append(f"auto net name changed (ignored): {na} -> {nb}")
            else:
                warnings.append(f"net renamed: {na!r} -> {nb!r} (pins {', '.join(f'{r}.{p}' for r, p in sorted(fs))})")

    ha, hb = netlist_hash(a), netlist_hash(b)
    if ha != hb and not failures:
        failures.append("canonical hash differs for an unclassified reason (treated as a failure)")
    if ha == hb and failures:
        raise AssertionError("internal error: failures found but hashes equal")
    status = FAIL if failures else (WARN if warnings else PASS)
    return {"status": status, "failures": failures, "warnings": warnings, "info": info,
            "hash_a": ha, "hash_b": hb}


# --------------------------------------------------------------------------- #
# ERC
# --------------------------------------------------------------------------- #
def load_erc(path: Path) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    sigs: Counter = Counter()
    by_type: Counter = Counter()
    for sheet in d.get("sheets", []):
        for v in sheet.get("violations", []):
            items = tuple(sorted(i.get("description", "") for i in v.get("items", [])))
            sigs[json.dumps([sheet.get("path"), v.get("severity"), v.get("type"), items])] += 1
            by_type[f"{v.get('severity')}:{v.get('type')}"] += 1
    return {"kicad_version": d.get("kicad_version"), "signatures": sigs, "by_type": by_type,
            "total": sum(by_type.values())}


def diff_erc(a: dict, b: dict) -> dict:
    failures, info = [], []
    for sig, n in sorted(b["signatures"].items()):
        before = a["signatures"].get(sig, 0)
        if n > before:
            path, sev, typ, items = json.loads(sig)
            failures.append(f"ERC new {sev} '{typ}' on {path}: {'; '.join(items)} (x{n - before})")
    for sig, n in sorted(a["signatures"].items()):
        after = b["signatures"].get(sig, 0)
        if after < n:
            path, sev, typ, items = json.loads(sig)
            info.append(f"ERC resolved {sev} '{typ}' on {path}: {'; '.join(items)} (x{n - after})")
    return {"failures": failures, "info": info,
            "before": dict(sorted(a["by_type"].items())), "after": dict(sorted(b["by_type"].items())),
            "total_before": a["total"], "total_after": b["total"]}


# --------------------------------------------------------------------------- #
# Git helpers
# --------------------------------------------------------------------------- #
def git(*args: str, cwd: Path = REPO, binary: bool = False, check: bool = True):
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=not binary)
    if check and r.returncode != 0:
        err = r.stderr if not binary else r.stderr.decode(errors="replace")
        raise ToolError(f"git {' '.join(args)} failed: {err.strip()}")
    return r


def extract_head_project(dest: Path) -> Path:
    """Write HEAD's committed project directory under `dest`; return that project dir."""
    z = git("archive", "--format=zip", "HEAD", "--", PROJECT_DIR_REL, binary=True)
    zipfile.ZipFile(io.BytesIO(z.stdout)).extractall(dest)
    proj = dest / PROJECT_DIR_REL
    if not (proj / ROOT_SHEET_NAME).is_file():
        raise ToolError(f"HEAD has no {PROJECT_DIR_REL}/{ROOT_SHEET_NAME}")
    return proj


def git_dirty_paths(pathspec: str) -> list[str]:
    out = git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--", pathspec).stdout
    paths = []
    entries = out.split("\0")
    i = 0
    while i < len(entries):
        e = entries[i]
        if not e:
            i += 1
            continue
        code, p = e[:2], e[3:]
        paths.append(p)
        if code[0] in "RC":   # rename/copy: next entry is the source path
            i += 1
            if i < len(entries) and entries[i]:
                paths.append(entries[i])
        i += 1
    return paths


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# --------------------------------------------------------------------------- #
# Snapshot / check / report
# --------------------------------------------------------------------------- #
def project_paths():
    proj = REPO / PROJECT_DIR_REL
    root = proj / ROOT_SHEET_NAME
    work = REPO / WORK_DIR_REL
    return proj, root, work


def hierarchy_sheet_files(nl: dict) -> list[str]:
    files = sorted({s["source"] for s in nl["sheets"] if s["source"]})
    if not files:
        raise ToolError("netlist lists no sheet files; cannot determine the hierarchy")
    return files


def offgrid_counts(proj: Path, sheet_files: list[str]) -> dict:
    out = {}
    for f in sheet_files:
        try:
            og = sch_inspect.offgrid(sch_inspect.load_sheet(proj / f))
        except Exception as e:  # unparsable sheet: validation reports it as a failure
            out[f] = {"total": None, "counts": {}, "error": f"{type(e).__name__}: {e}"}
            continue
        out[f] = {"total": og["total"], "counts": og["counts"]}
    return out


def _export_state(cli: str, root: Path, work: Path, tag: str, with_pdf: bool = True) -> dict:
    xml_p, erc_p, pdf_p = work / f"{tag}.xml", work / f"erc_{tag}.json", work / f"{tag}.pdf"
    export_netlist(cli, root, xml_p)
    export_erc(cli, root, erc_p)
    if with_pdf:
        export_pdf(cli, root, pdf_p)
    elif pdf_p.exists():
        pdf_p.unlink()          # never leave a stale PDF that looks current
    nl = load_netlist(xml_p)
    erc = load_erc(erc_p)
    sheets = hierarchy_sheet_files(nl)
    return {"netlist": nl, "erc": erc, "sheets": sheets, "xml": xml_p, "erc_path": erc_p, "pdf": pdf_p}


def parse_pin(s: str) -> tuple[str, str]:
    if "." not in s:
        raise ToolError(f"pin {s!r} must look like REF.PIN (e.g. U1.25)")
    ref, pin = s.rsplit(".", 1)
    return ref, pin


def resolve_merges(nl: dict, spec: dict) -> list[dict]:
    """Validate an expected-change spec against the *before* netlist.

    spec = {"description": str, "merges": [{"name": NET, "why": str, "pins": ["REF.PIN", ...]}, ...]}
    Each merge lists at least one pin from every before-net that must end up joined; the
    joined net must be named NET. Every pin must exist, every merge must join at least two
    different nets, and no net may take part in two merges (that would be one merge).
    """
    merges = spec.get("merges")
    if not isinstance(merges, list) or not merges:
        raise ToolError("expect spec needs a non-empty 'merges' list")
    net_of = {node: n["name"] for n in nl["nets"] for node in n["nodes"]}
    used: dict[str, str] = {}
    out = []
    for m in merges:
        name, pins = m.get("name"), m.get("pins")
        if not name or not isinstance(pins, list) or len(pins) < 2:
            raise ToolError(f"each merge needs a 'name' and at least two 'pins': {m}")
        nets = set()
        for p in pins:
            key = parse_pin(p)
            if key not in net_of:
                raise ToolError(f"merge {name!r}: pin {p} does not exist in the before netlist")
            nets.add(net_of[key])
        if len(nets) < 2:
            raise ToolError(f"merge {name!r}: pins {pins} are already on one net ({nets.pop()})")
        for n in nets:
            if n in used:
                raise ToolError(f"net {n!r} appears in two merges ({used[n]!r} and {name!r})")
            used[n] = name
        out.append({"name": name, "why": m.get("why", ""), "pins": pins, "nets_before": sorted(nets)})
    all_names = {n["name"] for n in nl["nets"]}
    for m in out:
        if m["name"] in all_names and m["name"] not in m["nets_before"]:
            raise ToolError(f"merge target name {m['name']!r} is already used by an unrelated net")
    return out


NC_SUFFIX = "+no_connect"


def resolve_expect(nl: dict, spec: dict) -> dict:
    """Validate a whole expected-change spec against the before netlist.

    Besides "merges", a spec may list "no_connect_removed": ["REF.PIN", ...], pins whose
    no-connect flag is deliberately removed (KiCad records the flag in the pin type).
    """
    if not str(spec.get("description", "")).strip():
        raise ToolError("expect spec needs a 'description' (it becomes the Intentional-Circuit-Change reason)")
    unknown = set(spec) - {"description", "merges", "no_connect_removed"}
    if unknown:
        raise ToolError(f"expect spec has unknown keys {sorted(unknown)}")
    merges = resolve_merges(nl, spec)
    ncr = []
    for p in spec.get("no_connect_removed", []):
        key = parse_pin(p)
        if key not in nl["pins"]:
            raise ToolError(f"no_connect_removed: pin {p} does not exist in the before netlist")
        if not nl["pins"][key][1].endswith(NC_SUFFIX):
            raise ToolError(f"no_connect_removed: pin {p} has no no-connect flag (type {nl['pins'][key][1]!r})")
        if not any(p in m["pins"] for m in merges):
            raise ToolError(f"no_connect_removed: pin {p} must also be listed in a merge")
        ncr.append(p)
    return {"description": spec["description"].strip(), "merges": merges, "no_connect_removed": ncr}


def apply_expect(nl: dict, expect: dict) -> dict:
    """The netlist we expect after the change: `nl` with exactly these nets joined
    and exactly these no-connect flags removed. Everything else is unchanged."""
    nets = {n["name"]: list(n["nodes"]) for n in nl["nets"]}
    for m in expect["merges"]:
        union = []
        for name in m["nets_before"]:
            union += nets.pop(name)
        nets[m["name"]] = union
    pins = dict(nl["pins"])
    for p in expect.get("no_connect_removed", []):
        key = parse_pin(p)
        fn, ty = pins[key]
        pins[key] = (fn, ty[: -len(NC_SUFFIX)])
    return {**nl, "nets": [{"name": k, "nodes": sorted(v)} for k, v in nets.items()], "pins": pins}


def cmd_snapshot(a) -> int:
    proj, root, work = project_paths()
    if a.kind not in BATCH_KINDS:
        raise ToolError(f"--kind must be one of {BATCH_KINDS}")
    if (a.kind == "circuit") != bool(a.expect):
        raise ToolError("--expect (the intended merges) is required for --kind circuit and only allowed there")
    declared = [s.strip() for s in a.sheets.split(",") if s.strip()]
    if not declared:
        raise ToolError("--sheets must name at least one sheet file")
    declared_files = [f.strip().replace("\\", "/") for f in (a.files or "").split(",") if f.strip()]
    for f in declared_files:
        if not f.startswith(KICAD_DIR_REL + "/") or ".." in f.split("/"):
            raise ToolError(f"--files entries must be repo-relative paths under {KICAD_DIR_REL}/: {f!r}")
    dirty = git_dirty_paths(KICAD_DIR_REL)
    if a.from_head:
        proj_rel = PROJECT_DIR_REL.rstrip("/") + "/"
        allowed = {proj_rel + s for s in declared} | set(declared_files)
        outside = [p for p in dirty if p not in allowed]
        if outside:
            raise ToolError("--from-head: these files have uncommitted changes but are not declared "
                            "(--sheets/--files); declare them or restore them first:\n  " + "\n  ".join(outside))
    elif dirty:
        raise ToolError("hardware/KiCAD has uncommitted changes; commit or restore them first "
                        "(or, if they are the edits to verify, use --from-head):\n  " + "\n  ".join(dirty))
    cli = find_kicad_cli()
    version = kicad_version(cli)
    work.mkdir(parents=True, exist_ok=True)
    for old in work.iterdir():
        if old.is_file():
            old.unlink()
    with tempfile.TemporaryDirectory(prefix="netcheck-head-") as t:
        # "before" is the clean worktree, or with --from-head HEAD's committed files.
        src = extract_head_project(Path(t)) if a.from_head else proj
        st = _export_state(cli, src / ROOT_SHEET_NAME, work, "before")
        invalid = validate_sheets(cli, src, st["sheets"])
        offgrid = offgrid_counts(src, st["sheets"])
    if invalid:
        raise ToolError("the starting schematic does not validate:\n  " + "\n  ".join(invalid))
    for s in declared:
        if s not in st["sheets"]:
            raise ToolError(f"declared sheet {s!r} is not part of the hierarchy {st['sheets']}")
    expect = None
    if a.expect:
        expect = resolve_expect(st["netlist"], json.loads(Path(a.expect).read_text(encoding="utf-8")))
    head_sha = git("rev-parse", "HEAD").stdout.strip()
    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    batch = {
        "slug": a.batch,
        "kind": a.kind,
        "declared_sheets": declared,
        "declared_files": declared_files,
        "expect": expect,
        "hierarchy_sheets": st["sheets"],
        "start_sha": head_sha,
        "branch": branch,
        "kicad_cli": cli,
        "kicad_cli_version": version,
        "netlist_sha256": netlist_hash(st["netlist"]),
        "erc_by_type": dict(sorted(st["erc"]["by_type"].items())),
        "erc_total": st["erc"]["total"],
        "offgrid": offgrid,
        "from_head": bool(a.from_head),
        "edits_before_snapshot": dirty if a.from_head else [],
        "created": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    (work / "batch.json").write_text(json.dumps(batch, indent=2), encoding="utf-8")
    print(f"snapshot '{a.batch}' ({a.kind}) at {head_sha[:12]} on {branch}")
    if a.from_head:
        print(f"  before = HEAD's committed project; edits already in the worktree: "
              f"{', '.join(dirty) if dirty else '(none)'}")
    print(f"  kicad-cli {version}: {cli}")
    print(f"  netlist sha256 {batch['netlist_sha256']}")
    print(f"  ERC violations {batch['erc_total']}")
    for s in declared:
        print(f"  off-grid points in {s}: {batch['offgrid'][s]['total']}")
    for f in declared_files:
        print(f"  may also change: {f}")
    if expect:
        print(f"  intended circuit change: {expect['description']}")
        for m in expect["merges"]:
            print(f"    merge -> {m['name']}: {' + '.join(m['nets_before'])}")
        for p in expect["no_connect_removed"]:
            print(f"    remove no-connect flag on {p}")
    print(f"  before files in {work}")
    return PASS


def _run_audit(nl: dict, erc_path: Path, failures: list[str], info: list[str]) -> dict | None:
    """Apply the sch_audit ratchet to an exported state (worktree baseline)."""
    base_path = REPO / AUDIT_BASELINE_REL
    if not base_path.is_file():
        info.append(f"audit skipped: no baseline at {AUDIT_BASELINE_REL}")
        return None
    import sch_audit  # local import: sch_audit imports this module
    r = sch_audit.compare(sch_audit.audit(nl, erc_path), sch_audit.load_baseline(base_path))
    for f in r["new"]:
        failures.append(f"audit: new finding {f.id}: {f.message}")
    for i in r["resolved"]:
        failures.append(f"audit: {i} is resolved; run `sch_audit.py prune` "
                        f"(and declare --files {sch_audit.BASELINE_REL})")
    return {"total": r["total"], "known": r["known"], "new": [f.id for f in r["new"]], "resolved": r["resolved"]}


def _load_batch(work: Path) -> dict:
    p = work / "batch.json"
    if not p.is_file():
        raise ToolError(f"no snapshot found ({p}); run `snapshot` first")
    return json.loads(p.read_text(encoding="utf-8"))


def run_check(with_pdf: bool = True) -> dict:
    proj, root, work = project_paths()
    batch = _load_batch(work)
    failures: list[str] = []
    warnings: list[str] = []
    info: list[str] = []

    head_sha = git("rev-parse", "HEAD").stdout.strip()
    if head_sha != batch["start_sha"]:
        # Not a verdict on the edit: the snapshot belongs to an earlier batch (or HEAD was
        # moved mid-batch), so comparing against it would report meaningless differences.
        raise ToolError(
            f"stale snapshot: batch '{batch['slug']}' was snapshotted at {batch['start_sha'][:12]}, "
            f"but HEAD is now {head_sha[:12]}. Its 'before' is not the state your edit started from.\n"
            f"  To see what changed against HEAD:  kicad_netcheck.py status\n"
            f"  To verify edits as a batch:        kicad_netcheck.py snapshot --batch <slug> --sheets <...> "
            f"[--from-head if the edits are already made]")

    cli = find_kicad_cli()
    version = kicad_version(cli)
    if version != batch["kicad_cli_version"]:
        failures.append(f"kicad-cli version changed since snapshot: {batch['kicad_cli_version']} -> {version}")

    proj_rel = PROJECT_DIR_REL.rstrip("/") + "/"
    allowed = {proj_rel + s for s in batch["declared_sheets"]} | set(batch.get("declared_files", []))
    changed = git_dirty_paths(KICAD_DIR_REL)
    outside = [p for p in changed if p not in allowed]
    for p in outside:
        failures.append(f"scope: {p} changed but is not a declared sheet or file of this batch")
    if not changed:
        info.append("no files changed since snapshot")

    after = _export_state(cli, root, work, "after", with_pdf=with_pdf)
    failures += [f"validation: {v}" for v in
                 validate_sheets(cli, proj, sorted(set(batch["hierarchy_sheets"]) | set(after["sheets"])))]
    before_nl = load_netlist(work / "before.xml")
    if netlist_hash(before_nl) != batch["netlist_sha256"]:
        failures.append("before.xml no longer matches the hash recorded at snapshot time (work dir tampered?)")
    expect = batch.get("expect")
    if expect:
        # Circuit batch: the result must equal "before with exactly the declared merges".
        reference = apply_expect(before_nl, expect)
        info.append(f"intended circuit change: {len(expect['merges'])} declared merge(s); "
                    f"everything else must be unchanged")
    else:
        reference = before_nl
    nd = diff_netlists(reference, after["netlist"])
    failures += [("not as declared: " if expect else "") + f for f in nd["failures"]]
    warnings += nd["warnings"]
    info += nd["info"]

    audit_summary = _run_audit(after["netlist"], after["erc_path"], failures, info)

    ed = diff_erc(load_erc(work / "erc_before.json"), after["erc"])
    failures += ed["failures"]
    info += ed["info"]

    if after["sheets"] != batch["hierarchy_sheets"]:
        failures.append(f"sheet hierarchy changed: {batch['hierarchy_sheets']} -> {after['sheets']}")

    og_after = offgrid_counts(proj, after["sheets"])
    og_before = batch["offgrid"]
    for s in after["sheets"]:
        b, c = og_before.get(s, {}).get("total"), og_after[s]["total"]
        if c is None:
            failures.append(f"off-grid count unavailable for {s}: {og_after[s]['error']}")
        elif b is not None and c > b:
            failures.append(f"off-grid connection points increased on {s}: {b} -> {c}")
    if batch["kind"] == "grid":
        for s in batch["declared_sheets"]:
            if og_after[s]["total"] is not None and og_after[s]["total"] >= og_before[s]["total"]:
                failures.append(f"grid batch did not reduce off-grid points on {s}: "
                                f"{og_before[s]['total']} -> {og_after[s]['total']}")

    # Git blob ids are directly verifiable against history: after the commit,
    # `git rev-parse HEAD:<path>` must equal after_blob. The worktree SHA-256 is only
    # used by `report` to prove the file did not change after this check.
    file_hashes = {}
    for p in changed:
        fp = REPO / p
        prev = git("rev-parse", "--verify", "-q", f"{batch['start_sha']}:{p}", check=False)
        file_hashes[p] = {
            "before_blob": prev.stdout.strip() if prev.returncode == 0 else None,
            "after_blob": git("hash-object", "--", p).stdout.strip() if fp.is_file() else None,
            "after_worktree_sha256": sha256_bytes(fp.read_bytes()) if fp.is_file() else None,
        }

    status = FAIL if failures else (WARN if warnings else PASS)
    result = {
        "status": {PASS: "PASS", FAIL: "FAIL", WARN: "WARN"}[status],
        "exit_code": status,
        "checked": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "batch": batch,
        "head_sha": head_sha,
        "kicad_cli_version": version,
        "netlist_sha256_before": netlist_hash(before_nl),
        "netlist_sha256_expected": nd["hash_a"],
        "netlist_sha256_after": nd["hash_b"],
        "audit": audit_summary,
        "erc": {"before": ed["before"], "after": ed["after"],
                "total_before": ed["total_before"], "total_after": ed["total_after"]},
        "offgrid_before": {s: og_before[s]["total"] for s in og_before},
        "offgrid_after": {s: og_after[s]["total"] for s in og_after},
        "changed_files": file_hashes,
        "failures": failures,
        "warnings": warnings,
        "info": info,
        "pdf_before": str(work / "before.pdf"),
        "pdf_after": str(work / "after.pdf"),
    }
    (work / "check.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def print_check(result: dict) -> None:
    b = result["batch"]
    print(f"netcheck {result['status']}: batch '{b['slug']}' ({b['kind']}), sheets {', '.join(b['declared_sheets'])}")
    print(f"  netlist sha256 before {result['netlist_sha256_before']}")
    if b.get("expect"):
        print(f"                 expect {result['netlist_sha256_expected']}  (before + declared merges)")
    print(f"                 after  {result['netlist_sha256_after']}")
    if result.get("audit"):
        a = result["audit"]
        print(f"  audit findings {a['total']} ({a['known']} known, {len(a['new'])} new, {len(a['resolved'])} resolved)")
    print(f"  ERC violations {result['erc']['total_before']} -> {result['erc']['total_after']}")
    for s in b["declared_sheets"]:
        print(f"  off-grid points on {s}: {result['offgrid_before'][s]} -> {result['offgrid_after'][s]}")
    for p, h in result["changed_files"].items():
        print(f"  changed {p}")
    for f in result["failures"]:
        print(f"  FAIL  {f}")
    for w in result["warnings"]:
        print(f"  WARN  {w}")
    for i in result["info"]:
        print(f"  info  {i}")
    print(f"  PDFs: {result['pdf_before']}  |  {result['pdf_after']}")


def cmd_check(a) -> int:
    result = run_check(with_pdf=not a.no_pdf)
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        print_check(result)
    return result["exit_code"]


def cmd_report(a) -> int:
    proj, root, work = project_paths()
    p = work / "check.json"
    if not p.is_file():
        raise ToolError("no check result found; run `check` first")
    result = json.loads(p.read_text(encoding="utf-8"))
    if result["exit_code"] == FAIL:
        raise ToolError("the last check FAILED; a report can only be written for a passing batch")
    if result["exit_code"] == WARN and not a.accept_warnings:
        raise ToolError("the last check has warnings; re-run with --accept-warnings once the user has accepted them")
    if a.decision != "approved":
        raise ToolError("reports are only written for approved batches (rejected batches are reverted, not committed)")
    # The files must be byte-identical to what was checked.
    changed_now = git_dirty_paths(KICAD_DIR_REL)
    if sorted(changed_now) != sorted(result["changed_files"]):
        raise ToolError(f"changed files differ from the last check ({sorted(changed_now)} vs "
                        f"{sorted(result['changed_files'])}); re-run `check`")
    for path, h in result["changed_files"].items():
        now = sha256_bytes((REPO / path).read_bytes()) if (REPO / path).is_file() else None
        if now != h["after_worktree_sha256"]:
            raise ToolError(f"{path} changed after the last check; re-run `check`")
    if git("rev-parse", "HEAD").stdout.strip() != result["head_sha"]:
        raise ToolError("HEAD moved after the last check; re-run `check`")

    reports = REPO / REPORTS_DIR_REL
    reports.mkdir(parents=True, exist_ok=True)
    date = _dt.date.today().isoformat()
    base = f"{date}_{result['batch']['slug']}"
    stem, n = base, 1
    while (reports / f"{stem}.json").exists() or (reports / f"{stem}.md").exists():
        n += 1
        stem = f"{base}-{n}"
    report = {
        "report_format": 1,
        "decision": a.decision,
        "accepted_warnings": result["warnings"] if a.accept_warnings else [],
        "note": a.note or "",
        **{k: result.get(k) for k in ("status", "checked", "head_sha", "kicad_cli_version",
                                      "netlist_sha256_before", "netlist_sha256_expected",
                                      "netlist_sha256_after", "erc", "audit",
                                      "offgrid_before", "offgrid_after", "changed_files",
                                      "failures", "warnings", "info")},
        "batch": {k: result["batch"].get(k) for k in ("slug", "kind", "declared_sheets", "declared_files",
                                                       "expect", "start_sha", "branch",
                                                       "kicad_cli_version", "created")},
    }
    expect = report["batch"].get("expect")
    jpath, mpath = reports / f"{stem}.json", reports / f"{stem}.md"
    jpath.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    b = report["batch"]
    lines = [
        f"# Netcheck report: {b['slug']}",
        "",
        f"- Decision: **{a.decision}**" + (f" ({a.note})" if a.note else ""),
        f"- Batch kind: `{b['kind']}`; declared sheets: {', '.join(f'`{s}`' for s in b['declared_sheets'])}",
        f"- Branch `{b['branch']}`, start commit `{b['start_sha']}`",
        f"- Snapshot {b['created']}; check {report['checked']}; kicad-cli `{report['kicad_cli_version']}`",
        f"- Result: **{report['status']}**",
        f"- Netlist SHA-256 before: `{report['netlist_sha256_before']}`",
        f"- Netlist SHA-256 after:  `{report['netlist_sha256_after']}`",
        f"- ERC violations: {report['erc']['total_before']} -> {report['erc']['total_after']}",
        *([f"- Audit findings: {report['audit']['total']} (all known to the baseline)"] if report.get("audit") else []),
        "",
        *([f"## Intended circuit change",
           "",
           f"{expect['description']}",
           "",
           f"Verified: the after netlist equals the before netlist with exactly these merges "
           f"(expected SHA-256 `{report['netlist_sha256_expected']}`).",
           "",
           "| Joined net | Nets before | Why |",
           "|---|---|---|",
           *[f"| `{m['name']}` | {', '.join(f'`{n}`' for n in m['nets_before'])} | {m['why']} |"
             for m in expect["merges"]],
           *([""] + [f"No-connect flag removed: `{p}`" for p in expect.get("no_connect_removed", [])]
             if expect.get("no_connect_removed") else []),
           ""] if expect else []),
        "## Off-grid connection points",
        "",
        "| Sheet | Before | After |",
        "|---|---:|---:|",
        *[f"| {s} | {report['offgrid_before'].get(s)} | {report['offgrid_after'][s]} |"
          for s in sorted(report["offgrid_after"])],
        "",
        "## Changed files (git blob ids)",
        "",
        "Verify with `git rev-parse <commit>:<path>`: the before id matches the start commit and",
        "the after id matches the commit that carries this report.",
        "",
        "| File | Before blob | After blob |",
        "|---|---|---|",
        *[f"| `{p}` | `{h['before_blob']}` | `{h['after_blob']}` |"
          for p, h in sorted(report["changed_files"].items())],
        "",
    ]
    if report["warnings"]:
        lines += ["## Accepted warnings", "", *[f"- {w}" for w in report["warnings"]], ""]
    if report["info"]:
        lines += ["## Notes from the check", "", *[f"- {i}" for i in report["info"]], ""]
    mpath.write_text("\n".join(lines), encoding="utf-8")
    rel_j = jpath.relative_to(REPO).as_posix()
    print(f"wrote {rel_j}")
    print(f"wrote {mpath.relative_to(REPO).as_posix()}")
    print("commit trailers:")
    if expect:
        print(f"Intentional-Circuit-Change: {expect['description']}")
    print(f"Netlist-SHA256: {report['netlist_sha256_after']}")
    print(f"Netcheck-Report: {rel_j}")
    return PASS


# --------------------------------------------------------------------------- #
# diff / hash
# --------------------------------------------------------------------------- #
def _netlist_from_path(path: str, cli_holder: list, tmp: Path) -> dict:
    p = Path(path)
    if p.suffix == ".xml":
        return load_netlist(p)
    if p.suffix == ".kicad_sch":
        if not cli_holder:
            cli_holder.append(find_kicad_cli())
        out = tmp / f"{len(list(tmp.iterdir()))}.xml"
        export_netlist(cli_holder[0], p.resolve(), out)
        return load_netlist(out)
    raise ToolError(f"{path}: expected a .xml netlist or a root .kicad_sch")


def print_diff(d: dict) -> None:
    status = {PASS: "PASS", FAIL: "FAIL", WARN: "WARN"}[d["status"]]
    print(f"{status}  hash A {d['hash_a']}")
    print(f"      hash B {d['hash_b']}")
    for f in d["failures"]:
        print(f"  FAIL  {f}")
    for w in d["warnings"]:
        print(f"  WARN  {w}")
    for i in d["info"]:
        print(f"  info  {i}")


def cmd_diff(a) -> int:
    holder: list = []
    with tempfile.TemporaryDirectory() as t:
        na = _netlist_from_path(a.a, holder, Path(t))
        nb = _netlist_from_path(a.b, holder, Path(t))
    d = diff_netlists(na, nb)
    if a.json:
        print(json.dumps(d, indent=2))
    else:
        print_diff(d)
    return d["status"]


def cmd_status(a) -> int:
    """Working tree vs HEAD, read-only: no snapshot needed, nothing written to the repo."""
    proj, root, _work = project_paths()
    cli = find_kicad_cli()
    head_sha = git("rev-parse", "HEAD").stdout.strip()
    changed = git_dirty_paths(KICAD_DIR_REL)
    audit_failures: list[str] = []
    info: list[str] = []
    with tempfile.TemporaryDirectory(prefix="netcheck-status-") as t:
        tmp = Path(t)
        head_proj = extract_head_project(tmp / "head")
        export_netlist(cli, head_proj / ROOT_SHEET_NAME, tmp / "head.xml")
        export_netlist(cli, root, tmp / "work.xml")
        export_erc(cli, root, tmp / "erc.json")
        head_nl, work_nl = load_netlist(tmp / "head.xml"), load_netlist(tmp / "work.xml")
        invalid = validate_sheets(cli, proj, hierarchy_sheet_files(work_nl))
        _run_audit(work_nl, tmp / "erc.json", audit_failures, info)
    d = diff_netlists(head_nl, work_nl)

    print(f"netcheck status: working tree vs HEAD {head_sha[:12]}")
    for p in changed:
        print(f"  changed {p}")
    if not changed:
        print("  (no uncommitted changes under hardware/KiCAD)")
    print(f"  netlist sha256 HEAD     {d['hash_a']}")
    print(f"                 worktree {d['hash_b']}")
    for v in invalid:
        print(f"  INVALID  {v}")
    for f in d["failures"]:
        print(f"  CIRCUIT  {f}")
    for w in d["warnings"]:
        print(f"  WARN     {w}")
    for f in audit_failures:
        print(f"  AUDIT    {f}")
    for i in info:
        print(f"  info     {i}")

    circuit = d["status"] == FAIL
    if invalid:
        print("=> a sheet does not validate: fix it before anything else.")
    if circuit:
        print("=> the circuit differs from HEAD (CIRCUIT lines). If every change is intended, commit with\n"
              "   an `Intentional-Circuit-Change: <why>` trailer; otherwise fix the schematic.")
    else:
        print("=> the circuit is identical to HEAD (only layout, text or net names differ).")
    if audit_failures:
        print("=> the audit baseline does not match (AUDIT lines): `sch_audit.py prune` for fixed findings;\n"
              "   new findings need a fix or an explicit `sch_audit.py accept --reason ...`.")
    if invalid or circuit or audit_failures:
        return FAIL
    return WARN if d["warnings"] else PASS


def cmd_hash(a) -> int:
    holder: list = []
    with tempfile.TemporaryDirectory() as t:
        nl = _netlist_from_path(a.path, holder, Path(t))
    print(netlist_hash(nl))
    return PASS


# --------------------------------------------------------------------------- #
# commit-msg hook
# --------------------------------------------------------------------------- #
def _parse_trailers(msgfile: Path) -> list[tuple[str, str]]:
    out = git("interpret-trailers", "--parse", str(msgfile)).stdout
    pairs = []
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            pairs.append((k.strip(), v.strip()))
    return pairs


def _export_tree_hash(cli: str, tree_dir: Path, tmp: Path, tag: str) -> dict | None:
    root = tree_dir / PROJECT_DIR_REL / ROOT_SHEET_NAME
    if not root.is_file():
        return None
    out = tmp / f"{tag}.xml"
    export_netlist(cli, root, out)
    return load_netlist(out)


def _hook_audit(cli: str, staged_dir: Path, tmp: Path, nl: dict) -> list[str]:
    """Audit ratchet on the staged tree, against the *staged* baseline (empty list = pass)."""
    import sch_audit  # local import: sch_audit imports this module
    base = staged_dir / AUDIT_BASELINE_REL
    if not base.is_file():
        return []
    erc_p = tmp / "staged_erc.json"
    export_erc(cli, staged_dir / PROJECT_DIR_REL / ROOT_SHEET_NAME, erc_p)
    r = sch_audit.compare(sch_audit.audit(nl, erc_p), sch_audit.load_baseline(base))
    return [] if r["status"] == PASS else sch_audit.format_result(r)


def hook_commit_msg(msgfile: Path) -> int:
    staged = git("diff", "--cached", "--name-only", "-z").stdout.split("\0")
    sch = [p for p in staged if p.endswith(".kicad_sch")]
    if not sch and AUDIT_BASELINE_REL not in staged:
        return PASS
    proj_rel = PROJECT_DIR_REL.rstrip("/") + "/"
    outside = [p for p in sch if not p.startswith(proj_rel)]
    if outside:
        print("netcheck hook: staged schematics outside the known project are not supported:\n  "
              + "\n  ".join(outside), file=sys.stderr)
        return FAIL
    cli = find_kicad_cli()
    with tempfile.TemporaryDirectory(prefix="netcheck-hook-") as t:
        tmp = Path(t)
        staged_dir, head_dir = tmp / "staged", tmp / "head"
        staged_dir.mkdir()
        head_dir.mkdir()
        files = git("ls-files", "-z", "--", PROJECT_DIR_REL, AUDIT_BASELINE_REL).stdout
        r = subprocess.run(["git", "checkout-index", "-z", "--stdin", f"--prefix={staged_dir.as_posix()}/"],
                           cwd=str(REPO), input=files, capture_output=True, text=True)
        if r.returncode != 0:
            raise ToolError(f"git checkout-index failed: {r.stderr}")
        head_ok = git("rev-parse", "--verify", "-q", "HEAD", check=False).returncode == 0
        if head_ok:
            z = git("archive", "--format=zip", "HEAD", "--", PROJECT_DIR_REL, binary=True, check=False)
            if z.returncode == 0:
                zipfile.ZipFile(io.BytesIO(z.stdout)).extractall(head_dir)
        staged_nl = _export_tree_hash(cli, staged_dir, tmp, "staged")
        if staged_nl is None:
            print(f"netcheck hook: root sheet {PROJECT_DIR_REL}/{ROOT_SHEET_NAME} is not staged/tracked",
                  file=sys.stderr)
            return FAIL
        staged_proj = staged_dir / PROJECT_DIR_REL
        to_validate = sorted(set(hierarchy_sheet_files(staged_nl))
                             | {Path(p).name for p in sch if Path(p).parent.as_posix() == PROJECT_DIR_REL
                                and (staged_proj / Path(p).name).exists()})
        invalid = validate_sheets(cli, staged_proj, to_validate)
        if invalid:
            print("netcheck hook: staged schematic files do not validate:\n  " + "\n  ".join(invalid)
                  + "\nCommit rejected.", file=sys.stderr)
            return FAIL
        audit_problems = _hook_audit(cli, staged_dir, tmp, staged_nl)
        if audit_problems:
            print("netcheck hook: the staged schematic does not match the audit baseline:\n"
                  + "\n".join(audit_problems) + "\nCommit rejected.", file=sys.stderr)
            return FAIL
        head_nl = _export_tree_hash(cli, head_dir, tmp, "head")

    staged_hash = netlist_hash(staged_nl)
    trailers = _parse_trailers(msgfile)
    given = [v for k, v in trailers if k.lower() == "netlist-sha256"]
    intentional = [v for k, v in trailers if k.lower() == "intentional-circuit-change" and v]

    if given and any(g != staged_hash for g in given):
        print(f"netcheck hook: Netlist-SHA256 trailer {given} does not match the staged schematic "
              f"({staged_hash}). Commit rejected.", file=sys.stderr)
        return FAIL
    if head_nl is not None:
        d = diff_netlists(head_nl, staged_nl)
        if d["status"] == FAIL and not intentional:
            print("netcheck hook: the staged schematic changes the circuit relative to HEAD:", file=sys.stderr)
            for f in d["failures"][:60]:
                print(f"  {f}", file=sys.stderr)
            if len(d["failures"]) > 60:
                print(f"  ... {len(d['failures']) - 60} more", file=sys.stderr)
            print("If this is intended, add a trailer to the commit message:\n"
                  "  Intentional-Circuit-Change: <why>\nCommit rejected.", file=sys.stderr)
            return FAIL
        if d["status"] == PASS and intentional:
            print("netcheck hook: note: Intentional-Circuit-Change given, but connectivity is unchanged.",
                  file=sys.stderr)
    if not given:
        git("interpret-trailers", "--in-place", "--trailer", f"Netlist-SHA256: {staged_hash}", str(msgfile))
    print(f"netcheck hook: Netlist-SHA256 {staged_hash}", file=sys.stderr)
    return PASS


def cmd_hook(a) -> int:
    return hook_commit_msg(Path(a.msgfile))


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("snapshot")
    p.add_argument("--batch", required=True, help="short slug, e.g. power-grid-1")
    p.add_argument("--sheets", required=True, help="comma-separated sheet files this batch may change")
    p.add_argument("--kind", default="other", choices=BATCH_KINDS)
    p.add_argument("--files", default="", help="comma-separated extra repo-relative files under hardware/KiCAD "
                                               "this batch may change (e.g. the audit baseline, .kicad_pro)")
    p.add_argument("--expect", help="JSON spec of the intended merges (required for --kind circuit)")
    p.add_argument("--from-head", action="store_true",
                   help="take 'before' from HEAD's committed files, so edits already in the worktree "
                        "(only the declared sheets/files) can be verified as this batch")
    p.set_defaults(fn=cmd_snapshot)
    p = sub.add_parser("status", help="compare the working tree's schematic with HEAD (read-only)")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("check")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-pdf", action="store_true", help="skip the PDF export (faster repair iterations)")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("report")
    p.add_argument("--decision", required=True, choices=("approved", "rejected"))
    p.add_argument("--accept-warnings", action="store_true")
    p.add_argument("--note", default="")
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("diff")
    p.add_argument("a"); p.add_argument("b"); p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_diff)
    p = sub.add_parser("hash")
    p.add_argument("path")
    p.set_defaults(fn=cmd_hash)
    p = sub.add_parser("hook-commit-msg")
    p.add_argument("msgfile")
    p.set_defaults(fn=cmd_hook)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except ToolError as e:
        print(f"netcheck ERROR: {e}", file=sys.stderr)
        return ERROR
    except Exception:  # never let a crash masquerade as an ordinary FAIL (1) verdict
        import traceback
        traceback.print_exc()
        print("netcheck ERROR: unexpected internal error (see traceback above)", file=sys.stderr)
        return ERROR


if __name__ == "__main__":
    sys.exit(main())
