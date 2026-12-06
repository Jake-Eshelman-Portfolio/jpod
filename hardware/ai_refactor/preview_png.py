#!/usr/bin/env python3
"""Rough PNG preview of one sheet's geometry (parts, pins, wires, labels) using
matplotlib. A fallback for reviewing layout when kicad-cli isn't available;
render.py (real KiCad PDF) is the reference.

    python preview_png.py SHEET.kicad_sch OUT.png
"""
import math
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from sch_model import Sheet, lib_to_sch  # noqa: E402


def draw(sheet, out):
    fig, ax = plt.subplots(figsize=(14, 10), dpi=110)
    draw_ax(sheet, ax)
    fig.tight_layout()
    fig.savefig(out)


def draw_ax(sheet, ax, page=True, title=None):
    """Draw one sheet onto a matplotlib axis."""
    for part in sheet.parts:
        sym = sheet._lib_node(part.lib_key)
        if sym is None:
            continue
        for g in sym.walk():
            if g.head == "rectangle":
                a = lib_to_sch(*g.first("start").nums()[:2], part)
                b = lib_to_sch(*g.first("end").nums()[:2], part)
                ax.add_patch(plt.Rectangle((min(a[0], b[0]), min(a[1], b[1])), abs(a[0] - b[0]), abs(a[1] - b[1]),
                                           fill=False, lw=1.2, color="#800000"))
            elif g.head == "polyline" and g.first("pts") is not None:
                pts = [lib_to_sch(*xy.nums()[:2], part) for xy in g.first("pts").children("xy")]
                ax.plot([p[0] for p in pts], [p[1] for p in pts], color="#800000", lw=1)
            elif g.head == "circle":
                c = lib_to_sch(*g.first("center").nums()[:2], part)
                ax.add_patch(plt.Circle(c, (g.first("radius").nums() or [0.5])[0], fill=False, color="#800000", lw=1))
        for pp in sheet.pins(part):
            a = math.radians(pp.pin.angle)
            body = lib_to_sch(pp.pin.x + math.cos(a) * pp.pin.length, pp.pin.y + math.sin(a) * pp.pin.length, part)
            ax.plot([pp.at[0], body[0]], [pp.at[1], body[1]], color="#800000", lw=0.8)
        for prop in part.node.children("property"):
            name = prop.arg(0)
            if name not in ("Reference", "Value") or prop.first("at") is None:
                continue
            hide = prop.first("hide")
            if hide is not None and hide.arg(0) != "no":
                continue
            if part.is_power and name == "Reference":
                continue
            at = prop.first("at").nums()
            ax.text(at[0], at[1], prop.arg(1), fontsize=6, ha="center", va="center", color="#006060",
                    rotation=((at[2] if len(at) > 2 else 0) + part.rot) % 180)   # KiCad: field angle is symbol-relative
    for sh in sheet.root.children("sheet"):            # hierarchical sheet boxes + their pins
        (x, y), (w_, h_) = sh.first("at").nums()[:2], sh.first("size").nums()[:2]
        ax.add_patch(plt.Rectangle((x, y), w_, h_, fill=False, lw=1.2, color="#804000"))
        ax.text(x, y - 1.5, sh.prop("Sheetname") or "", fontsize=8, color="#804000")
        for pin in sh.children("pin"):
            px, py, pa = (pin.first("at").nums() + [0])[:3]
            ax.plot([px], [py], marker="s", ms=3, color="#804000")
            off = {0: (-1, 0), 180: (1, 0), 90: (0, 1), 270: (0, -1)}.get(int(pa) % 360, (0, 0))
            ax.text(px + off[0] * 1.2, py + off[1] * 1.2, pin.arg(0), fontsize=5, color="#804000",
                    rotation=90 if int(pa) % 180 == 90 else 0,
                    ha="center" if off[0] == 0 else ("right" if off[0] < 0 else "left"),
                    va="top" if off[1] > 0 else ("bottom" if off[1] < 0 else "center"))
    for w in sheet.wires:
        st = w.node.first("stroke")
        c = st.first("color") if st is not None else None
        rgb = tuple(v / 255 for v in c.nums()[:3]) if c is not None and c.nums()[3] > 0 else (0, 0.5, 0)
        ax.plot([w.a[0], w.b[0]], [w.a[1], w.b[1]], color=rgb, lw=1.6)
    for j in sheet.junctions:
        ax.add_patch(plt.Circle(j, 0.45, color="#006000"))
    for l in sheet.labels:
        ax.text(l.at[0] + 0.3, l.at[1] - 0.3, l.name, fontsize=7, color="#000080")
    for p in sheet.no_connects:
        ax.plot([p[0] - .6, p[0] + .6], [p[1] - .6, p[1] + .6], color="b", lw=1)
        ax.plot([p[0] - .6, p[0] + .6], [p[1] + .6, p[1] - .6], color="b", lw=1)
    paper = sheet.root.first("paper") if page else None
    size = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420)}.get(paper.arg(0) if paper else "", None)
    if size:
        ax.add_patch(plt.Rectangle((0, 0), *size, fill=False, color="#999999", lw=0.8, ls="--"))
    ax.set_aspect("equal")
    ax.invert_yaxis()
    ax.autoscale_view()
    ax.margins(0.05)
    ax.grid(True, lw=0.2, alpha=0.4)
    if title:
        ax.set_title(title, fontsize=10)


if __name__ == "__main__":
    draw(Sheet(sys.argv[1]), sys.argv[2])
