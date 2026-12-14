import { describe, expect, it } from "vitest";
import type { VariantSpec } from "./types";

describe("V4 frontend schema contract", () => {
  it("accepts a well-typed VariantSpec payload", () => {
    const spec: VariantSpec = {
      id: "test-variant",
      name: "Test Variant",
      description: "Smoke check",
      dimensions: {
        width_mm: 1674,
        depth_mm: 1649,
        height_mm: 1080,
        back_opening_width_mm: 750,
        machine_width_mm: 1600,
        machine_depth_mm: 1600,
        machine_obstacle_height_mm: 600,
        workpiece_width_mm: 1219.2,
        workpiece_depth_mm: 1219.2,
        workpiece_thickness_mm: 100,
        right_wall_clearance_mm: 250,
        left_wall_clearance_mm: 1000,
        rear_wall_clearance_mm: 900,
        hose_od_mm: 40,
        hose_min_bend_radius_mm: 100,
      },
      frame_profile: "3060-headers",
      joinery: "cbr-plus-gussets",
      front_doors: "polycarb-5mm-inset",
      side_access: "swing-doors",
      roof_style: "three-panel-clamped",
      wall_material: "plywood-9mm",
      hose_system: "overhead-boom",
      hinge_class: "metal-heavy-duty",
      include_shear_walls: true,
      include_base_gasket: true,
    };
    expect(spec.dimensions.height_mm).toBe(1080);
    expect(spec.include_shear_walls).toBe(true);
  });
});
