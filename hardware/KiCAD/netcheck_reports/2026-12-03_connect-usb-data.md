# Netcheck report: connect-usb-data

- Decision: **approved** (connections approved by the user in session (pin-map / datasheet matched); result verified equal to the declared merges)
- Batch kind: `circuit`; declared sheets: `power.kicad_sch`, `usb_uart.kicad_sch`
- Branch `ai-prototyping`, start commit `6f1ffc15ef246149cec888fbe8dde32eed842087`
- Snapshot 2026-12-03T19:32:28-06:00; check 2026-12-03T19:32:38-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `2f27b4c941711410ae06374e2081a032c5d205becece8fb53f2c3451215e5481`
- Netlist SHA-256 after:  `053e6a7e92d1a72baa5b022ca0a9df86038e049987976e3e1b391d5a0a87447e`
- ERC violations: 29 -> 25
- Audit findings: 27 (all known to the baseline)

## Intended circuit change

connect CP2102N USB D+/D- to the USBLC6 ESD-protected lines (USB_DP/USB_DN)

Verified: the after netlist equals the before netlist with exactly these merges (expected SHA-256 `053e6a7e92d1a72baa5b022ca0a9df86038e049987976e3e1b391d5a0a87447e`).

| Joined net | Nets before | Why |
|---|---|---|
| `USB_DP` | `/power/D+`, `/usb_uart/I/01` | U14 pin 3 is D+; U8 I/O1 protected side (pin 6) carries D+ |
| `USB_DN` | `/power/D-`, `/usb_uart/I/02` | U14 pin 4 is D-; U8 I/O2 protected side (pin 4) carries D- |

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
| `hardware/KiCAD/audit_baseline.json` | `8577d87ff0857ba9e4a75c39e6605dbb7feefbe9` | `af459f62fa34bc2bc9227d259150a02d2c7a8c7a` |
| `hardware/KiCAD/jpod-v1.0/power.kicad_sch` | `f4606b59f136b579472096630ae39c801bd25e18` | `35e1c0b620673cc4d5b54351a7ec0a7e958c04c0` |
| `hardware/KiCAD/jpod-v1.0/usb_uart.kicad_sch` | `60c149cf301e72d01b6e38702f64625c081c8a83` | `ed41711e1473d13b49eabd0ee5dd28126edb9a8b` |

## Notes from the check

- intended circuit change: 2 declared merge(s); everything else must be unchanged
- ERC resolved warning 'isolated_pin_label' on /: Label 'D+' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Label 'D-' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Label 'I/01' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Label 'I/02' (x1)
