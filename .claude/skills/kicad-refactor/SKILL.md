---
name: kicad-refactor
description: Use when making layout-only refactors to the JPod KiCad schematic (moving wires, tidying, restyling, regrouping symbol pins) with the netlist invariant check, the ai_refactor pipeline and the revert scripts.
---

# KiCad refactor (JPod)

Refactors are guarded by a netlist invariant: snapshot the netlist before, edit, snapshot after, diff. An empty diff means every pin is still connected to the same pins. Checking scripts live in `hardware/helper_scripts/`, the editing pipeline in `hardware/ai_refactor/` (Python, stdlib only, Windows-first). Snapshots and previews go to `hardware/invariants/` (gitignored).

**Keep this file current.** When a script, rule or style practice changes, update this file (and `hardware/helper_scripts/README.md` / `hardware/ai_refactor/PLAN.md` as relevant). Add every style practice the user approves to the "Style guide".

## Workflow

1. Close KiCad.
2. `python hardware/helper_scripts/generate-netlist.py --label before`
3. Each sheet gets a folder `hardware/ai_refactor/plans/<sheet>/` with a generator `gen_<sheet>.py` that writes the plan JSON(s) next to it (all tracked). Experiments, throwaway plans and variant PNGs go in `plans/sketches/` (gitignored). Generators read real pin positions, so prefer them over hand-written JSON. Shared style: `plans/style_gamegear.json`.
4. Iterate fast: `python hardware/ai_refactor/variants.py plans/<sheet>/<sheet>_a.json plans/<sheet>/<sheet>_b.json --style plans/style_gamegear.json --zoom` applies each plan IN MEMORY (no project copy, nothing written) and renders them side by side (default `plans/sketches/<plan>_variants.png`) with connectivity/unrouted/crossings/overlaps/off-page in each title (~4 s). Generate several variants (e.g. `plans/display/gen_display.py` writes display_a/display_b) and show the user the grid. Only a variant whose title says OK and unrouted 0 is a candidate.
5. Optional KiCad preview of the chosen variant: copy the project into a NEW folder `hardware/invariants/preview_<sheet>_vN/` (deleting is blocked; never reuse a folder, and copy with `cp -r src/. dst/`), point the plan's `sheet` at the copy, run `apply_plan.py`, then look at it: `render.py` (KiCad PDF, view the page) or `preview_png.py SHEET OUT.png` (rough matplotlib fallback when kicad-cli isn't available). Iterate on the plan until it looks right; show the user.
6. Apply for real: `python hardware/ai_refactor/apply_plan.py PLAN.json --style STYLE.json`
7. `python hardware/helper_scripts/check_refactor.py --erc-errors-only`
8. On FAIL: fix, or `python hardware/helper_scripts/revert_kicad_refactor.py`. On PASS: open in KiCad, then commit (`check_refactor.py --archive` tidies snapshots).

## Rules (current scope: Stage 1, one sheet at a time, geometry/layout only)

- Don't re-annotate: reference designators must not change.
- Don't rename labels or pins; global labels and sheet pins are never retyped.
- Keep every pin's number; pins may move, be regrouped or restyled.
- Symbol changes go into the project library (`hardware/KiCAD/jpod-v1.0/library/`) AND the copy embedded in the `.kicad_sch` (`symbol_pins.regroup_symbol` does both; refuses `Device:`/`power:`).
- The agent writes plan files; it never hand-edits `.kicad_sch`.
- Keep KiCad files on LF line endings (`.gitattributes` handles this).
- **ERC starts clean: zero errors and zero warnings.** Fix warnings, or mark accepted ones as excluded in KiCad's ERC dialog (saved in the project, honoured by kicad-cli). Then any new warning fails the check. `--erc-errors-only` is an escape hatch, not the workflow.
- **A symbol shared by several sheets is not regrouped alone**: `regroup_symbol` refuses, because the other sheets' wires would detach at their next "update symbols from library". Refactor all those sheets in the same change and set `allow_shared_symbols: true`.
- **Nets that get special PCB treatment get a real label.** Net classes (wider power tracks), custom DRC rules and diff pairs match nets by name; KiCad's auto names (`Net-(R13-Pad2)`, `unconnected-(J1-A-PadSWA)`) can change when a schematic is redrawn, silently dropping the rule. Label the net first, then write the rule against the label.

## Style guide (approved; every plan follows this)

### Sheet structure
- Signal flow left to right; supplies on top, grounds on the bottom.
- Everything stays on the paper (`layout_checks.py` reports `off_page`); shift the main IC rather than shrinking spacing.
- Keep blocks compact: caps ~7.62 mm from a pin, rail symbols ~12.7 mm; long runs read as sprawl.

### IC pin layout (`pin_sides`)
- Inputs left, outputs right, supplies top, grounds bottom; `null` gaps separate groups.
- **Global labels go off to the side**, on a side of the IC with free space, away from local circuitry (DAC: I2S labels on the right under the headphone outputs, not next to the I2C pull-ups).
- **Unused pins are grouped together** at the end of one side (DAC: bottom-right), each with its no-connect marker.
- Signal pins strapped to GND (MCLK, VOL/MICDET) sit on the bottom with the grounds so their GND symbols point down.
- Gaps make pin spacing match the part they wire to (DAC HPR/HPL `["30", null, null, "27"]` = J4.3/J4.2, 7.62 mm).
- `regroup` pads the body corners automatically so pin names never collide; expect a roomier body.
- Standard regulator symbol: IN (+EN) left, OUT right, GND bottom.

### Connectors
- Connector exception: each pin goes straight out to its own label or rail symbol, and those symbols face the pin (pointing away from the connector), so a 20+ pin header stays one clean column. Tied ground pins share one GND. One-rail-per-net with long vertical rails was tried on the LCD header and rejected (crossings, unroutable).
- Nothing routes behind a connector: add a `keepout` rectangle on its back side.

### Wiring
- **Wires over local labels.** Within a sheet connect with wires (`wire_local_labels`, default on: one label kept on the wire, net name unchanged). Global labels stay; they cross sheets.
- **Straight lines.** Line pins up (`align`) so each connection is one straight segment.
- Every GND symbol points down, every rail symbol points up.
- Tied ground pins: joined along the bottom, one GND symbol straight under a middle pin, no kink.

### Motifs (reusable blocks; `plans/audio/gen_audio.py` has all of them)
1. **Decoupled supply column**: pin stub straight up to its rail symbol; the 0.1 uF + 10 uF pair beside it on a tap line (first cap 5.08 mm from the stub, second 10.16 mm further, leaving room for its text), each cap to its own GND; 25.4 mm per column. Caps are wired to the pin they serve so it's clear what they're for (a shared cap row was tried and rejected).
2. **Pull-up T**: straight signal line pin -> label; resistor from the rail dropping onto it with a junction; several pull-ups level, 10.16 mm apart (the lower line's drop crossing the upper line is normal).
3. **Regulator line**: rail symbol -> input cap T -> IN ... OUT -> output cap T -> rail symbol on one line; caps, their GNDs and the rail symbols level; regulator GND straight down; EN tied to IN.
4. **Point-to-point**: the other part aligned so its pin is straight out from the IC pin, label on the wire if the net has a name (DAC -> jack).
5. **IC frame**: the pin-layout rules above.

### Text
- **All text reads horizontally** unless it's packed text beside a vertical part. Power symbol names sit beyond the body, centred, horizontal (applied to every power symbol automatically).
- KiCad stores a field's angle relative to its symbol's rotation; `fields` / `set_field` take the angle you want to SEE and convert (stored = (seen - rotation) mod 180). Never write raw field angles.
- No sideways text: caps and resistors get Reference above Value, horizontal, small (`"size": 1.0`), left-justified just right of the part (`[x + 2.54, y -/+ 1.0]` for caps, `[x + 1.905, y -/+ 1.0]` for resistors). Space parts so this text fits (caps 10.16 mm apart) instead of rotating it. Text never sits inside a part body.
- `justify` in `fields` is the side you want to SEE; KiCad flips justification on symbols rotated 180 (so stored "left" shows as right-justified, running into the body). `set_field` compensates; never write raw justify on rotated parts.
- Labels moved with a pin are turned to read away from it automatically.
- Move an IC's Reference/Value clear of crowded pins (e.g. below the body, right side).
- Free text notes don't move on their own: use `texts`.

## helper_scripts (checking)

- `ai_refactor_setup.py` (`--check`): verifies Python, git, kicad-cli; offers winget install of KiCad on Windows. Linux is a placeholder.
- `generate-netlist.py --label before`: `kicad-cli sch export netlist` -> compact sorted `.txt` (`[parts]` ref/value/footprint/flags tab-separated (flags: dnp, exclude_from_bom, exclude_from_board, exclude_from_sim, or `-`), `[nets]` `NAME: REF.PIN ...`). Name `netlist_<timestamp>_<commit>[-dirty]_<label>.txt`. Lines starting with `#` are comments.
- `dif-netlists.py [before after]`: default newest `*_before` vs newest snapshot. Exit 0 PASS, 1 FAIL, one line per moved pin (`FAIL1  R24.2: GND -> unconnected-(R24-Pad2)`). FAIL: moved pin, part added/removed, value/footprint changed, DNP/exclude flags changed, labelled net renamed. WARN: auto-named net renamed (`--strict-names` fails it). `--archive` moves snapshots on PASS.
- `check_refactor.py`: after-snapshot + diff + `kicad-cli sch erc --exit-code-violations` (errors AND warnings; report in `invariants/erc_*.rpt`) . `--parity` (opt-in, only once PCB layout has started and the board is kept updated from the schematic) adds `kicad-cli pcb drc --schematic-parity`, judging only the parity section: PCB footprints/nets still match the schematic, i.e. symbol IDs survived the refactor; report in `invariants/parity_*.json`. `--erc-errors-only`, `--no-erc` are escape hatches.
- `revert_kicad_refactor.py` (`--dry-run`, `--yes`): backs up changed KiCad files to `invariants/reverted/<timestamp>/`, then `git restore`s them from HEAD.
- Tests: `python -m unittest discover hardware/helper_scripts/tests`.

## ai_refactor (editing pipeline)

`apply_plan.py PLAN.json [--style S.json] [--out F] [--dry-run] [--force]` runs:
merge same-name local-label islands (`wire_local_labels`) -> `join` same-net islands (one power symbol kept) -> regroup pins (`pin_sides`) -> place parts (`at`/`rot`/`mirror`; `near: "U1.38"` + `dist`; `align: ["J4.3", "U3.30"]` + `dist` + optional `offset`) -> snap -> items attached to a pin follow it (power symbols face outward, `orient_power`; parts placed by the plan are not moved) -> wired single-pin satellites follow a moved pin (`stub_mm`) -> labels moved by name (`labels`) -> drop duplicate labels/power symbols, rip up wires/junctions -> route each island -> color by style class regex -> junctions -> refuses to save if the sheet's connectivity changed (same-net islands count as one net). The project library is written only when the sheet saves. Exit 0 only if connectivity unchanged and nothing unrouted.

Plan keys: `allow_shared_symbols`, `sheet`, `snap`, `orient_power`, `stub_mm`, `wire_local_labels`, `join`, `pin_sides`, `parts`, `labels`, `texts` (move text notes by content: `{"match": "...", "at": [x, y]}`; notes don't move otherwise), `keepout` (`[[x1, y1, x2, y2]]` areas the router avoids), `fields` (`{"U3": {"Reference": [x, y, seen_angle]}}` or `{"at": [x, y], "angle": 0, "size": 1.0, "justify": "left"}`), `standard_power_text` (default on), `net_order`. Style: `{"colors": {class: "#rrggbb"}, "classes": {class: [regex, ...]}}`.

Modules:
- `sexpr.py`: lossless S-expression parse/dump (`dump(parse(t)) == t`); new nodes written KiCad-style. Not a library to grow; KiCad meaning lives in `sch_model.py`.
- `roundtrip_check.py`: every sheet/library must round-trip byte-identical.
- `sch_model.py`: `Sheet`/`load_project`: parts (`lib_name` overrides `lib_id`), absolute pin positions, wires, labels, junctions, `connectivity(merge_labels=True)`, `partition()`. Power symbols name nets only via `power_in` pins (PWR_FLAG ignored). Pins on a wire's middle count as connected. `save()` keeps the file's CRLF/LF.
- `validate_model.py`: model connectivity vs newest netlist snapshot; must print MATCH. `project_groups(top)` works on a project copy.
- `edit_ops.py`: `place_part`/`move_part`, `move_item`, `translate`, `add_wire`/`add_junction`, `delete_items`, `set_wire_color`, `snap_parts` (only inside rip-up).
- `symbol_pins.py`: `current_layout`, `regroup(sym, {left/right/top/bottom: [pin, [stacked], null gap]})`, `regroup_symbol`. Rectangular IC symbols only; unlisted pins keep their side.
- `router.py`: grid A* on 1.27 mm; walls = symbol graphics + pin lines; crossings allowed, no overlap/turn/end on another net; bends and crossings cost extra; wires leave pins outward.
- `layout_checks.py <sheet>`: off-page, off-grid, pin-mid-wire, dangling, overlaps, diagonal, missing junctions, crossings.
- `render.py [sheet]` (KiCad PDF), `preview_png.py SHEET OUT.png` (matplotlib fallback, draws real field positions), `variants.py PLAN... --zoom` (in-memory side-by-side variants, the fast loop).
- `buses.py`: net groups (numbered `A[0..15]`, prefix `SPI_*`) with their part pins; lists same-name nets that are NOT connected (known issue: sub-sheet local labels vs MCU global labels).
- Tests: `python -m unittest discover hardware/ai_refactor/tests` (sandbox copies only).

Part geometry notes: TL3342 switch at rot 180: signal pins 1/2 on top (x +/-7.62, y -11.43), GND pins 3/4 at the bottom. `Device:R`/`Device:C` at rot 180: pin 2 on top, pin 1 at the bottom (+/-3.81). J4 (SJ-43514) mirrored y: pins face left; pin1 GND y-5.08, pin4 GND y-2.54, pin3 HPR y0, pin2 HPL y+7.62.

Not built yet: bus drawing (bus + bus entries); Stage 2 (hierarchical sheets wired to the root, name-agnostic diff, moving parts between sheets).

## Known gaps

- Pin names/types are not in the netlist snapshot: renaming a pin inside a symbol (same number) passes. Not electrical, but the symbol would no longer match the datasheet.
