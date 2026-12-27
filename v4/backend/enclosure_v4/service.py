"""FastAPI HTTP service for Workbench Enclosure V4."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .exports import (
    export_assembly_step,
    export_bom_csv,
    export_cutlist_csv,
    export_fabrication_guide_md,
    export_panels_dxf,
    export_quotation_pack_zip,
)
from .schema import AblationImpact, ComparisonSummary, VariantEvaluation, VariantSpec
from .scoring import compare_variants, compute_ablation_impacts, evaluate_variant
from .variants import get_preset_by_id, get_preset_variants

app = FastAPI(title="Workbench Enclosure V4", version="4.4.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@lru_cache(maxsize=64)
def _eval_cached(variant_json: str) -> VariantEvaluation:
    spec = VariantSpec.model_validate_json(variant_json)
    return evaluate_variant(spec)


@lru_cache(maxsize=32)
def _ablation_cached(variant_json: str) -> list[AblationImpact]:
    spec = VariantSpec.model_validate_json(variant_json)
    return compute_ablation_impacts(spec)


class CompareRequest(BaseModel):
    variants: list[VariantSpec]


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "4.4.0"}


@app.get("/api/variants")
def list_variants() -> dict[str, object]:
    presets = get_preset_variants()
    return {
        "presets": [p.model_dump() for p in presets],
        "options": {
            "frame_profile": [
                {"value": "3030", "label": "30×30 everywhere"},
                {"value": "3060-headers", "label": "30×30 frame + upright 30×60 front header"},
                {"value": "3060-full", "label": "30×60 primary posts & headers"},
                {"value": "4040", "label": "40×40 heavy frame"},
                {"value": "pine-4545", "label": "45×45 pine + 6 mm plywood (complete design)"},
            ],
            "joinery": [
                {"value": "cbr-brackets", "label": "Die-cast corner brackets only (CBR3030)"},
                {"value": "cbr-plus-gussets", "label": "5-hole steel L-gusset plates (CJP3030L)"},
                {"value": "heavy-gussets-and-shear", "label": "Double steel gussets / heavy 4040"},
                {"value": "screwed-angles", "label": "Glue, long screws and steel angles (plywood design)"},
            ],
            "front_doors": [
                {"value": "glass-4mm-inset", "label": "4 mm tempered glass (inset, heavy)"},
                {"value": "polycarb-5mm-inset", "label": "5 mm polycarbonate (inset, light & shatter-safe)"},
                {"value": "polycarb-6mm-mullion", "label": "6 mm polycarbonate + removable centre mullion"},
                {"value": "polycarb-4mm-overlay", "label": "4 mm polycarbonate on pine, closing over the frame (plywood design)"},
            ],
            "side_access": [
                {"value": "left-hinged-rear-hatch", "label": "Hinged left door + lift-off plywood rear hatch"},
                {"value": "sliding-exterior", "label": "Exterior 1D sliding doors (zero swing, zero lifting, zero Lexan holes)"},
                {"value": "lift-off-framed", "label": "Lift-off · 30×30 alum perimeter frame (T-slot handles, zero Lexan holes)"},
                {"value": "lift-off-vhb", "label": "Lift-off · 3M VHB J-edge pulls (lightest, zero Lexan holes)"},
                {"value": "swing-doors", "label": "Simple outward hinged swing doors (zero Lexan holes)"},
                {"value": "bifold-printed-track", "label": "Printed PETG overhead track bifolds (v3)"},
                {"value": "left-pair-rear-panels", "label": "Two narrow left doors + two rear lift-off panels (plywood design)"},
            ],
            "roof_style": [
                {"value": "one-piece-single-beam", "label": "1 solid roof deck · 1 stout upright 30×60 centre beam (stiffest)"},
                {"value": "two-panel-bolted", "label": "2 panels screwed to the frame slots (order-grade design)"},
                {"value": "two-panel-hinged", "label": "2 panels · 1 stout upright 30×60 centre beam + 4 latches"},
                {"value": "three-panel-clamped", "label": "3 panels · 2 crossbars + 12 quick-release clamps"},
                {"value": "four-panel-clamped", "label": "4 panels · 16 quick-release clamps"},
                {"value": "six-panel-bolted", "label": "6 panels · 84 M6 bolts (v3)"},
            ],
            "wall_material": [
                {"value": "wood-6mm", "label": "6 mm plywood (non-structural)"},
                {"value": "plywood-9mm", "label": "9 mm birch structural plywood"},
                {"value": "plywood-12mm", "label": "12 mm birch structural plywood"},
            ],
            "hose_system": [
                {"value": "straight-placeholder", "label": "Straight roof hole (unmanaged, v3)"},
                {"value": "overhead-boom", "label": "Single swinging overhead hose arm"},
                {"value": "xy-trolley", "label": "Frame-supported XY sliding trolley (PR #23)"},
            ],
            "hinge_class": [
                {"value": "cfg-3030-pa6", "label": "CFG.30/30 PA6 technopolymer hinges"},
                {"value": "metal-heavy-duty", "label": "Die-cast zinc/steel-pin heavy hinges"},
                {"value": "steel-butt", "label": "Ordinary steel butt hinges (plywood design)"},
            ],
        },
    }


@app.get("/api/evaluate/{variant_id}", response_model=VariantEvaluation)
def evaluate_preset(variant_id: str) -> VariantEvaluation:
    try:
        spec = get_preset_by_id(variant_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _eval_cached(spec.model_dump_json())


@app.post("/api/evaluate", response_model=VariantEvaluation)
def evaluate_custom(spec: VariantSpec) -> VariantEvaluation:
    return _eval_cached(spec.model_dump_json())


@app.post("/api/evals/ablations", response_model=list[AblationImpact])
def variant_ablations(spec: VariantSpec) -> list[AblationImpact]:
    return _ablation_cached(spec.model_dump_json())


@app.get("/api/evals/presets", response_model=ComparisonSummary)
def compare_presets() -> ComparisonSummary:
    return compare_variants(get_preset_variants())


@app.post("/api/evals/compare", response_model=ComparisonSummary)
def compare_custom(req: CompareRequest) -> ComparisonSummary:
    if not req.variants:
        raise HTTPException(status_code=422, detail="At least one variant is required.")
    return compare_variants(req.variants)


@app.post("/api/export/{fmt}")
def export_artifact(fmt: str, spec: VariantSpec) -> Response:
    ev = _eval_cached(spec.model_dump_json())
    slug = f"{ev.design.variant.id}-{ev.design.revision}"
    if fmt == "bom.csv":
        return Response(
            content=export_bom_csv(ev),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{slug}-bom.csv"'},
        )
    if fmt == "cutlist.csv":
        return Response(
            content=export_cutlist_csv(ev),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{slug}-cutlist.csv"'},
        )
    if fmt == "panels.dxf":
        return Response(
            content=export_panels_dxf(ev),
            media_type="application/dxf",
            headers={"Content-Disposition": f'attachment; filename="{slug}-panels.dxf"'},
        )
    if fmt == "assembly.step":
        return Response(
            content=export_assembly_step(ev),
            media_type="application/step",
            headers={"Content-Disposition": f'attachment; filename="{slug}-assembly.step"'},
        )
    if fmt == "guide.md":
        return Response(
            content=export_fabrication_guide_md(ev),
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{slug}-fabrication-guide.md"'},
        )
    if fmt == "pack.zip":
        return Response(
            content=export_quotation_pack_zip(ev),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{slug}-quotation-pack.zip"'},
        )
    if fmt == "report.json":
        return Response(
            content=ev.model_dump_json(indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{slug}-report.json"'},
        )
    raise HTTPException(status_code=404, detail=f"Unsupported export format: {fmt}")


# Mount built SolidJS frontend if present
_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    assets_dir = _FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        candidate = _FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_FRONTEND_DIST / "index.html"))
