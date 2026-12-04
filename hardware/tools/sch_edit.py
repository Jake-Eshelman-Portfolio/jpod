#!/usr/bin/env python3
"""
Small, deterministic edits to KiCad 10 schematic sheets (.kicad_sch).

Why this exists: editing S-expression text by hand (or by LLM) is where mistakes
creep in: a coordinate typed wrong, a block matched twice, line endings changed.
Every operation here:
  * touches only the top-level blocks it targets, found by uuid or by label text;
  * requires the exact number of matches it expects (otherwise nothing is written);
  * keeps the file's line endings (CRLF stays CRLF) and writes atomically;
  * puts new items where KiCad's own save would put them (kind group, uuid order),
    so saving in KiCad afterwards does not reshuffle the file;
  * prints every change it makes, and with --dry-run writes nothing.
Whether an edit kept (or intentionally changed) the circuit is NOT this tool's
job: verify with kicad_netcheck.py.

Operations:
  label-to-global <sheet> --name N [--new-name M] [--shape S]
      Convert every *local* label with text N on the sheet into a global label
      (optionally renamed to M). Position and uuid are kept; the flag is turned to
      point away from the wire/pin it sits on (kept and marked REVIEW if ambiguous).
  rename-global <sheet> --name N --new-name M
      Rename every global label with text N on the sheet.
  rename-label <sheet> --name N --new-name M
      Rename every local label with text N on the sheet.
  add-global-at-pin <sheet> <REF> <PIN> --name N [--shape S] [--stub MM]
      Add a global label exactly on a pin's end, pointing away from the symbol
      body. Refuses if anything else already sits on that pin end. With --stub,
      first draw a straight wire of that length away from the body and put the
      label at its far end; refuses if the far end is occupied or if any other
      connection point lies on the new wire (it would connect there).
  remove-no-connect <sheet> <REF> <PIN>
      Delete the no-connect flag (X) on a pin's end, so the pin can be connected.

Label text is matched exactly. KiCad stores '/' as {slash}; on the command line
either form works ('I/01' is converted to 'I{slash}01').
Shapes: input, output, bidirectional, tri_state, passive.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import uuid as _uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sch_inspect as si  # noqa: E402

SHAPES = ("input", "output", "bidirectional", "tri_state", "passive")


class EditError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# Text helpers (the file is handled with '\n'; CRLF is restored on write)
# --------------------------------------------------------------------------- #
def read_sheet(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    crlf = b"\r\n" in raw
    return raw.decode("utf-8").replace("\r\n", "\n"), crlf


def write_sheet(path: Path, text: str, crlf: bool) -> None:
    si.parse_sexpr(text)                       # never write something that does not parse
    data = (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".sch_edit-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def balanced_end(text: str, start: int) -> int:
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
    raise EditError("unbalanced block")


def top_level_blocks(text: str, kind: str) -> list[tuple[int, int]]:
    """(start, end) of top-level `(kind ...)` items; KiCad indents them with one tab."""
    return [(m.start() + 2, balanced_end(text, m.start() + 2))
            for m in re.finditer(r"\n\t\(" + re.escape(kind) + r"\b", text)]


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def label_text(block: str) -> str:
    m = re.match(r'\((?:label|global_label) "((?:[^"\\]|\\.)*)"', block)
    if not m:
        raise EditError(f"cannot read label text from {block[:60]!r}")
    return si._unescape(m.group(1))


def _field(block: str, name: str) -> re.Match:
    m = re.search(r"\n\t\t\(" + name + r" ([^()\n]*)\)", block)
    if not m:
        raise EditError(f"label block has no ({name} ...): {block[:80]!r}")
    return m


def _justify_for(rot: int) -> str:
    # A global label's anchor is its flag tip; text runs right for 0/90, left for 180/270.
    return "left" if rot % 360 in (0, 90) else "right"


def global_label_block(name: str, shape: str, x: str, y: str, rot: int, uid: str) -> str:
    j = _justify_for(rot)
    return (f'(global_label "{esc(name)}"\n'
            f"\t\t(shape {shape})\n"
            f"\t\t(at {x} {y} {rot})\n"
            f"\t\t(fields_autoplaced yes)\n"
            f"\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n\t\t\t(justify {j})\n\t\t)\n"
            f'\t\t(uuid "{uid}")\n'
            f'\t\t(property "Intersheetrefs" "${{INTERSHEET_REFS}}"\n'
            f"\t\t\t(at {x} {y} 0)\n\t\t\t(hide yes)\n\t\t\t(show_name no)\n\t\t\t(do_not_autoplace no)\n"
            f"\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1.27 1.27)\n\t\t\t\t)\n\t\t\t\t(justify {j})\n\t\t\t)\n"
            f"\t\t)\n\t)")


# --------------------------------------------------------------------------- #
# Operations (pure: text in, text out, plus a change log)
# --------------------------------------------------------------------------- #
def _sign(v: int) -> int:
    return (v > 0) - (v < 0)


def away_rotation(sheet: si.Sheet, p: tuple[int, int]) -> tuple[int | None, str]:
    """Rotation that makes a global label at p point away from what is attached there.

    A global label's flag extends in its rotation direction (0 = right, 90 = up,
    180 = left, 270 = down), verified against the labels already placed in this
    project. Attachments: wire ends (the wire runs towards its other end) and pin
    ends (the pin runs towards its symbol body). Returns (None, reason) when the
    attachments do not give exactly one direction.
    """
    dirs, desc = set(), []
    for t in si.things_at(sheet, p):
        if t["kind"] in ("wire_end", "bus_end"):
            a = tuple(round(float(v) * si.IU_PER_MM) for v in t["from"].strip("()").split(","))
            b = tuple(round(float(v) * si.IU_PER_MM) for v in t["to"].strip("()").split(","))
            other = b if a == p else a
            d = (_sign(other[0] - p[0]), _sign(other[1] - p[1]))
            if 0 not in d:
                return None, "diagonal wire"
            dirs.add(d)
            desc.append(f"wire towards {si.fmt_pt(other)}")
        elif t["kind"] in ("pin", "power_pin"):
            inst = next(x for x in sheet.symbols if x.uuid == t["uuid"])
            dirs.add(inst.pin_dirs[t["pin"]])
            desc.append(f"pin {t['ref']}.{t['pin']}")
        elif t["kind"] in ("wire_through", "bus_through"):
            return None, "label sits in the middle of a wire"
    if len(dirs) != 1:
        return None, f"attachments give {len(dirs)} directions ({'; '.join(desc) or 'nothing attached'})"
    (dx, dy), = dirs
    return _rot_pointing(-dx, -dy), "; ".join(desc)


def op_label_to_global(text: str, name: str, new_name: str | None, shape: str,
                       sheet: si.Sheet | None = None) -> tuple[str, list[str]]:
    """With `sheet` (the parsed file), each new flag is turned to point away from its
    attachment; without it, or when that is ambiguous, the label's rotation is kept."""
    if shape not in SHAPES:
        raise EditError(f"shape must be one of {SHAPES}")
    spans = [(s, e) for s, e in top_level_blocks(text, "label") if label_text(text[s:e]) == name]
    if not spans:
        raise EditError(f"no local label with text {name!r}")
    log, new_blocks = [], []
    for s, e in reversed(spans):
        block = text[s:e]
        at = _field(block, "at").group(1).split()
        x, y, rot = at[0], at[1], int(round(float(at[2]))) % 360 if len(at) > 2 else 0
        note = "rotation kept"
        if sheet is not None:
            new_rot, why = away_rotation(sheet, (si.to_iu(x), si.to_iu(y)))
            if new_rot is None:
                note = f"rotation kept ({why}): REVIEW"
            else:
                note = f"rotation {rot} -> {new_rot} (away from {why})"
                rot = new_rot
        uid = re.search(r'\(uuid "([^"]+)"\)', block).group(1)
        new_blocks.append(global_label_block(new_name or name, shape, x, y, rot, uid))
        if text[s - 2:s] != "\n\t" or text[e:e + 1] != "\n":
            raise EditError(f"unexpected layout around label {name!r} uuid {uid}")
        text = text[:s - 1] + text[e + 1:]     # remove the label with its tab and newline
        log.append(f"label {name!r} at ({x}, {y}) -> global_label {new_name or name!r} ({shape}), "
                   f"{note}, uuid {uid}")
    # A global label belongs in KiCad's global_label group, not where the local label was.
    return _insert_items(text, new_blocks), list(reversed(log))


def op_rename(text: str, kind: str, name: str, new_name: str) -> tuple[str, list[str]]:
    spans = [(s, e) for s, e in top_level_blocks(text, kind) if label_text(text[s:e]) == name]
    if not spans:
        raise EditError(f"no {kind} with text {name!r}")
    log = []
    opener = f'({kind} "{esc(name)}"'
    for s, e in reversed(spans):
        block = text[s:e]
        if not block.startswith(opener):
            raise EditError(f"unexpected label opener {block[:60]!r}")
        uid = re.search(r'\(uuid "([^"]+)"\)', block).group(1)
        text = text[:s] + f'({kind} "{esc(new_name)}"' + block[len(opener):] + text[e:]
        log.append(f"{kind} {name!r} -> {new_name!r} uuid {uid}")
    return text, list(reversed(log))


def _rot_pointing(dx: int, dy: int) -> int:
    """Label rotation whose text runs in screen direction (dx, dy) (Y down)."""
    return {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}[(dx, dy)]


def wire_block(a: tuple[int, int], b: tuple[int, int], uid: str) -> str:
    return (f"(wire\n\t\t(pts\n\t\t\t(xy {si.mm_str(a[0])} {si.mm_str(a[1])}) "
            f"(xy {si.mm_str(b[0])} {si.mm_str(b[1])})\n\t\t)\n"
            f"\t\t(stroke\n\t\t\t(width 0)\n\t\t\t(type default)\n\t\t)\n"
            f'\t\t(uuid "{uid}")\n\t)')


def connection_points(sheet: si.Sheet) -> set[tuple[int, int]]:
    """Every point where KiCad could make a connection: pin ends, wire/bus ends,
    label anchors, junctions, no-connect flags."""
    pts = {pos for s in sheet.symbols for (_n, _x, pos) in s.pins}
    for it in sheet.items:
        if it.kind in ("wire", "bus"):
            pts.update((it.points[0], it.points[-1]))
        else:
            pts.update(it.points)
    return pts


# --------------------------------------------------------------------------- #
# KiCad's save order. Observed on every sheet of this project right after a KiCad
# 10.0.6 save, and re-verified by the tests against the committed sheets:
#   header items, then the body items grouped by kind in BODY_ORDER, each group
#   sorted by the item's own uuid (as a string), then the trailer items.
# New items are inserted where KiCad would put them, so a later save in KiCad
# leaves our edits where they are (no diff noise). Kinds not listed have not been
# observed, so inserting one, or editing a sheet that contains one, is refused
# rather than guessed.
# --------------------------------------------------------------------------- #
HEADER_KINDS = ("version", "generator", "generator_version", "uuid", "paper", "title_block", "lib_symbols")
BODY_ORDER = ("text", "junction", "no_connect", "wire", "label", "global_label", "symbol")
TRAILER_KINDS = ("sheet_instances", "embedded_fonts")
_TOP_ITEM = re.compile(r"\n\t\((\w+)")
_OWN_UUID = re.compile(r'\n\t\t\(uuid "([^"]+)"\)')


def top_items(text: str) -> list[tuple[int, str, str]]:
    """(position of the item's leading tab, kind, own uuid or '') for every top-level item."""
    ms = list(_TOP_ITEM.finditer(text))
    out = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        u = _OWN_UUID.search(text, m.end(), end)
        out.append((m.start() + 1, m.group(1), u.group(1) if u else ""))
    return out


def _order_key(kind: str, uid: str):
    if kind in HEADER_KINDS:
        return (0, HEADER_KINDS.index(kind), "")
    if kind in BODY_ORDER:
        return (1, BODY_ORDER.index(kind), uid)
    if kind in TRAILER_KINDS:
        return (2, TRAILER_KINDS.index(kind), "")
    return None


def kicad_order_problems(text: str) -> list[str]:
    """Why `text` is not in KiCad's save order (empty list: it is)."""
    problems, prev = [], None
    for _pos, kind, uid in top_items(text):
        key = _order_key(kind, uid)
        if key is None:
            problems.append(f"({kind} ...): KiCad's save order for this kind has not been verified")
            continue
        if key[0] == 1 and not uid:
            problems.append(f"({kind} ...) has no uuid of its own")
        if prev is not None and key < prev[0]:
            problems.append(f"({kind} {uid}) comes after ({prev[1]} {prev[2]})")
        prev = (key, kind, uid)
    return problems


def insert_sorted(text: str, block: str) -> str:
    """Insert one top-level block (written for one-tab indentation) at KiCad's position."""
    m = re.match(r"\((\w+)", block)
    kind = m.group(1) if m else "?"
    if kind not in BODY_ORDER:
        raise EditError(f"inserting ({kind} ...) is not supported: KiCad's save order for it is not verified")
    u = _OWN_UUID.search(block)
    if not u:
        raise EditError(f"new ({kind} ...) block has no uuid line")
    problems = kicad_order_problems(text)
    if problems:
        raise EditError("the sheet is not in KiCad's save order, so a new item has no well-defined place. "
                        "Open and save it in KiCad once, then retry:\n  " + "\n  ".join(problems[:5]))
    key = _order_key(kind, u.group(1))
    for pos, k, uid in top_items(text):
        if _order_key(k, uid) > key:
            return text[:pos] + "\t" + block + "\n" + text[pos:]
    body = text.rstrip()
    if not body.endswith(")"):
        raise EditError("sheet does not end with ')'")
    return body[:-1] + "\t" + block + "\n)\n"


def _insert_items(text: str, blocks: list[str]) -> str:
    for b in blocks:
        text = insert_sorted(text, b)
    return text


def op_add_global_at_pin(text: str, sheet: si.Sheet, ref: str, pin: str, name: str,
                         shape: str, stub_mm: str | None = None) -> tuple[str, list[str]]:
    """Global label on a pin end; with stub_mm, at the end of a new straight wire of that
    length running away from the symbol body (the usual way labels are drawn)."""
    if shape not in SHAPES:
        raise EditError(f"shape must be one of {SHAPES}")
    insts = si.find_symbol(sheet, ref)
    hits = [(s, pos) for s in insts for (num, _n, pos) in s.pins if num == pin]
    if len(hits) != 1:
        raise EditError(f"{ref}.{pin}: found {len(hits)} times on {sheet.path.name}")
    s, pos = hits[0]
    others = si.things_at(sheet, pos, exclude=("pin", s.uuid, pin))
    if others:
        raise EditError(f"{ref}.{pin} at {si.fmt_pt(pos)} is not free: {others}")
    bx, by = s.pin_dirs[pin]                       # towards the body
    rot = _rot_pointing(-bx, -by)                  # label points away from the body
    blocks, log = [], []
    anchor = pos
    if stub_mm is not None:
        length = si.to_iu(stub_mm)
        if length <= 0 or length % si.GRID_IU:
            raise EditError(f"--stub must be a positive multiple of 1.27 mm, got {stub_mm}")
        anchor = (pos[0] - bx * length, pos[1] - by * length)
        at_end = si.things_at(sheet, anchor)
        if at_end:
            raise EditError(f"stub end {si.fmt_pt(anchor)} is not free: {at_end}")
        lo_x, hi_x = sorted((pos[0], anchor[0]))
        lo_y, hi_y = sorted((pos[1], anchor[1]))
        inside = sorted(p for p in connection_points(sheet)
                        if lo_x <= p[0] <= hi_x and lo_y <= p[1] <= hi_y and p not in (pos, anchor))
        if inside:
            raise EditError(f"stub {si.fmt_pt(pos)} -> {si.fmt_pt(anchor)} would touch connection points "
                            f"{[si.fmt_pt(p) for p in inside]}")
        wuid = str(_uuid.uuid4())
        blocks.append(wire_block(pos, anchor, wuid))
        log.append(f"added wire {si.fmt_pt(pos)} -> {si.fmt_pt(anchor)} from {ref}.{pin} uuid {wuid}")
    uid = str(_uuid.uuid4())
    blocks.append(global_label_block(name, shape, si.mm_str(anchor[0]), si.mm_str(anchor[1]), rot, uid))
    log.append(f"added global_label {name!r} ({shape}) at {si.fmt_pt(anchor)} rot {rot} "
               f"{'at the stub end' if stub_mm else 'on'} {ref}.{pin} uuid {uid}")
    return _insert_items(text, blocks), log


def op_remove_no_connect(text: str, sheet: si.Sheet, ref: str, pin: str) -> tuple[str, list[str]]:
    insts = si.find_symbol(sheet, ref)
    hits = [pos for s in insts for (num, _n, pos) in s.pins if num == pin]
    if len(hits) != 1:
        raise EditError(f"{ref}.{pin}: found {len(hits)} times on {sheet.path.name}")
    pos = hits[0]
    want = f"(at {si.mm_str(pos[0])} {si.mm_str(pos[1])})"
    spans = []
    for s_, e in top_level_blocks(text, "no_connect"):
        at = _field(text[s_:e], "at").group(1).split()
        if (si.to_iu(at[0]), si.to_iu(at[1])) == pos:
            spans.append((s_, e))
    if len(spans) != 1:
        raise EditError(f"{ref}.{pin} at {si.fmt_pt(pos)}: expected exactly one no-connect flag, found {len(spans)}")
    s_, e = spans[0]
    uid = re.search(r'\(uuid "([^"]+)"\)', text[s_:e]).group(1)
    # remove the block together with its leading newline + tab
    if text[s_ - 2:s_] != "\n\t":
        raise EditError("unexpected indentation before the no-connect block")
    return text[:s_ - 2] + text[e:], [f"removed no_connect {want} on {ref}.{pin} uuid {uid}"]


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the changes, write nothing")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("label-to-global")
    p.add_argument("sheet"); p.add_argument("--name", required=True); p.add_argument("--new-name")
    p.add_argument("--shape", default="passive", choices=SHAPES)
    for kind in ("rename-global", "rename-label"):
        p = sub.add_parser(kind)
        p.add_argument("sheet"); p.add_argument("--name", required=True); p.add_argument("--new-name", required=True)
    p = sub.add_parser("add-global-at-pin")
    p.add_argument("sheet"); p.add_argument("ref"); p.add_argument("pin"); p.add_argument("--name", required=True)
    p.add_argument("--shape", default="passive", choices=SHAPES)
    p.add_argument("--stub", metavar="MM", help="draw a wire of this length (multiple of 1.27) away from "
                                                "the body and put the label at its end")
    p = sub.add_parser("remove-no-connect")
    p.add_argument("sheet"); p.add_argument("ref"); p.add_argument("pin")
    a = ap.parse_args(argv)
    # KiCad stores '/' in label text as {slash}; accept the readable form on the command line.
    for attr in ("name", "new_name"):
        if getattr(a, attr, None):
            setattr(a, attr, getattr(a, attr).replace("/", "{slash}"))

    path = Path(a.sheet)
    try:
        text, crlf = read_sheet(path)
        if a.cmd == "label-to-global":
            text, log = op_label_to_global(text, a.name, a.new_name, a.shape, si.load_sheet(path))
        elif a.cmd == "rename-global":
            text, log = op_rename(text, "global_label", a.name, a.new_name)
        elif a.cmd == "rename-label":
            text, log = op_rename(text, "label", a.name, a.new_name)
        elif a.cmd == "remove-no-connect":
            text, log = op_remove_no_connect(text, si.load_sheet(path), a.ref, a.pin)
        else:
            text, log = op_add_global_at_pin(text, si.load_sheet(path), a.ref, a.pin, a.name, a.shape, a.stub)
        for line in log:
            print(f"{path.name}: {line}")
        if a.dry_run:
            print("(dry run: nothing written)")
        else:
            write_sheet(path, text, crlf)
        return 0
    except (EditError, ValueError) as e:
        print(f"sch_edit ERROR: {e} (nothing written)", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
