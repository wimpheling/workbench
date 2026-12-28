"""Declarative Pydantic v2 schema for Workbench Enclosure V4.

All lengths are millimetres (mm), forces Newtons (N), stresses MPa (N/mm^2),
masses kilograms (kg), angles degrees unless suffixed `_rad`, stiffnesses N/mm
or N*mm/rad, prices EUR. Every approximated parameter retains explicit
provenance and [min, nominal, max] uncertainty bounds.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Provenance = Literal["verified-spec", "datasheet-estimate", "assumed"]
Severity = Literal["hard", "advisory"]
CheckStatus = Literal["pass", "fail", "warn", "unknown"]
DetailLevel = Literal["concept", "order"]

FrameProfileChoice = Literal["3030", "3060-headers", "3060-full", "4040", "pine-4545"]
JoineryChoice = Literal["cbr-brackets", "cbr-plus-gussets", "heavy-gussets-and-shear", "screwed-angles"]
FrontDoorChoice = Literal["glass-4mm-inset", "polycarb-5mm-inset", "polycarb-6mm-mullion", "polycarb-4mm-overlay"]
SideAccessChoice = Literal[
    "bifold-printed-track",
    "swing-doors",
    "lift-off-framed",
    "lift-off-vhb",
    "sliding-exterior",
    "left-hinged-rear-hatch",
    "left-pair-rear-panels",
]
RoofStyleChoice = Literal[
    "one-piece-single-beam",
    "two-panel-hinged",
    "two-panel-bolted",
    "three-panel-clamped",
    "four-panel-clamped",
    "six-panel-bolted",
]
WallMaterialChoice = Literal["wood-6mm", "wood-6mm-double", "plywood-9mm", "plywood-12mm"]
HoseSystemChoice = Literal["straight-placeholder", "overhead-boom", "xy-trolley"]
HingeClassChoice = Literal["cfg-3030-pa6", "metal-heavy-duty", "steel-butt"]


class RangeValue(BaseModel):
    """Explicit uncertainty interval [min, nominal, max]."""

    model_config = ConfigDict(frozen=True)

    min: float
    nominal: float
    max: float
    unit: str = ""
    provenance: Provenance = "assumed"
    note: str = ""

    @model_validator(mode="after")
    def _check_order(self) -> RangeValue:
        if not (self.min <= self.nominal <= self.max):
            raise ValueError(f"Range must satisfy min <= nominal <= max: {self}")
        return self


class EnclosureDimensions(BaseModel):
    """Clear internal envelope and machine/workpiece constraints (mm)."""

    model_config = ConfigDict(frozen=True)

    width_mm: float = Field(default=1674.0, ge=1400.0, le=2400.0)
    depth_mm: float = Field(default=1749.0, ge=1400.0, le=2400.0)
    height_mm: float = Field(default=1080.0, ge=700.0, le=1500.0)
    back_opening_width_mm: float = Field(default=750.0, ge=600.0, le=900.0)
    left_opening_width_mm: float = Field(
        default=712.0, ge=600.0, le=780.0,
        description="Clear left opening; only used by left-hinged-rear-hatch.",
    )
    machine_width_mm: float = Field(default=1600.0, ge=1000.0, le=2200.0)
    machine_depth_mm: float = Field(default=1600.0, ge=1000.0, le=2200.0)
    machine_obstacle_height_mm: float = Field(
        default=600.0,
        ge=400.0,
        le=900.0,
        description="Assumed top of Makita router/Z-carriage at Z-home; requires physical measurement.",
    )
    workpiece_width_mm: float = Field(default=1219.2, ge=300.0, le=2000.0)
    workpiece_depth_mm: float = Field(default=1219.2, ge=300.0, le=2000.0)
    workpiece_thickness_mm: float = Field(default=100.0, ge=10.0, le=250.0)
    right_wall_clearance_mm: float = Field(
        default=250.0,
        ge=50.0,
        le=2000.0,
        description="Workshop wall gap on the inaccessible right side (200-300 mm).",
    )
    left_wall_clearance_mm: float = Field(
        default=1000.0,
        ge=200.0,
        le=3000.0,
        description="Operator side workspace clearance on the left.",
    )
    rear_wall_clearance_mm: float = Field(
        default=900.0,
        ge=200.0,
        le=3000.0,
        description="Rear maintenance/door clearance.",
    )
    hose_od_mm: float = Field(default=40.0, ge=28.0, le=110.0)
    hose_min_bend_radius_mm: float = Field(default=100.0, ge=50.0, le=250.0)


class VariantSpec(BaseModel):
    """High-level architectural & parametric configuration for A/B testing."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1, max_length=64)
    name: str
    description: str = ""
    dimensions: EnclosureDimensions = Field(default_factory=EnclosureDimensions)
    frame_profile: FrameProfileChoice = "3060-headers"
    joinery: JoineryChoice = "cbr-plus-gussets"
    front_doors: FrontDoorChoice = "polycarb-5mm-inset"
    side_access: SideAccessChoice = "swing-doors"
    roof_style: RoofStyleChoice = "three-panel-clamped"
    wall_material: WallMaterialChoice = "plywood-9mm"
    hose_system: HoseSystemChoice = "overhead-boom"
    hinge_class: HingeClassChoice = "metal-heavy-duty"
    include_shear_walls: bool = True
    include_base_gasket: bool = True
    detail_level: DetailLevel = Field(
        default="concept",
        description=(
            "concept = comparison-only layout; order = real connector seating, fixings, glazing "
            "bite, door stops and accessory mounts are modelled and gated."
        ),
    )

    measurements: dict[str, float] = Field(
        default_factory=dict,
        description="Values measured on the real machine, keyed by MeasurementItem id.",
    )

    @model_validator(mode="after")
    def _order_detail_scope(self) -> VariantSpec:
        wood = {
            "frame_profile": "pine-4545", "joinery": "screwed-angles", "front_doors": "polycarb-4mm-overlay",
            "side_access": "left-pair-rear-panels", "hinge_class": "steel-butt",
        }
        chosen = [k for k, v in wood.items() if getattr(self, k) == v]
        double = self.wall_material == "wood-6mm-double"
        if chosen or double:
            fixed = {**wood, "roof_style": "two-panel-bolted", "wall_material": "wood-6mm-double" if double else "wood-6mm", "hose_system": "overhead-boom", "detail_level": "order"}
            wrong = [k for k, v in fixed.items() if getattr(self, k) != v]
            if wrong:
                raise ValueError(f"The plywood design is one fixed set of choices; these do not belong to it: {', '.join(wrong)}")
            return self
        if self.detail_level == "order" and (
            self.frame_profile != "3060-full"
            or self.side_access != "left-hinged-rear-hatch"
            or self.front_doors != "polycarb-5mm-inset"
            or self.roof_style != "two-panel-bolted"
            or self.wall_material != "plywood-9mm"
            or self.hinge_class != "metal-heavy-duty"
            or self.hose_system != "overhead-boom"
        ):
            raise ValueError(
                "Order-level detail only exists for the 3060-full / left-hinged-rear-hatch / "
                "polycarb-5mm / two-panel-bolted / plywood-9mm / metal-hinge / boom design"
            )
        return self


# ---------------------------------------------------------------------------
# Compiled Design Graph (authoritative geometry + physics + BOM structure)
# ---------------------------------------------------------------------------


class Node3D(BaseModel):
    """Structural FEA / topology node in world mm (X right, Y rear, Z up)."""

    model_config = ConfigDict(frozen=True)

    id: str
    xyz_mm: tuple[float, float, float]
    support: Literal["free", "table-contact", "pinned", "fixed"] = "free"
    tag: str = ""


class BeamMember(BaseModel):
    """1D structural beam/extrusion member between two nodes."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    catalog_id: str
    node_i: str
    node_j: str
    section_width_mm: float
    section_height_mm: float
    roll_deg: float = 0.0
    length_mm: float
    assembly: str
    joint_i_id: str | None = None
    joint_j_id: str | None = None
    color: str = "#9aa6b2"
    motion_group: str = "static"


class PanelElement(BaseModel):
    """2D plate/panel (wall, roof, door glazing) in world mm."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    catalog_id: str
    center_mm: tuple[float, float, float]
    size_mm: tuple[float, float, float]  # world-aligned box before rotation
    normal_axis: Literal["x", "y", "z"]
    thickness_mm: float
    assembly: str
    structural_shear: bool = False
    corner_node_ids: list[str] = Field(default_factory=list)
    cutouts_mm: list[dict[str, float]] = Field(default_factory=list)
    free_span_mm: tuple[float, float] | None = Field(
        default=None, description="Largest bay between supports, when ribs divide the sheet; None = the whole sheet.",
    )
    color: str = "#c9a66b"
    opacity: float = 1.0
    motion_group: str = "static"


class JointConnection(BaseModel):
    """Semi-rigid structural joint (corner bracket, gusset, blind connector, hinge)."""

    model_config = ConfigDict(frozen=True)

    id: str
    catalog_id: str
    node_id: str
    member_ids: list[str]
    kind: Literal[
        "corner-bracket", "gusset-plate", "blind-connector", "hinge", "rail-adapter", "clamp"
    ]
    rotational_stiffness_nmm_per_rad: RangeValue
    max_moment_nmm: RangeValue
    max_shear_n: RangeValue
    fastener_count: int
    onsite_ops: list[str] = Field(default_factory=list)
    connector_ids: list[str] = Field(default_factory=list)
    axis_stiffness_factors: tuple[float, float, float] = Field(
        default=(1.0, 1.0, 1.0),
        description="Multiplier on rotational stiffness about global X, Y, Z.",
    )


class ConnectorSpec(BaseModel):
    """One physical bracket/plate, its seat, and exactly which parts it joins."""

    model_config = ConfigDict(frozen=True)

    id: str
    catalog_id: str
    visual_part_id: str
    joins_part_ids: tuple[str, str]
    joint_ids: list[str] = Field(default_factory=list)
    plane_normal_axis: Literal["x", "y", "z"]
    heel_mm: tuple[float, float, float]
    leg_dirs: tuple[tuple[int, int, int], tuple[int, int, int]]


class FixingGroup(BaseModel):
    """A set of identical fasteners clamping one part to one or more supports."""

    model_config = ConfigDict(frozen=True)

    id: str
    fastener_catalog_id: str
    clamps_part_id: str
    into_part_ids: list[str]
    points_mm: list[tuple[float, float, float]]
    max_spacing_mm: float
    glued: bool = False  # sheet also bonded along every bar it is screwed to
    screw_length_mm: float = 0.0
    stack_mm: float = 0.0
    note: str = ""


class GlazingRetention(BaseModel):
    """Pane engagement in the door-frame slots, worst case over all listed effects."""

    model_config = ConfigDict(frozen=True)

    panel_id: str
    daylight_mm: tuple[float, float]
    cut_mm: tuple[float, float]
    slot_depth_mm: float
    nominal_bite_mm: float
    thermal_loss_mm: float
    cut_tolerance_loss_mm: float
    position_loss_mm: float
    edge_gap_mm: float
    thermal_growth_need_mm: float


class AccessoryMount(BaseModel):
    """How a part that is not frame, sheet or door hardware is held up."""

    model_config = ConfigDict(frozen=True)

    id: str
    part_id: str
    host_part_id: str
    kind: Literal["bolt", "wood-screw", "strap", "hole-fit", "glue"]
    points_mm: list[tuple[float, float, float]] = Field(min_length=1)
    hole_mm: float = Field(description="Hole drilled in the host sheet; 0 = drill from the real part or no hole.")
    standoff_mm: float = 0.0
    note: str = ""


class MachinePlacement(BaseModel):
    """Machine footprint plus travel overhang inside the enclosure (world mm)."""

    model_config = ConfigDict(frozen=True)

    footprint_mm: tuple[float, float]
    origin_xy_mm: tuple[float, float]
    overhang_front_mm: float
    overhang_rear_mm: float
    overhang_left_mm: float
    overhang_right_mm: float
    table_z_mm: float
    top_z_mm: float
    clearance_front_mm: float
    clearance_rear_mm: float
    clearance_left_mm: float
    clearance_right_mm: float
    provenance: Provenance = "assumed"


class DoorMechanism(BaseModel):
    """Kinematic & dynamic door definition."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    side: Literal["front-left", "front-right", "left-rear", "back-right"]
    mechanism: Literal["swing", "bifold-track", "lift-off-framed", "lift-off-vhb", "lift-off-hatch", "sliding-exterior"]
    hinge_pivot_mm: tuple[float, float, float]
    hinge_axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    open_angle_deg: float = 100.0
    swing_sign: Literal[-1, 1] = 1
    leaf_width_mm: float
    leaf_height_mm: float
    secondary_width_mm: float = 0.0
    leaf_mass_kg: float
    secondary_mass_kg: float = 0.0
    hinge_count: int = 3
    hinge_catalog_id: str = "CFG3030"
    hinge_z_stations_mm: list[float] = Field(default_factory=list)
    opening_order: int = 0
    part_ids_primary: list[str] = Field(default_factory=list)
    part_ids_secondary: list[str] = Field(default_factory=list)
    guide_header_member_id: str | None = None
    guide_rail_eccentricity_mm: float = 0.0
    printed_parts_count: int = 0
    hardware_parts_count: int = 0


class VisualPart(BaseModel):
    """Authoritative 3D primitive for viewport, picking, exploded view, and STEP export."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    category: Literal[
        "extrusion",
        "timber",
        "panel",
        "glazing",
        "hardware",
        "hose",
        "reference",
        "printed",
        "electrical",
        "airflow",
    ]
    assembly: str
    center_mm: tuple[float, float, float]
    size_mm: tuple[float, float, float]
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)
    shape: Literal["box", "cylinder"] = "box"
    color: str = "#9aa6b2"
    opacity: float = 1.0
    motion_group: str = "static"
    catalog_id: str | None = None
    step_mesh_id: str | None = None
    step_source_file: str | None = None
    mass_kg: float = 0.0
    provenance: Provenance = "datasheet-estimate"
    explode_dir: tuple[float, float, float] = (0.0, 0.0, 0.0)
    assembly_step: int = Field(default=1, ge=1, le=7)


class HoseRouteSpec(BaseModel):
    """Vacuum dust-hose routing geometry and parameters (from PR #23 study)."""

    model_config = ConfigDict(frozen=True)

    system: HoseSystemChoice
    roof_entry_xy_mm: tuple[float, float]
    boom_pivot_xy_mm: tuple[float, float] = (0.0, 0.0)
    boom_link_length_mm: float = 430.0
    roof_underside_z_mm: float
    obstacle_top_z_mm: float
    available_headroom_mm: float
    suspension_drop_mm: float
    hanging_length_mm: float = 0.0
    hose_od_mm: float
    min_bend_radius_mm: float
    required_loop_height_mm: float
    hose_mass_kg_per_m: float = 0.35
    hose_bend_stiffness_nm_per_rad: float = 1.2
    estimated_total_length_mm: float = 2800.0
    bulkhead_beam_clearance_mm: float = 100.0


class GeometryClearanceReport(BaseModel):
    """Geometric clearance, workpiece loading, airflow inlet, and collision screening."""

    model_config = ConfigDict(frozen=True)

    workpiece_loading_ok: bool
    front_aperture_width_mm: float
    front_aperture_height_mm: float
    loading_margin_width_mm: float
    loading_margin_height_mm: float
    swept_door_collision_free: bool
    air_inlet_width_mm: float
    air_inlet_height_mm: float
    air_inlet_min_passage_mm2: float
    hose_cross_section_mm2: float
    inlet_to_hose_ratio: float
    right_wall_no_service_items: bool
    collision_pair_count: int = 0
    collision_pairs: list[str] = Field(default_factory=list)
    swept_collisions: list[str] = Field(default_factory=list)
    machine_conflicts: list[str] = Field(default_factory=list)
    seating_issues: list[str] = Field(default_factory=list)
    fixing_issues: list[str] = Field(default_factory=list)
    mounting_issues: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class DesignGraph(BaseModel):
    """Compiled, deterministic engineering representation of a VariantSpec."""

    model_config = ConfigDict(frozen=True)

    schema_version: str = "4.4.0"
    revision: str
    variant: VariantSpec
    nodes: list[Node3D]
    beams: list[BeamMember]
    panels: list[PanelElement]
    joints: list[JointConnection]
    doors: list[DoorMechanism]
    visual_parts: list[VisualPart]
    hose: HoseRouteSpec
    clearance: GeometryClearanceReport
    total_mass_kg: float
    center_of_mass_mm: tuple[float, float, float]
    connectors: list[ConnectorSpec] = Field(default_factory=list)
    fixings: list[FixingGroup] = Field(default_factory=list)
    glazing: list[GlazingRetention] = Field(default_factory=list)
    mounts: list[AccessoryMount] = Field(default_factory=list)
    machine: MachinePlacement | None = None


# ---------------------------------------------------------------------------
# Simulation, Invariant, BOM, Mountability & Evaluation Outputs
# ---------------------------------------------------------------------------


class JointLoadResult(BaseModel):
    """Recovered end moment & shear on a structural joint."""

    model_config = ConfigDict(frozen=True)

    joint_id: str
    catalog_id: str
    node_id: str
    moment_nm: float
    shear_n: float
    utilization: float


class LoadCaseResult(BaseModel):
    """Result of one 3D FEA static load case."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    description: str
    joint_stiffness_scenario: Literal["conservative", "nominal", "rigid"]
    max_displacement_mm: float
    max_displacement_node: str
    front_beam_sag_mm: float
    racking_drift_mm: float
    max_beam_stress_mpa: float
    max_beam_utilization: float
    max_joint_utilization: float
    worst_joint_id: str
    roof_beam_sag_mm: float = 0.0
    panel_fastener_utilization: float = 0.0
    max_uplift_n: float = 0.0
    base_shear_n: float = 0.0
    equilibrium_residual: float = 0.0
    node_displacements_mm: dict[str, tuple[float, float, float]]
    node_rotations_rad: dict[str, tuple[float, float, float]] = Field(default_factory=dict)
    beam_utilizations: dict[str, float]
    top_joint_loads: list[JointLoadResult] = Field(default_factory=list)


class ModalMode(BaseModel):
    """3D structural vibration mode shape and frequency."""

    model_config = ConfigDict(frozen=True)

    mode_index: int
    freq_hz: float
    dominant_axis: Literal["X", "Y", "Z", "torsion"]
    node_mode_shape: dict[str, tuple[float, float, float]]


class DoorSagResult(BaseModel):
    """Cantilever sag and hinge/post load result for a door."""

    model_config = ConfigDict(frozen=True)

    door_id: str
    mechanism: str
    leaf_mass_kg: float
    open_tip_sag_mm: float
    closed_hinge_moment_nm: float
    hinge_load_utilization: float
    header_twist_deflection_mm: float = 0.0


class PanelFlexResult(BaseModel):
    """Kirchhoff/Mindlin rectangular plate deflection check."""

    model_config = ConfigDict(frozen=True)

    panel_id: str
    assembly: str
    span_short_mm: float
    span_long_mm: float
    thickness_mm: float
    gravity_sag_mm: float
    live_load_sag_mm: float
    vacuum_400pa_sag_mm: float = 0.0
    fault_pressure_pa: float = 400.0
    edge_pull_in_mm: float = 0.0
    max_stress_mpa: float
    utilization: float


class UncertaintySensitivityItem(BaseModel):
    """Sensitivity of a key output metric to an unconfirmed physical assumption."""

    model_config = ConfigDict(frozen=True)

    assumption: str
    metric: str
    unit: str
    low_label: str
    high_label: str
    low_value: float
    nominal_value: float
    high_value: float
    limit: float
    changes_pass_fail: bool


class FeaReport(BaseModel):
    """Complete structural FEA report including uncertainty sweeps & modal analysis."""

    model_config = ConfigDict(frozen=True)

    solver: str = "3D-Timoshenko-SemiRigid-DirectStiffness-v4.1"
    solve_time_ms: float
    load_cases: list[LoadCaseResult]
    door_sag: list[DoorSagResult]
    panel_flex: list[PanelFlexResult]
    modal_modes: list[ModalMode] = Field(default_factory=list)
    sensitivity: list[UncertaintySensitivityItem] = Field(default_factory=list)
    first_modal_freq_hz: float
    second_modal_freq_hz: float
    conservative_max_racking_mm: float
    nominal_max_racking_mm: float
    conservative_front_sag_mm: float
    nominal_front_sag_mm: float
    vacuum_400pa_max_panel_sag_mm: float = 0.0
    min_column_buckling_sf: float = 25.0
    worst_door_sag_mm: float
    worst_hinge_utilization: float
    worst_joint_utilization: float
    worst_beam_utilization: float
    worst_panel_sag_mm: float
    structural_safety_factor: float


class PhysicsFrame(BaseModel):
    """One recorded simulation keyframe for 3D playback."""

    model_config = ConfigDict(frozen=True)

    t_s: float
    door_angles_deg: dict[str, float] = Field(default_factory=dict)
    door_secondary_angles_deg: dict[str, float] = Field(default_factory=dict)
    gantry_xy_mm: tuple[float, float] = (837.0, 824.5)
    hose_points_mm: list[tuple[float, float, float]] = Field(default_factory=list)
    peak_force_n: float = 0.0
    frame_tilt_deg: float = 0.0


class DoorDynamicTest(BaseModel):
    """MuJoCo dynamic opening/closing + jam-sensitivity test for a door."""

    model_config = ConfigDict(frozen=True)

    door_id: str
    mechanism: str
    target_angle_deg: float
    achieved_angle_deg: float
    peak_pull_force_n: float
    steady_pull_force_n: float
    misaligned_2mm_peak_force_n: float = 0.0
    jammed: bool
    jam_risk_score: float = Field(ge=0.0, le=1.0)
    vacuum_on_peak_force_n: float = 0.0
    solver_stable: bool = True
    hinge_peak_reaction_n: float
    angle_trace_deg: list[float] = Field(default_factory=list)
    force_trace_n: list[float] = Field(default_factory=list)
    note: str = ""


class HoseDynamicTest(BaseModel):
    """MuJoCo articulated vacuum hose sweep across CNC XY travel."""

    model_config = ConfigDict(frozen=True)

    system: HoseSystemChoice
    headroom_margin_mm: float
    min_achieved_clearance_mm: float
    peak_carriage_drag_n: float
    max_hose_bend_angle_deg: float
    snagged_or_kinked: bool
    min_bend_radius_mm: float = 0.0
    stiff_hose_drag_n: float = 0.0
    solver_stable: bool = True
    frames: list[PhysicsFrame] = Field(default_factory=list)
    note: str = ""


class StabilityTest(BaseModel):
    """MuJoCo whole-enclosure stability, bump, and CNC E-stop impulse test."""

    model_config = ConfigDict(frozen=True)

    all_doors_open_com_margin_mm: float
    tip_over_push_force_n: float
    max_tilt_under_150n_deg: float
    cnc_estop_impulse_n: float = 180.0
    cnc_estop_tilt_deg: float = 0.0
    stability_frames: list[PhysicsFrame] = Field(default_factory=list)
    stable: bool


class MujocoReport(BaseModel):
    """Full MuJoCo multi-body physical simulation report."""

    model_config = ConfigDict(frozen=True)

    engine: str
    solve_time_ms: float
    door_tests: list[DoorDynamicTest]
    hose_test: HoseDynamicTest
    stability_test: StabilityTest
    door_playback_frames: list[PhysicsFrame] = Field(default_factory=list)
    any_door_jammed: bool
    max_door_pull_force_n: float
    hose_snag_free: bool
    stable: bool


class InvariantResult(BaseModel):
    """One named engineering invariant evaluated against measured physics/geometry."""

    model_config = ConfigDict(frozen=True)

    id: str
    category: Literal["structure", "dynamics", "geometry", "hose", "airflow", "mounting", "budget", "solver"]
    severity: Severity
    status: CheckStatus
    title: str
    measured: float
    limit: float
    unit: str
    comparison: Literal["<=", ">="]
    provenance: Provenance
    message: str


class BomLineItem(BaseModel):
    """Aggregated Bill of Materials line item with provenance and cost interval."""

    model_config = ConfigDict(frozen=True)

    catalog_id: str
    name: str
    category: str
    supplier: str
    product_code: str
    quantity: int
    unit: str
    cut_lengths_mm: list[float] = Field(default_factory=list)
    total_length_m: float = 0.0
    total_area_m2: float = 0.0
    mass_kg: float
    unit_price_eur: RangeValue
    total_price_eur: RangeValue
    provenance: Provenance
    notes: str = ""


class AssemblyStep(BaseModel):
    """Generated workshop assembly/commissioning step for a variant."""

    model_config = ConfigDict(frozen=True)

    step_number: int
    title: str
    estimated_minutes: int
    people_required: int = 1
    tools: list[str]
    details: str


class BomReport(BaseModel):
    """Full BOM, cost range breakdown, and assembly sequence."""

    model_config = ConfigDict(frozen=True)

    lines: list[BomLineItem]
    total_price_eur: RangeValue
    cost_by_category_eur: dict[str, float]
    cost_by_supplier_eur: dict[str, float] = Field(default_factory=dict)
    total_mass_kg: float
    verified_cost_share_pct: float
    assembly_steps: list[AssemblyStep] = Field(default_factory=list)


class MountabilityReport(BaseModel):
    """Quantitative ease-of-mounting and maintenance assessment."""

    model_config = ConfigDict(frozen=True)

    score_0_to_100: float = Field(ge=0.0, le=100.0)
    total_part_count: int
    unique_sku_count: int
    total_fastener_count: int
    roof_fastener_count: int
    printed_part_count: int
    onsite_metal_ops_count: int
    onsite_ops_list: list[str]
    estimated_assembly_hours: RangeValue
    roof_panel_removal_seconds: float
    two_person_steps: int
    notes: list[str] = Field(default_factory=list)


class ScoreCard(BaseModel):
    """Normalized A/B comparison scorecard (0-100) + hard pass/fail gate."""

    model_config = ConfigDict(frozen=True)

    solidity_score: float = Field(ge=0.0, le=100.0)
    mountability_score: float = Field(ge=0.0, le=100.0)
    price_score: float = Field(ge=0.0, le=100.0)
    overall_score: float = Field(ge=0.0, le=100.0)
    hard_invariants_passed: int
    hard_invariants_total: int
    hard_invariants_failed: int
    warnings_count: int
    all_hard_passed: bool


class AirflowCase(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    suction_pa: float
    flow_m3h: float
    inlet_share_pct: float
    air_rise_k: float
    seam_gap_mm: float


class AirflowReport(BaseModel):
    """Suction, flow and heating from the vacuum/inlet/leakage balance."""

    model_config = ConfigDict(frozen=True)

    cases: list[AirflowCase]
    operating_pa: float
    fault_pa: float
    note: str = ""


class MeasurementItem(BaseModel):
    """A physical value no simulation can supply, with the band the design tolerates."""

    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    how: str
    unit: str
    design_value: float
    accept_min: float | None = None
    accept_max: float | None = None
    measured: float | None = None
    status: CheckStatus = "unknown"
    blocks: list[str] = Field(default_factory=list)


class OrderReadiness(BaseModel):
    """Whether the design may be ordered, and what still stands in the way."""

    model_config = ConfigDict(frozen=True)

    detail_level: DetailLevel
    digital_pass: bool
    ready_to_order: bool
    failed_checks: list[str] = Field(default_factory=list)
    measurements: list[MeasurementItem] = Field(default_factory=list)
    physical_only: list[str] = Field(default_factory=list)
    summary: str = ""


class VariantEvaluation(BaseModel):
    """Complete evaluation package for a single variant."""

    model_config = ConfigDict(frozen=True)

    design: DesignGraph
    fea: FeaReport
    mujoco: MujocoReport
    bom: BomReport
    mountability: MountabilityReport
    invariants: list[InvariantResult]
    scorecard: ScoreCard
    airflow: AirflowReport | None = None
    order: OrderReadiness | None = None


class AblationImpact(BaseModel):
    """Single-factor what-if delta from toggling one design decision on a variant."""

    model_config = ConfigDict(frozen=True)

    change_label: str
    field: str
    new_value: str
    delta_solidity: float
    delta_mountability: float
    delta_price_eur: float
    delta_racking_mm: float
    delta_hard_passed: int
    all_hard_passed_after: bool


class ComparisonSummary(BaseModel):
    """Side-by-side A/B evaluation across multiple variants."""

    model_config = ConfigDict(frozen=True)

    evaluations: list[VariantEvaluation]
    recommended_variant_id: str
    pareto_frontier_ids: list[str]
