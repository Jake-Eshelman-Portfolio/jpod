# Netcheck report: connect-esp-io0

- Decision: **approved** (connections approved by the user in session (pin-map / datasheet matched); result verified equal to the declared merges)
- Batch kind: `circuit`; declared sheets: `mcu.kicad_sch`, `usb_uart.kicad_sch`
- Branch `ai-prototyping`, start commit `11e0021d1e90192289db1adebcd73b651d549e3d`
- Snapshot 2026-12-03T19:31:52-06:00; check 2026-12-03T19:32:02-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `86164e52c7103afa09acccff82ce5666797571fd617c2d26cbdc5b01efa70b97`
- Netlist SHA-256 after:  `2f27b4c941711410ae06374e2081a032c5d205becece8fb53f2c3451215e5481`
- ERC violations: 30 -> 29
- Audit findings: 35 (all known to the baseline)

## Intended circuit change

connect the auto-program transistor Q16 to ESP32 IO0 (boot strap)

Verified: the after netlist equals the before netlist with exactly these merges (expected SHA-256 `2f27b4c941711410ae06374e2081a032c5d205becece8fb53f2c3451215e5481`).

| Joined net | Nets before | Why |
|---|---|---|
| `ESP_IO0` | `/usb_uart/ESP_IO0`, `unconnected-(U1-IO0-Pad25)` | Q16 collector pulls IO0 low for download mode |

No-connect flag removed: `U1.25`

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
| `hardware/KiCAD/audit_baseline.json` | `84450d91044955d453dd785da5de01eadc556b69` | `8577d87ff0857ba9e4a75c39e6605dbb7feefbe9` |
| `hardware/KiCAD/jpod-v1.0/mcu.kicad_sch` | `df7528fc5247e0695f69e1c146672d4c4c5e1472` | `71ca31e6cfcc39a824eaa447e843e59166812cce` |
| `hardware/KiCAD/jpod-v1.0/usb_uart.kicad_sch` | `496d5df7058ec63b561ca45ec0bf788328ad090e` | `60c149cf301e72d01b6e38702f64625c081c8a83` |

## Notes from the check

- intended circuit change: 1 declared merge(s); everything else must be unchanged
- ERC resolved warning 'isolated_pin_label' on /: Label 'ESP_IO0' (x1)
