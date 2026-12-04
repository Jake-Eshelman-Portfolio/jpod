"""Write-side operations on a Sheet (sch_model.Sheet). Each op edits the parsed
tree in place; call sheet.reload() (or Sheet(path) after save) to refresh the model.

All coordinates are mm in schematic space. Nothing here checks connectivity:
that's the netlist diff's job.
"""
import math
import uuid

from sch_model import GRID_MM, lib_to_sch, pt
from sexpr import Atom, Node, atom, node, q

# ---------------------------------------------------------------- basics


def new_uuid():
    return node("uuid", Atom(q(str(uuid.uuid4()))))


def snap(v, grid=GRID_MM):
    return round(round(v / grid) * grid, 4)


def snap_pt(p, grid=GRID_MM):
    return (snap(p[0], grid), snap(p[1], grid))


def _coord_nodes(n):
    """Every (at x y ...) and (xy x y) inside n (including n)."""
    return [c for c in n.walk() if c.head in ("at", "xy") and len(c.nums()) >= 2]


def translate(n, dx, dy):
    """Move every coordinate inside a node (symbol + its fields, label, wire, junction...)."""
    for c in _coord_nodes(n):
        x, y = c.nums()[:2]
        c.set_nums([round(x + dx, 4), round(y + dy, 4)])


def _top_depth():
    return 1   # children of (kicad_sch ...) are indented with one tab


def _insert(sheet, n):
    """Append a new top-level item, before (sheet_instances)/(embedded_fonts) if present."""
    from sexpr import _reindent
    root = sheet.root
    _reindent(n, _top_depth())
    tail = [i for i, c in enumerate(root.items)
            if isinstance(c, Node) and c.head in ("sheet_instances", "embedded_fonts")]
    if tail:
        root.items.insert(tail[0], n)
    else:
        root.items.append(n)
    return n


# ---------------------------------------------------------------- parts


def place_part(sheet, ref, x=None, y=None, rot=None, mirror=None):
    """Move/rotate/mirror a part. Fields (reference/value text) move with it.

    rot is in degrees (0/90/180/270). mirror: '', 'x' or 'y'.
    """
    p = sheet.part(ref)
    n = p.node
    at = n.first("at")
    ox, oy = p.x, p.y
    nx = ox if x is None else x
    ny = oy if y is None else y
    new_rot = p.rot if rot is None else rot % 360

    # fields keep their offset from the part origin, rotated with the part
    d_rot = math.radians(new_rot - p.rot)
    c, s = round(math.cos(d_rot)), round(math.sin(d_rot))
    for prop in n.children("property"):
        pa = prop.first("at")
        if pa is None:
            continue
        fx, fy = pa.nums()[:2]
        rx, ry = fx - ox, fy - oy
        rx, ry = rx * c + ry * s, -rx * s + ry * c
        pa.set_nums([round(nx + rx, 4), round(ny + ry, 4)])

    at.set_nums([nx, ny, new_rot])
    if mirror is not None:
        m = n.first("mirror")
        if mirror and m:
            m.atoms()[0].raw = mirror
        elif mirror and not m:
            n.items.insert(n.items.index(at) + 1, _fmt_child(node("mirror", Atom(mirror)), at))
        elif not mirror and m:
            n.remove(m)
        p.mirror = mirror
    p.x, p.y, p.rot = nx, ny, new_rot


def move_part(sheet, ref, dx, dy):
    p = sheet.part(ref)
    place_part(sheet, ref, p.x + dx, p.y + dy)


def _fmt_child(child, sibling):
    child.pre = sibling.pre
    for a in child.items[1:]:
        a.pre = " "
    return child


def pin_at(sheet, ref, number):
    """Schematic position of a part's pin."""
    p = sheet.part(ref)
    for pp in sheet.pins(p):
        if pp.pin.number == str(number):
            return pp.at
    raise KeyError(f"{ref}.{number}")


# ---------------------------------------------------------------- wires / junctions


def stroke(color=None, width=0):
    items = [node("width", width), node("type", Atom("default"))]
    if color:
        r, g, b = hex_rgb(color)
        items.append(node("color", r, g, b, 1))
    return node("stroke", *items)


def hex_rgb(color):
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def add_wire(sheet, a, b, color=None, kind="wire"):
    """Add a straight wire (or bus) segment from a to b."""
    n = node(kind, node("pts", node("xy", *a), node("xy", *b)), stroke(color), new_uuid())
    return _insert(sheet, n)


def add_polyline_wire(sheet, points, color=None, kind="wire"):
    """Add consecutive segments through points (one wire item per segment, like KiCad)."""
    return [add_wire(sheet, points[i], points[i + 1], color, kind)
            for i in range(len(points) - 1) if points[i] != points[i + 1]]


def add_junction(sheet, p):
    n = node("junction", node("at", *p), node("diameter", 0), node("color", 0, 0, 0, 0), new_uuid())
    return _insert(sheet, n)


def delete_items(sheet, heads=("wire", "junction")):
    """Remove every top-level item of the given kinds (rip-up). Returns how many."""
    root = sheet.root
    keep = [c for c in root.items if not (isinstance(c, Node) and c.head in heads)]
    removed = len(root.items) - len(keep)
    root.items[:] = keep
    return removed


def set_wire_color(wire_node, color):
    """Set (or clear, with color=None) the stroke color of a wire/bus node."""
    st = wire_node.first("stroke")
    old = st.first("color")
    if old is not None:
        st.remove(old)
    if color:
        r, g, b = hex_rgb(color)
        c = node("color", r, g, b, 1)
        width = st.first("width")
        c.pre = width.pre
        c.items[1].pre = " "
        for a in c.items[2:]:
            a.pre = " "
        st.items.append(c)


# ---------------------------------------------------------------- labels / markers


def move_item(n, x, y):
    """Move a label / no_connect / junction / power symbol so its anchor is at (x, y)."""
    at = n.first("at")
    ox, oy = at.nums()[:2]
    translate(n, x - ox, y - oy)


def snap_parts(sheet, grid=GRID_MM):
    """Snap every part's origin to the grid (pins then land on grid for normal symbols).

    This disconnects anything wired to the old pin positions, so use it in the
    rip-up flow (snap, then reroute), not on a finished sheet. Returns parts moved.
    """
    moved = 0
    for p in sheet.parts:
        sx, sy = snap_pt((p.x, p.y), grid)
        if (sx, sy) != (p.x, p.y):
            place_part(sheet, p.ref, sx, sy)
            moved += 1
    return moved
