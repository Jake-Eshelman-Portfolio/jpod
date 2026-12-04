---
name: kicad-schematic-refactor
description: Beautify or simplify the jPod KiCad schematics (snap to the 1.27 mm grid, tidy layout, replace long wires with labels, add notes) by editing .kicad_sch files in small, verified batches. Every batch must keep the circuit identical (netlist hash, ERC), is reviewed by the user, and is committed with an audit report. Use whenever asked to clean up, tidy, beautify, simplify, re-grid or refactor a schematic sheet in hardware/KiCAD.
---

# KiCad schematic refactor (verified batches)

Goal: make the schematic easier to read **without changing the circuit**. KiCad is the
oracle: `hardware/tools/kicad_netcheck.py` exports the netlist + ERC before and after each
batch and compares them canonically. Geometry comes from `hardware/tools/sch_inspect.py`,
whose pin transform is verified against KiCad by the test suite. Nothing is assumed;
every step below produces a checkable fact. If a step's fact is not what it should be,
**stop and report** instead of improvising.

Paths below are relative to the repo root. The project is `hardware/KiCAD/jpod-v1.0/`
(root sheet `jpod-v1.0.kicad_sch`; sub-sheets power, usb_uart, mcu, audio, display,
storage, input). What each tool does and why: `hardware/tools/README.md`.

## 0. Preconditions (all must hold; check them, do not assume)

| Check | Command | Required result |
|---|---|---|
| Branch | `git rev-parse --abbrev-ref HEAD` | `ai-prototyping` (do not switch branches) |
| Clean KiCad tree | `git status --porcelain -- hardware/KiCAD` | empty |
| kicad-cli | `kicad-cli version` (or `$KICAD_CLI version`) | `10.0.x` |
| Hook active | `git config core.hooksPath` | `.githooks` |
| Test suite | `python -m unittest discover -s hardware/tools/tests` | `OK`, 0 skipped (run once per session, ~3 min) |
| Eeschema closed | ask the user | the user confirms the sheet is not open in KiCad (Eeschema does not reload external edits and would overwrite them on save) |

If the KiCad tree is not clean because the user edited in KiCad, do not snapshot over it and
do not run `check` against an old snapshot (it is refused as stale). Run
`python hardware/tools/kicad_netcheck.py status`, report what it says (circuit identical to
HEAD or not, net by net), and agree with the user what to do. To verify, finish or fix those
edits as a batch, use `snapshot --from-head` with the edited sheets declared: "before" is
then HEAD's committed circuit.

If kicad-cli is not found, the fix is PATH (it must contain the KiCad **bin directory**,
e.g. `C:\Program Files\KiCad\10.0\bin`) or `KICAD_CLI=<full path to kicad-cli>`.
Never guess an install path silently.

## 1. Plan one batch

One sheet, one kind of change, small enough to review (about 5–15 symbols or one
functional block). Kinds: `grid` (snap to 1.27 mm), `layout` (move/align for readability),
`labels` (replace long wires with net labels), `annotate` (notes, section titles), `other`.
Tell the user what the batch will do before starting.

## 2. Snapshot

```
python hardware/tools/kicad_netcheck.py snapshot --batch <slug> --sheets <sheet>.kicad_sch --kind <kind>
```
Must exit 0. It refuses a dirty tree and records HEAD, the netlist hash, ERC, off-grid
counts and the kicad-cli version in `hardware/KiCAD/.netcheck/batch.json`.

## 3. Edit (Read/Edit tools on the .kicad_sch text)

Inspect before every edit:
- `python hardware/tools/sch_inspect.py pins <sheet> <REF> --attached` gives absolute pin ends,
  the snap target/offset and **everything attached to each pin** (wire ends with uuid,
  labels, power symbols, other pins).
- `python hardware/tools/sch_inspect.py at <sheet> <x> <y>` lists everything at a point.
- `python hardware/tools/sch_inspect.py offgrid <sheet> [--summary]` lists off-grid points.

Hard rules:
- Never change any `(uuid ...)`, the `lib_symbols` block, `instances` / `sheet_instances`
  blocks, or property *values* (Reference, Value, Footprint, Datasheet, MPN, ...).
- Never compute pin positions by hand. Use `sch_inspect`.
- Coordinates: millimetres, at most 4 decimals, no trailing zeros (`255.27`, not `255.2700`).
- Keep each item's original text layout (tabs/newlines); change only the numbers you mean to change.
- Do not delete or merge nets; do not add or remove no-connect flags (they are part of the hash).
- New top-level items go where KiCad would save them: grouped by kind (text, junction,
  no_connect, wire, label, global_label, symbol), sorted by uuid within the group.
  `sch_edit.py` does this (`insert_sorted`); after any hand edit,
  `sch_edit.kicad_order_problems(text)` must be empty. Otherwise KiCad's next save
  reshuffles the file and buries the real change in noise.

Moving a symbol (also how grid snapping works):
1. `pins <sheet> <REF> --attached` and note the offset `dx, dy` (for grid batches: the printed snap offset).
2. Change the symbol's own `(at X Y R)` (the line directly under `lib_id`, one level deep) by `dx, dy`.
3. Move each of its property `(at ...)` positions by the same `dx, dy` so the text stays with the body.
4. For every item attached to a pin, move the **attached point** by the same `dx, dy`:
   wire end (edit that end in the wire's `(pts ...)`), label/junction `at`, and any power
   symbol whose pin sits on the pin (move that power symbol's `at` and properties too).
5. Re-run `pins <sheet> <REF> --attached`: every pin must show the same attachments as before.

Snapping free points (wire corners, labels, junctions that are not on a pin): use `at` on the
off-grid point, then move **every** item at that point to the same snapped point together.
Afterwards `at` on the new point must list exactly those items. Wires that end on a
symbol pin are handled by the symbol move above, not here.

Iterate quickly with `python hardware/tools/kicad_netcheck.py check --no-pdf`.

## 4. Check

```
python hardware/tools/kicad_netcheck.py check
```
- Exit 0 PASS: continue.
- Exit 2 WARN (user-named net renamed): continue, but the user must accept each warning explicitly.
- Exit 1 FAIL: read the per-net report (`net N {...} is now M {...}; moved away: X.n (to K);
  joined: Y.m (from L)`), repair, and
  re-check. At most **3** repair attempts. Then revert (step 6, rejected path) and report
  what failed and why.
- Exit 3 ERROR: the check could not run. Fix the cause (tool, state). Never treat it as a pass.

PASS also guarantees that the sheets validate, ERC did not gain any violation, the
`sch_audit.py` ratchet holds (no new finding, no fixed finding left in the baseline), no file
outside the declared sheets/files changed, HEAD did not move, the kicad-cli version did not
change, off-grid points did not increase anywhere, and (for `grid`) they decreased on the
declared sheet.

## 5. Visual review, then user decision

1. Read `hardware/KiCAD/.netcheck/before.pdf` and `after.pdf` with the Read tool (`pages`
   parameter). The page order follows the netlist sheet numbers (root = 1, power = 2,
   usb_uart = 3, mcu = 4, audio = 5, display = 6, storage = 7, input = 8). Confirm the page
   by its content. Look for overlaps, text over wires, labels detached from wires,
   unreadable crossings.
2. Give the user the facts: what changed (symbols/items moved), the check result, netlist
   hash before = after, ERC before → after, off-grid count before → after, any warnings,
   and both PDF paths. Suggest they also open the sheet in KiCad.
3. Ask for a decision with AskUserQuestion: approve / reject / adjust. Never commit without
   an explicit approval.

## 6. Finish

**Approved:**
```
python hardware/tools/kicad_netcheck.py report --decision approved [--accept-warnings] --note "<what the user said>"
git add hardware/KiCAD/jpod-v1.0/<sheet>.kicad_sch hardware/KiCAD/netcheck_reports/<files printed by report>
git commit   # message below
```
Commit message: a summary line such as `schematic(power): snap C17-C22 to 1.27 mm grid`, a
short body, then the two trailers printed by `report` (`Netlist-SHA256: ...`,
`Netcheck-Report: ...`), then the required co-author line. The commit-msg hook re-exports
the **staged** schematic and rejects the commit if the hash does not match or if the circuit
differs from HEAD. Never use `--no-verify`. If the hook rejects, stop and investigate.

**Rejected (or 3 failed repairs):**
```
git restore --source=HEAD --staged --worktree -- hardware/KiCAD/jpod-v1.0/<sheet>.kicad_sch
git status --porcelain -- hardware/KiCAD      # must be empty
```

## Intentional circuit changes (`--kind circuit`)

Refactor batches never change the circuit. A real circuit change is its own batch and its
own commit, and only after the user has confirmed **each connection's intent** (cite the
evidence: `hardware/pinmap.md`, datasheet pin functions, the audit finding).

1. Write the spec (JSON, outside the repo, e.g. in the scratchpad):
   `{"description": "<one line; becomes Intentional-Circuit-Change>",
     "merges": [{"name": "<joined net name as KiCad will export it>", "why": "<evidence>",
                 "pins": ["<one REF.PIN from every net to join>", ...]}],
     "no_connect_removed": ["<REF.PIN>", ...]}`
   Global net names have no sheet prefix (`ESP_IO0`); local ones do (`/power/VBUS`).
2. `python hardware/tools/kicad_netcheck.py snapshot --batch <slug> --kind circuit --expect <spec>
   --sheets <sheets> --files hardware/KiCAD/audit_baseline.json`. It refuses a spec that does
   not fit the current netlist; fix the spec, never the check.
3. Edit with `hardware/tools/sch_edit.py` (dry-run first, then for real), not by hand.
4. `python hardware/tools/sch_audit.py prune` to remove the findings the change fixed. If
   `check` reports *new* findings, they need the user's decision (fix, or `accept` with their
   reason); never accept on your own.
5. `check` must PASS: the result equals before + exactly the declared merges.
6. Steps 5-6 above (review, user decision, `report`, commit with the three trailers `report`
   prints). Stage the sheets, the baseline and the report.
