# Netcheck report: connect-buttons

- Decision: **approved** (connections approved by the user in session (pin-map matched); result verified equal to the declared merges)
- Batch kind: `circuit`; declared sheets: `input.kicad_sch`
- Branch `ai-prototyping`, start commit `63c7f23f356bcc5d8dbb2630e2c0676ae62c4401`
- Snapshot 2026-12-03T19:24:08-06:00; check 2026-12-03T19:24:17-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `3e1373a597eedbaed8d0653ffed96184229aa04f85e647f899ca9aea68bc3099`
- Netlist SHA-256 after:  `f5c148d07f6a48368808f476257f713c789549e23bd3270e4f5d71e01365e4c4`
- ERC violations: 69 -> 59
- Audit findings: 95 (all known to the baseline)

## Intended circuit change

connect the five buttons on the input sheet to the ESP32 (local labels -> global)

Verified: the after netlist equals the before netlist with exactly these merges (expected SHA-256 `f5c148d07f6a48368808f476257f713c789549e23bd3270e4f5d71e01365e4c4`).

| Joined net | Nets before | Why |
|---|---|---|
| `BTN_UP` | `/input/BTN_UP`, `BTN_UP` | hardware/pinmap.md: BTN_UP -> U1.6 |
| `BTN_DOWN` | `/input/BTN_DOWN`, `BTN_DOWN` | hardware/pinmap.md: BTN_DOWN -> U1.7 |
| `BTN_LEFT` | `/input/BTN_LEFT`, `BTN_LEFT` | hardware/pinmap.md: BTN_LEFT -> U1.4 |
| `BTN_RIGHT` | `/input/BTN_RIGHT`, `BTN_RIGHT` | hardware/pinmap.md: BTN_RIGHT -> U1.5 |
| `BTN_SEL` | `/input/BTN_SEL`, `BTN_SEL` | hardware/pinmap.md: BTN_SEL -> U1.8 |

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
| `hardware/KiCAD/audit_baseline.json` | `26714a4fec6005c89ab6b7b3bb03a63c6b6c5a7a` | `5561629da13c6d551d79041b76e41ab357098652` |
| `hardware/KiCAD/jpod-v1.0/input.kicad_sch` | `29919e40e359daeeccfe2977d5b761e10d8acf76` | `a4159e87776768f1fd746b9241b89c4d7417f216` |

## Notes from the check

- intended circuit change: 5 declared merge(s); everything else must be unchanged
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'BTN_DOWN' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'BTN_LEFT' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'BTN_RIGHT' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'BTN_SEL' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'BTN_UP' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'BTN_DOWN'; Label 'BTN_DOWN' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'BTN_LEFT'; Label 'BTN_LEFT' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'BTN_RIGHT'; Label 'BTN_RIGHT' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'BTN_SEL'; Label 'BTN_SEL' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'BTN_UP'; Label 'BTN_UP' (x1)
