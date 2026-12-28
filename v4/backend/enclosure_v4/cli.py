"""CLI for Workbench Enclosure V4: export schemas, run A/B benchmarks, and generate files."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from .exports import (
    export_assembly_step,
    export_bom_csv,
    export_cutlist_csv,
    export_fabrication_guide_md,
    export_panels_dxf,
    export_quotation_pack_zip,
    write_json_schemas,
)
from .results import drop_old_versions, evaluation
from .scoring import compare_variants, evaluate_variant
from .variants import get_preset_by_id, get_preset_variants


def main() -> None:
    parser = argparse.ArgumentParser(description="Workbench Enclosure V4 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_schema = sub.add_parser("export-schemas", help="Export JSON Schemas to v4/schema/")
    p_schema.add_argument("--out", default="schema", help="Output directory")

    sub.add_parser("benchmark", help="Run full FEA + MuJoCo + BOM A/B benchmark across presets")

    sub.add_parser("precompute", help="Simulate every preset once and save the results for the web app")

    p_exp = sub.add_parser("export", help="Export quotation pack, STEP, DXF, CSV, guide & report")
    p_exp.add_argument("--variant", default="hybrid-3060-sliding")
    p_exp.add_argument("--out", default="artifacts")

    args = parser.parse_args()
    if args.cmd == "export-schemas":
        paths = write_json_schemas(Path(args.out))
        for p in paths:
            print(f"Wrote {p}")
    elif args.cmd == "benchmark":
        summary = compare_variants(get_preset_variants())
        print(f"Recommended: {summary.recommended_variant_id}")
        print(f"Pareto frontier: {', '.join(summary.pareto_frontier_ids)}\n")
        for ev in summary.evaluations:
            v = ev.design.variant
            sc = ev.scorecard
            f = ev.fea
            b = ev.bom
            print(
                f"{v.id:25s} | pass {sc.hard_invariants_passed:2d}/{sc.hard_invariants_total} "
                f"| Sol {sc.solidity_score:5.1f} | Mnt {sc.mountability_score:5.1f} | Prc {sc.price_score:5.1f} "
                f"| EUR {b.total_price_eur.min:.0f}-{b.total_price_eur.nominal:.0f}-{b.total_price_eur.max:.0f} "
                f"| rack {f.conservative_max_racking_mm:.2f}mm | door {f.worst_door_sag_mm:.2f}mm"
            )
    elif args.cmd == "precompute":
        drop_old_versions()
        for v in get_preset_variants():
            t0 = time.perf_counter()
            evaluation(v)
            print(f"{v.id}: {time.perf_counter() - t0:.1f} s")
    elif args.cmd == "export":
        ev = evaluate_variant(get_preset_by_id(args.variant))
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "bom.csv").write_text(export_bom_csv(ev), encoding="utf-8")
        (out / "cutlist.csv").write_text(export_cutlist_csv(ev), encoding="utf-8")
        (out / "panels.dxf").write_bytes(export_panels_dxf(ev))
        (out / "assembly.step").write_bytes(export_assembly_step(ev))
        (out / "fabrication-guide.md").write_text(export_fabrication_guide_md(ev), encoding="utf-8")
        (out / "report.json").write_text(ev.model_dump_json(indent=2), encoding="utf-8")
        (out / "quotation-pack.zip").write_bytes(export_quotation_pack_zip(ev))
        print(f"Exported {args.variant} (rev {ev.design.revision}) to {out}")


if __name__ == "__main__":
    main()
