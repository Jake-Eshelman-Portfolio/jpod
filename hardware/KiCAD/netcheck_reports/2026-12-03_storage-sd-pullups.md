# Netcheck report: storage-sd-pullups

- Decision: **approved** (User chose 'Apply and commit' after reviewing the dry-run render; renames PU1->SD_DAT1 and PU2->SD_DAT2 accepted (the alternative 'keep PU1/PU2' was offered). Commit only if identical to the dry run: verified (byte-identical file, same hash).)
- Batch kind: `layout`; declared sheets: `storage.kicad_sch`
- Branch `ai-prototyping`, start commit `5bae4e047289b8be5278e01058f29376c17a72f4`
- Snapshot 2026-12-03T21:44:58-06:00; check 2026-12-03T21:45:05-06:00; kicad-cli `10.0.6`
- Result: **WARN**
- Netlist SHA-256 before: `4b5b52979ec6c56fee937d0706e8850402752bbb08ca27825e33b6db7df89d26`
- Netlist SHA-256 after:  `4b5b52979ec6c56fee937d0706e8850402752bbb08ca27825e33b6db7df89d26`
- ERC violations: 18 -> 18
- Audit findings: 18 (all known to the baseline)

## Off-grid connection points

| Sheet | Before | After |
|---|---:|---:|
| audio.kicad_sch | 232 | 232 |
| display.kicad_sch | 61 | 61 |
| input.kicad_sch | 71 | 71 |
| jpod-v1.0.kicad_sch | 0 | 0 |
| mcu.kicad_sch | 0 | 0 |
| power.kicad_sch | 201 | 201 |
| storage.kicad_sch | 114 | 0 |
| usb_uart.kicad_sch | 52 | 52 |

## Changed files (git blob ids)

Verify with `git rev-parse <commit>:<path>`: the before id matches the start commit and
the after id matches the commit that carries this report.

| File | Before blob | After blob |
|---|---|---|
| `hardware/KiCAD/jpod-v1.0/jpod-v1.0.kicad_pro` | `9fe43c7a5303b961d8aa3504b6dba9867a7ba3d6` | `9ff021127cc24158d9ec608482030b2d2ee815dd` |
| `hardware/KiCAD/jpod-v1.0/storage.kicad_sch` | `a6252d1f45a45bbf98762937827c1eb140d62f52` | `9ab1790428d38a703bf2af2aadc07e770d946326` |

## Accepted warnings

- net renamed: '/storage/PU2' -> '/storage/SD_DAT2' (pins J1.1, R5.1)
- net renamed: '/storage/PU1' -> '/storage/SD_DAT1' (pins J1.8, R8.1)
