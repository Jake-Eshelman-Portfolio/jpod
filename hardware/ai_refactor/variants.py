#!/usr/bin/env python3
"""Fast layout iteration: apply one or more plans IN MEMORY (nothing is written,
no project copy) and render them side by side in one PNG, with each variant's
connectivity/route/crossing result in its title.

    python variants.py plans/display/display_a.json plans/display/display_b.json --style plans/style_gamegear.json
    python variants.py plans/display_a.json --zoom          # crop to the drawing instead of the whole page

When a variant is picked, apply it for real with apply_plan.py.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import apply_plan as A  # noqa: E402
from layout_checks import check  # noqa: E402
from preview_png import draw_ax  # noqa: E402


def run(plan_path, style):
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    sheet_path = Path(plan["sheet"])
    if not sheet_path.is_absolute():
        cand = [Path(plan_path).parent / sheet_path, A.PROJECT / sheet_path]
        sheet_path = next((c for c in cand if c.is_file()), cand[-1])
    report, sheet = A.apply(plan, style, sheet_path, dry_run=True)
    rep = check(sheet)
    ok = "OK" if report["connectivity_ok"] else "CONNECTIVITY CHANGED"
    title = (f"{Path(plan_path).stem}: {ok}, unrouted {len(report['unrouted'])}, "
             f"crossings {rep['crossings']}, overlaps {len(rep['overlaps'])}, off-page {len(rep['off_page'])}")
    return sheet, title, plan.get("_intent")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plans", nargs="+")
    ap.add_argument("--style", type=Path)
    ap.add_argument("--out", type=Path, help="default: plans/sketches/<first plan>_variants.png (gitignored)")
    ap.add_argument("--zoom", action="store_true", help="crop to the drawing, not the whole page")
    a = ap.parse_args()
    style = json.loads(a.style.read_text(encoding="utf-8")) if a.style else {}
    if a.out is None:
        sketches = Path(__file__).resolve().parent / "plans" / "sketches"
        sketches.mkdir(parents=True, exist_ok=True)
        a.out = sketches / f"{Path(a.plans[0]).stem}_variants.png"
    n = len(a.plans)
    cols = 1 if n == 1 else 2
    rows = math.ceil(n / cols)
    fig, axes = plt.subplots(rows, cols, figsize=(11 * cols, 8 * rows), dpi=100, squeeze=False)
    for ax, p in zip(axes.flat, a.plans):
        sheet, title, _ = run(p, style)
        draw_ax(sheet, ax, page=not a.zoom, title=title)
        print(title)
    for ax in list(axes.flat)[n:]:
        ax.axis("off")
    fig.tight_layout()
    fig.savefig(a.out)
    print(a.out)


if __name__ == "__main__":
    main()
