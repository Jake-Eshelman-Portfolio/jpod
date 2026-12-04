# Netcheck report: connect-esp-en

- Decision: **approved** (connections approved by the user in session (pin-map / datasheet matched); result verified equal to the declared merges)
- Batch kind: `circuit`; declared sheets: `mcu.kicad_sch`, `audio.kicad_sch`, `display.kicad_sch`, `usb_uart.kicad_sch`
- Branch `ai-prototyping`, start commit `c3e7a6d559141e4dee71287f4c973b51aed51b23`
- Snapshot 2026-12-03T19:29:18-06:00; check 2026-12-03T19:29:29-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `bad019139df6f898f4b3303f666a506372199a4b07dac40a3c75d67deb088fb3`
- Netlist SHA-256 after:  `86164e52c7103afa09acccff82ce5666797571fd617c2d26cbdc5b01efa70b97`
- ERC violations: 33 -> 30
- Audit findings: 37 (all known to the baseline)

## Intended circuit change

rename EN to ESP_EN; connect the auto-reset transistor and the LCD reset to it

Verified: the after netlist equals the before netlist with exactly these merges (expected SHA-256 `86164e52c7103afa09acccff82ce5666797571fd617c2d26cbdc5b01efa70b97`).

| Joined net | Nets before | Why |
|---|---|---|
| `ESP_EN` | `/display/EN`, `/usb_uart/ESP_EN`, `EN` | Q17 collector pulls EN for auto-reset; LCD RST tied to EN per pinmap.md (user decision) |

## Off-grid connection points

| Sheet | Before | After |
|---|---:|---:|
| audio.kicad_sch | 232 | 232 |
| display.kicad_sch | 61 | 61 |
| input.kicad_sch | 71 | 71 |
| jpod-v1.0.kicad_sch | 0 | 0 |
| mcu.kicad_sch | 0 | 0 |
| power.kicad_sch | 201 | 201 |
| storage.kicad_sch | 114 | 114 |
| usb_uart.kicad_sch | 52 | 52 |

## Changed files (git blob ids)

Verify with `git rev-parse <commit>:<path>`: the before id matches the start commit and
the after id matches the commit that carries this report.

| File | Before blob | After blob |
|---|---|---|
| `hardware/KiCAD/audit_baseline.json` | `a08fb6b995b4ba3263865c9b226c86aca9a225c4` | `84450d91044955d453dd785da5de01eadc556b69` |
| `hardware/KiCAD/jpod-v1.0/audio.kicad_sch` | `c55c302b5a5e0339e2972c6517623a7efc5a1851` | `184ed815449c2c1c00a56744e5d1be574bbb7b9a` |
| `hardware/KiCAD/jpod-v1.0/display.kicad_sch` | `d351b9236794c321b1243037b5ec6dca3d297dcc` | `87e73a0464740528056bfb94f5eeaef53dacd9ca` |
| `hardware/KiCAD/jpod-v1.0/mcu.kicad_sch` | `fdd13cb0ea38c917a3d5f1132dfe83eaf6f0f644` | `df7528fc5247e0695f69e1c146672d4c4c5e1472` |
| `hardware/KiCAD/jpod-v1.0/usb_uart.kicad_sch` | `916b685072ae5c41f40ddd24abc4c0d036647dec` | `496d5df7058ec63b561ca45ec0bf788328ad090e` |

## Notes from the check

- intended circuit change: 1 declared merge(s); everything else must be unchanged
- ERC resolved warning 'isolated_pin_label' on /: Label 'EN' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Label 'ESP_EN' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'EN'; Label 'EN' (x1)
