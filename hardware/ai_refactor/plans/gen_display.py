#!/usr/bin/env python3
"""Builds layout variants for the display sheet (LCD header J3 + backlight driver).

  display_a  "inline": J3 on the left, every pin straight out to its own label or
             rail symbol at the connector (connector exception: those symbols face
             the pin); LCD ground pins tied, one GND; C6 decoupling the +3V3 pin;
             backlight: J3.1 -> R13 -> +3V3 inline, J3.2 (CAT) -> Q1 drain, Q1
             low-side with R11 gate resistor from BACKLIGHT and R12 pull-down.
  display_b  "rails": same blocks, but all +3V3 pins on one rail with one symbol on
             top (pointing up) and all GND pins on one rail with one symbol at the
             bottom (pointing down); fewer symbols, more wire.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import apply_plan as A  # noqa: E402
import edit_ops as ops  # noqa: E402
from sch_model import Sheet  # noqa: E402

SHEET = HERE.parent.parent / "KiCAD" / "jpod-v1.0" / "display.kicad_sch"
J3_AT = (63.5, 101.6)


def g(v):
    return round(round(v / 1.27) * 1.27, 2)


def base():
    s = Sheet(SHEET)
    members = A.net_members(s)

    def power_ref(pin_key, net):
        for n in members:
            keys = [k for _, k in n["members"]]
            if pin_key in keys and net in n["names"]:
                return next((k.split(".")[0] for k in keys if k.startswith("#")), None)
        return None

    ops.place_part(s, "J3", *J3_AT, rot=0)
    s.reload()
    pin = {pp.pin.number: pp.at for pp in s.pins(s.part("J3"))}
    x = pin["1"][0]
    parts = {"J3": {"at": list(J3_AT), "rot": 0}}
    fields = {"J3": {"Reference": [J3_AT[0], g(pin["1"][1] - 5.08)], "Value": [J3_AT[0], g(pin["1"][1] - 2.54)]}}

    # LED anode: J3.1 -> R13 -> +3V3, one straight line
    parts["R13"] = {"align": ["R13.1", "J3.1"], "dist": 10.16, "rot": 90}
    r13x = g(x + 10.16 + 7.62)            # R13.2 end
    parts[power_ref("R13.2", "+3V3")] = {"at": [g(r13x + 5.08), pin["1"][1]], "rot": 0}
    fields["R13"] = {"Reference": {"at": [g(x + 13.97), g(pin["1"][1] - 2.54)], "size": 1.0},
                     "Value": {"at": [g(x + 13.97), g(pin["1"][1] + 2.54)], "size": 1.0}}

    # backlight switch: Q1 low side, drain up to CAT, gate left via R11, R12 pull-down
    qx, qy = g(x + 50.8), g(pin["17"][1])     # below-right, clear of the connector's power pins
    parts["Q1"] = {"at": [qx, qy], "rot": 0}
    gate = (qx - 5.08, qy)
    parts["R11"] = {"align": ["R11.1", "Q1.1"], "dist": 7.62, "rot": 270}
    parts["R12"] = {"at": [g(gate[0] - 2.54), g(qy + 5.08 + 3.81)], "rot": 180}
    fields["R11"] = {"Reference": {"at": [g(gate[0] - 11.43), g(qy - 2.54)], "size": 1.0},
                     "Value": {"at": [g(gate[0] - 11.43), g(qy + 2.54)], "size": 1.0}}
    fields["R12"] = {"Reference": {"at": [g(gate[0] - 0.635), g(qy + 7.62)], "size": 1.0, "justify": "left"},
                     "Value": {"at": [g(gate[0] - 0.635), g(qy + 9.65)], "size": 1.0, "justify": "left"}}
    fields["Q1"] = {"Reference": {"at": [g(qx + 5.08), g(qy - 1.0)], "size": 1.0, "justify": "left"},
                    "Value": {"at": [g(qx + 5.08), g(qy + 1.0)], "size": 1.0, "justify": "left"}}
    labels = {"BACKLIGHT": {"at": [g(gate[0] - 22.86), qy]}, "CAT": {"at": [g(x + 20.32), pin["2"][1]]}}
    texts = [{"match": "Ifwd", "at": [g(x + 7.62), g(pin["1"][1] - 10.16)]},
             {"match": "IM pins", "at": [g(x + 38.1), g(pin["5"][1])]}]
    keepout = [[g(x - 30), g(pin["1"][1] - 10), g(x - 1.27), g(pin["22"][1] + 10)]]   # nothing behind J3
    return s, pin, x, parts, fields, labels, texts, power_ref, keepout


def variant_a():
    s, pin, x, parts, fields, labels, texts, power_ref, keepout = base()
    # tied LCD grounds (7-14): one GND facing out at the middle of the group
    k = power_ref("J3.10", "GND")
    parts[k] = {"at": [g(x + 7.62), pin["11"][1]], "rot": 90}
    # C6 decouples the +3V3 pin 6: hangs off its line, rail symbol at the line end
    parts["C6"] = {"align": ["C6.2", "J3.6"], "dist": 15.24, "offset": [0, 5.08], "rot": 180}
    parts[power_ref("J3.6", "+3V3")] = {"at": [g(x + 22.86), pin["6"][1]], "rot": 270}
    fields["C6"] = {"Reference": {"at": [g(x + 17.78), g(pin["6"][1] + 7.88)], "size": 1.0, "justify": "left"},
                    "Value": {"at": [g(x + 17.78), g(pin["6"][1] + 9.9)], "size": 1.0, "justify": "left"}}
    return {"sheet": "display.kicad_sch", "_intent": "inline: every pin to its own label/symbol",
            "stub_mm": 7.62, "orient_power": True, "parts": parts, "fields": fields,
            "labels": labels, "texts": texts, "keepout": keepout}


def variant_b():
    s, pin, x, parts, fields, labels, texts, power_ref, keepout = base()
    joins = [
        {"net": "+3V3", "pins": ["J3.3", "J3.4", "J3.15"], "keep": power_ref("J3.3", "+3V3")},
        {"net": "GND", "pins": ["J3.5", "J3.10", "J3.22"], "keep": power_ref("J3.10", "GND")},
    ]
    parts[joins[0]["keep"]] = {"at": [g(x + 12.7), g(pin["3"][1] - 5.08)], "rot": 0}
    parts[joins[1]["keep"]] = {"at": [g(x + 7.62), g(pin["22"][1] + 5.08)], "rot": 0}
    parts["C6"] = {"align": ["C6.2", "J3.6"], "dist": 20.32, "offset": [0, 5.08], "rot": 180}
    parts[power_ref("J3.6", "+3V3")] = {"at": [g(x + 25.4), pin["6"][1]], "rot": 270}
    fields["C6"] = {"Reference": {"at": [g(x + 22.86), g(pin["6"][1] + 7.88)], "size": 1.0, "justify": "left"},
                    "Value": {"at": [g(x + 22.86), g(pin["6"][1] + 9.9)], "size": 1.0, "justify": "left"}}
    return {"sheet": "display.kicad_sch", "_intent": "rails: one +3V3 rail, one GND rail",
            "stub_mm": 7.62, "orient_power": True, "join": joins, "parts": parts, "fields": fields,
            "labels": labels, "texts": texts, "keepout": keepout}


if __name__ == "__main__":
    for name, fn in (("display_a", variant_a), ("display_b", variant_b)):
        out = HERE / f"{name}.json"
        out.write_text(json.dumps(fn(), indent=2), encoding="utf-8")
        print(out)
