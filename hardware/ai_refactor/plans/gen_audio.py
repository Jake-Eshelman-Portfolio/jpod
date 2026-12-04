#!/usr/bin/env python3
"""Generates plans/audio.json (the agent's layout for the audio sheet).

Layout idea (signal flows left -> right, supplies on top, grounds on the bottom):
  U3 DAC in the middle, pins regrouped: I2S / I2C / control on the left,
  headphone + unused speaker outputs on the right, all supplies on top,
  all grounds on the bottom.
  I2C pull-ups dropping onto straight SDA/SCL lines on the left; I2S global
  labels on the right; unused pins grouped bottom-right; headphone jack wired
  straight to HPL/HPR (no label hop); each decoupling cap pair wired to the
  supply pin it serves;
  1.8 V LDO block (C7 -> U2 -> C8) bottom-left.
Pin positions after the regroup are read back from the model so every placement
lines up with real pins.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import apply_plan as A  # noqa: E402
import edit_ops as ops  # noqa: E402
import symbol_pins as sp  # noqa: E402
from sch_model import Sheet  # noqa: E402

SHEET = HERE.parent.parent / "KiCAD" / "jpod-v1.0" / "audio.kicad_sch"
G = 2.54

COL = [None] * 9          # 25.4 mm column per decoupled supply pin (stub + 2 caps + their text)
U3_PINS = {
    # I2C + reset on the left (pull-ups there); global I2S labels on the right with
    # the headphone outputs so they don't run into the pull-ups
    "left":   ["9", "10", None, "31"],
    "right":  ["30", None, None, "27", None, None, "7", "6", "5"],   # HPR/HPL spaced like J4's pins
    "top":    ["2"] + COL + ["3"] + COL + ["17"] + COL + ["28"] + COL + ["21", None, "24"],
    # grounds (and GND-strapped MCLK, VOL/MICDET) bottom-left, all unused pins
    # grouped bottom-right with their no-connect markers
    "bottom": ["1", "18", "16", "29", "20", "25", None, "33", None, "8", None, "11",
               None, None, "13", "14", "32", "12", "22", "19", "26", "23"],
}
U3_AT = (124.46, 106.68)   # wide DAC: keep the whole sheet on the A4 page
U2_PINS = {"left": ["1", "3"], "right": ["5"], "bottom": ["2"], "top": []}


def g(v):
    return round(round(v / 1.27) * 1.27, 2)


def main():
    s = Sheet(SHEET)
    u3 = s.part("U3")
    sp.regroup(s._lib_node(u3.lib_key), U3_PINS)     # in memory only, to read pin spots
    s.reload()
    ops.place_part(s, "U3", *U3_AT, rot=0)
    s.reload()
    pin = {pp.pin.number: pp.at for pp in s.pins(s.part("U3"))}
    bb = s.body_bbox(s.part("U3"))

    parts = {"U3": {"at": list(U3_AT), "rot": 0}}
    fields_r = {}

    # I2C pull-ups, standard style: SDA/SCL run straight left from the DAC to their
    # labels; each pull-up hangs from +3V3 and drops onto its line (T junction).
    # Both resistors sit level, 5.08 mm above the SDA line.
    parts["R15"] = {"align": ["R15.1", "U3.9"], "dist": 10.16, "offset": [0, -5.08], "rot": 180}
    parts["R14"] = {"align": ["R14.1", "U3.10"], "dist": 20.32, "offset": [0, -7.62], "rot": 180}
    # their text horizontal, small, just right of each resistor (they're 10.16 mm apart)
    for ref, num, dist, up in (("R15", "9", 10.16, 5.08), ("R14", "10", 20.32, 7.62)):
        rx = g(pin[num][0] - dist)
        ry = round(pin[num][1] - up - 3.81, 2)        # resistor centre
        fields_r[ref] = {"Reference": {"at": [round(rx + 1.905, 2), round(ry - 1.0, 2)], "size": 1.0, "justify": "left"},
                         "Value": {"at": [round(rx + 1.905, 2), round(ry + 1.0, 2)], "size": 1.0, "justify": "left"}}
    labels = {
        "SDA": {"at": [g(pin["9"][0] - 27.94), pin["9"][1]]},
        "SCL": {"at": [g(pin["10"][0] - 27.94), pin["10"][1]]},
        # headphone: one straight wire per channel DAC -> jack, label on the wire
        "HPR": {"at": [g(pin["30"][0] + 10.16), pin["30"][1]]},
        "HPL": {"at": [g(pin["27"][0] + 10.16), pin["27"][1]]},
    }

    # headphone jack mirrored so its pins face the DAC, HPR (J4.3) straight out from U3.30;
    # the right-side gap makes J4.2 (HPL) line up with U3.27 too
    parts["J4"] = {"align": ["J4.3", "U3.30"], "dist": 25.4, "rot": 0, "mirror": "y"}

    members = A.net_members(Sheet(SHEET))

    def power_ref(pin_key, net):
        for n in members:
            keys = [k for _, k in n["members"]]
            if pin_key in keys:
                for k in keys:
                    if k.startswith("#") and net in n["names"]:
                        return k.split(".")[0]
        return None

    # decoupling caps wired straight to the supply pin they serve: rail symbol at the
    # top of the pin's stub, the 0.1 uF + 10 uF pair hanging off a tap to the right
    # of the stub, each cap to its own GND. +1V8 pair -> DVDD; the identical +3V3
    # pairs -> IOVDD, AVDD, HPVDD in order. SPKVDD (speaker unused) gets none.
    fields = {}
    decouple = [("2", "+3V3", ("C9", "C14")), ("3", "+1V8", ("C12", "C13")),
                ("17", "+3V3", ("C11", "C16")), ("28", "+3V3", ("C10", "C15"))]
    joins = []
    for num, net, caps in decouple:
        px, py = pin[num]                    # top pin tip
        tap = round(py - 12.7, 2)            # cap tops sit on this line
        for i, c in enumerate(caps):
            cx = round(px + 5.08 + 10.16 * i, 2)
            cy = round(tap + 3.81, 2)
            parts[c] = {"at": [cx, cy], "rot": 180}
            # ref + value as vertical text right of the cap, so packed caps don't collide
            # ref above value, horizontal, small, just right of the cap
            fields[c] = {"Reference": {"at": [round(cx + 2.54, 2), round(cy - 1.0, 2)], "size": 1.0, "justify": "left"},
                         "Value": {"at": [round(cx + 2.54, 2), round(cy + 1.0, 2)], "size": 1.0, "justify": "left"}}
            kg = power_ref(c + ".1", "GND")
            if kg:
                parts[kg] = {"at": [cx, round(tap + 7.62, 2)], "rot": 0}
        keep = power_ref(f"U3.{num}", net)
        joins.append({"net": net, "pins": [f"U3.{num}"] + [c + ".2" for c in caps], "keep": keep})
        parts[keep] = {"at": [px, round(py - 20.32, 2)], "rot": 0}
    x0, y_caps = g(bb[0]), g(bb[1] - 25.4)

    # DAC grounds: tied along the bottom, one GND symbol straight under a middle pin
    gnd_pins = ["1", "18", "16", "29", "20", "25"]
    mid = pin[gnd_pins[len(gnd_pins) // 2]]
    kdg = power_ref("U3.16", "GND")
    parts[kdg] = {"at": [mid[0], g(mid[1] + 5.08)], "rot": 0}

    # 1.8 V LDO bottom-left, standard regulator symbol: IN (+EN) left, OUT right,
    # GND bottom, so IN and OUT sit on one line. IN/OUT run straight out to their
    # rail symbols, caps drop from those lines; caps, GNDs and rail symbols line up.
    ux, uy = g(bb[0] - 50.8), g(bb[3] + 30.48)
    parts["U2"] = {"at": [ux, uy], "rot": 0}
    parts["C7"] = {"align": ["C7.2", "U2.1"], "dist": 7.62, "offset": [0, 5.08], "rot": 180}
    parts["C8"] = {"align": ["C8.2", "U2.5"], "dist": 7.62, "offset": [0, 5.08], "rot": 180}
    tmp = Sheet(SHEET)
    sp.regroup(tmp._lib_node(tmp.part("U2").lib_key), U2_PINS)
    tmp.reload()
    ops.place_part(tmp, "U2", ux, uy, rot=0)
    tmp.reload()
    upin = {pp.pin.number: pp.at for pp in tmp.pins(tmp.part("U2"))}
    k_in = power_ref("U2.1", "+3V3")
    k_out = power_ref("U2.5", "+1V8")
    k_ug = power_ref("U2.2", "GND")
    parts[k_in] = {"at": [g(upin["1"][0] - 12.7), upin["1"][1]], "rot": 0}
    parts[k_out] = {"at": [g(upin["5"][0] + 12.7), upin["5"][1]], "rot": 0}
    parts[k_ug] = {"at": [upin["2"][0], g(upin["2"][1] + 5.08)], "rot": 0}   # straight down

    plan = {"sheet": "audio.kicad_sch", "snap": True, "orient_power": True, "stub_mm": 5.08,
            "_intent": __doc__.strip().splitlines()[2:9],
            "wire_local_labels": True, "join": joins,
            "pin_sides": {"U3": U3_PINS, "U2": U2_PINS},
            "fields": {**fields, **fields_r,
                       "U3": {"Reference": [g(bb[2] + 5.08), g(bb[3] + 5.08)],
                              "Value": [g(bb[2] + 5.08), g(bb[3] + 7.62)]}},
            "texts": [{"match": "These are for", "at": [g(x0 - 25.4), g(y_caps - 15.24)]}], "parts": parts, "labels": labels}
    out = HERE / "audio.json"
    out.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
