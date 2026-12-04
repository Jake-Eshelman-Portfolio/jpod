# Hardware

An index of this folder: one line per item, with details in the linked files. When you
add, move or remove something here, update its line. `hardware/tools/tests/test_docs.py`
fails when a link breaks.

| Item | What it is |
|---|---|
| [`block_diagram.md`](block_diagram.md) | Mermaid block diagram of the board's subsystems (USB, power, MCU, audio, display, storage, input) |
| [`pinmap.md`](pinmap.md) | ESP32-WROVER-E-N16R8 pin plan: which GPIO goes where |
| [`schematic_checks_todo.md`](schematic_checks_todo.md) | Open schematic review items |
| [`jpod_breadboard.png`](jpod_breadboard.png) | Wiring diagram of the breadboard prototype: ESP32-DevKitC, 2" TFT, microSD breakout, 5 buttons with pull-ups |
| [`BOM/BOM.md`](BOM/BOM.md) | Part selection record and availability notes for the two BOM CSVs in [`BOM/`](BOM/) |
| [`KiCAD/jpod-v1.0/`](KiCAD/jpod-v1.0/) | The KiCad 10 project. Root sheet `jpod-v1.0.kicad_sch` with sub-sheets power, usb_uart, mcu, audio, display, storage, input; custom library in `library/` (status: [`library/symbol_checklist.md`](KiCAD/jpod-v1.0/library/symbol_checklist.md)) |
| [`KiCAD/netcheck_reports/`](KiCAD/netcheck_reports/) | Committed audit reports, one per approved schematic cleanup batch |
| [`tools/`](tools/README.md) | Schematic tools: netlist-equivalence check, geometry inspector, tests, workflows. **Read its README before editing schematics.** |

Schematic commits are checked by a git hook. Enable it once per clone with
`git config core.hooksPath .githooks`; see [`tools/README.md`](tools/README.md).
