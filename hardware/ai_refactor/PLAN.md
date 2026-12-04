# AI schematic refactor — plan

Goal: give the agent a sample schematic image ("I like this style") plus a request
("group bus pins, color code them, line parts up so it's clear what connects to what"),
and have it restyle the JPod schematic **without changing what is connected**.

## Core loop

```
agent ──► style.json + layout_plan.json ──► scripts apply them ──► checks + render ──► agent reviews
  ▲                                                                                    │
  └────────────────────────────── adjust plan, rerun ──────────────────────────────────┘
```

- The agent never hand-edits `.kicad_sch` files. It writes plan files; scripts carry them out.
  Every run is repeatable and starts from the same `before` state.
- Guarded by `hardware/helper_scripts/` (netlist snapshot/diff, ERC, revert).

## Split of work

| Scripts (deterministic)                                   | Agent (judgment)                                     |
|-----------------------------------------------------------|------------------------------------------------------|
| Load/save `.kicad_sch` without touching unrelated content | Read the sample image → `style.json`                 |
| Query parts, pins (absolute positions), wires, labels     | Floorplan: what goes where, functional grouping      |
| Edit ops: move/rotate parts, wires, junctions, colors     | Pin side/order choices per symbol (bus faces peer)   |
| Bus detection from net names (`A0..A15` → `A[15..0]`)     | Which nets get wires vs labels                       |
| Pin regrouping in symbols (library + embedded copy)       | Review the render against the sample, iterate        |
| Orthogonal routing on the grid, bus entries               |                                                      |
| Checks: netlist diff, ERC, off-grid, overlaps, crossings  |                                                      |
| Render to PDF for the agent to look at                    |                                                      |

## Folder layout (`hardware/ai_refactor/`)

```
PLAN.md                 this file
sexpr.py                lossless KiCad S-expression parser/writer (byte-exact round trip)
roundtrip_check.py      M1 gate: every sheet/library round-trips unchanged
sch_model.py            load/save + query layer: parts, pin positions, wires, labels, connectivity
validate_model.py       model connectivity vs kicad-cli netlist snapshot (must MATCH)
edit_ops.py             move/rotate/wire/junction/color/snap operations
buses.py                bus detection from net names
symbol_pins.py          regroup pins on a symbol, keep pin numbers
router.py               orthogonal grid router + bus entries
layout_checks.py        off-grid, overlaps, wire-through-pin, crossing count
render.py               kicad-cli sch export pdf; the agent views the PDF page directly
examples/               style.json + layout_plan.json starting points
plans/                  style_gamegear.json (from the sample image) + one folder per sheet: plans/<sheet>/gen_<sheet>.py writes the plan JSON(s) (tracked); plans/sketches/ is gitignored scratch
preview_png.py          rough matplotlib PNG of a sheet, for review when kicad-cli isn't available
apply_plan.py           entry point: style.json + layout_plan.json -> edited sheet
tests/                  sandbox sheet(s) + unit tests, never the real project
```

## Plan files (first draft of the formats)

Plan files are JSON so everything stays stdlib-only (no PyYAML install on Windows).

`style.json`, written by the agent from the sample image:
```json
{
  "grid_mil": 50,
  "colors":  {"address": "#2040ff", "data": "#20a0c0", "control": "#e08000", "power": null},
  "classes": {"address": ["A\\d+"], "data": ["D\\d+"], "control": ["RD", "WR", "CS.*", "RESET"]},
  "buses": true,
  "spacing_mil": {"part_gap": 400, "wire_gap": 100}
}
```

`layout_plan.json`, written by the agent per sheet:
```json
{
  "sheet": "input.kicad_sch",
  "parts": {"U1": {"at": [100, 80], "rot": 0}, "R12": {"near": "U1.38", "side": "right"}},
  "pin_sides": {"U1": {"left": ["bus:A", "bus:D"], "right": ["class:control"]}},
  "nets": {"I2C_SDA": "wire"}
}
```
(`pin_sides` regroups pins; pin numbers never change. `nets`: `wire` or `label`.)

## Stage 1 — single sheet, geometry and style only

Scope: one `.kicad_sch` at a time. Inter-sheet connections (global labels, sheet pins)
stay exactly as they are; labels may move to follow their pin but are never renamed
or retyped. The netlist diff must PASS with default settings.

| #  | Milestone | Done when | Status |
|----|-----------|-----------|--------|
| M0 | Setup | Nothing to install: pipeline is stdlib-only (askiff couldn't be installed here; own parser instead) | done |
| M1 | **Round-trip gate**: `sexpr.py` loads and writes every sheet and library | `roundtrip_check.py`: 41/41 files byte-identical | done |
| M2 | `sch_model.py`: parts, pins with absolute positions (rotation/mirror), wires, labels, junctions, per-sheet connectivity | `validate_model.py`: all 120 nets MATCH kicad-cli | done |
| M3 | `edit_ops.py`: move/rotate/mirror parts (fields follow), move labels/markers, add/delete wires and junctions, wire color, snap parts | Sandbox tests: rip-up + rewire keeps connectivity; moving one part breaks it | done |
| M4 | `render.py` + `layout_checks.py` | PDF of a sheet the agent can view + a report: off-grid items, overlaps, crossings | done (render untested: no kicad-cli here) |
| M5 | `buses.py` | Finds signal groups + which part pins carry them | done, waiting on Jake review |
| M6 | `symbol_pins.py`: reorder pins by side/group in the project library and the embedded copy | Regrouped symbol passes the netlist diff once wires are rerouted | done |
| M7 | `router.py`: orthogonal routing around symbol bodies, bus + bus entries | Sandbox sheet fully rerouted, diff + ERC (errors) PASS | done (no bus drawing yet) |
| M8 | `apply_plan.py`: runs style + layout plan end to end (place → regroup pins → rip up intra-sheet wires → reroute → color) | One command from plan files to edited sheet | done |
| M9 | First real run on a small sheet (`input.kicad_sch`), agent loop documented in the `kicad-refactor` skill | Jake approves the result, diff + ERC PASS | KiCad opens rerouted files (confirmed). `plans/input.json` (5 identical button columns) previewed in `invariants/preview_input/`: connectivity MATCH, 0 crossings/off-grid. Waiting on Jake's review before applying for real |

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

## Layout conventions (what plans should aim for)

- Within a sheet, connect with wires, not local labels. `wire_local_labels` (default on)
  joins islands that share a local label into one wired net and keeps a single label
  on the wire, so the net name doesn't change. Global labels stay (they cross sheets).
- Prefer straight wires: line pins up (`align` placement, pin-side gaps that match the
  other part's pin spacing) so a connection is one straight segment.
- Pull-ups: the signal runs straight from pin to its label; the resistor hangs from the
  rail and drops onto the line (T junction). Several pull-ups sit level, staggered
  along the lines.
- Supplies on top, grounds on the bottom, signals left -> right.
- Decoupling caps: one row, straight shared rails (`join`), one symbol per rail.
- Regulator: IN/OUT straight to rail symbols, caps drop from the lines.
- Tied IC grounds: one GND symbol straight under a pin, no kink.
- The full, maintained list lives in `.claude/skills/kicad-refactor/SKILL.md`.

## Decisions

- Intra-sheet wires are ripped up and rerouted each run (invariant catches mistakes).
- Review render is a PDF from `kicad-cli sch export pdf`: the agent can view PDF pages
  as images, so no PNG converter is needed. Raw SVG is XML text, not something the
  agent can visually judge.
- ERC in checks can run errors-only (`check_refactor.py --erc-errors-only`) because some
  existing warnings are accepted.

- Routing works on wired "islands", not whole nets: two +3V3 symbols on one sheet are
  joined by name, so no wire is drawn between them, and the original split is kept.
- Power symbols sitting on a pin are turned to point away from it (`orient_power`,
  default on), so dense pin rows don't collide.
- A power symbol or label on a short wire to a single pin follows that pin when it
  moves, placed straight out from it.
- `apply_plan.py` writes the project library only after the sheet passes its own
  connectivity check and is saved.

## Open questions

- Resolved: askiff wasn't installable here, so `sexpr.py` keeps files byte-exact by construction.

## Results so far

- Identity plan (snap + rip up + reroute, nothing moved) on all 7 sub-sheets of a
  project copy: 0 unrouted, 0 off-grid, whole-project connectivity MATCHES kicad-cli.
  MCU sheet crossings 23 -> 3. Preview copy: `hardware/invariants/preview_reroute/`.
- Moving U3 on the audio sheet + regrouping its pins: connectivity unchanged,
  library updated, embedded copy and library agree (sandbox test).

## Findings so far

- `buses.py` found nets with the same name that are **not connected across sheets**:
  sub-sheets use local labels (`/input/BTN_DOWN`, `/storage/SPI_CLK`, `/audio/SDA` ...)
  while the MCU sheet uses global labels (`BTN_DOWN`, `SPI_CLK`, `SDA`). Fixing that is
  a label change (Stage 2 territory / manual), not a layout refactor.
- `layout_checks.py`: input sheet 64 off-grid items, power sheet 208, MCU sheet 23 wire crossings.
- Snapping parts alone breaks wiring; it only makes sense inside rip-up-and-reroute.
