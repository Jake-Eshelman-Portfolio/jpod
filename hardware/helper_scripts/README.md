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
python check_refactor.py                    # = generate --label after + dif-netlists
python dif-netlists.py                      # newest *_before vs newest snapshot
python dif-netlists.py --archive            # on PASS, moves snapshots to invariants/archive/
```

`dif-netlists.py` exits 0 on PASS and 1 on FAIL. Net renames with the same pins are
warnings only (`--strict-names` makes them failures). Changes to values and footprints fail.
Ask the AI not to re-annotate (renumber refs), or the diff will be noise.

Tests (sandbox fixtures only, nothing touches the real schematic):
`python -m unittest discover tests`

If a refactor goes wrong: close KiCad, then `python revert_kicad_refactor.py` (backs up the current files to `invariants/reverted/`, then restores the KiCad files from the last commit).
