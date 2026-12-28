export type Provenance = "verified-spec" | "datasheet-estimate" | "assumed";
export type CheckStatus = "pass" | "fail" | "warn" | "unknown";

export interface RangeValue {
  min: number;
  nominal: number;
  max: number;
  unit: string;
  provenance: Provenance;
  note: string;
}

export interface EnclosureDimensions {
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  back_opening_width_mm: number;
  machine_width_mm: number;
  machine_depth_mm: number;
  machine_obstacle_height_mm: number;
  workpiece_width_mm: number;
  workpiece_depth_mm: number;
  workpiece_thickness_mm: number;
  right_wall_clearance_mm: number;
  left_wall_clearance_mm: number;
  rear_wall_clearance_mm: number;
  hose_od_mm: number;
  hose_min_bend_radius_mm: number;
}

export interface VariantSpec {
  id: string;
  name: string;
  description: string;
  dimensions: EnclosureDimensions;
  frame_profile: "3030" | "3060-headers" | "3060-full" | "4040" | "pine-4545";
  joinery: "cbr-brackets" | "cbr-plus-gussets" | "heavy-gussets-and-shear" | "screwed-angles";
  front_doors: "glass-4mm-inset" | "polycarb-5mm-inset" | "polycarb-6mm-mullion" | "polycarb-4mm-overlay";
  side_access:
    | "bifold-printed-track"
    | "swing-doors"
    | "lift-off-framed"
    | "lift-off-vhb"
    | "sliding-exterior"
    | "left-hinged-rear-hatch"
    | "left-pair-rear-panels";
  roof_style:
    | "one-piece-single-beam"
    | "two-panel-hinged"
    | "two-panel-bolted"
    | "three-panel-clamped"
    | "four-panel-clamped"
    | "six-panel-bolted";
  wall_material: "wood-6mm" | "wood-6mm-double" | "plywood-9mm" | "plywood-12mm";
  hose_system: "straight-placeholder" | "overhead-boom" | "xy-trolley";
  hinge_class: "cfg-3030-pa6" | "metal-heavy-duty" | "steel-butt";
  include_shear_walls: boolean;
  include_base_gasket: boolean;
  detail_level?: "concept" | "order";
  measurements?: Record<string, number>;
}

export interface Node3D {
  id: string;
  xyz_mm: [number, number, number];
  support: string;
  tag: string;
}

export interface BeamMember {
  id: string;
  name: string;
  catalog_id: string;
  node_i: string;
  node_j: string;
  section_width_mm: number;
  section_height_mm: number;
  roll_deg: number;
  length_mm: number;
  assembly: string;
  color: string;
}

export interface PanelElement {
  id: string;
  name: string;
  catalog_id: string;
  center_mm: [number, number, number];
  size_mm: [number, number, number];
  normal_axis: "x" | "y" | "z";
  thickness_mm: number;
  assembly: string;
  structural_shear: boolean;
  color: string;
  opacity: number;
  motion_group: string;
}

export interface DoorMechanism {
  id: string;
  name: string;
  side: "front-left" | "front-right" | "left-rear" | "back-right";
  mechanism:
    | "swing"
    | "bifold-track"
    | "lift-off-framed"
    | "lift-off-vhb"
    | "lift-off-hatch"
    | "sliding-exterior";
  hinge_pivot_mm: [number, number, number];
  open_angle_deg: number;
  swing_sign: -1 | 1;
  leaf_width_mm: number;
  leaf_height_mm: number;
  secondary_width_mm: number;
  leaf_mass_kg: number;
  secondary_mass_kg: number;
  hinge_count: number;
  hinge_catalog_id: string;
  opening_order: number;
  part_ids_primary: string[];
  part_ids_secondary: string[];
}

export interface VisualPart {
  id: string;
  name: string;
  category: string;
  assembly: string;
  center_mm: [number, number, number];
  size_mm: [number, number, number];
  rotation_deg: [number, number, number];
  shape: "box" | "cylinder";
  color: string;
  opacity: number;
  motion_group: string;
  catalog_id?: string | null;
  step_mesh_id?: string | null;
  step_source_file?: string | null;
  mass_kg: number;
  provenance: Provenance;
  explode_dir: [number, number, number];
  assembly_step?: number;
}

export interface HoseRouteSpec {
  system: VariantSpec["hose_system"];
  roof_entry_xy_mm: [number, number];
  boom_pivot_xy_mm?: [number, number];
  boom_link_length_mm?: number;
  hanging_length_mm?: number;
  roof_underside_z_mm: number;
  obstacle_top_z_mm: number;
  available_headroom_mm: number;
  suspension_drop_mm: number;
  hose_od_mm: number;
  min_bend_radius_mm: number;
  required_loop_height_mm: number;
  estimated_total_length_mm: number;
  bulkhead_beam_clearance_mm?: number;
}

export interface GeometryClearanceReport {
  workpiece_loading_ok: boolean;
  front_aperture_width_mm: number;
  front_aperture_height_mm: number;
  loading_margin_width_mm: number;
  loading_margin_height_mm: number;
  swept_door_collision_free: boolean;
  air_inlet_width_mm: number;
  air_inlet_height_mm: number;
  air_inlet_min_passage_mm2: number;
  hose_cross_section_mm2: number;
  inlet_to_hose_ratio: number;
  right_wall_no_service_items: boolean;
  collision_pair_count?: number;
  collision_pairs?: string[];
  notes: string[];
}

export interface MeasurementItem {
  id: string;
  title: string;
  how: string;
  unit: string;
  design_value: number;
  accept_min: number | null;
  accept_max: number | null;
  measured: number | null;
  status: CheckStatus;
  blocks: string[];
}

export interface OrderReadiness {
  detail_level: "concept" | "order";
  digital_pass: boolean;
  ready_to_order: boolean;
  failed_checks: string[];
  measurements: MeasurementItem[];
  physical_only: string[];
  summary: string;
}

export interface AirflowReport {
  cases: { id: string; name: string; suction_pa: number; flow_m3h: number; air_rise_k: number }[];
  operating_pa: number;
  fault_pa: number;
  note: string;
}

export interface DesignGraph {
  schema_version: string;
  revision: string;
  variant: VariantSpec;
  nodes: Node3D[];
  beams: BeamMember[];
  panels: PanelElement[];
  doors: DoorMechanism[];
  visual_parts: VisualPart[];
  hose: HoseRouteSpec;
  clearance: GeometryClearanceReport;
  total_mass_kg: number;
  center_of_mass_mm: [number, number, number];
}

export interface JointLoadResult {
  joint_id: string;
  catalog_id: string;
  node_id: string;
  moment_nm: number;
  shear_n: number;
  utilization: number;
}

export interface LoadCaseResult {
  id: string;
  name: string;
  description: string;
  joint_stiffness_scenario: "conservative" | "nominal" | "rigid";
  max_displacement_mm: number;
  max_displacement_node: string;
  front_beam_sag_mm: number;
  racking_drift_mm: number;
  max_beam_stress_mpa: number;
  max_beam_utilization: number;
  max_joint_utilization: number;
  worst_joint_id: string;
  node_displacements_mm: Record<string, [number, number, number]>;
  node_rotations_rad: Record<string, [number, number, number]>;
  beam_utilizations: Record<string, number>;
  top_joint_loads: JointLoadResult[];
}

export interface ModalMode {
  mode_index: number;
  freq_hz: number;
  dominant_axis: "X" | "Y" | "Z" | "torsion";
  node_mode_shape: Record<string, [number, number, number]>;
}

export interface DoorSagResult {
  door_id: string;
  mechanism: string;
  leaf_mass_kg: number;
  open_tip_sag_mm: number;
  closed_hinge_moment_nm: number;
  hinge_load_utilization: number;
  header_twist_deflection_mm: number;
}

export interface PanelFlexResult {
  panel_id: string;
  assembly: string;
  span_short_mm: number;
  span_long_mm: number;
  thickness_mm: number;
  gravity_sag_mm: number;
  live_load_sag_mm: number;
  vacuum_400pa_sag_mm: number;
  max_stress_mpa: number;
  utilization: number;
}

export interface UncertaintySensitivityItem {
  assumption: string;
  metric: string;
  unit: string;
  low_label: string;
  high_label: string;
  low_value: number;
  nominal_value: number;
  high_value: number;
  limit: number;
  changes_pass_fail: boolean;
}

export interface FeaReport {
  solver: string;
  solve_time_ms: number;
  load_cases: LoadCaseResult[];
  door_sag: DoorSagResult[];
  panel_flex: PanelFlexResult[];
  modal_modes: ModalMode[];
  sensitivity: UncertaintySensitivityItem[];
  first_modal_freq_hz: number;
  second_modal_freq_hz: number;
  conservative_max_racking_mm: number;
  nominal_max_racking_mm: number;
  conservative_front_sag_mm: number;
  nominal_front_sag_mm: number;
  vacuum_400pa_max_panel_sag_mm: number;
  min_column_buckling_sf: number;
  worst_door_sag_mm: number;
  worst_hinge_utilization: number;
  worst_joint_utilization: number;
  worst_beam_utilization: number;
  worst_panel_sag_mm: number;
  structural_safety_factor: number;
}

export interface PhysicsFrame {
  t_s: number;
  door_angles_deg: Record<string, number>;
  door_secondary_angles_deg: Record<string, number>;
  gantry_xy_mm: [number, number];
  hose_points_mm: [number, number, number][];
  peak_force_n: number;
  frame_tilt_deg: number;
}

export interface DoorDynamicTest {
  door_id: string;
  mechanism: string;
  target_angle_deg: number;
  achieved_angle_deg: number;
  peak_pull_force_n: number;
  steady_pull_force_n: number;
  misaligned_2mm_peak_force_n: number;
  jammed: boolean;
  jam_risk_score: number;
  hinge_peak_reaction_n: number;
  angle_trace_deg: number[];
  force_trace_n: number[];
  note: string;
}

export interface HoseDynamicTest {
  system: VariantSpec["hose_system"];
  headroom_margin_mm: number;
  min_achieved_clearance_mm: number;
  peak_carriage_drag_n: number;
  max_hose_bend_angle_deg: number;
  snagged_or_kinked: boolean;
  frames: PhysicsFrame[];
  note: string;
}

export interface StabilityTest {
  all_doors_open_com_margin_mm: number;
  tip_over_push_force_n: number;
  max_tilt_under_150n_deg: number;
  cnc_estop_impulse_n: number;
  cnc_estop_tilt_deg: number;
  stability_frames: PhysicsFrame[];
  stable: boolean;
}

export interface MujocoReport {
  engine: string;
  solve_time_ms: number;
  door_tests: DoorDynamicTest[];
  hose_test: HoseDynamicTest;
  stability_test: StabilityTest;
  door_playback_frames: PhysicsFrame[];
  any_door_jammed: boolean;
  max_door_pull_force_n: number;
  hose_snag_free: boolean;
  stable: boolean;
}

export interface InvariantResult {
  id: string;
  category: string;
  severity: "hard" | "advisory";
  status: CheckStatus;
  title: string;
  measured: number;
  limit: number;
  unit: string;
  comparison: "<=" | ">=";
  provenance: Provenance;
  message: string;
}

export interface BomLineItem {
  catalog_id: string;
  name: string;
  category: string;
  supplier: string;
  product_code: string;
  quantity: number;
  unit: string;
  cut_lengths_mm: number[];
  total_length_m: number;
  total_area_m2: number;
  mass_kg: number;
  unit_price_eur: RangeValue;
  total_price_eur: RangeValue;
  provenance: Provenance;
  notes: string;
}

export interface AssemblyStep {
  step_number: number;
  title: string;
  estimated_minutes: number;
  people_required: number;
  tools: string[];
  details: string;
}

export interface BomReport {
  lines: BomLineItem[];
  total_price_eur: RangeValue;
  cost_by_category_eur: Record<string, number>;
  cost_by_supplier_eur: Record<string, number>;
  total_mass_kg: number;
  verified_cost_share_pct: number;
  assembly_steps: AssemblyStep[];
}

export interface MountabilityReport {
  score_0_to_100: number;
  total_part_count: number;
  unique_sku_count: number;
  total_fastener_count: number;
  roof_fastener_count: number;
  printed_part_count: number;
  onsite_metal_ops_count: number;
  onsite_ops_list: string[];
  estimated_assembly_hours: RangeValue;
  roof_panel_removal_seconds: number;
  two_person_steps: number;
  notes: string[];
}

export interface ScoreCard {
  solidity_score: number;
  mountability_score: number;
  price_score: number;
  overall_score: number;
  hard_invariants_passed: number;
  hard_invariants_total: number;
  hard_invariants_failed: number;
  warnings_count: number;
  all_hard_passed: boolean;
}

export interface VariantEvaluation {
  design: DesignGraph;
  fea: FeaReport;
  mujoco: MujocoReport;
  bom: BomReport;
  mountability: MountabilityReport;
  invariants: InvariantResult[];
  scorecard: ScoreCard;
  airflow?: AirflowReport | null;
  order?: OrderReadiness | null;
}

export interface AblationImpact {
  change_label: string;
  field: string;
  new_value: string;
  delta_solidity: number;
  delta_mountability: number;
  delta_price_eur: number;
  delta_racking_mm: number;
  delta_hard_passed: number;
  all_hard_passed_after: boolean;
}

export interface ComparisonSummary {
  evaluations: VariantEvaluation[];
  recommended_variant_id: string;
  pareto_frontier_ids: string[];
}

export interface OptionChoice {
  value: string;
  label: string;
}

export interface VariantsMetadata {
  presets: VariantSpec[];
  options: Record<string, OptionChoice[]>;
}
