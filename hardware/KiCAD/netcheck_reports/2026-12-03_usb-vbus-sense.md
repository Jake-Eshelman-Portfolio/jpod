# Netcheck report: usb-vbus-sense

- Decision: **approved** (connections approved by the user in session (pin-map / datasheet matched); result verified equal to the declared merges)
- Batch kind: `circuit`; declared sheets: `power.kicad_sch`, `usb_uart.kicad_sch`
- Branch `ai-prototyping`, start commit `8216db7279f9dd7461c781866ee93e7a39dd1503`
- Snapshot 2026-12-03T19:33:24-06:00; check 2026-12-03T19:33:34-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `053e6a7e92d1a72baa5b022ca0a9df86038e049987976e3e1b391d5a0a87447e`
- Netlist SHA-256 after:  `b47e39d8130bb5238632974fb1ed3eca983969ac47b591393d9a400e103c9e3e`
- ERC violations: 25 -> 23
- Audit findings: 23 (all known to the baseline)

## Intended circuit change

feed the CP2102N VBUS-sense divider from USB VBUS instead of VSYS

Verified: the after netlist equals the before netlist with exactly these merges (expected SHA-256 `b47e39d8130bb5238632974fb1ed3eca983969ac47b591393d9a400e103c9e3e`).

| Joined net | Nets before | Why |
|---|---|---|
| `USB_VBUS` | `/power/VBUS`, `VSYS` | CP2102N VBUS pin senses cable presence; VSYS is live on battery (user decision) |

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
| `hardware/KiCAD/audit_baseline.json` | `af459f62fa34bc2bc9227d259150a02d2c7a8c7a` | `b9521745a09955f62f81bd536ea22ccd6bf99c5f` |
| `hardware/KiCAD/jpod-v1.0/power.kicad_sch` | `35e1c0b620673cc4d5b54351a7ec0a7e958c04c0` | `2f31c4293d027b271aedf627005ea0241f4c1b30` |
| `hardware/KiCAD/jpod-v1.0/usb_uart.kicad_sch` | `ed41711e1473d13b49eabd0ee5dd28126edb9a8b` | `2cd4b32e9dc99e7802b1ddb2c2b8eaeb0c4f712d` |

## Notes from the check

- intended circuit change: 1 declared merge(s); everything else must be unchanged
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'VSYS' (x1)
- ERC resolved warning 'same_local_global_label' on /usb_uart/: Global Label 'VSYS'; Label 'VSYS' (x1)
