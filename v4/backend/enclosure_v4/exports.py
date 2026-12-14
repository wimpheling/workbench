"""BOM CSV, cut-list CSV, 1:1 mm DXF panel outlines, and JSON Schema exports."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import ezdxf as _ezdxf

from .schema import ComparisonSummary, DesignGraph, VariantEvaluation, VariantSpec

ezdxf: Any = _ezdxf


def export_bom_csv(ev: VariantEvaluation) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "catalog_id",
            "category",
            "name",
            "supplier",
            "product_code",
            "quantity",
            "unit",
            "total_length_m",
            "total_area_m2",
            "mass_kg",
            "price_min_eur",
            "price_nominal_eur",
            "price_max_eur",
            "provenance",
            "notes",
        ]
    )
    for line in ev.bom.lines:
        w.writerow(
            [
                line.catalog_id,
                line.category,
                line.name,
                line.supplier,
                line.product_code,
                line.quantity,
                line.unit,
                line.total_length_m,
                line.total_area_m2,
                line.mass_kg,
                line.total_price_eur.min,
                line.total_price_eur.nominal,
                line.total_price_eur.max,
                line.provenance,
                line.notes,
            ]
        )
    w.writerow(
        [
            "TOTAL",
            "",
            f"Variant: {ev.design.variant.name} (rev {ev.design.revision})",
            "",
            "",
            "",
            "",
            "",
            "",
            ev.bom.total_mass_kg,
            ev.bom.total_price_eur.min,
            ev.bom.total_price_eur.nominal,
            ev.bom.total_price_eur.max,
            ev.bom.total_price_eur.provenance,
            f"Verified/datasheet cost share: {ev.bom.verified_cost_share_pct}%",
        ]
    )
    return buf.getvalue()


def export_cutlist_csv(ev: VariantEvaluation) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["kind", "id", "name", "catalog_id", "assembly", "dim_a_mm", "dim_b_mm", "thickness_mm"])
    for bm in ev.design.beams:
        w.writerow(
            [
                "extrusion",
                bm.id,
                bm.name,
                bm.catalog_id,
                bm.assembly,
                round(bm.length_mm, 1),
                bm.section_width_mm,
                bm.section_height_mm,
            ]
        )
    for pnl in ev.design.panels:
        dims = sorted(pnl.size_mm)
        w.writerow(
            [
                "panel",
                pnl.id,
                pnl.name,
                pnl.catalog_id,
                pnl.assembly,
                round(dims[2], 1),
                round(dims[1], 1),
                round(dims[0], 1),
            ]
        )
    return buf.getvalue()


def export_panels_dxf(ev: VariantEvaluation) -> bytes:
    """Export 1:1 millimetre closed DXF outlines of all panels laid out in a clean grid."""
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    msp = doc.modelspace()
    doc.layers.add("CUT_OUTLINE", color=1)
    doc.layers.add("LABELS", color=3)

    cursor_x = 0.0
    cursor_y = 0.0
    row_h = 0.0
    max_row_w = 3200.0
    gap = 60.0

    for pnl in ev.design.panels:
        dims = sorted(pnl.size_mm)
        t, h, w = dims[0], dims[1], dims[2]
        if cursor_x + w > max_row_w and cursor_x > 0:
            cursor_x = 0.0
            cursor_y += row_h + gap
            row_h = 0.0

        pts = [
            (cursor_x, cursor_y),
            (cursor_x + w, cursor_y),
            (cursor_x + w, cursor_y + h),
            (cursor_x, cursor_y + h),
            (cursor_x, cursor_y),
        ]
        msp.add_lwpolyline(pts, dxfattribs={"layer": "CUT_OUTLINE"})
        msp.add_text(
            f"{pnl.id} ({pnl.catalog_id}) {w:.1f}x{h:.1f}x{t:.1f}mm",
            dxfattribs={"layer": "LABELS", "height": 22.0, "insert": (cursor_x + 20.0, cursor_y + h / 2.0)},
        )
        cursor_x += w + gap
        row_h = max(row_h, h)

    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def write_json_schemas(schema_dir: Path) -> list[Path]:
    """Write authoritative JSON Schemas into `v4/schema/`."""
    schema_dir.mkdir(parents=True, exist_ok=True)
    outputs = [
        ("variant.schema.json", VariantSpec.model_json_schema()),
        ("design.schema.json", DesignGraph.model_json_schema()),
        ("evaluation.schema.json", VariantEvaluation.model_json_schema()),
        ("comparison.schema.json", ComparisonSummary.model_json_schema()),
    ]
    written: list[Path] = []
    for filename, payload in outputs:
        p = schema_dir / filename
        p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        written.append(p)
    return written
