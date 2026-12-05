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
    "R12": {"near": "U1.38", "dist": 7.62},        # put R12 beside that pin, outward
    "J4":  {"align": ["J4.3", "U3.30"], "dist": 25.4, "mirror": "y"},   # J4.3 straight out from U3.30
    "R15": {"align": ["R15.1", "U3.9"], "dist": 10.16, "offset": [0, -7.62], "rot": 180}  # pull-up tapping the line
  },
  "wire_local_labels": true,                      # same-name local labels on this sheet -> one wire, one label (default)
  "join": [{"net": "+3V3", "pins": ["C9.2", "C14.2"], "keep": "#PWR045"}],  # wire same-net islands together, one power symbol
  "labels": {"BTN_UP": {"at": [90.17, 60.96]}},    # move free-standing labels by name
  "pin_sides": {"U1": {"left": ["12", "13"], "right": [["1","33"], null, "2"]}},
  "texts": [{"match": "These are for", "at": [90.17, 30.48]}],   # move text notes by content
  "fields": {"U3": {"Reference": [180.34, 113.03], "Value": [180.34, 115.57]},   # [x, y, seen angle]
             "R14": {"Reference": {"at": [95.25, 80.01], "size": 1.0, "justify": "left"}}},
  "keepout": [[50, 70, 63.5, 135]],              # optional: rectangles (mm) the router avoids
  "net_order": ["GND"],                           # optional: route these nets first
  "orient_power": true,                           # power symbols on a pin face away from it (default)
  "stub_mm": 5.08                                 # optional: same stub length for every moved satellite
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


def merge_local_labels(sheet, members):
    """Join islands that are connected only through a same-named local label, so
    they get drawn as one wired net. One label is kept (net name unchanged); the
    other copies are returned for deletion. Global labels are left alone."""
    labels = {_uuid(l.node): l for l in sheet.labels}
    by_name = {}
    for i, n in enumerate(members):
        for kind, key in n["members"]:
            if kind == "label" and key in labels and labels[key].kind == "label":
                by_name.setdefault(labels[key].name, set()).add(i)
    drop, merged, used = [], [], set()
    for name, idxs in by_name.items():
        if len(idxs) < 2:
            continue
        idxs = sorted(idxs)
        joined = {"name": name, "members": [], "names": set()}
        keep = None
        for i in idxs:
            used.add(i)
            joined["names"] |= members[i]["names"]
            for kind, key in members[i]["members"]:
                if kind == "label" and key in labels and labels[key].kind == "label" and labels[key].name == name:
                    if keep is None:
                        keep = key
                    elif key != keep:
                        drop.append(labels[key].node)
                        continue
                joined["members"].append((kind, key))
        merged.append(joined)
    rest = [n for i, n in enumerate(members) if i not in used]
    return rest + merged, drop


def join_islands(sheet, members, joins):
    """Wire separate islands of the same net together, e.g. a row of decoupling caps
    on one +3V3 rail. joins: [{"net": "+3V3", "pins": ["C9.2", "C14.2"], "keep": "#PWR045"}].
    Power symbols of that net in the joined island are reduced to one ("keep", or
    the first); the rest are returned for deletion. Connectivity is unchanged: all
    joined islands are already on the same net."""
    pins = {pp.key: pp for pp in sheet.pins()}
    drop = []
    for j in joins or []:
        want = set(j["pins"])
        idxs = [i for i, n in enumerate(members) if any(k in want for _, k in n["members"])]
        if len(idxs) < 1:
            continue
        joined = {"name": j["net"], "members": [], "names": set()}
        power_refs = []
        for i in idxs:
            joined["names"] |= members[i]["names"]
            for kind, key in members[i]["members"]:
                if kind == "pin" and pins[key].part.is_power and pins[key].part.value == j["net"]:
                    power_refs.append(key.rpartition(".")[0])
                    continue
                joined["members"].append((kind, key))
        keep = j.get("keep") or (power_refs[0] if power_refs else None)
        if keep:
            joined["members"].append(("pin", f"{keep}.1"))
        for ref in power_refs:
            if ref != keep:
                drop.append(pins[f"{ref}.1"].part.node)
        members = [n for i, n in enumerate(members) if i not in idxs] + [joined]
    return members, drop


def face_label(node, facing):
    """Turn a label so its text runs away from the pin it hangs off
    (facing = direction from the pin toward the label)."""
    angle = {"E": 0, "N": 90, "W": 180, "S": 270}[facing]
    just = "left" if facing in ("E", "N") else "right"
    at = node.first("at")
    nums = at.nums()
    if len(nums) >= 3:
        at.set_nums([angle], start=2)
    for n in [node] + node.children("property"):
        eff = n.first("effects")
        j = eff.first("justify") if eff is not None else None
        if j is not None:
            j.atoms()[0].raw = just


def set_field(part_node, name, x, y, angle=0, size=None, justify=None):
    """Place a symbol field (Reference/Value) at x, y.

    `angle` is the angle you want to SEE (0 = horizontal, 90 = vertical). KiCad
    stores field angles relative to the symbol's rotation, so the stored value is
    (angle - symbol rotation) mod 180. `size` sets the font (mm); `justify` is the
    side you want to SEE text start from ('left' = text runs right of x, y) or None
    for centred. KiCad keeps text readable by flipping justification when the
    symbol's rotation turns it upside down, so that is compensated here too."""
    at = part_node.first("at").nums()
    rot = at[2] if len(at) > 2 else 0
    stored = (angle - rot) % 180
    if justify and (stored + rot) % 360 >= 180:
        justify = {"left": "right", "right": "left"}.get(justify, justify)
    for prop in part_node.children("property"):
        if prop.arg(0) != name or prop.first("at") is None:
            continue
        prop.first("at").set_nums([x, y, stored])
        eff = prop.first("effects")
        if eff is None:
            continue
        j = eff.first("justify")
        if j is not None:
            eff.remove(j)
        if justify:
            from sexpr import Atom, node as mk
            jn = mk("justify", Atom(justify))
            font = eff.first("font")
            jn.pre = font.pre if font is not None else " "
            jn.items[1].pre = " "
            eff.items.append(jn)
            if "\n" in (font.pre if font is not None else ""):
                eff.post = eff.post or font.pre[:-1]
        if size and eff.first("font") is not None and eff.first("font").first("size") is not None:
            eff.first("font").first("size").set_nums([size, size])


def standard_power_field(sheet, ref):
    """Put a power symbol's value text (GND, +3V3...) where KiCad puts it by default:
    beyond the symbol body, centred, horizontal."""
    part = sheet.part(ref)
    pp = sheet.pins(part)[0]
    pin_dir = pin_outward(pp)
    if pin_dir is None:
        return
    body = CCW[(CCW.index(pin_dir) + 2) % 4]
    bb = sheet.body_bbox(part)
    gap = 1.27
    x = {"E": bb[2] + gap + 2.54, "W": bb[0] - gap - 2.54}.get(body, (bb[0] + bb[2]) / 2)
    y = {"S": bb[3] + gap + 1.27, "N": bb[1] - gap}.get(body, (bb[1] + bb[3]) / 2)
    set_field(part.node, "Value", round(x, 4), round(y, 4), 0)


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
    drop_labels = []
    if plan.get("wire_local_labels", True):
        members, drop_labels = merge_local_labels(sheet, members)
    members, drop_power = join_islands(sheet, members, plan.get("join"))
    placed_refs = set((plan.get("parts") or {}).keys())
    follow = [(n, k) for n, k in attached(sheet)
              if not (n.head == "symbol" and n.prop("Reference") in placed_refs)]   # plan wins
    pins_before = {pp.key: pp.at for pp in sheet.pins()}
    sats = satellites(sheet, members, follow, plan)
    if plan.get("stub_mm"):
        sats = [(k, n, key, plan["stub_mm"]) for k, n, key, _ in sats]
    follow_offsets = []
    for node, key in follow:
        at = node.first("at").nums()[:2]
        pin = find_pin(sheet, key)
        follow_offsets.append((node, key, (at[0] - pin[0], at[1] - pin[1])))

    # 1. pin regrouping (embedded now; project library written only if we save)
    lib_commits, lib_cache = [], {}
    for ref, layout in (plan.get("pin_sides") or {}).items():
        part = sheet.part(ref)
        commit, others = sp.regroup_symbol(sheet, part.lib_key, layout, lib_cache,
                                           allow_shared=plan.get("allow_shared_symbols", False))
        if not lib_commits:          # one shared tree per library file: write it once
            lib_commits.append(commit)
        if others:
            print(f"note: {part.lib_key} is also used in {', '.join(others)}; "
                  "update those sheets from library in KiCad")

    # 2. placement
    for ref, spec in (plan.get("parts") or {}).items():
        if "align" in spec:
            _place_aligned(sheet, ref, spec)
        elif "at" in spec:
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
            face_label(node, facing)
    sheet.reload()
    if plan.get("standard_power_text", True):      # every power symbol: text beyond the body, horizontal
        for p in list(sheet.parts):
            if p.is_power and sheet.pins(p):
                standard_power_field(sheet, p.ref)
    for ref, fields in (plan.get("fields") or {}).items():   # {"U3": {"Reference": [x, y, angle]}}
        for name, pos in fields.items():
            if isinstance(pos, dict):       # {"at": [x, y], "angle": 0, "size": 1.0, "justify": "left"}
                set_field(sheet.part(ref).node, name, pos["at"][0], pos["at"][1], pos.get("angle", 0),
                          pos.get("size"), pos.get("justify"))
            else:
                set_field(sheet.part(ref).node, name, pos[0], pos[1], pos[2] if len(pos) > 2 else 0)
    for t in plan.get("texts") or []:          # move free text notes: {"match": "...", "at": [x, y]}
        for n in sheet.root.children("text"):
            if t["match"] in (n.arg(0) or ""):
                ops.move_item(n, *t["at"])
    for name, spec in (plan.get("labels") or {}).items():
        for l in sheet.labels:
            if l.name == name and "at" in spec:
                ops.move_item(l.node, *spec["at"])
    for l in sheet.labels:
        x, y = l.node.first("at").nums()[:2]
        ops.move_item(l.node, *ops.snap_pt((x, y)))
    sheet.reload()

    # 4. rip up and reroute (duplicate local labels go; their islands are wired now)
    for node in drop_labels + drop_power:
        if node in sheet.root.items:
            sheet.root.remove(node)
    ops.delete_items(sheet, ("wire", "junction"))
    sheet.reload()
    router = Router(sheet)
    for x1, y1, x2, y2 in plan.get("keepout") or []:     # areas wires must not enter, e.g. behind a connector
        router._fill((x1, y1), (x2, y2))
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
    standard_power_field(sheet, ref)


def _place_aligned(sheet, ref, spec):
    """{"align": ["J4.3", "U3.30"], "dist": 25.4, "rot": 0, "mirror": "y"}:
    orient the part, then put its pin straight out from the target pin at `dist`,
    so the wire between them is one straight line. An optional "offset" [dx, dy]
    shifts it afterwards (e.g. to tap a resistor onto a line)."""
    ops.place_part(sheet, ref, rot=spec.get("rot"), mirror=spec.get("mirror"))
    sheet.reload()
    my_pin, target = spec["align"]
    t_ref, _, t_num = target.rpartition(".")
    tp = next(p for p in sheet.pins(sheet.part(t_ref)) if p.pin.number == t_num)
    d = pin_outward(tp) or "E"
    dist = spec.get("dist", 12.7)
    ux, uy = {"E": (1, 0), "W": (-1, 0), "S": (0, 1), "N": (0, -1)}[d]
    ox, oy = spec.get("offset", [0, 0])
    goal = (tp.at[0] + ux * dist + ox, tp.at[1] + uy * dist + oy)
    m_num = my_pin.rpartition(".")[2]
    part = sheet.part(ref)
    mp = next(p for p in sheet.pins(part) if p.pin.number == m_num)
    ops.place_part(sheet, ref, part.x + goal[0] - mp.at[0], part.y + goal[1] - mp.at[1])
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
