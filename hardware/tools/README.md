# Schematic tools: netlist-equivalence guard and audit

These tools answer two questions:
1. **Did the circuit change?** (`kicad_netcheck.py`) People and LLMs can tidy the KiCad
   schematics (grid snapping, layout, labels, notes) and prove the circuit stayed the same.
   Real circuit changes are allowed, but they are declared, and for a circuit batch the tool
   proves the result is *exactly* the declared change.
2. **Does the circuit break a rule we wrote down?** (`sch_audit.py`) For example, a signal
   that looks connected by name but is not. Known problems are listed in a committed
   baseline that may only shrink.

The netlist is never stored or edited by hand. KiCad derives it from the `.kicad_sch`
files on every `kicad-cli` export, so KiCad itself is the authority these tools rely on.

Exact flags: `python <tool> --help` is the reference and is always up to date. This file
explains *what* each part does and *why*.

## One-time setup (each person, each clone)

1. Put the KiCad **bin folder** on PATH (e.g. `C:\Program Files\KiCad\10.0\bin`), restart the
   terminal, and check with `kicad-cli version` (expects `10.0.x`). Alternative: set
   `KICAD_CLI` to the full path of `kicad-cli`. The tools never guess install locations.
2. `git config core.hooksPath .githooks`. **This setting is not committed**, so everyone has to
   run it in their own clone. Until they do, nothing checks their commits.
3. Run the tests once: `python -m unittest discover -s hardware/tools/tests`. This takes about
   3 minutes. It must end with `OK` and no skips; tests that need kicad-cli fail rather than
   skip when it is missing.

## Files

### [`kicad_netcheck.py`](kicad_netcheck.py): did the circuit change?
1. **Export:** runs `kicad-cli` to get the netlist (XML), the ERC report (JSON) and a PDF.
2. **Canonical form:** drops everything that changes without meaning anything (dates, file
   paths, net numbering, ordering). What remains is "the circuit":
   - which pins are connected together, ignoring net names;
   - every field of every component (value, footprint, symbol UUID, ...);
   - each pin's electrical type, including no-connect flags.

   This is hashed with SHA-256. **Same hash means same circuit.**
3. **Compare:** explains any difference one line per changed net, naming every pin that left
   it or joined it, e.g.
   `net /SDA {R1.1, U1.3} is now /SDA {U1.3}; moved away: R1.1 (to /SCL)`.
   Nets of more than 10 pins are shown as `+3V3 (50 pins)`; the moved pins are always named.

`status` answers "what did my edit change?" with no setup: it compares the working tree's
circuit with HEAD's (plus sheet validation and the audit ratchet) and writes nothing.

Around that comparison it provides a batch workflow:
- `snapshot` records the starting state in `hardware/KiCAD/.netcheck/` (gitignored). It needs
  a clean `hardware/KiCAD`, unless `--from-head`: then "before" is HEAD's committed project,
  so edits already made (e.g. in KiCad) can be verified as a batch. Only the declared sheets
  and files may have uncommitted changes.
- `check` compares the current state with the snapshot. It refuses to run (exit `3`) when
  HEAD is no longer the commit the snapshot was taken at: that snapshot belongs to an
  earlier batch, and comparing against it would only produce meaningless failures. It fails if:
  - a sheet does not validate;
  - ERC gained a violation;
  - a file outside the declared sheets changed;
  - the kicad-cli version changed;
  - off-grid points increased (or, for a `grid` batch, did not decrease).
- `report` writes the audit report that gets committed to [`../KiCAD/netcheck_reports/`](../KiCAD/netcheck_reports/).
- `snapshot --kind circuit --expect spec.json` declares an intended circuit change as a list
  of merges ("these pins must end up on one net named N"), optionally with pins whose
  no-connect flag is removed. `check` then builds the *expected* netlist (before + exactly
  those merges) and requires the result to equal it. Any extra or missing connection fails.
  The spec's `description` becomes the commit's `Intentional-Circuit-Change:` line.
- `--files` lets a batch also change named non-sheet files (e.g. the audit baseline or
  `.kicad_pro`); anything else outside the declared sheets still fails the scope check.
- `check` also runs the `sch_audit.py` ratchet when a baseline exists.
- `diff A B` and `hash X` compare or hash netlists directly.
- `hook-commit-msg` is the entry point for the git hook.

**Sheet validation:** `kicad-cli` is lenient when it loads sub-sheets through the root sheet.
A sheet missing its final `)` still loads. A sheet with a broken item in the middle is
silently dropped: its parts vanish from the netlist and the exit code is still 0. Every sheet
therefore also has to pass a strict parse and load on its own.

Exit codes: `0` PASS, `1` FAIL, `2` PASS with warnings you must accept (a user-named net was
renamed), `3` the check could not run. A crash also exits `3`, so it can never look like a verdict.

> **TL;DR:** Uses KiCad to export the netlist before and after an edit, reduces both to a
> canonical form and hash, and fails if connectivity, components, pin types or ERC changed.
> Also runs the batch workflow and the commit hook.

### [`sch_inspect.py`](sch_inspect.py): where exactly is everything?
In KiCad a wire is connected to a pin only when its end lands **exactly** on the pin's end.
When a symbol moves, everything attached to its pins has to move with it. Working those
coordinates out by hand (rotation, mirroring, and the library's upward Y-axis versus the
sheet's downward Y-axis) is error-prone, so this tool calculates them.

It is **read-only** and does not use KiCad: it parses the `.kicad_sch` text itself.
Its subcommands:
- `pins <sheet> <REF> --attached`: pin positions, what touches each pin, and the snap offset
- `at <sheet> x y`: everything at an exact point
- `offgrid <sheet>`: everything off the 1.27 mm grid
- `symbols <sheet>`: every symbol's position, rotation and mirroring

`kicad_netcheck.py` uses it to count off-grid points. It also knows which way each pin
points (towards its symbol's body), which `sch_edit.py` uses to orient new labels.

> **TL;DR:** Calculates exact pin positions and what is attached to them, so moving things
> does not depend on mental math. Its math is verified against KiCad by the tests.

### [`sch_audit.py`](sch_audit.py): does the circuit break a written-down rule?
Never edits anything. It exports the netlist and ERC with KiCad and applies rules, each
giving findings with a **stable id** (the same problem always has the same id):
- `split-name`: one signal name exists as two or more *separate* nets. Example: a local label
  `BTN_UP` on the input sheet and a global label `BTN_UP` on the MCU sheet. KiCad never joins
  labels of different kinds, so the button is not connected, even though it looks like it is.
- `isolated-net`: a net named by a label that has only one pin, i.e. it connects to nothing.
- `erc`: every ERC violation, identified by type, sheet and the items involved.

The **ratchet**: [`../KiCAD/audit_baseline.json`](../KiCAD/audit_baseline.json) lists the accepted
findings, each with a reason and the commit at which it was accepted.
- A finding not in the baseline fails (nothing new slips in).
- A baseline entry that no longer occurs also fails until `prune` removes it, so a fix is
  recorded in the same commit as the baseline shrinking.
- Adding to the baseline is always explicit: `accept --id <id> --reason <why>`.

`kicad_netcheck.py check` and the commit hook both run it (the hook against the **staged**
baseline).

> **TL;DR:** Lists rule violations (split signals, dangling labels, ERC) with stable ids and
> fails on anything new or anything fixed but not yet removed from the baseline.

### [`sch_edit.py`](sch_edit.py): small, exact edits
Editing S-expression text by hand is where mistakes happen. Each operation finds exactly
what it targets (by label text or by a pin found with `sch_inspect.py`), refuses if the match
is ambiguous or missing, keeps the file's line endings, refuses to write text that does not
parse, writes atomically and prints every change. `--dry-run` writes nothing.
- `label-to-global`: turn every local label with a given name on a sheet into a global label
  (optionally renamed). Position and UUID are kept. The flag is turned to point away from
  the wire or pin it sits on (a global label drawn into its wire covers it). If that is
  ambiguous, e.g. the label sits in the middle of a wire, the rotation is kept and the
  output says `REVIEW`.
- `rename-label` / `rename-global`: rename labels of one kind.
- `add-global-at-pin`: put a new global label exactly on a pin's end, pointing away from the
  symbol. Refuses if anything already touches that pin end. `--stub MM` first draws a short
  straight wire away from the symbol and puts the label at its end (how labels are usually
  drawn). It refuses if the far end is occupied or if any connection point lies on the new
  wire, because a wire end touching it there would connect.
- `remove-no-connect`: delete the no-connect flag (X) on a pin so it can be connected.

**KiCad's save order.** KiCad writes a sheet's items grouped by kind (text, junction,
no_connect, wire, label, global_label, symbol), each group sorted by UUID. New items are
inserted at exactly that position, so opening and saving the sheet in KiCad afterwards
changes nothing. Before this rule, KiCad's first save re-sorted every sheet we had edited,
producing large diffs with no content. A sheet that is not in that order, or an item kind
whose order has not been observed (buses, sheets, graphics), is refused rather than guessed.

It does not decide whether an edit is right; `kicad_netcheck.py` verifies the result.

> **TL;DR:** Does the text surgery for label changes exactly and loudly, so the only thing
> left to judge is whether the resulting connections are the intended ones.

### [`tests/_support.py`](tests/_support.py): shared test helpers
- Finds kicad-cli (failing, never skipping, when it is missing).
- Copies the project to a temporary folder, so tests never touch the real files.
- Text-surgery helpers: find one top-level block by UUID or text, replace text exactly once
  (anything else fails the test), add a note or wire.
- A small `git` wrapper.

### [`tests/test_kicad_netcheck.py`](tests/test_kicad_netcheck.py): does the comparator give the right verdict?
1. **Unit tests (no KiCad).** `COMPS`/`NETS` describe a tiny made-up circuit and `mk_xml` turns
   it into netlist XML. Each test makes one deliberate change and asserts the verdict:
   - reordering: PASS
   - renaming a net: WARN
   - moving a pin to another net, merging nets, disconnecting a pin, changing a value or
     footprint, deleting a part, changing a UUID: FAIL, with a specific message (the exact
     per-net lines are asserted, including the summary form for large nets)
2. **ERC tests:** the same idea with made-up ERC reports. A *new* violation fails even when
   the total count is unchanged.
3. **Integration tests (real KiCad, copy of the real project):** each makes one text edit to
   `power.kicad_sch`, exports, and compares with the untouched copy.
   - Must PASS: add a note, change a wire's line style, split a wire, a correct grid snap
     (symbol plus its wire ends).
   - Must FAIL: a wire end moved off its pin, a label renamed onto another net, a value
     changed, a symbol deleted, a symbol moved without its wires.
   - Corruption: KiCad's lenient behaviour is recorded as a fact, and validation must catch it.

> **TL;DR:** Proves the comparator gives the right verdict, first on handmade netlists, then
> on real edits to a copy of the project, including edits that must be caught.

### [`tests/test_sch_inspect.py`](tests/test_sch_inspect.py): is the pin math right?
The printed CLI output is not tested; the logic underneath it is.
1. **Parser:** quoted strings, parentheses inside strings, unbalanced input rejected, every
   project sheet parses.
2. **Math:** grid snapping and number formatting; rotation and mirror examples worked out by hand.
3. **KiCad ground truth (the important one):** builds a schematic with two asymmetric symbols
   in all 12 rotation/mirror combinations. It puts a uniquely named label where the tool
   *thinks* each pin ends, and asks KiCad which net each pin landed on. All 240 must match.
   Two deliberately wrong formulas must produce mismatches, which proves the test can fail.
4. **Real project:** every pin KiCad calls connected has something at its computed position;
   every pin KiCad calls unconnected has nothing there (apart from a no-connect flag).

> **TL;DR:** Proves the pin-position math matches KiCad's behaviour, both on purpose-built
> cases and on our real project.

### [`tests/test_sch_audit.py`](tests/test_sch_audit.py): are the rules and the declared-change model right?
1. **Rules on handmade netlists:** split names (including a label with `/` in its text),
   isolated nets, stable and distinct ERC ids.
2. **Ratchet:** all-known passes; new fails; resolved fails until pruned; baseline format.
3. **Declared changes:** the expected netlist is exactly "before + the declared merges"; an
   extra merge, a missing merge, and ten kinds of malformed spec are all refused.
4. **Real KiCad:** on a copy of the project, a split net is created (the audit must report
   it), then fixed with `sch_edit.py` (the finding must disappear, and the netlist must equal
   the before netlist plus exactly the declared merge). Also: the audit is deterministic.

> **TL;DR:** Proves the audit finds what it claims, the ratchet refuses what it should, and a
> declared circuit change is checked exactly.

### [`tests/test_sch_edit.py`](tests/test_sch_edit.py): do the edits do exactly what they say?
1. **Unit:** each operation on a handwritten sheet: what changes, what stays byte-identical,
   CRLF kept, unparsable output refused without touching the file, missing targets refused,
   `--dry-run` writes nothing.
2. **Pin direction:** for every resistor and capacitor in the project, each pin's direction
   points at the other pin. A deliberately wrong direction table fails this test (checked).
3. **Label orientation:** every global label a person placed in KiCad (sheets as of commit
   `63c7f23`) must not point into its own wire/pin, and at least 20 must match the computed
   orientation exactly. A flipped convention fails on 30 labels (checked).
4. **KiCad's save order:** every project sheet is in that order; taking *any* item out of a
   KiCad-saved sheet and inserting it again reproduces the file byte for byte (300+ items;
   the old "append at the end" rule fails most of them, checked); whole groups removed and
   re-inserted in random order rebuild the file exactly; unordered sheets and unobserved
   kinds are refused.
5. **Real KiCad:** remove a no-connect flag and put a global label on that pin in a copy of
   the project; KiCad must put the pin on that net, and nothing else may change.
   The same with `--stub`: a junction placed on the would-be wire is refused, and the
   shortest free stub connects the pin to the label's net.

> **TL;DR:** Proves each edit changes exactly what it claims, and KiCad agrees.

### [`tests/test_workflow.py`](tests/test_workflow.py): does the whole cycle and the hook behave?
Builds a throwaway git repo containing a copy of the project, the tools and the hook, with
the hook enabled and a placeholder git identity. Every test gets a fresh clone and runs the
real commands and real `git commit`s:
- `snapshot` refuses uncommitted changes; with `--from-head` it accepts them only in the
  declared files, and "before" is HEAD's circuit.
- `check` passes when nothing changed and fails on scope violations, corrupt sheets, or a
  grid batch that does not reduce off-grid points. A stale snapshot (HEAD moved) is an
  error with no verdict printed.
- `status` reports "identical to HEAD" for a cosmetic edit and names a changed value,
  and writes no batch files.
- `report` refuses after a failed check, or when a file changed after the check.
- A declared circuit batch passes, reports and commits; doing a different change, or none,
  fails. `--kind circuit` and `--expect` must go together. `--files` widens the scope.
- The hook:
  - rejects an undeclared circuit change, a wrong hash in the message, and a corrupt staged sheet;
  - accepts a declared circuit change;
  - ignores commits without schematics;
  - checks the **staged** content, not the working folder (tested in both directions);
  - enforces the audit ratchet: a new finding is rejected until accepted, a fixed one until pruned.

> **TL;DR:** Runs the whole snapshot → check → report → commit cycle and the hook in a
> throwaway repo, including the ways it must refuse.

### [`tests/test_docs.py`](tests/test_docs.py): are the docs still true?
Fails when this README misses a Python file in this folder, when [`../README.md`](../README.md)
misses an item in `hardware/`, when a relative link in either README is broken, or when the
skill or the hook name a tool path that does not exist. It also checks that `.gitattributes`
keeps the hook and every `.sh` script LF: with `core.autocrlf=true` they would otherwise be
checked out with CRLF and fail under Linux/WSL. It does not need kicad-cli.

> **TL;DR:** Turns "remember to update the docs" into a failing test.

### Related files outside this folder
- [`../../.githooks/commit-msg`](../../.githooks/commit-msg): the hook. For commits that stage
  `.kicad_sch` files or the audit baseline it validates the sheets, runs the audit ratchet,
  adds or verifies `Netlist-SHA256:`, and rejects circuit changes not declared with
  `Intentional-Circuit-Change:`.
- [`../../.claude/skills/kicad-schematic-refactor/SKILL.md`](../../.claude/skills/kicad-schematic-refactor/SKILL.md):
  the step-by-step procedure an LLM follows (workflow B below, in detail).
- [`../KiCAD/netcheck_reports/`](../KiCAD/netcheck_reports/): committed audit reports, one per approved batch.

## Workflows

### A. A person editing in KiCad (everyday work)
1. Edit in KiCad, save, and close the schematic. KiCad saves **every** sheet of the project;
   sheets you did not touch may change order only, which is harmless.
2. `python hardware/tools/kicad_netcheck.py status`: does the circuit still equal HEAD's?
   It lists each changed net with the pins that moved. A layout tidy-up must say
   "identical to HEAD". If it does not, the drawing changed the circuit (e.g. a resistor
   drawn in series instead of as a pull-up).
3. `git add` and `git commit` as usual. The hook validates the staged sheets, compares the
   staged circuit with HEAD, and adds the `Netlist-SHA256:` line.
4. If you *meant* to change the circuit, add `Intentional-Circuit-Change: <why>` to the
   message. Without it, the commit is rejected and the hook lists the differences.
5. Optional, for the full report (ERC, PDFs, committed audit report):
   `snapshot --from-head --batch <slug> --sheets <the sheets you edited>`, then `check`, `report`.
   Do **not** run `check` without a snapshot of your own: a snapshot left by an earlier batch
   is refused as stale.

### B. A cosmetic cleanup by an LLM (or by hand, with the paperwork)
1. Preconditions: right branch, clean `hardware/KiCAD`, KiCad closed, hook active.
2. `snapshot --batch <slug> --sheets <sheet> --kind <grid|layout|labels|annotate|other>`
   (one batch, one sheet, one kind of change).
3. Edit, using `sch_inspect.py` for every coordinate. Moving a symbol means moving everything
   attached to its pins by the same offset.
4. `check`. On FAIL, repair at most 3 times, then revert.
5. Review the before/after PDFs; a person approves or rejects.
6. If approved: `report --decision approved`, then commit the sheet plus the report with the
   two lines `report` prints. If rejected:
   `git restore --source=HEAD --staged --worktree -- <sheet>`.

### C. A real circuit change
Never mix it into a cosmetic batch. Make it its own commit carrying
`Intentional-Circuit-Change: <reason>`, so history shows exactly when the circuit changed.

With the paperwork (how the LLM does it, and recommended for anyone):
1. Write a spec with the description and the merges, each listing one pin from every net
   that must be joined and the joined net's name, e.g.
   `{"description": "...", "merges": [{"name": "ESP_IO0", "why": "...", "pins": ["Q16.3", "U1.25"]}],
   "no_connect_removed": ["U1.25"]}`. `snapshot` refuses specs that do not fit the current
   netlist (unknown pin, pins already joined, a net in two merges, ...).
2. `snapshot --kind circuit --expect spec.json --sheets ... [--files hardware/KiCAD/audit_baseline.json]`
3. Edit (e.g. with `sch_edit.py`), then `sch_audit.py prune` if the change fixes findings.
4. `check`: passes only if the result is exactly the declared change.
5. `report`, then commit with the three trailer lines it prints.

## What a valid schematic commit looks like
- **Cosmetic:** the hook adds `Netlist-SHA256:` (or verifies it if you wrote one). Batches from
  workflow B also carry `Netcheck-Report: <path>`.
- **Circuit change:** additionally `Intentional-Circuit-Change: <reason>`.
- Commits without `.kicad_sch` files are not affected by the hook.

## Limits (by design, or known)
- **What the hash ignores:** graphics, text and positions. That is the point: it only sees the circuit.
- **Net renames:** `check` warns about them, but **the hook does not**. A renamed net passes
  the hook without comment.
- **ERC:** `check` compares ERC before/after. The hook sees ERC only through the audit
  ratchet, and only once [`../KiCAD/audit_baseline.json`](../KiCAD/audit_baseline.json) exists.
- **The audit is not a design review:** it knows only the rules written in `sch_audit.py`.
- **Bypass:** `git commit --no-verify` skips the hook. The skill never uses it.
- **KiCad is trusted:** everything rests on kicad-cli's netlist being right. Sheet validation
  exists because that trust has known limits.
- **Single project:** the tools are set up for `hardware/KiCAD/jpod-v1.0` (constants at the top
  of `kicad_netcheck.py`).
