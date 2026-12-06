# Footprint pads with no symbol pin (ICs)

Date: 2026-12-05. Scope: The IC footprints that checks.py lists with pads no symbol pin uses: U2, U3, U4, U5, U14. Connectors (J3, P1) are out of scope.
Generated from `2026-12-05-unconnected-pads.json` by KiCad-auditor's `review.py render` (https://github.com/PaulBeggs/KiCad-auditor); every netlist claim and quote below was checked by `review.py check`. Edit the JSON, not this file.

| Finding | Subject | Status |
|---|---|---|
| [u2-pad4](#u2-pad4) | U2 TLV75518PDBVR (1.8 V LDO), pad 4 | OK |
| [u3-pads-4-15](#u3-pads-4-15) | U3 TLV320DAC3100IRHBT (audio DAC), pads 4 and 15 | OK |
| [u3-thermal-vias](#u3-thermal-vias) | U3 TLV320DAC3100IRHBT (audio DAC), thermal vias (pads 34 to 38) | PROBLEM |
| [u4-thermal-vias](#u4-thermal-vias) | U4 BQ24075RGTR (charger), thermal vias (pads 18 to 22) | PROBLEM |
| [u5-thermal-vias](#u5-thermal-vias) | U5 TPS63020DSJT (buck-boost), thermal vias (pads 16 to 30) | PROBLEM |
| [u5-pg-open](#u5-pg-open) | U5 TPS63020DSJT, PG (pin 14) unconnected | OK |
| [u14-pads-10-16](#u14-pads-10-16) | U14 CP2102N-A02-GQFN24R (USB-UART bridge), pads 10 and 16 | UNVERIFIED |

<a id="u2-pad4"></a>
## u2-pad4: U2 TLV75518PDBVR (1.8 V LDO), pad 4 (OK)

Pad 4 of the SOT-23-5 (DBV) package is NC, so leaving it without a symbol pin is correct. The other four pins match the DBV pin table.

**Schematic facts:**
- U2: footprint jpod:TLV75518PDBVR
- jpod:TLV75518PDBVR pad 4 (smd)
- U2.4: no such symbol pin
- U2.1: name IN, net +3V3
- U2.2: name GND, net GND
- U2.3: name EN, net +3V3
- U2.5: name OUT, net +1V8

**Datasheet:**
- tlv755p (TLV755P 500mA, Low-IQ , Small-Size, Low-Dropout Regulator datasheet (Rev. D)), page 3: "Figure 4-2. DBV Package, 5-Pin SOT-23 (Top View)"
- tlv755p (TLV755P 500mA, Low-IQ , Small-Size, Low-Dropout Regulator datasheet (Rev. D)), page 3: "NC — 4 4 2, 5 — No internal connection."
- tlv755p (TLV755P 500mA, Low-IQ , Small-Size, Low-Dropout Regulator datasheet (Rev. D)), page 3: "OUT 1 5 5 1 O Regulated output voltage pin."

**Reasoning:** The pin table's DBV column gives NC = 4 (no internal connection), IN = 1, GND = 2, EN = 3, OUT = 5. The symbol has exactly pins 1, 2, 3 and 5 with those names, and no pin 4.

<a id="u3-pads-4-15"></a>
## u3-pads-4-15: U3 TLV320DAC3100IRHBT (audio DAC), pads 4 and 15 (OK)

Pins 4 and 15 are NC on the DAC, so pads 4 and 15 correctly have no symbol pin.

**Schematic facts:**
- U3: footprint jpod:TLV320DAC3100IRHBT
- jpod:TLV320DAC3100IRHBT pad 4 (smd)
- jpod:TLV320DAC3100IRHBT pad 15 (smd)
- U3.4: no such symbol pin
- U3.15: no such symbol pin

**Datasheet:**
- tlv320dac3100 (TLV320DAC3100 Low-Power Stereo Audio DAC With	 Audio Processing 	 and Mono Class-D Speaker Amplifier  datasheet (Rev. C)), page 5: "NC 4, 15 I No connection"

**Reasoning:** The pin table lists pins 4 and 15 as NC (no connection). Nothing has to be connected to them, so a symbol without these pins is fine.

<a id="u3-thermal-vias"></a>
## u3-thermal-vias: U3 TLV320DAC3100IRHBT (audio DAC), thermal vias (pads 34 to 38) (PROBLEM)

The footprint's five thermal vias are numbered 34 to 38 instead of 33 (the exposed pad). KiCad gives a pad a net by its number, and no symbol pin has these numbers, so on the board the vias belong to no net: they are not connected to ground, which the datasheet requires.

**Schematic facts:**
- U3: footprint jpod:TLV320DAC3100IRHBT
- U3.33: name EP, net GND
- jpod:TLV320DAC3100IRHBT pad 33 (smd)
- jpod:TLV320DAC3100IRHBT pad 34 (thru_hole)
- jpod:TLV320DAC3100IRHBT pad 35 (thru_hole)
- jpod:TLV320DAC3100IRHBT pad 36 (thru_hole)
- jpod:TLV320DAC3100IRHBT pad 37 (thru_hole)
- jpod:TLV320DAC3100IRHBT pad 38 (thru_hole)
- U3.34: no such symbol pin
- U3.38: no such symbol pin
- Package_DFN_QFN:QFN-32-1EP_5x5mm_P0.5mm_EP3.45x3.45mm_ThermalVias pad 33 (thru_hole)
- Package_DFN_QFN:Texas_RHB0032E_VQFN-32-1EP_5x5mm_P0.5mm_EP3.45x3.45mm_ThermalVias pad 33 (thru_hole)

**Datasheet:**
- tlv320dac3100 (TLV320DAC3100 Low-Power Stereo Audio DAC With	 Audio Processing 	 and Mono Class-D Speaker Amplifier  datasheet (Rev. C)), page 100: "The TLV320DAC3100 thermal pad must be connected to analog output driver ground using multiple VIAS to minimize impedance between the device and ground."

**Reasoning:** Pad 33 (exposed pad, 3.45 x 3.45 mm at the centre) is on GND through symbol pin 33. The vias 34 to 38 are through-hole pads at (0, 0) and 1.475 mm from the centre, i.e. inside pad 33 (positions read from the footprint file; review.py checks their existence and type, not their position). Their numbers match no symbol pin, so they get no net. KiCad's own thermal-via footprints number every via like the exposed pad: both stock 5 x 5 mm QFN-32 thermal-via footprints use 33 for their through-hole pads.

| Option | Pros | Cons |
|---|---|---|
| Renumber pads 34-38 to 33 in jpod:TLV320DAC3100IRHBT | vias join GND automatically; same convention as KiCad's own footprints; smallest change | edits the project footprint library; the board must update the footprint afterwards |
| Use the stock Package_DFN_QFN:Texas_RHB0032E_VQFN-32-1EP_5x5mm_P0.5mm_EP3.45x3.45mm_ThermalVias | made for TI's RHB package (the IRHB in the part number); vias already numbered 33 | must first be compared pad by pad with the datasheet's land pattern; not done in this review |
| Delete the vias from the footprint and place ground vias in the PCB layout | full freedom in layout | easy to forget; the datasheet asks for multiple vias at the pad |
| Leave as is | no work | the vias are copper with no net inside a ground pad: not grounded, contrary to the datasheet |

**Recommendation:** Renumber pads 34-38 to 33 in jpod:TLV320DAC3100IRHBT, then update the footprint on the board. This is a footprint-library edit, which this checker does not make.

<a id="u4-thermal-vias"></a>
## u4-thermal-vias: U4 BQ24075RGTR (charger), thermal vias (pads 18 to 22) (PROBLEM)

Same as U3: the five thermal vias are numbered 18 to 22 instead of 17 (the exposed pad, on GND), so on the board they belong to no net.

**Schematic facts:**
- U4: footprint jpod:BQ24075RGTR
- U4.17: name EXP, net GND
- U4.8: name VSS, net GND
- jpod:BQ24075RGTR pad 17 (smd)
- jpod:BQ24075RGTR pad 18 (thru_hole)
- jpod:BQ24075RGTR pad 22 (thru_hole)
- U4.18: no such symbol pin
- U4.22: no such symbol pin

**Datasheet:**
- bq24075 (BQ2407x Standalone 1-Cell 1.5-A Linear Battery Charger with PowerPath datasheet (Rev. N)), page 9: "The thermal pad must be connected to the same potential as the VSS pin on the printed circuit board."

**Reasoning:** Pad 17 (exposed pad, 1.68 x 1.68 mm at the centre) is on GND, as is VSS (pin 8), which satisfies the datasheet for the pad itself. The vias 18 to 22 are through-hole pads at the centre and at (+/-0.58, +/-0.58) mm, i.e. inside pad 17 (positions read from the footprint file), with numbers no symbol pin has, so they get no net.

| Option | Pros | Cons |
|---|---|---|
| Renumber pads 18-22 to 17 in jpod:BQ24075RGTR | vias join GND; same convention as KiCad's own footprints | footprint-library edit; update the board afterwards |
| Delete the vias and place ground vias in the PCB layout | layout freedom | easy to forget |
| Leave as is | no work | unconnected copper inside the ground pad |

**Recommendation:** Renumber pads 18-22 to 17 in jpod:BQ24075RGTR.

<a id="u5-thermal-vias"></a>
## u5-thermal-vias: U5 TPS63020DSJT (buck-boost), thermal vias (pads 16 to 30) (PROBLEM)

Same as U3: fifteen thermal vias numbered 16 to 30 instead of 15 (the exposed pad, PGND), so on the board they belong to no net.

**Schematic facts:**
- U5: footprint jpod:TPS63020DSJT
- U5.15: name PGND, net GND
- jpod:TPS63020DSJT pad 15
- jpod:TPS63020DSJT pad 16 (thru_hole)
- jpod:TPS63020DSJT pad 30 (thru_hole)
- U5.16: no such symbol pin
- U5.30: no such symbol pin

**Datasheet:**
- tps63020 (TPS6302x High Efficiency Single Inductor	 Buck-boost Converter with 4-A Switches  datasheet (Rev. I)), page 4: "The exposed thermal pad is connected to PGND."

**Reasoning:** Pad 15 (exposed pad, a 1.5 x 2.8 mm custom pad at the centre) is PGND on GND. The vias 16 to 30 form a 3 x 5 grid, 0.5 mm apart, within +/-0.5 x +/-1 mm of the centre, i.e. inside pad 15 (positions read from the footprint file), with numbers no symbol pin has, so they get no net.

| Option | Pros | Cons |
|---|---|---|
| Renumber pads 16-30 to 15 in jpod:TPS63020DSJT | vias join GND (PGND); same convention as KiCad's own footprints | footprint-library edit; update the board afterwards |
| Delete the vias and place ground vias in the PCB layout | layout freedom | easy to forget; a buck-boost at up to 4 A switch current needs good thermal and ground connection |
| Leave as is | no work | unconnected copper inside the PGND pad |

**Recommendation:** Renumber pads 16-30 to 15 in jpod:TPS63020DSJT.

<a id="u5-pg-open"></a>
## u5-pg-open: U5 TPS63020DSJT, PG (pin 14) unconnected (OK)

PG is unconnected, which the datasheet allows.

**Schematic facts:**
- U5.14: name PG, net unconnected-(U5-PG-Pad14)

**Datasheet:**
- tps63020 (TPS6302x High Efficiency Single Inductor	 Buck-boost Converter with 4-A Switches  datasheet (Rev. I)), page 4: "PG 14 O Output power good (1 good, 0 failure; open-drain), can be left open"

**Reasoning:** Found while reading the pin table for u5-thermal-vias: PG is an open-drain status output that may be left open, and it is.

<a id="u14-pads-10-16"></a>
## u14-pads-10-16: U14 CP2102N-A02-GQFN24R (USB-UART bridge), pads 10 and 16 (UNVERIFIED)

Pads 10 and 16 have no symbol pin. They may be NC pins, but that is not confirmed.

**Schematic facts:**
- U14: footprint jpod:CP2102N-A02-GQFN24R
- jpod:CP2102N-A02-GQFN24R pad 10 (smd)
- jpod:CP2102N-A02-GQFN24R pad 16 (smd)
- U14.10: no such symbol pin
- U14.16: no such symbol pin

**Not verified because:** The CP2102N datasheet could not be downloaded (silabs.com answers 403 to scripts). Download it in a browser, register it with `datasheets.py add --id cp2102n --file ...`, and check pins 10 and 16 in its QFN24 pin table.
