# helper_scripts — netlist invariant for schematic refactors

Snapshot the netlist, let AI tidy the schematic, snapshot again, diff.
An empty diff means every pin is still connected to the same pins.

Snapshots are small sorted text files (gitignored), one net per line:

```
[parts]
C16    0.1uF    Capacitor_SMD:C_0603_1608Metric
[nets]
+3V3: C1.2 C2.2 C16.2 U1.2
```

```
python ai_refactor_setup.py                 # once: checks for kicad-cli
python generate-netlist.py --label before   # snapshot -> ../invariants/
# ... AI makes readability/wiring changes ...
python check_refactor.py                    # = generate --label after + dif-netlists + ERC
                                            #   (--parity also checks the PCB, once layout has started); ERC fails on any warning:
                                            #   start from zero warnings (exclude accepted ones in KiCad's ERC dialog)
python dif-netlists.py                      # newest *_before vs newest snapshot
python dif-netlists.py --archive            # on PASS, moves snapshots to invariants/archive/
```

`dif-netlists.py` exits 0 on PASS and 1 on FAIL. Renaming a labelled net fails; auto-named nets
(`Net-(R5-Pad1)`) renaming is only a warning (`--strict-names` makes it fail). Changes to values, footprints and DNP/exclude flags fail.
Ask the AI not to re-annotate (renumber refs), or the diff will be noise.

Tests (sandbox fixtures only, nothing touches the real schematic):
`python -m unittest discover tests`

If a refactor goes wrong: close KiCad, then `python revert_kicad_refactor.py` (backs up the current files to `invariants/reverted/`, then restores the KiCad files from the last commit).

## Rules for AI refactors

- Don't re-annotate: reference designators (R5, U3…) must not change.
- Don't rename labels or pins; geometry/layout changes only for now.
- Keep every pin's **number**; pins may move, be regrouped or restyled freely.
- When changing a symbol, edit it in the project library (`KiCAD/jpod-v1.0/library/`)
  **and** the copy embedded in the `.kicad_sch` (`lib_symbols`), so "update from
  library" doesn't undo it.
- Close KiCad while files are being edited, then reopen.
- Finish with `python check_refactor.py`; revert with `revert_kicad_refactor.py` on FAIL.

## Maintenance

These scripts are also described in the `kicad-refactor` Claude skill; update both when anything here changes.
