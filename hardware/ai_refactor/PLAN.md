# AI schematic refactor — plan

Goal: give the agent a sample schematic image ("I like this style") plus a request
("group bus pins, color code them, line parts up so it's clear what connects to what"),
and have it restyle the JPod schematic **without changing what is connected**.

## Core loop

```
agent ──► style.yaml + layout_plan.yaml ──► scripts apply them ──► checks + render ──► agent reviews
  ▲                                                                                    │
  └────────────────────────────── adjust plan, rerun ──────────────────────────────────┘
```

- The agent never hand-edits `.kicad_sch` files. It writes plan files; scripts carry them out.
  Every run is repeatable and starts from the same `before` state.
- Guarded by `hardware/helper_scripts/` (netlist snapshot/diff, ERC, revert).

## Split of work

| Scripts (deterministic)                                   | Agent (judgment)                                     |
|-----------------------------------------------------------|------------------------------------------------------|
| Load/save `.kicad_sch` without touching unrelated content | Read the sample image → `style.yaml`                 |
| Query parts, pins (absolute positions), wires, labels     | Floorplan: what goes where, functional grouping      |
| Edit ops: move/rotate parts, wires, junctions, colors     | Pin side/order choices per symbol (bus faces peer)   |
| Bus detection from net names (`A0..A15` → `A[15..0]`)     | Which nets get wires vs labels                       |
| Pin regrouping in symbols (library + embedded copy)       | Review the render against the sample, iterate        |
| Orthogonal routing on the grid, bus entries               |                                                      |
| Checks: netlist diff, ERC, off-grid, overlaps, crossings  |                                                      |
| Render to SVG/PNG for review                              |                                                      |

## Folder layout (`hardware/ai_refactor/`)

```
PLAN.md                 this file
sch_model.py            load/save + query layer (wraps askiff)
edit_ops.py             move/rotate/wire/junction/color/snap operations
buses.py                bus detection from net names
symbol_pins.py          regroup pins on a symbol, keep pin numbers
router.py               orthogonal grid router + bus entries
layout_checks.py        off-grid, overlaps, wire-through-pin, crossing count
render.py               kicad-cli sch export svg (+ png if available)
apply_plan.py           entry point: style.yaml + layout_plan.yaml -> edited sheet
examples/               sample style.yaml / layout_plan.yaml
tests/                  sandbox sheet(s) + unit tests, never the real project
```

## Plan files (first draft of the formats)

`style.yaml`, written by the agent from the sample image:
```yaml
grid_mil: 50
colors:                 # wire/bus stroke colors by signal class
  address: "#2040ff"
  data:    "#20a0c0"
  control: "#e08000"
  power:   default
classes:                # net-name patterns -> class
  address: ["A\\d+"]
  data:    ["D\\d+"]
  control: ["RD", "WR", "CS.*", "RESET"]
buses: true             # draw detected buses as bus + entries
spacing_mil: {part_gap: 400, wire_gap: 100}
```

`layout_plan.yaml`, written by the agent per sheet:
```yaml
sheet: input.kicad_sch
parts:
  U1: {at: [100, 80], rot: 0}
  R12: {near: U1.38, side: right}
pin_sides:              # pin regrouping; pin numbers never change
  U1:
    left:  [bus: A, bus: D]
    right: [control]
nets:
  I2C_SDA: wire         # wire | label (keep the global label)
```

## Stage 1 — single sheet, geometry and style only

Scope: one `.kicad_sch` at a time. Inter-sheet connections (global labels, sheet pins)
stay exactly as they are; labels may move to follow their pin but are never renamed
or retyped. The netlist diff must PASS with default settings.

| #  | Milestone | Done when |
|----|-----------|-----------|
| M0 | Setup: add askiff + PyYAML to `ai_refactor_setup.py` | Setup script installs/checks them on Windows |
| M1 | **Round-trip gate**: load and save every JPod sheet with askiff | `git diff` is empty for all 8 sheets. If this fails, stop and pick another parser |
| M2 | `sch_model.py`: parts, pins with absolute positions (rotation/mirror), wires, labels, junctions, per-sheet connectivity | Its connectivity matches the netlist snapshot for each sheet |
| M3 | `edit_ops.py`: move/rotate a part (attached labels follow), add/delete wires, junctions, wire color, snap to grid | Moving a part then re-wiring passes the netlist diff on the sandbox |
| M4 | `render.py` + `layout_checks.py` | SVG of a sheet + a report: off-grid items, overlaps, crossings |
| M5 | `buses.py` | Finds A/D/control groups on the MCU sheet; output reviewed by Jake |
| M6 | `symbol_pins.py`: reorder pins by side/group in the project library and the embedded copy | Regrouped symbol passes the netlist diff once wires are rerouted |
| M7 | `router.py`: orthogonal routing around symbol bodies, bus + bus entries | Sandbox sheet fully rerouted, diff + ERC PASS |
| M8 | `apply_plan.py`: runs style + layout plan end to end (place → regroup pins → rip up intra-sheet wires → reroute → color) | One command from plan files to edited sheet |
| M9 | First real run on a small sheet (`input.kicad_sch`), agent loop documented in the `kicad-refactor` skill | Jake approves the result, diff + ERC PASS |

Order matters: M1 is a hard gate, and M3/M4 come before anything smart so every later
step has editing and visual feedback.

## Stage 2 — TODO

- Hierarchical sheets connected to the main sheet with wires (sheet pins / hierarchical
  labels instead of global labels).
- Netlist diff mode that compares pin groups only and ignores net names, since
  global → hierarchical turns `VBAT` into `/power/VBAT`. The moved-pin check
  stays on in that mode.
- Global label change checks: allow label retyping (global → hierarchical) but still
  catch real renames.
- Moving parts between sheets.

## Open questions

- Rip-up-and-reroute per sheet (simplest, relies on the invariant) vs editing existing
  wires in place (less churn in git diffs). Plan assumes rip-up for intra-sheet wires.
- PNG render on Windows: `kicad-cli` gives SVG; PNG needs a converter (e.g. cairosvg) or
  the agent reads the SVG directly.
- Does askiff handle everything in KiCad 10 files we use (groups, variants, hop-overs)? M1 answers it.
