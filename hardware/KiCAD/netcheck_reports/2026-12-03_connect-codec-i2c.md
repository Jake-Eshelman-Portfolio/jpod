# Netcheck report: connect-codec-i2c

- Decision: **approved** (connections approved by the user in session (pin-map / datasheet matched); result verified equal to the declared merges)
- Batch kind: `circuit`; declared sheets: `audio.kicad_sch`
- Branch `ai-prototyping`, start commit `85a78779cb38b5fd5f93aacdf62f9b35e00c974a`
- Snapshot 2026-12-03T19:27:05-06:00; check 2026-12-03T19:27:14-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `f5c148d07f6a48368808f476257f713c789549e23bd3270e4f5d71e01365e4c4`
- Netlist SHA-256 after:  `49b14942ff663b32fd47b372f5b7d9e53b405b7bfc5d716d1b7d06f909957b72`
- ERC violations: 59 -> 57
- Audit findings: 91 (all known to the baseline)

## Intended circuit change

connect the audio codec I2C (SCL/SDA) to the shared ESP32 I2C bus

Verified: the after netlist equals the before netlist with exactly these merges (expected SHA-256 `49b14942ff663b32fd47b372f5b7d9e53b405b7bfc5d716d1b7d06f909957b72`).

| Joined net | Nets before | Why |
|---|---|---|
| `SCL` | `/audio/SCL`, `SCL` | hardware/pinmap.md: I2C SCL shared by codec and fuel gauge |
| `SDA` | `/audio/SDA`, `SDA` | hardware/pinmap.md: I2C SDA shared by codec and fuel gauge |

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
| `hardware/KiCAD/audit_baseline.json` | `5561629da13c6d551d79041b76e41ab357098652` | `92f81b4f3632522a601f5ded510940850071064f` |
| `hardware/KiCAD/jpod-v1.0/audio.kicad_sch` | `26802bb1e6cc6d264a91fd2feea68c47d9e5a829` | `c55c302b5a5e0339e2972c6517623a7efc5a1851` |

## Notes from the check

- intended circuit change: 2 declared merge(s); everything else must be unchanged
- ERC resolved warning 'same_local_global_label' on /power/: Global Label 'SCL'; Label 'SCL' (x1)
- ERC resolved warning 'same_local_global_label' on /power/: Global Label 'SDA'; Label 'SDA' (x1)
