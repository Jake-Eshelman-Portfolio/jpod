#!/usr/bin/env python3
"""Apply a style + layout plan to one sheet: place parts, regroup symbol pins,
rip up the sheet's wires, reroute every net, color wires, add junctions.

    python apply_plan.py PLAN.json [--style STYLE.json] [--out OUT.kicad_sch] [--dry-run]

Before saving it rebuilds the sheet's connectivity and refuses to write if any
pin, label or power symbol ended up on a different net (use --force to save
anyway for inspection). The sheet path in the plan is relative to the plan file
or to hardware/KiCAD/jpod-v1.0/.

Plan (layout_plan.json):
{
  "sheet": "input.kicad_sch",
  "snap": true,                                   # snap parts to the 1.27 mm grid (default true)
  "parts": {
    "U1":  {"at": [101.6, 76.2], "rot": 0, "mirror": ""},
    "R12": {"near": "U1.38", "dist": 7.62}         # put R12 beside that pin, outward
  },
  "labels": {"BTN_UP": {"at": [90.17, 60.96]}},    # move free-standing labels by name
  "pin_sides": {"U1": {"left": ["12", "13"], "right": [["1","33"], null, "2"]}},
  "net_order": ["GND"],                           # optional: route these nets first
  "orient_power": true                            # power symbols on a pin face away from it (default)
}
Style (style.json):
{"colors": {"spi": "#2040ff"}, "classes": {"spi": ["SPI_.*", "MOSI", "MISO"]}}
"""
import argparse
import json
import re
import sys
from pathlib import Path

import edit_ops as ops
import symbol_pins as sp
from layout_checks import check, summary
from router import Router, Terminal, cell, pin_outward
from sch_model import Sheet, partition

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent / "KiCAD" / "jpod-v1.0"


# ------------------------------------------------------------------ net membership
def net_members(sheet):
    """Wired islands of a sheet as stable member lists (pin keys incl. power symbols,
    label uuids), so they can be found again after parts move and wires are removed.

    An island is what is physically wired together. Islands of the same net joined
    only by a shared label/power name (two +3V3 symbols) stay separate: they need
    no wire between them, and keeping them apart preserves the original structure."""
    pins_at = {}
    for pp in sheet.pins():
        pins_at.setdefault(pp.at, []).append(("pin", pp.key))
    nets = []
    for g in sheet.connectivity(merge_labels=False):
        members = [m for p in g["points"] for m in pins_at.get(p, [])]
        for l in sheet.labels:
            if l.at in g["label_points"]:
                members.append(("label", _uuid(l.node)))
        names = g["globals"] | g["power"] | g["labels"]
        nets.append({"name": sorted(names)[0] if names else None,
                     "members": sorted(set(members)), "names": names})
    return [n for n in nets if n["members"]]


def _uuid(n):
    u = n.first("uuid")
    return u.arg(0) if u is not None else str(id(n))


# ------------------------------------------------------------------ plan steps
def attached(sheet):
    """Labels / no-connects sitting exactly on a pin: they follow that pin."""
    pin_at = {pp.at: pp.key for pp in sheet.pins() if not pp.part.is_power}
    out = []
    for l in sheet.labels:
        if l.at in pin_at:
            out.append((l.node, pin_at[l.at]))
    for n in sheet.root.children("no_connect"):
        p = tuple(round(v, 4) for v in n.first("at").nums()[:2])
        if p in pin_at:
            out.append((n, pin_at[p]))
    # power symbols whose pin sits on a part pin follow it too
    for pp in sheet.pins():
        if pp.part.is_power and pp.at in pin_at:
            out.append((pp.part.node, pin_at[pp.at]))
    return out


def satellites(sheet, members, follow, plan):
    """Power symbols and labels wired (not directly attached) to exactly one real pin.
    Returns [(kind, node, host_pin_key, stub_length_mm)]."""
    attached_nodes = {id(n) for n, _ in follow}
    placed = set((plan.get("parts") or {}).keys())
    placed_labels = set((plan.get("labels") or {}).keys())
    pins = {pp.key: pp for pp in sheet.pins()}
    labels = {_uuid(l.node): l for l in sheet.labels}
    out = []
    for n in members:
        real = [k for kind, k in n["members"] if kind == "pin" and not pins[k].part.is_power]
        if len(real) != 1:
            continue
        host = pins[real[0]]
        for kind, k in n["members"]:
            if kind == "pin" and pins[k].part.is_power:
                part = pins[k].part
                if id(part.node) in attached_nodes or part.ref in placed:
                    continue
                d = abs(pins[k].at[0] - host.at[0]) + abs(pins[k].at[1] - host.at[1])
                out.append(("power", part.node, host.key, _stub(d)))
            elif kind == "label":
                l = labels[k]
                if id(l.node) in attached_nodes or l.name in placed_labels:
                    continue
                d = abs(l.at[0] - host.at[0]) + abs(l.at[1] - host.at[1])
                out.append(("label", l.node, host.key, _stub(d)))
    return out


def _stub(d):
    """Stub length: keep the original, clamped to 2.54..7.62 mm, on the grid."""
    return round(min(max(d, 2.54), 7.62) / 1.27) * 1.27


def find_pin(sheet, key):
    ref, _, num = key.rpartition(".")
    return ops.pin_at(sheet, ref, num)


def apply(plan, style, sheet_path, out_path=None, dry_run=False, force=False):
    sheet = Sheet(sheet_path)
    before = partition(sheet)
    members = net_members(sheet)
    follow = attached(sheet)
    pins_before = {pp.key: pp.at for pp in sheet.pins()}
    sats = satellites(sheet, members, follow, plan)
    follow_offsets = []
    for node, key in follow:
        at = node.first("at").nums()[:2]
        pin = find_pin(sheet, key)
        follow_offsets.append((node, key, (at[0] - pin[0], at[1] - pin[1])))

    # 1. pin regrouping (embedded now; project library written only if we save)
    lib_commits = []
    for ref, layout in (plan.get("pin_sides") or {}).items():
        part = sheet.part(ref)
        commit, others = sp.regroup_symbol(sheet, part.lib_key, layout)
        lib_commits.append(commit)
        if others:
            print(f"note: {part.lib_key} is also used in {', '.join(others)}; "
                  "update those sheets from library in KiCad")

    # 2. placement
    for ref, spec in (plan.get("parts") or {}).items():
        if "at" in spec:
            ops.place_part(sheet, ref, spec["at"][0], spec["at"][1], spec.get("rot"), spec.get("mirror"))
        elif "near" in spec:
            _place_near(sheet, ref, spec)
        elif "rot" in spec or "mirror" in spec:
            ops.place_part(sheet, ref, rot=spec.get("rot"), mirror=spec.get("mirror"))
    if plan.get("snap", True):
        ops.snap_parts(sheet)
    sheet.reload()

    # 3. attached items follow their pins; free labels move per plan, then snap
    host = {pp.key: pp for pp in sheet.pins()}
    for node, key, (dx, dy) in follow_offsets:
        p = find_pin(sheet, key)
        if node.head == "symbol":
            ref = next(pp.part.ref for pp in sheet.pins() if pp.part.node is node)
            if plan.get("orient_power", True):
                _face_outward(sheet, ref, pin_outward(host[key]))
            part = sheet.part(ref)
            pin0 = sheet.pins(part)[0].at
            ops.place_part(sheet, ref, part.x + (p[0] - pin0[0]), part.y + (p[1] - pin0[1]))
        else:
            ops.move_item(node, p[0] + dx, p[1] + dy)
    # wired satellites (power symbol / label on a short wire to one pin) follow a
    # pin that moved, placed straight out from it
    host = {pp.key: pp for pp in sheet.pins()}
    for kind, node, key, dist in sats:
        if host[key].at == pins_before[key]:
            continue
        facing = pin_outward(host[key]) or "E"
        dx, dy = {"E": (1, 0), "W": (-1, 0), "S": (0, 1), "N": (0, -1)}[facing]
        tx, ty = host[key].at[0] + dx * dist, host[key].at[1] + dy * dist
        if kind == "power":
            ref = node.prop("Reference")
            if plan.get("orient_power", True):
                _face_outward(sheet, ref, facing)
            pin0 = sheet.pins(sheet.part(ref))[0].at
            part = sheet.part(ref)
            ops.place_part(sheet, ref, part.x + tx - pin0[0], part.y + ty - pin0[1])
        else:
            ops.move_item(node, tx, ty)
    sheet.reload()
    for name, spec in (plan.get("labels") or {}).items():
        for l in sheet.labels:
            if l.name == name and "at" in spec:
                ops.move_item(l.node, *spec["at"])
    for l in sheet.labels:
        x, y = l.node.first("at").nums()[:2]
        ops.move_item(l.node, *ops.snap_pt((x, y)))
    sheet.reload()

    # 4. rip up and reroute
    ops.delete_items(sheet, ("wire", "junction"))
    sheet.reload()
    router = Router(sheet)
    pins = {pp.key: pp for pp in sheet.pins()}
    labels = {_uuid(l.node): l for l in sheet.labels}
    nets = []
    for n in members:
        terms = []
        for kind, key in n["members"]:
            if kind == "pin" and key in pins:
                terms.append(Terminal(pins[key].at, pin_outward(pins[key])))
            elif kind == "label" and key in labels:
                terms.append(Terminal(labels[key].at, None))
        nets.append((f"{n['name'] or n['members'][0][1]}#{len(nets)}", terms, n["names"]))
    for name, terms, _ in nets:
        router.claim_terminals(name, terms)
    order = plan.get("net_order") or []
    nets.sort(key=lambda t: (t[0] not in order, _spread(t[1])))
    for name, terms, _ in nets:
        router.route_net(name, terms)
    colors = color_map(style, nets)
    router.emit(sheet, colors)

    after = partition(sheet)
    ok = after == before
    report = {"unrouted": router.failures, "connectivity_ok": ok,
              "changed_nets": [sorted(g) for g in before ^ after][:20]}
    if (ok or force) and not dry_run:
        sheet.save(out_path)
        for commit in lib_commits:
            print(f"library updated: {commit()}")
    return report, sheet


CCW = ["N", "W", "S", "E"]   # rotating a part +90 deg turns N->W->S->E


def _face_outward(sheet, ref, outward):
    """Rotate a power symbol sitting on a pin so its body points the way the pin
    points (away from the IC). Keeps dense pin rows from colliding."""
    if outward is None:
        return
    part = sheet.part(ref)
    ops.place_part(sheet, ref, rot=0, mirror="")
    sheet.reload()
    pp = sheet.pins(sheet.part(ref))[0]
    pin_dir = pin_outward(pp)             # away from the power symbol's body
    if pin_dir is None:
        return
    body = CCW[(CCW.index(pin_dir) + 2) % 4]
    k = (CCW.index(outward) - CCW.index(body)) % 4
    ops.place_part(sheet, ref, rot=90 * k)
    sheet.reload()


def _place_near(sheet, ref, spec):
    target_ref, _, num = spec["near"].rpartition(".")
    tp = sheet.pins(sheet.part(target_ref))
    pp = next(p for p in tp if p.pin.number == num)
    d = pin_outward(pp) or "E"
    dist = spec.get("dist", 7.62)
    dx, dy = {"E": (dist, 0), "W": (-dist, 0), "S": (0, dist), "N": (0, -dist)}[d]
    rot = spec.get("rot", 90 if d in ("E", "W") else 0)
    ops.place_part(sheet, ref, pp.at[0] + dx, pp.at[1] + dy, rot)


def _spread(terms):
    if not terms:
        return 0
    xs = [t.point[0] for t in terms]
    ys = [t.point[1] for t in terms]
    return (max(xs) - min(xs)) + (max(ys) - min(ys))


def color_map(style, nets):
    """Net name -> color from style classes (regexes matched against any of the net's names)."""
    if not style:
        return {}
    colors, classes = style.get("colors", {}), style.get("classes", {})
    out = {}
    for name, _, names in nets:
        for cls, patterns in classes.items():
            if colors.get(cls) and any(re.fullmatch(p, n) for p in patterns for n in (names or {name})):
                out[name] = colors[cls]
                break
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plan", type=Path)
    ap.add_argument("--style", type=Path)
    ap.add_argument("--out", type=Path, help="write here instead of editing the sheet in place")
    ap.add_argument("--dry-run", action="store_true", help="run everything, write nothing")
    ap.add_argument("--force", action="store_true", help="save even if connectivity changed")
    a = ap.parse_args()

    plan = json.loads(a.plan.read_text(encoding="utf-8"))
    style = json.loads(a.style.read_text(encoding="utf-8")) if a.style else {}
    sheet_path = Path(plan["sheet"])
    if not sheet_path.is_absolute():
        cand = [a.plan.parent / sheet_path, PROJECT / sheet_path]
        sheet_path = next((c for c in cand if c.is_file()), cand[-1])

    report, sheet = apply(plan, style, sheet_path, a.out, a.dry_run, a.force)
    print(f"sheet: {sheet_path}")
    print(f"unrouted terminals: {len(report['unrouted'])}")
    for net, p in report["unrouted"][:20]:
        print(f"    {net} at {p}")
    if report["connectivity_ok"]:
        print("connectivity: unchanged" + (" (dry run, not saved)" if a.dry_run else " -> saved"))
    else:
        print("connectivity: CHANGED" + (" -> saved anyway (--force)" if a.force else " -> NOT saved"))
        for g in report["changed_nets"]:
            print(f"    {g}")
    print("\nlayout:\n" + summary(check(sheet)))
    sys.exit(0 if report["connectivity_ok"] and not report["unrouted"] else 1)


if __name__ == "__main__":
    main()
