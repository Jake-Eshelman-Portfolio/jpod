# Netcheck report: connect-spi

- Decision: **approved** (connections approved by the user in session (pin-map / datasheet matched); result verified equal to the declared merges)
- Batch kind: `circuit`; declared sheets: `display.kicad_sch`, `storage.kicad_sch`
- Branch `ai-prototyping`, start commit `3243926783568ba78a7e594891294b6cea42852c`
- Snapshot 2026-12-03T19:27:59-06:00; check 2026-12-03T19:28:09-06:00; kicad-cli `10.0.6`
- Result: **PASS**
- Netlist SHA-256 before: `49b14942ff663b32fd47b372f5b7d9e53b405b7bfc5d716d1b7d06f909957b72`
- Netlist SHA-256 after:  `368ab21ca9740a6afacc9c6fe6c62c5389e896685c5bb4cbeafc0d00b76acf21`
- ERC violations: 57 -> 39
- Audit findings: 55 (all known to the baseline)

## Intended circuit change

connect the LCD and SD card SPI bus, chip selects and LCD D/C to the ESP32

Verified: the after netlist equals the before netlist with exactly these merges (expected SHA-256 `368ab21ca9740a6afacc9c6fe6c62c5389e896685c5bb4cbeafc0d00b76acf21`).

| Joined net | Nets before | Why |
|---|---|---|
| `SPI_CLK` | `/display/SPI_CLK`, `/storage/SPI_CLK`, `SPI_CLK` | hardware/pinmap.md: shared SPI clock |
| `MOSI` | `/display/MOSI`, `/storage/MOSI`, `MOSI` | hardware/pinmap.md: shared SPI MOSI |
| `MISO` | `/storage/MISO`, `MISO` | hardware/pinmap.md: SD card MISO |
| `SD_CS` | `/storage/SD_CS`, `SD_CS` | hardware/pinmap.md: SD chip select |
| `LCD_CS` | `/display/LCD_CS`, `/storage/LCD_CS`, `LCD_CS` | hardware/pinmap.md: LCD chip select (also on SPI debug header J2.5) |
| `LCD_DC` | `/display/LCD_DC`, `/storage/LCD_DC`, `LCD_DC` | hardware/pinmap.md: LCD data/command (also on SPI debug header J2.6) |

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
| `hardware/KiCAD/audit_baseline.json` | `92f81b4f3632522a601f5ded510940850071064f` | `08c505256401fed2b239b64bd18c75239fa6cad3` |
| `hardware/KiCAD/jpod-v1.0/display.kicad_sch` | `d7165d625dbf57c80c293fbe11a20cd2492a3b2a` | `ddab70b0df6eaefa6c51da820332e8d4f7000d23` |
| `hardware/KiCAD/jpod-v1.0/storage.kicad_sch` | `7e98a101038e34e746d537f756e9201e0ed62454` | `a6252d1f45a45bbf98762937827c1eb140d62f52` |

## Notes from the check

- intended circuit change: 6 declared merge(s); everything else must be unchanged
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'LCD_CS' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'LCD_DC' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'MISO' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'MOSI' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'SD_CS' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Global Label 'SPI_CLK' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Label 'LCD_CS' (x2)
- ERC resolved warning 'isolated_pin_label' on /: Label 'LCD_DC' (x2)
- ERC resolved warning 'isolated_pin_label' on /: Label 'MOSI' (x1)
- ERC resolved warning 'isolated_pin_label' on /: Label 'SPI_CLK' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'LCD_CS'; Label 'LCD_CS' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'LCD_DC'; Label 'LCD_DC' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'MISO'; Label 'MISO' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'MOSI'; Label 'MOSI' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'SD_CS'; Label 'SD_CS' (x1)
- ERC resolved warning 'same_local_global_label' on /mcu/: Global Label 'SPI_CLK'; Label 'SPI_CLK' (x1)
