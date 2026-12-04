"""Shared helpers for the netcheck / sch_inspect test suites.

Integration tests need kicad-cli. They never skip: if kicad-cli cannot be found,
`require_kicad_cli()` raises and the test errors with fix instructions.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent                      # <repo>/hardware/tools
sys.path.insert(0, str(TOOLS))

import kicad_netcheck as nc  # noqa: E402
import sch_inspect as si     # noqa: E402

REPO = nc.REPO
TOOLS_REL = TOOLS.relative_to(REPO).as_posix()   # "hardware/tools"

PROJECT = REPO / nc.PROJECT_DIR_REL
ROOT_NAME = nc.ROOT_SHEET_NAME

_cli_cache: list[str] = []


def require_kicad_cli() -> str:
    """Return the kicad-cli path or raise (never skip)."""
    if not _cli_cache:
        try:
            _cli_cache.append(nc.find_kicad_cli())
        except nc.ToolError as e:
            raise RuntimeError(f"Integration tests require kicad-cli.\n{e}") from None
    return _cli_cache[0]


def copy_project(dst: Path) -> Path:
    """Copy the KiCad project (without local history/backups) into dst/proj and return that path."""
    target = dst / "proj"
    shutil.copytree(PROJECT, target, ignore=shutil.ignore_patterns(
        ".history", "*-backups", "*.lck", "fp-info-cache", "#auto_saved_files#", "_autosave-*"))
    return target


def copy_project_to(target: Path) -> Path:
    """Copy the KiCad project into exactly `target` (which must not exist)."""
    shutil.copytree(PROJECT, target, ignore=shutil.ignore_patterns(
        ".history", "*-backups", "*.lck", "fp-info-cache", "#auto_saved_files#", "_autosave-*"))
    return target


def change_first_cap_value(text: str, sheet_path: Path) -> tuple[str, str]:
    """Change the Value of the lowest-numbered capacitor on a sheet. Returns (new_text, ref)."""
    sheet = si.load_sheet(sheet_path)
    refs = sorted({s.ref for s in sheet.symbols if s.ref.startswith("C") and not s.is_power},
                  key=lambda r: (len(r), r))
    ref = refs[0]
    s, e = block_containing(text, "symbol", f'(property "Reference" "{ref}"\n')
    m = re.search(r'\(property "Value" "([^"]*)"', text[s:e])
    old = m.group(0)
    return replace_once(text, old, old[:-1] + '_changed"', s, e), ref


def export_netlist(proj: Path, out_name: str = "out.xml") -> dict:
    out = proj.parent / out_name
    nc.export_netlist(require_kicad_cli(), proj / ROOT_NAME, out)
    return nc.load_netlist(out)


def balanced_end(text: str, start: int) -> int:
    """Index one past the ')' that closes the '(' at text[start]."""
    assert text[start] == "("
    depth, i, in_str = 0, start, False
    while i < len(text):
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced block")


def top_level_blocks(text: str, kind: str) -> list[tuple[int, int]]:
    """(start, end) spans of top-level `(kind ...)` items (KiCad indents them with exactly one tab)."""
    spans = []
    for m in re.finditer(r"\n\t\(" + re.escape(kind) + r"\b", text):
        s = m.start() + 2
        spans.append((s, balanced_end(text, s)))
    return spans


def block_containing(text: str, kind: str, needle: str) -> tuple[int, int]:
    hits = [(s, e) for s, e in top_level_blocks(text, kind) if needle in text[s:e]]
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one top-level ({kind}) containing {needle!r}, found {len(hits)}")
    return hits[0]


def block_by_uuid(text: str, kind: str, uid: str) -> tuple[int, int]:
    return block_containing(text, kind, f'(uuid "{uid}")\n\t)')


def replace_once(text: str, old: str, new: str, start: int = 0, end: int | None = None) -> str:
    end = len(text) if end is None else end
    seg = text[start:end]
    n = seg.count(old)
    if n != 1:
        raise AssertionError(f"expected exactly one occurrence of {old!r} in target span, found {n}")
    return text[:start] + seg.replace(old, new) + text[end:]


def append_top_level(text: str, item: str) -> str:
    body = text.rstrip()
    assert body.endswith(")")
    return body[:-1] + "\t" + item + "\n)\n"


def new_uuid() -> str:
    return str(uuid.uuid4())


def text_note(x_mm: float, y_mm: float, msg: str) -> str:
    return (f'(text "{msg}"\n\t\t(exclude_from_sim no)\n\t\t(at {x_mm} {y_mm} 0)\n'
            f'\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n\t\t)\n'
            f'\t\t(uuid "{new_uuid()}")\n\t)')


def wire_item(a: tuple[int, int], b: tuple[int, int]) -> str:
    return (f"(wire\n\t\t(pts\n\t\t\t(xy {si.mm_str(a[0])} {si.mm_str(a[1])}) "
            f"(xy {si.mm_str(b[0])} {si.mm_str(b[1])})\n\t\t)\n"
            f"\t\t(stroke\n\t\t\t(width 0)\n\t\t\t(type default)\n\t\t)\n"
            f'\t\t(uuid "{new_uuid()}")\n\t)')


def set_wire_points(text: str, uid: str, a: tuple[int, int], b: tuple[int, int]) -> str:
    s, e = block_by_uuid(text, "wire", uid)
    block = text[s:e]
    m = re.search(r"\(pts\s*\(xy [^)]*\)\s*\(xy [^)]*\)\s*\)", block)
    assert m, f"wire {uid} has no 2-point pts"
    new_pts = (f"(pts\n\t\t\t(xy {si.mm_str(a[0])} {si.mm_str(a[1])}) "
               f"(xy {si.mm_str(b[0])} {si.mm_str(b[1])})\n\t\t)")
    return text[:s] + block[:m.start()] + new_pts + block[m.end():] + text[e:]


def git(cwd: Path, *args: str, check: bool = True, env=None) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")
    return r
