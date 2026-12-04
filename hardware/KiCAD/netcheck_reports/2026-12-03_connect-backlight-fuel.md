# Netcheck report: connect-backlight-fuel

- Decision: **approved** (connections approved by the user in session (pin-map / datasheet matched); result verified equal to the declared merges)
- Batch kind: `circuit`; declared sheets: `display.kicad_sch`, `power.kicad_sch`
- Branch `ai-prototyping`, start commit `366fe95a8af5298282a35d60fe14399f9d0f2cd3`
- Snapshot 2026-12-03T19:28:38-06:00; check 2026-12-03T19:28:48-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `368ab21ca9740a6afacc9c6fe6c62c5389e896685c5bb4cbeafc0d00b76acf21`
- Netlist SHA-256 after:  `bad019139df6f898f4b3303f666a506372199a4b07dac40a3c75d67deb088fb3`
- ERC violations: 39 -> 33
- Audit findings: 43 (all known to the baseline)

## Intended circuit change

connect LCD backlight control and fuel-gauge ALERT to the ESP32

Verified: the after netlist equals the before netlist with exactly these merges (expected SHA-256 `bad019139df6f898f4b3303f666a506372199a4b07dac40a3c75d67deb088fb3`).

| Joined net | Nets before | Why |
|---|---|---|
| `BACKLIGHT` | `/display/BACKLIGHT`, `BACKLIGHT` | hardware/pinmap.md: backlight PWM -> Q1 gate resistor R11 |
| `FUEL` | `/power/FUEL`, `FUEL` | hardware/pinmap.md: MAX17048 ~ALERT -> ESP32 (optional per pin map; user chose to connect) |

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
| `hardware/KiCAD/audit_baseline.json` | `08c505256401fed2b239b64bd18c75239fa6cad3` | `a08fb6b995b4ba3263865c9b226c86aca9a225c4` |
| `hardware/KiCAD/jpod-v1.0/display.kicad_sch` | `ddab70b0df6eaefa6c51da820332e8d4f7000d23` | `d351b9236794c321b1243037b5ec6dca3d297dcc` |
| `hardware/KiCAD/jpod-v1.0/power.kicad_sch` | `c54c0980a67213e0c4ebdd6f29780f3974255bef` | `f4606b59f136b579472096630ae39c801bd25e18` |

## Notes from the check

- intended circuit change: 2 declared merge(s); everything else must be unchanged
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'BACKLIGHT' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'FUEL' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Label 'BACKLIGHT' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Label 'FUEL' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'BACKLIGHT'; Label 'BACKLIGHT' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'FUEL'; Label 'FUEL' (x1)
