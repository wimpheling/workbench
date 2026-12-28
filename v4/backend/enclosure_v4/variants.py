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
        id="hybrid-3060-hinged",
        name="3060 Frame · Hinged Left Door + Rear Hatch · 1-Beam Roof (1080mm)",
        description=(
            "30×60 posts and headers with one 60×60 roof beam and 9 mm birch shear walls. Two hinged "
            "front doors, one hinged clear door on the left, and a lift-off plywood hatch at the back "
            "right for the air filter. The E-stop and controller sit outside the back wall."
        ),
        dimensions=EnclosureDimensions(height_mm=1080.0, left_wall_clearance_mm=800.0, rear_wall_clearance_mm=350.0),
        frame_profile="3060-full",
        joinery="cbr-plus-gussets",
        front_doors="polycarb-5mm-inset",
        side_access="left-hinged-rear-hatch",
        roof_style="two-panel-bolted",
        wall_material="plywood-9mm",
        hose_system="overhead-boom",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
        detail_level="order",
    ),
    VariantSpec(
        id="plywood-pine",
        name="Pine + Plywood · Overlay Doors · Rear Lift-Off Panels (1080mm)",
        description=(
            "Cheaper, lighter alternative to the aluminium design. 45 mm pine battens with 6 mm plywood glued and "
            "screwed on, and 95 mm battens for the front header and roof beam. Two clear front doors, two narrow clear "
            "doors on the left and two light plywood panels at the back. The E-stop and controller stay outside the back wall."
        ),
        dimensions=EnclosureDimensions(height_mm=1080.0, left_wall_clearance_mm=800.0, rear_wall_clearance_mm=350.0),
        frame_profile="pine-4545",
        joinery="screwed-angles",
        front_doors="polycarb-4mm-overlay",
        side_access="left-pair-rear-panels",
        roof_style="two-panel-bolted",
        wall_material="wood-6mm",
        hose_system="overhead-boom",
        hinge_class="steel-butt",
        include_shear_walls=True,
        detail_level="order",
    ),
    VariantSpec(
        id="plywood-pine-double",
        name="Pine + Double Plywood Walls · Overlay Doors · Rear Lift-Off Panels (1080mm)",
        description=(
            "The pine and plywood design with a second 6 mm layer glued inside every fixed wall and both rear panels, "
            "to resist thrown pieces better. The frame, doors and roof are the same as the single-layer design."
        ),
        dimensions=EnclosureDimensions(height_mm=1080.0, left_wall_clearance_mm=800.0, rear_wall_clearance_mm=350.0),
        frame_profile="pine-4545",
        joinery="screwed-angles",
        front_doors="polycarb-4mm-overlay",
        side_access="left-pair-rear-panels",
        roof_style="two-panel-bolted",
        wall_material="wood-6mm-double",
        hose_system="overhead-boom",
        hinge_class="steel-butt",
        include_shear_walls=True,
        detail_level="order",
    ),
    VariantSpec(
        id="hybrid-3060-sliding",
        name="3060 Frame · Exterior Sliding Doors · 1-Beam Roof (1080mm)",
        description=(
            "Zero outward swing clearance & zero lifting: 30×60 primary posts, headers & "
            "ONE stout 60×60 central roof beam, CBR3030 + CJP3030L corner joints + 9 mm birch "
            "shear walls, aluminium-framed 1D exterior sliding doors on left-rear and back-right "
            "(zero Lexan holes), 5 mm polycarb front doors, 2-panel roof bolted to the T-slots, single swinging hose arm."
        ),
        dimensions=EnclosureDimensions(height_mm=1080.0),
        frame_profile="3060-full",
        joinery="cbr-plus-gussets",
        front_doors="polycarb-5mm-inset",
        side_access="sliding-exterior",
        roof_style="two-panel-bolted",
        wall_material="plywood-9mm",
        hose_system="overhead-boom",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="hybrid-3060-liftoff-framed",
        name="3060 Frame · Alum-Framed Lift-Off · 1-Beam Roof (1080mm)",
        description=(
            "Zero-drill framed removable doors: 30×60 frame + ONE stout upright 30×60 central "
            "roof beam + gussets + 9 mm shear walls, left-rear and back-right Lexan captured "
            "in 30×30 aluminium perimeter frames with FSP08 rubber (zero Lexan holes), bottom "
            "drop-in resting channel, 2-panel roof, pivoting hose boom."
        ),
        dimensions=EnclosureDimensions(height_mm=1080.0),
        frame_profile="3060-full",
        joinery="cbr-plus-gussets",
        front_doors="polycarb-5mm-inset",
        side_access="lift-off-framed",
        roof_style="two-panel-hinged",
        wall_material="plywood-9mm",
        hose_system="overhead-boom",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="hybrid-3060-liftoff-vhb",
        name="3060 Frame · 3M VHB Lift-Off · 1-Beam Solid Roof (1080mm)",
        description=(
            "Lightest & cheapest zero-drill lift-off: 30×60 frame + ONE stout upright 30×60 "
            "central roof beam + single solid roof deck, gussets + 9 mm shear walls, frameless "
            "4 mm Lexan sheets (~4.6 kg) with 3M VHB J-edge pulls (zero Lexan holes), "
            "5 mm polycarb front doors, pivoting hose boom."
        ),
        dimensions=EnclosureDimensions(height_mm=1080.0),
        frame_profile="3060-full",
        joinery="cbr-plus-gussets",
        front_doors="polycarb-5mm-inset",
        side_access="lift-off-vhb",
        roof_style="one-piece-single-beam",
        wall_material="plywood-9mm",
        hose_system="overhead-boom",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="stiff-3030-gusset-swing",
        name="Stiff 3030 + Gussets · Swing Doors · Polycarb · Boom (1080mm)",
        description=(
            "Affordable 30×30 frame + upright 30×60 front header, CJP3030L corner gussets + "
            "9 mm birch shear walls, heavy-duty metal hinges, 5 mm polycarbonate front doors, "
            "simple outward swing side/rear doors (if aisle space allows), 3-panel clamped roof, "
            "and 1080 mm height with overhead hose boom."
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
        name="Heavy 4040 Frame · Sliding Doors · Metal Hinges · XY Hose (1120mm)",
        description=(
            "Maximum structural stiffness benchmark: full 40×40 extrusion frame, "
            "heavy 4040 brackets + gusset plates + 12 mm birch shear walls, exterior 1D "
            "sliding side/rear doors, 5 mm polycarbonate front doors on metal hinges, "
            "3-panel toggle-clamped roof, and 1120 mm height with XY linear hose suspension."
        ),
        dimensions=EnclosureDimensions(height_mm=1120.0),
        frame_profile="4040",
        joinery="heavy-gussets-and-shear",
        front_doors="polycarb-5mm-inset",
        side_access="sliding-exterior",
        roof_style="three-panel-clamped",
        wall_material="plywood-12mm",
        hose_system="xy-trolley",
        hinge_class="metal-heavy-duty",
        include_shear_walls=True,
    ),
    VariantSpec(
        id="budget-plywood-hybrid",
        name="Budget 3030 + 12mm Shear Box · 3M VHB Lift-Off · Boom (1060mm)",
        description=(
            "Tests pure 30×30 frame stiffened by 12 mm birch plywood shear walls + "
            "3M VHB lift-off side/rear doors — demonstrates why an upright 30×60 front "
            "header is still required to prevent 4.3 mm front beam sag."
        ),
        dimensions=EnclosureDimensions(height_mm=1060.0),
        frame_profile="3030",
        joinery="heavy-gussets-and-shear",
        front_doors="polycarb-5mm-inset",
        side_access="lift-off-vhb",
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
        name="Compact 900mm Test · 3060 Sliding · Boom (Headroom A/B)",
        description=(
            "Same stiff zero-clearance sliding design at 900 mm height — "
            "explicitly demonstrates the PR #23 hose headroom/kink failure vs 1080 mm."
        ),
        dimensions=EnclosureDimensions(height_mm=900.0),
        frame_profile="3060-headers",
        joinery="cbr-plus-gussets",
        front_doors="polycarb-5mm-inset",
        side_access="sliding-exterior",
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
