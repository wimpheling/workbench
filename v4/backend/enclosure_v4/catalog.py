"""Component catalog with structural properties, Portugal/EU pricing, and provenance.

Datasheet values come from the Reiman Portugal / Wolweiss 30/40-series catalogue
and Elesa+Ganter datasheets retained in `v3/backend/enclosure/assets/`.
Unsourced or approximated hardware is explicitly labeled `datasheet-estimate`
or `assumed` with realistic [min, nominal, max] uncertainty ranges.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .schema import Provenance, RangeValue


class ProfileSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    catalog_id: str
    name: str
    supplier: str
    product_code: str
    width_mm: float
    height_mm: float
    area_mm2: float
    ix_mm4: float  # bending about local X (height axis is Y)
    iy_mm4: float  # bending about local Y (width axis is X)
    j_mm4: float  # torsional constant
    e_mpa: float = 69000.0  # 6063-T5/T6 aluminium
    g_mpa: float = 26000.0
    yield_mpa: float = 160.0  # 6063-T5 conservative yield
    mass_kg_per_m: float
    price_eur_per_m: RangeValue
    cut_fee_eur: float = 1.50
    provenance: Provenance


class PanelMaterialSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    catalog_id: str
    name: str
    supplier: str
    product_code: str
    material_kind: str
    thickness_mm: float
    density_kg_per_m3: float
    e_mpa: float
    g_mpa: float
    poisson: float
    allowable_stress_mpa: float
    price_eur_per_m2: RangeValue
    provenance: Provenance


class JointHardwareSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    catalog_id: str
    name: str
    supplier: str
    product_code: str
    kind: str
    mass_kg: float
    rotational_stiffness_nmm_per_rad: RangeValue
    max_moment_nmm: RangeValue
    max_shear_n: RangeValue
    fastener_count: int
    unit_price_eur: RangeValue
    provenance: Provenance
    notes: str = ""


class HingeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    catalog_id: str
    name: str
    supplier: str
    product_code: str
    mass_kg: float
    max_radial_load_n: RangeValue
    max_axial_load_n: RangeValue
    rotational_sag_stiffness_nmm_per_rad: RangeValue
    friction_torque_nm: float
    fastener_count: int
    unit_price_eur: RangeValue
    provenance: Provenance
    notes: str = ""


class MiscHardwareSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    catalog_id: str
    name: str
    supplier: str
    product_code: str
    category: str
    mass_kg: float
    unit_price_eur: RangeValue
    provenance: Provenance
    notes: str = ""


# ---------------------------------------------------------------------------
# Extrusion profiles (Wolweiss / Reiman Portugal catalogue)
# ---------------------------------------------------------------------------

PROFILES: dict[str, ProfileSpec] = {
    "AST03003004": ProfileSpec(
        catalog_id="AST03003004",
        name="30×30 T-slot aluminium extrusion (slot 8)",
        supplier="Reiman Portugal / Wolweiss",
        product_code="AST03003004",
        width_mm=30.0,
        height_mm=30.0,
        area_mm2=333.0,
        ix_mm4=29000.0,  # 2.9 cm^4 from Wolweiss p. catalogue
        iy_mm4=29000.0,
        j_mm4=16500.0,  # closed centre bore + open slots estimate
        mass_kg_per_m=0.90,
        price_eur_per_m=RangeValue(
            min=8.5, nominal=11.0, max=14.5, unit="EUR/m", provenance="datasheet-estimate",
            note="EU/Portugal retail cut-to-length 3030 slot-8 estimate",
        ),
        cut_fee_eur=1.5,
        provenance="verified-spec",
    ),
    "AST03006006": ProfileSpec(
        catalog_id="AST03006006",
        name="30×60 T-slot aluminium extrusion (slot 8)",
        supplier="Reiman Portugal / Wolweiss",
        product_code="AST03006006",
        width_mm=30.0,
        height_mm=60.0,
        area_mm2=592.0,
        ix_mm4=199000.0,  # 19.9 cm^4 strong axis (60 mm tall)
        iy_mm4=53000.0,  # 5.3 cm^4 weak axis (30 mm wide)
        j_mm4=62000.0,
        mass_kg_per_m=1.60,
        price_eur_per_m=RangeValue(
            min=15.0, nominal=19.5, max=25.0, unit="EUR/m", provenance="datasheet-estimate",
            note="EU/Portugal retail cut-to-length 3060 slot-8 estimate",
        ),
        cut_fee_eur=2.0,
        provenance="verified-spec",
    ),
    "AST04004004": ProfileSpec(
        catalog_id="AST04004004",
        name="40×40 T-slot aluminium extrusion (slot 8/10)",
        supplier="Reiman Portugal / Wolweiss",
        product_code="AST04004004",
        width_mm=40.0,
        height_mm=40.0,
        area_mm2=580.0,
        ix_mm4=94000.0,  # ~9.4 cm^4 typical 4040 light/medium
        iy_mm4=94000.0,
        j_mm4=52000.0,
        mass_kg_per_m=1.58,
        price_eur_per_m=RangeValue(
            min=14.0, nominal=18.5, max=24.0, unit="EUR/m", provenance="datasheet-estimate",
            note="Standard EU 4040 extrusion estimate",
        ),
        cut_fee_eur=2.0,
        provenance="datasheet-estimate",
    ),
}


# ---------------------------------------------------------------------------
# Sheet / Glazing Panels
# ---------------------------------------------------------------------------

PANELS: dict[str, PanelMaterialSpec] = {
    "WOOD-6MM": PanelMaterialSpec(
        catalog_id="WOOD-6MM",
        name="6 mm birch/poplar plywood panel",
        supplier="Leroy Merlin / local timber supplier",
        product_code="PLY-6MM",
        material_kind="wood",
        thickness_mm=6.0,
        density_kg_per_m3=620.0,
        e_mpa=6500.0,
        g_mpa=520.0,
        poisson=0.30,
        allowable_stress_mpa=12.0,
        price_eur_per_m2=RangeValue(
            min=12.0, nominal=17.0, max=24.0, unit="EUR/m2", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
    "PLY-9MM": PanelMaterialSpec(
        catalog_id="PLY-9MM",
        name="9 mm birch structural plywood",
        supplier="Leroy Merlin / local timber supplier",
        product_code="PLY-9MM",
        material_kind="wood",
        thickness_mm=9.0,
        density_kg_per_m3=680.0,
        e_mpa=8500.0,
        g_mpa=650.0,
        poisson=0.30,
        allowable_stress_mpa=15.0,
        price_eur_per_m2=RangeValue(
            min=18.0, nominal=25.0, max=34.0, unit="EUR/m2", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
    "PLY-12MM": PanelMaterialSpec(
        catalog_id="PLY-12MM",
        name="12 mm birch structural plywood",
        supplier="Leroy Merlin / local timber supplier",
        product_code="PLY-12MM",
        material_kind="wood",
        thickness_mm=12.0,
        density_kg_per_m3=680.0,
        e_mpa=9000.0,
        g_mpa=700.0,
        poisson=0.30,
        allowable_stress_mpa=16.0,
        price_eur_per_m2=RangeValue(
            min=24.0, nominal=32.0, max=42.0, unit="EUR/m2", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
    "GLASS-4MM": PanelMaterialSpec(
        catalog_id="GLASS-4MM",
        name="4 mm tempered safety glass (custom cut)",
        supplier="Lisbon glazier (to quote)",
        product_code="TEMP-GLASS-4MM",
        material_kind="glass",
        thickness_mm=4.0,
        density_kg_per_m3=2500.0,
        e_mpa=70000.0,
        g_mpa=28500.0,
        poisson=0.22,
        allowable_stress_mpa=35.0,  # tempered allowable with safety factor
        price_eur_per_m2=RangeValue(
            min=55.0, nominal=80.0, max=120.0, unit="EUR/m2", provenance="assumed",
            note="Tempered cut-to-size with polished edges",
        ),
        provenance="assumed",
    ),
    "PC-4MM": PanelMaterialSpec(
        catalog_id="PC-4MM",
        name="4 mm clear polycarbonate (Lexan/Makrolon)",
        supplier="Plastics supplier PT/EU",
        product_code="PC-CLEAR-4MM",
        material_kind="polycarbonate",
        thickness_mm=4.0,
        density_kg_per_m3=1200.0,
        e_mpa=2350.0,
        g_mpa=860.0,
        poisson=0.37,
        allowable_stress_mpa=22.0,
        price_eur_per_m2=RangeValue(
            min=38.0, nominal=52.0, max=70.0, unit="EUR/m2", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
    "PC-5MM": PanelMaterialSpec(
        catalog_id="PC-5MM",
        name="5 mm clear polycarbonate (Lexan/Makrolon)",
        supplier="Plastics supplier PT/EU",
        product_code="PC-CLEAR-5MM",
        material_kind="polycarbonate",
        thickness_mm=5.0,
        density_kg_per_m3=1200.0,
        e_mpa=2350.0,
        g_mpa=860.0,
        poisson=0.37,
        allowable_stress_mpa=22.0,
        price_eur_per_m2=RangeValue(
            min=48.0, nominal=64.0, max=85.0, unit="EUR/m2", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
    "PC-6MM": PanelMaterialSpec(
        catalog_id="PC-6MM",
        name="6 mm clear polycarbonate (Lexan/Makrolon)",
        supplier="Plastics supplier PT/EU",
        product_code="PC-CLEAR-6MM",
        material_kind="polycarbonate",
        thickness_mm=6.0,
        density_kg_per_m3=1200.0,
        e_mpa=2350.0,
        g_mpa=860.0,
        poisson=0.37,
        allowable_stress_mpa=22.0,
        price_eur_per_m2=RangeValue(
            min=58.0, nominal=78.0, max=102.0, unit="EUR/m2", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
}


# ---------------------------------------------------------------------------
# Structural Joint Hardware (with explicit semi-rigid rotational stiffness!)
# Typical 3030 die-cast L-bracket rotational stiffness is ~1.5e6 - 8e6 N*mm/rad
# depending on bolt preload & slot seating; gusset plates raise this ~3-5x.
# ---------------------------------------------------------------------------

JOINTS: dict[str, JointHardwareSpec] = {
    "CBR3030": JointHardwareSpec(
        catalog_id="CBR3030",
        name="Die-cast 30×30 corner bracket + M6 slot hardware",
        supplier="Reiman Portugal / Wolweiss",
        product_code="CBR3030",
        kind="corner-bracket",
        mass_kg=0.055,
        rotational_stiffness_nmm_per_rad=RangeValue(
            min=1.2e6, nominal=3.5e6, max=7.0e6, unit="N*mm/rad", provenance="assumed",
            note="Semi-rigid T-slot bracket stiffness; conservative bound models slight slot compliance",
        ),
        max_moment_nmm=RangeValue(
            min=18000.0, nominal=32000.0, max=48000.0, unit="N*mm", provenance="assumed",
            note="Bolt slip/bracket yield moment for 2x M6 slot-8 bolts",
        ),
        max_shear_n=RangeValue(
            min=650.0, nominal=1100.0, max=1600.0, unit="N", provenance="assumed",
        ),
        fastener_count=2,
        unit_price_eur=RangeValue(
            min=1.8, nominal=2.6, max=3.8, unit="EUR", provenance="datasheet-estimate"
        ),
        provenance="verified-spec",
        notes="STEP asset present in v3; rotational stiffness estimated conservatively.",
    ),
    "CJP3030L": JointHardwareSpec(
        catalog_id="CJP3030L",
        name="5-hole steel L-gusset corner plate (30-series) + M6 hardware",
        supplier="Reiman Portugal / Wolweiss",
        product_code="CJP3030L",
        kind="gusset-plate",
        mass_kg=0.145,
        rotational_stiffness_nmm_per_rad=RangeValue(
            min=5.5e6, nominal=14.0e6, max=28.0e6, unit="N*mm/rad", provenance="assumed",
            note="Longer lever arm (88 mm) & 5 bolts substantially stiffen frame corners vs L-bracket",
        ),
        max_moment_nmm=RangeValue(
            min=55000.0, nominal=95000.0, max=140000.0, unit="N*mm", provenance="assumed",
        ),
        max_shear_n=RangeValue(
            min=1500.0, nominal=2400.0, max=3400.0, unit="N", provenance="assumed",
        ),
        fastener_count=5,
        unit_price_eur=RangeValue(
            min=3.5, nominal=5.2, max=7.5, unit="EUR", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
    "CBR4040": JointHardwareSpec(
        catalog_id="CBR4040",
        name="Heavy die-cast 40×40 corner bracket + M8 slot hardware",
        supplier="Reiman Portugal / Wolweiss",
        product_code="CBR4040",
        kind="corner-bracket",
        mass_kg=0.13,
        rotational_stiffness_nmm_per_rad=RangeValue(
            min=6.0e6, nominal=16.0e6, max=32.0e6, unit="N*mm/rad", provenance="assumed",
        ),
        max_moment_nmm=RangeValue(
            min=65000.0, nominal=115000.0, max=170000.0, unit="N*mm", provenance="assumed",
        ),
        max_shear_n=RangeValue(
            min=1800.0, nominal=2800.0, max=4000.0, unit="N", provenance="assumed",
        ),
        fastener_count=2,
        unit_price_eur=RangeValue(
            min=3.2, nominal=4.6, max=6.5, unit="EUR", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
    "CIB08T": JointHardwareSpec(
        catalog_id="CIB08T",
        name="Internal blind T-slot connector (slot 8)",
        supplier="Reiman Portugal / Wolweiss",
        product_code="CIB08T",
        kind="blind-connector",
        mass_kg=0.045,
        rotational_stiffness_nmm_per_rad=RangeValue(
            min=0.7e6, nominal=2.0e6, max=4.2e6, unit="N*mm/rad", provenance="assumed",
            note="Compact blind connector; lower rotational stiffness than external gusset",
        ),
        max_moment_nmm=RangeValue(
            min=12000.0, nominal=22000.0, max=35000.0, unit="N*mm", provenance="assumed",
        ),
        max_shear_n=RangeValue(
            min=500.0, nominal=900.0, max=1300.0, unit="N", provenance="assumed",
        ),
        fastener_count=2,
        unit_price_eur=RangeValue(
            min=2.4, nominal=3.5, max=5.0, unit="EUR", provenance="datasheet-estimate"
        ),
        provenance="verified-spec",
    ),
    "RAIL-ADAPTER-3030": JointHardwareSpec(
        catalog_id="RAIL-ADAPTER-3030",
        name="46×8 mm drilled/tapped steel bifold guide adapter",
        supplier="Custom metalwork / local shop",
        product_code="CUSTOM-ADAPTER-46x8",
        kind="rail-adapter",
        mass_kg=0.38,
        rotational_stiffness_nmm_per_rad=RangeValue(
            min=0.45e6, nominal=1.4e6, max=3.2e6, unit="N*mm/rad", provenance="assumed",
            note="Single centre M5 slot row under eccentric track load is prone to local roll",
        ),
        max_moment_nmm=RangeValue(
            min=7000.0, nominal=14000.0, max=22000.0, unit="N*mm", provenance="assumed",
        ),
        max_shear_n=RangeValue(
            min=350.0, nominal=650.0, max=1000.0, unit="N", provenance="assumed",
        ),
        fastener_count=8,
        unit_price_eur=RangeValue(
            min=12.0, nominal=22.0, max=38.0, unit="EUR", provenance="assumed",
            note="Includes cutting, drilling, countersinking, M4 tapping",
        ),
        provenance="assumed",
    ),
}


# ---------------------------------------------------------------------------
# Hinges
# ---------------------------------------------------------------------------

HINGES: dict[str, HingeSpec] = {
    "CFG3030": HingeSpec(
        catalog_id="CFG3030",
        name="Elesa+Ganter CFG.30/30 SH-6-C33 technopolymer hinge",
        supplier="Elesa+Ganter / Reiman",
        product_code="CFG.30/30 SH-6-C33",
        mass_kg=0.042,
        # Catalogue working loads for technopolymer 30/30 hinges are modest (~180-350 N working)
        max_radial_load_n=RangeValue(
            min=160.0, nominal=260.0, max=380.0, unit="N", provenance="datasheet-estimate",
            note="Conservative working radial load per hinge (with 6 mm spacer overhang)",
        ),
        max_axial_load_n=RangeValue(
            min=140.0, nominal=220.0, max=320.0, unit="N", provenance="datasheet-estimate",
        ),
        rotational_sag_stiffness_nmm_per_rad=RangeValue(
            min=2.8e7, nominal=6.5e7, max=1.2e8, unit="N*mm/rad", provenance="assumed",
            note="Pair couple stiffness across ~700 mm span for PA6 hinge + 6 mm spacer overhang (kr ~120-260 N/mm)",
        ),
        friction_torque_nm=0.08,
        fastener_count=4,
        unit_price_eur=RangeValue(
            min=4.5, nominal=6.5, max=9.0, unit="EUR", provenance="datasheet-estimate"
        ),
        provenance="verified-spec",
        notes="Vendor STEP retained in v3; PA6 body stiffness and spacer bending limit heavy glass doors.",
    ),
    "HINGE-ZN-HEAVY": HingeSpec(
        catalog_id="HINGE-ZN-HEAVY",
        name="Die-cast zinc/aluminium heavy-duty 30/40 hinge (steel pin)",
        supplier="Reiman / Motedis / Elesa+Ganter",
        product_code="ZN-HD-HINGE",
        mass_kg=0.115,
        max_radial_load_n=RangeValue(
            min=450.0, nominal=750.0, max=1100.0, unit="N", provenance="datasheet-estimate",
        ),
        max_axial_load_n=RangeValue(
            min=400.0, nominal=650.0, max=950.0, unit="N", provenance="datasheet-estimate",
        ),
        rotational_sag_stiffness_nmm_per_rad=RangeValue(
            min=2.4e8, nominal=5.5e8, max=9.5e8, unit="N*mm/rad", provenance="assumed",
            note="Pair couple stiffness across ~700 mm span for die-cast metal hinge + steel pin (kr ~1000-2200 N/mm)",
        ),
        friction_torque_nm=0.05,
        fastener_count=4,
        unit_price_eur=RangeValue(
            min=6.5, nominal=9.5, max=13.5, unit="EUR", provenance="datasheet-estimate"
        ),
        provenance="datasheet-estimate",
    ),
}


# ---------------------------------------------------------------------------
# Miscellaneous Hardware (fasteners, clamps, latches, bifold kit, hose gear)
# ---------------------------------------------------------------------------

MISC_HARDWARE: dict[str, MiscHardwareSpec] = {
    "ROOF-BOLT-SET": MiscHardwareSpec(
        catalog_id="ROOF-BOLT-SET",
        name="M6×16 screw + OBO wide washer + slot-8 nut",
        supplier="Reiman / fastener retail",
        product_code="M6x16-OBO-NUT",
        category="fasteners",
        mass_kg=0.018,
        unit_price_eur=RangeValue(min=0.45, nominal=0.70, max=1.05, unit="EUR", provenance="datasheet-estimate"),
        provenance="datasheet-estimate",
    ),
    "TOGGLE-CLAMP-KIT": MiscHardwareSpec(
        catalog_id="TOGGLE-CLAMP-KIT",
        name="Frame-mounted quarter-turn / draw latch + rubber pad (zero-drill panel retention)",
        supplier="Industrial hardware EU",
        product_code="TOGGLE-DRAW-M6",
        category="hardware",
        mass_kg=0.075,
        unit_price_eur=RangeValue(min=3.2, nominal=5.0, max=7.5, unit="EUR", provenance="assumed"),
        provenance="assumed",
        notes="Mounts to frame T-slot; holds panel without drilling Lexan",
    ),
    "VHB-EDGE-PULL-PAIR": MiscHardwareSpec(
        catalog_id="VHB-EDGE-PULL-PAIR",
        name="Anodized aluminium J-profile edge-pull handles + 3M VHB 4950 tape (pair, zero-drill)",
        supplier="Hardware / 3M retail EU",
        product_code="ALU-J-PULL-VHB",
        category="hardware",
        mass_kg=0.16,
        unit_price_eur=RangeValue(min=10.0, nominal=15.0, max=22.0, unit="EUR", provenance="assumed"),
        provenance="assumed",
        notes="Bonds cleanly to polycarbonate edge with 3M VHB tape; zero holes in Lexan",
    ),
    "SLIDING-TRACK-KIT": MiscHardwareSpec(
        catalog_id="SLIDING-TRACK-KIT",
        name="Exterior 1D sliding door track kit (top/bottom anodized rails, 4× V-wheel carriages, stops, pull)",
        supplier="Reiman / industrial sliding hardware EU",
        product_code="SLIDE-1D-1650-KIT",
        category="mechanism",
        mass_kg=1.85,
        unit_price_eur=RangeValue(min=35.0, nominal=52.0, max=78.0, unit="EUR", provenance="assumed"),
        provenance="assumed",
        notes="Bolts directly to outer T-slots; zero swing clearance and zero on-site metal tapping",
    ),
    "MAG-LATCH-KIT": MiscHardwareSpec(
        catalog_id="MAG-LATCH-KIT",
        name="Heavy-duty magnetic door catch / quarter-turn latch + handle",
        supplier="Reiman / hardware retail",
        product_code="DOOR-LATCH-HANDLE",
        category="hardware",
        mass_kg=0.14,
        unit_price_eur=RangeValue(min=6.0, nominal=9.5, max=14.0, unit="EUR", provenance="assumed"),
        provenance="assumed",
    ),
    "EPDM-GASKET-M": MiscHardwareSpec(
        catalog_id="EPDM-GASKET-M",
        name="EPDM sponge seal 6×3 mm self-adhesive (per metre)",
        supplier="Sealing retail PT/EU",
        product_code="EPDM-6x3",
        category="sealing",
        mass_kg=0.03,
        unit_price_eur=RangeValue(min=1.2, nominal=2.0, max=3.2, unit="EUR/m", provenance="datasheet-estimate"),
        provenance="datasheet-estimate",
    ),
    "FSP08-GLAZING-M": MiscHardwareSpec(
        catalog_id="FSP08-GLAZING-M",
        name="Slot-8 glazing retention profile FSP08 (per metre)",
        supplier="Reiman Portugal / Wolweiss",
        product_code="FSP08",
        category="sealing",
        mass_kg=0.08,
        unit_price_eur=RangeValue(min=2.8, nominal=4.2, max=6.0, unit="EUR/m", provenance="datasheet-estimate"),
        provenance="datasheet-estimate",
    ),
    "BIFOLD-TRACK-KIT": MiscHardwareSpec(
        catalog_id="BIFOLD-TRACK-KIT",
        name="Per-door bifold track assembly (5× PETG modules, GN753.1 roller, steel keepers, carrier angle, end stops, 60+ screws)",
        supplier="Mixed: Elesa+Ganter + steel stock + 3D print",
        product_code="BIFOLD-REVC-KIT",
        category="mechanism",
        mass_kg=2.65,
        unit_price_eur=RangeValue(min=65.0, nominal=105.0, max=165.0, unit="EUR", provenance="assumed",
            note="Includes GN753.1/2 roller+bushes, steel flat/angle stock, fasteners, PETG filament, machining"),
        provenance="assumed",
    ),
    "HOSE-BOOM-KIT": MiscHardwareSpec(
        catalog_id="HOSE-BOOM-KIT",
        name="Articulated overhead dust-hose boom + roof bulkhead swivel + printed saddles",
        supplier="Mixed hardware + 3D print",
        product_code="HOSE-BOOM-V4",
        category="hose",
        mass_kg=1.4,
        unit_price_eur=RangeValue(min=35.0, nominal=60.0, max=95.0, unit="EUR", provenance="assumed"),
        provenance="assumed",
    ),
    "HOSE-XY-TROLLEY-KIT": MiscHardwareSpec(
        catalog_id="HOSE-XY-TROLLEY-KIT",
        name="Frame-supported XY linear sliding hose suspension (2× Y rails + X bridge + trolley + loops)",
        supplier="Reiman / Rollon / igus (PR #23 study)",
        product_code="HOSE-XY-SUSP",
        category="hose",
        mass_kg=4.2,
        unit_price_eur=RangeValue(min=120.0, nominal=195.0, max=310.0, unit="EUR", provenance="assumed"),
        provenance="assumed",
    ),
    "HOSE-COLLAR-BASIC": MiscHardwareSpec(
        catalog_id="HOSE-COLLAR-BASIC",
        name="Basic roof hose flange collar (no internal travel support)",
        supplier="3D print / retail duct flange",
        product_code="HOSE-FLANGE-BASIC",
        category="hose",
        mass_kg=0.25,
        unit_price_eur=RangeValue(min=8.0, nominal=15.0, max=25.0, unit="EUR", provenance="assumed"),
        provenance="assumed",
    ),
    "REAR-ELECTRICAL-KIT": MiscHardwareSpec(
        catalog_id="REAR-ELECTRICAL-KIT",
        name="Rear controller backing pads + printed STOP cradle + split cable cover",
        supplier="3D print + plywood + fasteners",
        product_code="REAR-ELEC-V4",
        category="electrical",
        mass_kg=0.85,
        unit_price_eur=RangeValue(min=12.0, nominal=22.0, max=35.0, unit="EUR", provenance="assumed"),
        provenance="assumed",
    ),
    "FASTENER-PACK-FRAME": MiscHardwareSpec(
        catalog_id="FASTENER-PACK-FRAME",
        name="Panel mounting screws, washers & slot nuts (per panel)",
        supplier="Reiman / hardware retail",
        product_code="PANEL-FIX-PACK",
        category="fasteners",
        mass_kg=0.18,
        unit_price_eur=RangeValue(min=4.0, nominal=6.5, max=10.0, unit="EUR", provenance="datasheet-estimate"),
        provenance="datasheet-estimate",
    ),
}
