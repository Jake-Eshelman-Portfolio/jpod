"""Orthogonal grid router for one schematic sheet (stdlib only).

Routes each net's terminals with right-angle wires on the 1.27 mm grid:
  * part bodies and pin lines are walls; other nets' pin ends are walls
  * a wire may cross another net's wire at a right angle, but never overlap it,
    turn on it, or end on it (that would connect the nets in KiCad)
  * bends and crossings cost extra, so routes come out straight and tidy
  * wires leave a pin in the direction the pin points
Junction dots are added where 3+ wire ends/pins meet or a wire ends on a wire.

Usage (normally via apply_plan.py):
    r = Router(sheet)
    r.route_net(name, [Terminal(point, outward), ...])
    failures = r.failures; r.emit(sheet, colors={name: "#2040ff"})
"""
import heapq
import math
from dataclasses import dataclass

import edit_ops as ops
from sch_model import GRID_MM, lib_to_sch

BEND, CROSS, STEP = 6, 10, 1
DIRS = {"E": (1, 0), "W": (-1, 0), "S": (0, 1), "N": (0, -1)}
AXIS = {"E": "H", "W": "H", "S": "V", "N": "V"}


@dataclass
class Terminal:
    point: tuple          # mm, schematic coords
    outward: str = None   # 'E','W','N','S' direction a wire should leave in, or None


def cell(p):
    return (round(p[0] / GRID_MM), round(p[1] / GRID_MM))


def mm(c):
    return (round(c[0] * GRID_MM, 4), round(c[1] * GRID_MM, 4))


def pin_outward(pp):
    """Direction pointing away from the body at a placed pin's connection end."""
    lp, part = pp.pin, pp.part
    a = math.radians(lp.angle)
    ix, iy = lib_to_sch(lp.x + math.cos(a), lp.y + math.sin(a), part)   # 1 mm toward body
    dx, dy = round(pp.at[0] - ix, 3), round(pp.at[1] - iy, 3)
    if abs(dx) > abs(dy):
        return "E" if dx > 0 else "W"
    if abs(dy) > 0:
        return "S" if dy > 0 else "N"
    return None


class Router:
    def __init__(self, sheet, margin_cells=12):
        self.sheet = sheet
        self.blocked = set()        # walls for everyone
        self.owner = {}             # cell -> net that owns it as a terminal/node
        self.wires = {}             # cell -> {net: set(axes)}
        self.nodes = {}             # cell -> net (wire end / bend / junction: not crossable)
        self.paths = {}             # net -> list of cell paths
        self.failures = []
        self._walls(sheet)
        xs = [c[0] for c in self.blocked] or [0]
        ys = [c[1] for c in self.blocked] or [0]
        for l in sheet.labels:
            c = cell(l.at)
            xs.append(c[0])
            ys.append(c[1])
        self.bounds = (max(min(xs) - margin_cells, 0), max(min(ys) - margin_cells, 0),
                       max(xs) + margin_cells, max(ys) + margin_cells)

    # ------------------------------------------------------------ obstacles
    def _walls(self, sheet):
        for part in sheet.parts:
            sym = sheet._lib_node(part.lib_key)
            if sym is not None:
                for g in sym.walk():
                    self._wall_graphic(g, part)
            for pp in sheet.pins(part):
                end = cell(pp.at)
                a = math.radians(pp.pin.angle)
                steps = int(round(pp.pin.length / GRID_MM))
                for k in range(1, steps + 1):
                    lx = pp.pin.x + math.cos(a) * k * GRID_MM
                    ly = pp.pin.y + math.sin(a) * k * GRID_MM
                    self.blocked.add(cell(lib_to_sch(lx, ly, part)))
                self.blocked.discard(end)
        for p in sheet.no_connects:
            self.blocked.add(cell(p))

    def _wall_graphic(self, g, part):
        """Rasterize one symbol graphic into wall cells: rectangles are filled,
        polylines follow their segments, circles/arcs use their bounding box."""
        def sch(n):
            return lib_to_sch(*n.nums()[:2], part)
        if g.head == "rectangle":
            self._fill(sch(g.first("start")), sch(g.first("end")))
        elif g.head in ("polyline", "bezier"):
            pts = [sch(xy) for xy in g.first("pts").children("xy")] if g.first("pts") else []
            for a, b in zip(pts, pts[1:]):
                self._line(a, b)
            if len(pts) == 1:
                self.blocked.add(cell(pts[0]))
        elif g.head == "circle":
            c = g.first("center").nums()[:2]
            r = (g.first("radius").nums() or [0])[0]
            self._fill(lib_to_sch(c[0] - r, c[1] - r, part), lib_to_sch(c[0] + r, c[1] + r, part))
        elif g.head == "arc":
            pts = [sch(g.first(k)) for k in ("start", "mid", "end") if g.first(k) is not None]
            if pts:
                self._fill((min(p[0] for p in pts), min(p[1] for p in pts)),
                           (max(p[0] for p in pts), max(p[1] for p in pts)))

    def _fill(self, a, b):
        c1, c2 = cell((min(a[0], b[0]), min(a[1], b[1]))), cell((max(a[0], b[0]), max(a[1], b[1])))
        for x in range(c1[0], c2[0] + 1):
            for y in range(c1[1], c2[1] + 1):
                self.blocked.add((x, y))

    def _line(self, a, b):
        n = max(1, int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / (GRID_MM / 2)))
        for k in range(n + 1):
            self.blocked.add(cell((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)))

    def claim_terminals(self, net, terminals):
        for t in terminals:
            c = cell(t.point)
            self.owner[c] = net
            self.blocked.discard(c)

    # ------------------------------------------------------------ routing
    def route_net(self, net, terminals):
        """Connect all terminals of one net. Records failures instead of raising."""
        uniq, seen = [], set()
        for t in terminals:
            c = cell(t.point)
            if c not in seen:
                seen.add(c)
                uniq.append(t)
        if len(uniq) < 2:
            return
        tree = {cell(uniq[0].point)}
        self.paths.setdefault(net, [])
        todo = uniq[1:]
        while todo:
            # nearest remaining terminal to the tree first
            todo.sort(key=lambda t: min(abs(cell(t.point)[0] - c[0]) + abs(cell(t.point)[1] - c[1]) for c in tree))
            t = todo.pop(0)
            path = self._astar(net, t, tree)
            if path is None:
                self.failures.append((net, t.point))
                continue
            self._commit(net, path)
            tree.update(path)

    def _free(self, net, c, d, prev_cross):
        """Can a wire of `net` moving in direction d enter cell c?"""
        x, y = c
        b = self.bounds
        if not (b[0] <= x <= b[2] and b[1] <= y <= b[3]):
            return None
        if c in self.blocked:
            return None
        own = self.owner.get(c)
        if own is not None and own != net:
            return None
        if self.nodes.get(c, net) != net:
            return None
        others = {n: ax for n, ax in self.wires.get(c, {}).items() if n != net}
        if others:
            if any(AXIS[d] in ax for ax in others.values()):
                return None          # would overlap another net's wire
            return "cross"
        return "free"

    def _astar(self, net, term, tree):
        start = cell(term.point)
        goal_box = tree
        gx = sum(c[0] for c in tree) / len(tree)
        gy = sum(c[1] for c in tree) / len(tree)

        def h(c):
            return min(abs(c[0] - t[0]) + abs(c[1] - t[1]) for t in goal_box) if len(goal_box) < 40 \
                else abs(c[0] - gx) + abs(c[1] - gy) * 0.5

        open_ = [(h(start), 0, start, term.outward, False)]
        best = {(start, term.outward): 0}
        came = {}
        n_expanded = 0
        while open_:
            f, g, c, d, crossing = heapq.heappop(open_)
            if c in tree and c != start and not crossing:
                return self._backtrack(came, (c, d), start)
            n_expanded += 1
            if n_expanded > 200000:
                return None
            for nd, (dx, dy) in DIRS.items():
                if crossing and nd != d:
                    continue                      # no turning on a crossing
                if d is not None and DIRS[d] == (-dx, -dy):
                    continue                      # no reversing
                nc = (c[0] + dx, c[1] + dy)
                state = self._free(net, nc, nd, crossing)
                if state is None:
                    continue
                cost = g + STEP + (BEND if d is not None and nd != d else 0) + (CROSS if state == "cross" else 0)
                key = (nc, nd)
                if cost < best.get(key, 1e18):
                    best[key] = cost
                    came[key] = (c, d)
                    heapq.heappush(open_, (cost + h(nc), cost, nc, nd, state == "cross"))
        return None

    @staticmethod
    def _backtrack(came, key, start):
        path = [key[0]]
        while key in came:
            key = came[key]
            path.append(key[0])
        return path[::-1]

    def _commit(self, net, path):
        self.paths[net].append(path)
        for i, c in enumerate(path):
            if i + 1 < len(path):
                ax = "H" if path[i + 1][1] == c[1] else "V"
                for cc in (c, path[i + 1]):
                    self.wires.setdefault(cc, {}).setdefault(net, set()).add(ax)
        for i, c in enumerate(path):
            is_end = i in (0, len(path) - 1)
            is_bend = 0 < i < len(path) - 1 and \
                (path[i - 1][0] != path[i + 1][0] and path[i - 1][1] != path[i + 1][1])
            if is_end or is_bend:
                self.nodes[c] = net

    # ------------------------------------------------------------ output
    def segments(self, net):
        """Straight segments (mm) of a net's paths, collinear runs merged."""
        out = []
        for path in self.paths.get(net, []):
            pts = [path[0]]
            for i in range(1, len(path) - 1):
                a, b, c = path[i - 1], path[i], path[i + 1]
                if (a[0] == b[0] == c[0]) or (a[1] == b[1] == c[1]):
                    continue
                pts.append(b)
            pts.append(path[-1])
            out += [(mm(pts[i]), mm(pts[i + 1])) for i in range(len(pts) - 1)]
        return out

    def emit(self, sheet, colors=None):
        """Write wires and junctions into the sheet."""
        colors = colors or {}
        all_segs = []
        for net in self.paths:
            for a, b in self.segments(net):
                ops.add_wire(sheet, a, b, color=colors.get(net))
                all_segs.append((net, a, b))
        sheet.reload()
        for p in junction_points(sheet):
            ops.add_junction(sheet, p)
        sheet.reload()


def junction_points(sheet):
    """Points needing a junction dot: 3+ wire ends/pins, or a wire end on a wire's middle."""
    from collections import Counter
    from sch_model import on_segment
    wires = [w for w in sheet.wires if w.kind == "wire"]
    count = Counter()
    for w in wires:
        count[w.a] += 1
        count[w.b] += 1
    for pp in sheet.pins():
        if count[pp.at]:
            count[pp.at] += 1
    out = []
    have = set(sheet.junctions)
    for p, n in count.items():
        mids = sum(1 for w in wires if p not in (w.a, w.b) and on_segment(p, w.a, w.b))
        if (n >= 3 or (n >= 1 and mids)) and p not in have:
            out.append(p)
    return out

