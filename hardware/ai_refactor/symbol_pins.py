"""Regroup the pins of a rectangular IC symbol by side and order. Pin numbers,
names and types never change; only pin positions/orientations and the body
rectangle size do.

Layout format (also used in layout_plan.json "pin_sides"):
    {"left":   ["12", "13", null, "14"],      # null = one empty slot (visual gap)
     "right":  [["1", "33"], "2"],            # inner list = pins stacked on one spot
     "top":    [], "bottom": []}
Pins not listed stay on their current side, after the listed ones, in their
current order. Library coords: y up; left pins point right (angle 0), right pins
point left (180), top pins point down (270), bottom pins point up (90).
"""
import re
from pathlib import Path

from sexpr import Node, dump, parse

PITCH = 2.54
SIDES = ("left", "right", "top", "bottom")


def _pins(sym):
    """All (pin_node) in a lib symbol, across its unit sub-symbols."""
    return [p for sub in [sym] + sym.children("symbol") for p in sub.children("pin")]


def _rect(sym):
    for sub in [sym] + sym.children("symbol"):
        r = sub.first("rectangle")
        if r is not None:
            return r
    return None


def _side(pin):
    angle = int(round(pin.first("at").nums()[2])) % 360 if len(pin.first("at").nums()) > 2 else 0
    return {0: "left", 180: "right", 270: "top", 90: "bottom"}[angle]


def current_layout(sym):
    """Pins per side in visual order (top->bottom for left/right, left->right for top/bottom)."""
    out = {s: [] for s in SIDES}
    for p in _pins(sym):
        x, y = p.first("at").nums()[:2]
        out[_side(p)].append(((-y, x) if _side(p) in ("left", "right") else (x, -y), _num(p)))
    return {s: [n for _, n in sorted(v)] for s, v in out.items()}


def _num(pin):
    return pin.first("number").arg(0)


def regroup(sym, layout, pitch=PITCH, corner_clearance=True):
    """Apply a layout to a lib symbol node in place. Returns the final layout."""
    rect = _rect(sym)
    if rect is None:
        raise ValueError("symbol has no body rectangle; only rectangular IC symbols are supported")
    pins = {}
    for p in _pins(sym):
        pins.setdefault(_num(p), []).append(p)

    listed = set()
    final = {}
    for side in SIDES:
        slots = []
        for e in layout.get(side, []) or []:
            group = [] if e is None else ([e] if isinstance(e, str) else list(e))
            for n in group:
                if n not in pins:
                    raise KeyError(f"pin {n} not in symbol")
                if n in listed:
                    raise ValueError(f"pin {n} listed twice")
                listed.add(n)
            slots.append(group)
        final[side] = slots
    cur = current_layout(sym)
    for side in SIDES:
        for n in cur[side]:
            if n not in listed:
                final[side].append([n])
                listed.add(n)

    if corner_clearance:
        _pad_corners(final, pins, sym, pitch)

    (x1, y1), (x2, y2) = rect.first("start").nums()[:2], rect.first("end").nums()[:2]
    left, right, top = min(x1, x2), max(x1, x2), max(y1, y2)
    rows = max(len(final["left"]), len(final["right"]), 1)
    cols = max(len(final["top"]), len(final["bottom"]), 0)
    height = (rows + 1) * pitch
    width = max(right - left, (cols + 1) * pitch)
    right = left + width
    bottom = top - height

    def put(pin, x, y, angle):
        pin.first("at").set_nums([round(x, 4), round(y, 4), angle])

    for i, slot in enumerate(final["left"]):
        for n in slot:
            for p in pins[n]:
                put(p, left - _len(p), top - pitch * (i + 1), 0)
    for i, slot in enumerate(final["right"]):
        for n in slot:
            for p in pins[n]:
                put(p, right + _len(p), top - pitch * (i + 1), 180)
    for i, slot in enumerate(final["top"]):
        for n in slot:
            for p in pins[n]:
                put(p, left + pitch * (i + 1), top + _len(p), 270)
    for i, slot in enumerate(final["bottom"]):
        for n in slot:
            for p in pins[n]:
                put(p, left + pitch * (i + 1), bottom - _len(p), 90)

    rect.first("start").set_nums([round(left, 4), round(top, 4)])
    rect.first("end").set_nums([round(right, 4), round(bottom, 4)])
    return current_layout(sym)


def _name_mm(pin, sym):
    """Rough printed length of a pin name inside the body (stroke font ~ size per char)."""
    name = re.sub(r"[~{}]", "", pin.first("name").arg(0) or "")
    if name in ("", "~"):
        return 0.0
    size = 1.27
    eff = pin.first("name").first("effects")
    if eff is not None and eff.first("font") is not None and eff.first("font").first("size") is not None:
        size = eff.first("font").first("size").nums()[0]
    off = 1.016
    pn = sym.first("pin_names")
    if pn is not None and pn.first("offset") is not None:
        off = pn.first("offset").nums()[0]
    return len(name) * size * 0.9 + off


def _pad_corners(final, pins, sym, pitch):
    """Keep pin names from colliding in the body corners: side pins start below the
    longest top-pin name (and end above the longest bottom-pin name); top/bottom
    pins start right of the longest left-pin name and end left of the right ones."""
    def longest(side):
        return max([_name_mm(pins[n][0], sym) for slot in final[side] for n in slot] or [0])
    import math
    rows_top = math.ceil(longest("top") / pitch) if final["top"] else 0
    rows_bot = math.ceil(longest("bottom") / pitch) if final["bottom"] else 0
    cols_l = math.ceil(longest("left") / pitch) if final["left"] else 0
    cols_r = math.ceil(longest("right") / pitch) if final["right"] else 0
    for side in ("left", "right"):
        if final[side]:
            final[side] = [[]] * rows_top + final[side] + [[]] * rows_bot
    for side in ("top", "bottom"):
        if final[side]:
            final[side] = [[]] * cols_l + final[side] + [[]] * cols_r


def _len(pin):
    return (pin.first("length").nums() or [0])[0]


# ---------------------------------------------------------------- project library


def library_path(project_dir, nickname):
    """Resolve a library nickname through the project's sym-lib-table."""
    table = Path(project_dir) / "sym-lib-table"
    if not table.is_file():
        return None
    for lib in parse(table.read_text(encoding="utf-8")).items[0].children("lib"):
        if lib.first("name").arg(0) == nickname:
            uri = lib.first("uri").arg(0).replace("${KIPRJMOD}", str(project_dir))
            return Path(uri)
    return None


def regroup_symbol(sheet, lib_key, layout, lib_cache=None, allow_shared=False):
    """Regroup a symbol in the sheet's embedded copy (now, in memory) and prepare the
    same change for the project library.

    Returns (commit, other_sheets): call commit() to write the library file, only
    once the sheet itself is being saved. Raises if the symbol's library is not a
    project library (e.g. Device:, power:), since the change would be lost on the
    next "update symbols from library".

    Pass the same `lib_cache` dict for every symbol in one run, so several symbols
    from one library file are edited in one tree (otherwise each commit would
    overwrite the previous one's change).
    """
    emb = sheet._lib_node(lib_key)
    if emb is None:
        raise KeyError(f"{lib_key} not embedded in {sheet.path.name}")
    nickname, _, name = lib_key.partition(":")
    lib_file = library_path(sheet.path.parent, nickname)
    if lib_file is None or not lib_file.is_file():
        raise ValueError(f"'{nickname}' is not a project library; refusing to edit only the embedded copy")

    others = [p.name for p in sheet.path.parent.glob("*.kicad_sch")
              if p != sheet.path and f'(lib_id "{lib_key}")' in p.read_text(encoding="utf-8")]
    if others and not allow_shared:
        raise ValueError(f"{lib_key} is also used in {', '.join(others)}: changing its pins would "
                         "detach wires there on the next 'update symbols from library'. Refactor "
                         "those sheets in the same change, then set allow_shared_symbols.")
    cache = lib_cache if lib_cache is not None else {}
    if lib_file not in cache:
        with open(lib_file, encoding="utf-8", newline="") as f:
            text = f.read()
        cache[lib_file] = (text, parse(text))
    text, tree = cache[lib_file]
    lib_sym = next((s for s in tree.items[0].children("symbol") if s.arg(0) == name), None)
    if lib_sym is None:
        raise KeyError(f"{name} not found in {lib_file}")

    regroup(emb, layout)
    regroup(lib_sym, layout)

    def commit():
        out = dump(tree)
        if "\r\n" in text:
            out = re.sub(r"(?<!\r)\n", "\r\n", out)
        with open(lib_file, "w", encoding="utf-8", newline="") as f:
            f.write(out)
        return lib_file

    sheet.reload()
    return commit, others
