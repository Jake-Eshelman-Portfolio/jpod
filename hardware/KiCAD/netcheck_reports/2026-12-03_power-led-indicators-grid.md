# Netcheck report: power-led-indicators-grid

- Decision: **approved** (Approved by the user in session review: pilot grid snap of LED indicator block)
- Batch kind: `grid`; declared sheets: `power.kicad_sch`
- Branch `ai-prototyping`, start commit `6177093e09ab30e17c22189a353fe0c0b567ea4e`
- Snapshot 2026-12-03T16:37:32-06:00; check 2026-12-03T16:45:47-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `3e1373a597eedbaed8d0653ffed96184229aa04f85e647f899ca9aea68bc3099`
- Netlist SHA-256 after:  `3e1373a597eedbaed8d0653ffed96184229aa04f85e647f899ca9aea68bc3099`
- ERC violations: 69 -> 69

## Off-grid connection points

| Sheet | Before | After |
|---|---:|---:|
| audio.kicad_sch | 232 | 232 |
| display.kicad_sch | 61 | 61 |
| input.kicad_sch | 71 | 71 |
| jpod-v1.0.kicad_sch | 0 | 0 |
| mcu.kicad_sch | 0 | 0 |
| power.kicad_sch | 217 | 201 |
| storage.kicad_sch | 114 | 114 |
| usb_uart.kicad_sch | 52 | 52 |

## Changed files (git blob ids)

Verify with `git rev-parse <commit>:<path>`: the before id matches the start commit and
the after id matches the commit that carries this report.

| File | Before blob | After blob |
|---|---|---|
| `hardware/KiCAD/jpod-v1.0/power.kicad_sch` | `175c097354d1d1f3894d5045af31395dba00e276` | `c54c0980a67213e0c4ebdd6f29780f3974255bef` |
