"""Preset architectural variants for A/B benchmarking (Solidity × Mountability × Price)."""

from __future__ import annotations

from .schema import EnclosureDimensions, VariantSpec

PRESET_VARIANTS: list[VariantSpec] = [
    VariantSpec(
        id="v3-baseline",
        name="V3 Baseline (900mm · 3030 · Glass · Bifolds · 84-Bolt Roof)",
        description=(
            "Faithful representation of the current v3 main design: 900 mm height, "
            "30×30 frame with upright 30×60 front header, CBR3030 brackets + CIB08T, "
            "4 mm tempered glass front doors on CFG.30/30 PA6 hinges, printed-guide "
            "bifold tracks on left-rear and back-right, 6-panel 84-bolt roof, and "
            "unmanaged straight roof hose."
        ),
        dimensions=EnclosureDimensions(height_mm=900.0),
        frame_profile="3060-headers",
        joinery="cbr-brackets",
        front_doors="glass-4mm-inset",
        side_access="bifold-printed-track",
        roof_style="six-panel-bolted",
        wall_material="wood-6mm",
        hose_system="straight-placeholder",
        hinge_class="cfg-3030-pa6",
        include_shear_walls=False,
    ),
    VariantSpec(
        id="stiff-3030-gusset-swing",
        name="Stiff 3030 + Gussets · Swing Doors · Polycarb · Boom (1080mm)",
        description=(
            "Balanced candidate: affordable 30×30 frame + upright 30×60 front header, "
            "upgraded with CJP3030L steel corner gussets and structural 9 mm birch "
            "plywood shear walls, heavy-duty metal hinges, lightweight 5 mm polycarbonate "
            "front doors, simple outward swing side/rear doors (eliminating 300+ bifold "
            "parts), 3-panel toggle-clamped roof, and 1080 mm height with overhead hose boom."
        ),
        dimensions=EnclosureDimensions(height_mm=1080.0),
        frame_profile="3060-headers",
        joinery="cbr-plus-gussets",
        front_doors="polycarb-5mm-inset",
        side_access="swing-doors",
        roof_style="three-panel-clamped",
        wall_material="plywood-9mm",
        hose_system="overhead-boom",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="heavy-4040-swing",
        name="Heavy 4040 Frame · Gussets · Metal Hinges · XY Hose (1120mm)",
        description=(
            "Maximum structural stiffness benchmark: full 40×40 extrusion frame, "
            "heavy 4040 brackets + gusset plates + 12 mm birch shear walls, heavy-duty "
            "metal hinges, 5 mm polycarbonate front doors, simple swing access doors, "
            "3-panel toggle-clamped roof, and 1120 mm height with frame-supported XY "
            "linear hose suspension (PR #23 top pick)."
        ),
        dimensions=EnclosureDimensions(height_mm=1120.0),
        frame_profile="4040",
        joinery="heavy-gussets-and-shear",
        front_doors="polycarb-5mm-inset",
        side_access="swing-doors",
        roof_style="three-panel-clamped",
        wall_material="plywood-12mm",
        hose_system="xy-trolley",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="hybrid-3060-lift-off",
        name="3060 Frame · Lift-Off Side Panels · 2-Panel Roof (1080mm)",
        description=(
            "Simplest assembly & zero side swing clearance: 30×60 primary posts and "
            "headers with corner gussets + 9 mm shear panels, tool-free quarter-turn "
            "lift-off panels on left-rear and back-right (zero tracks, zero side hinges), "
            "5 mm polycarbonate front doors, 2-panel hinged roof, and overhead boom."
        ),
        dimensions=EnclosureDimensions(height_mm=1080.0),
        frame_profile="3060-full",
        joinery="cbr-plus-gussets",
        front_doors="polycarb-5mm-inset",
        side_access="lift-off-panels",
        roof_style="two-panel-hinged",
        wall_material="plywood-9mm",
        hose_system="overhead-boom",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="budget-plywood-hybrid",
        name="Budget 3030 + 12mm Shear Box · Lift-Off · Boom (1060mm)",
        description=(
            "Best solidity-per-euro candidate: economical 30×30 frame everywhere "
            "stiffened primarily by 12 mm birch plywood structural shear walls + "
            "corner gussets, 5 mm polycarbonate front doors on metal hinges, lift-off "
            "side/rear service panels, 3-panel clamped roof, and overhead hose boom."
        ),
        dimensions=EnclosureDimensions(height_mm=1060.0),
        frame_profile="3030",
        joinery="heavy-gussets-and-shear",
        front_doors="polycarb-5mm-inset",
        side_access="lift-off-panels",
        roof_style="three-panel-clamped",
        wall_material="plywood-12mm",
        hose_system="overhead-boom",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="v3-fixed-bifold-tall",
        name="Reinforced Bifold · 3060 Full · Glass · XY Hose (1120mm)",
        description=(
            "Tests whether keeping bifold doors and 4 mm glass can be made structurally "
            "sound: upgrades entire frame + bifold headers to 30×60, adds gussets + "
            "9 mm shear walls + metal hinges, simplifies roof to 4-panel clamped, and "
            "raises height to 1120 mm with XY hose suspension."
        ),
        dimensions=EnclosureDimensions(height_mm=1120.0),
        frame_profile="3060-full",
        joinery="heavy-gussets-and-shear",
        front_doors="glass-4mm-inset",
        side_access="bifold-printed-track",
        roof_style="four-panel-clamped",
        wall_material="plywood-9mm",
        hose_system="xy-trolley",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="compact-900-warning",
        name="Compact 900mm Test · Stiff 3030 · Boom (Headroom A/B)",
        description=(
            "Identical to Stiff 3030 Gusset Swing except height stays at 900 mm — "
            "explicitly demonstrates the PR #23 hose headroom/kink failure vs 1080 mm."
        ),
        dimensions=EnclosureDimensions(height_mm=900.0),
        frame_profile="3060-headers",
        joinery="cbr-plus-gussets",
        front_doors="polycarb-5mm-inset",
        side_access="swing-doors",
        roof_style="three-panel-clamped",
        wall_material="plywood-9mm",
        hose_system="overhead-boom",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
]


def get_preset_variants() -> list[VariantSpec]:
    return list(PRESET_VARIANTS)


def get_preset_by_id(variant_id: str) -> VariantSpec:
    for v in PRESET_VARIANTS:
        if v.id == variant_id:
            return v
    raise KeyError(f"Unknown preset variant: {variant_id}")
