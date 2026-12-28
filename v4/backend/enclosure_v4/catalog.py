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

# Ungraded DIY pine. The low-end stiffness of class C18 (EN 338) is used everywhere, not the mean,
# and bending strength is a design value for service with vibration and changing humidity.
PINE_E = 6000.0
PINE_G = 380.0
PINE_FM = 10.0
PINE_DENSITY = 420.0

PROFILES: dict[str, ProfileSpec] = {
    "PINE-45X45": ProfileSpec(
        catalog_id="PINE-45X45", name="45x45 mm planed pine batten", supplier="Timber merchant / DIY store PT", product_code="PINE-45x45",
        width_mm=45.0, height_mm=45.0, area_mm2=2025.0, ix_mm4=341719.0, iy_mm4=341719.0, j_mm4=577505.0,
        e_mpa=PINE_E, g_mpa=PINE_G, yield_mpa=PINE_FM, mass_kg_per_m=0.851,
        price_eur_per_m=RangeValue(min=2.8, nominal=3.9, max=5.5, unit="EUR/m", provenance="assumed"), cut_fee_eur=0.0, provenance="assumed",
    ),
    "PINE-45X95": ProfileSpec(
        catalog_id="PINE-45X95", name="45x95 mm planed pine batten", supplier="Timber merchant / DIY store PT", product_code="PINE-45x95",
        width_mm=45.0, height_mm=95.0, area_mm2=4275.0, ix_mm4=3215156.0, iy_mm4=721406.0, j_mm4=2028107.0,
        e_mpa=PINE_E, g_mpa=PINE_G, yield_mpa=PINE_FM, mass_kg_per_m=1.796,
        price_eur_per_m=RangeValue(min=4.5, nominal=6.5, max=9.5, unit="EUR/m", provenance="assumed"), cut_fee_eur=0.0, provenance="assumed",
    ),
    "PINE-45X27": ProfileSpec(
        catalog_id="PINE-45X27", name="45x27 mm planed pine batten", supplier="Timber merchant / DIY store PT", product_code="PINE-45x27",
        width_mm=45.0, height_mm=27.0, area_mm2=1215.0, ix_mm4=73811.0, iy_mm4=205031.0, j_mm4=184848.0,
        e_mpa=PINE_E, g_mpa=PINE_G, yield_mpa=PINE_FM, mass_kg_per_m=0.510,
        price_eur_per_m=RangeValue(min=1.6, nominal=2.4, max=3.6, unit="EUR/m", provenance="assumed"), cut_fee_eur=0.0, provenance="assumed",
    ),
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
    "AST06006008": ProfileSpec(
        catalog_id="AST06006008",
        name="60×60 T-slot aluminium extrusion (8-slot, slot 8 — 2 parallel tracks @ 30 mm)",
        supplier="Motedis / Aluxprofile / Reiman EU",
        product_code="60x60-B-SLOT8",
        width_mm=60.0,
        height_mm=60.0,
        area_mm2=1180.0,
        ix_mm4=450000.0,  # ~45 cm^4 conservative 8-slot 6060 B-type
        iy_mm4=450000.0,
        j_mm4=240000.0,
        mass_kg_per_m=3.18,
        price_eur_per_m=RangeValue(
            min=28.0, nominal=36.0, max=46.0, unit="EUR/m", provenance="datasheet-estimate",
            note="EU retail cut-to-length 60×60 8-slot B-type slot-8 (shares M6 slot-8 nuts with 3030/3060 frame)",
        ),
        cut_fee_eur=2.5,
        provenance="datasheet-estimate",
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
    "ANGLE-90": JointHardwareSpec(
        catalog_id="ANGLE-90", name="Steel angle 90x90x40x2.5 with six 5x40 screws, plus two 6x120 screws through the joint", supplier="DIY store PT", product_code="ANGLE-90", kind="corner-bracket", mass_kg=0.13,
        rotational_stiffness_nmm_per_rad=RangeValue(min=600000.0, nominal=2000000.0, max=6000000.0, unit="N*mm/rad", provenance="assumed"),
        max_moment_nmm=RangeValue(min=15000.0, nominal=30000.0, max=50000.0, unit="N*mm", provenance="assumed"),
        max_shear_n=RangeValue(min=800.0, nominal=1500.0, max=2200.0, unit="N", provenance="assumed"),
        fastener_count=8, unit_price_eur=RangeValue(min=1.0, nominal=1.8, max=3.2, unit="EUR", provenance="assumed"), provenance="assumed",
        notes="Glue on the end grain is ignored. Pilot-drill every screw. Test one corner before trusting the stiffness.",
    ),
    "ANGLE-50": JointHardwareSpec(
        catalog_id="ANGLE-50", name="Steel angle 50x50x35x2 with four 5x40 screws, plus one 6x120 screw", supplier="DIY store PT", product_code="ANGLE-50", kind="corner-bracket", mass_kg=0.05,
        rotational_stiffness_nmm_per_rad=RangeValue(min=200000.0, nominal=700000.0, max=2000000.0, unit="N*mm/rad", provenance="assumed"),
        max_moment_nmm=RangeValue(min=6000.0, nominal=12000.0, max=20000.0, unit="N*mm", provenance="assumed"),
        max_shear_n=RangeValue(min=400.0, nominal=800.0, max=1200.0, unit="N", provenance="assumed"),
        fastener_count=5, unit_price_eur=RangeValue(min=0.5, nominal=0.9, max=1.6, unit="EUR", provenance="assumed"), provenance="assumed",
        notes="Ribs and roof battens only.",
    ),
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
        name="Wolweiss CJP3030L 5-hole zinc-plated steel L-gusset plate (88×88×2.0 mm, 30 mm pitch) + M6 hardware",
        supplier="Reiman Portugal / Wolweiss",
        product_code="CJP3030L",
        kind="gusset-plate",
        mass_kg=0.095,
        rotational_stiffness_nmm_per_rad=RangeValue(
            min=5.5e6, nominal=14.0e6, max=28.0e6, unit="N*mm/rad", provenance="assumed",
            note="STEP-verified 88×88×2.0 mm steel plate (5× Ø6.5 mm holes on exact 30.0 mm T-slot pitch); pair with CBR3030 for out-of-plane stiffness",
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
        provenance="verified-spec",
        notes="Vendor STEP verified in v4/assets/step/CJP3030L.stp (88.0×88.0×2.0 mm, vol 7.47 cm³, ~59 g plate + 36 g M6 hardware).",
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
    "HINGE-BUTT-80": HingeSpec(
        catalog_id="HINGE-BUTT-80", name="Steel butt hinge 80x50 mm, removable pin", supplier="DIY store PT", product_code="BUTT-80x50", mass_kg=0.09,
        max_radial_load_n=RangeValue(min=150.0, nominal=300.0, max=500.0, unit="N", provenance="assumed"), max_axial_load_n=RangeValue(min=120.0, nominal=250.0, max=400.0, unit="N", provenance="assumed"),
        rotational_sag_stiffness_nmm_per_rad=RangeValue(min=50000000.0, nominal=150000000.0, max=300000000.0, unit="N*mm/rad", provenance="assumed", note='Pair couple stiffness, limited by 4 mm screws in pine'),
        friction_torque_nm=0.08, fastener_count=6, unit_price_eur=RangeValue(min=1.2, nominal=2.2, max=4.0, unit="EUR", provenance="assumed"), provenance="assumed",
        notes="No load rating published. Fixed with 4x30 screws.",
    ),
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
        name="Elesa+Ganter GN 237-ZD-60-60-A-SW zinc die-cast hinge (60×60 mm, m1=36 mm T-slot fit, AISI 303 pin)",
        supplier="Elesa+Ganter / TME / Misumi EU",
        product_code="GN 237-ZD-60-60-A-SW",
        mass_kg=0.115,
        max_radial_load_n=RangeValue(
            min=300.0, nominal=600.0, max=1000.0, unit="N", provenance="assumed",
            note="The GN 237 datasheet publishes no load rating; conservative engineering assumption",
        ),
        max_axial_load_n=RangeValue(
            min=200.0, nominal=400.0, max=600.0, unit="N", provenance="assumed",
            note="The GN 237 datasheet publishes no load rating; conservative engineering assumption",
        ),
        rotational_sag_stiffness_nmm_per_rad=RangeValue(
            min=2.4e8, nominal=5.5e8, max=9.5e8, unit="N*mm/rad", provenance="assumed",
            note="Pair couple stiffness across ~700 mm span for die-cast metal hinge + steel pin (kr ~1000-2200 N/mm)",
        ),
        friction_torque_nm=0.05,
        fastener_count=4,
        unit_price_eur=RangeValue(
            min=6.5, nominal=9.2, max=12.5, unit="EUR", provenance="datasheet-estimate",
            note="TME / Elesa+Ganter EU distributor range for 60×60 zinc size (upgraded from 30×30 whose m1=18 mm was too narrow for 3030 T-slots)",
        ),
        provenance="verified-spec",
        notes="Upgraded from GN 237-ZD-30-30 (verified STEP m1=18 mm too narrow for 34 mm 3030 slot pitch) to 60×60 (m1=36 mm).",
    ),
}


# ---------------------------------------------------------------------------
# Miscellaneous Hardware (fasteners, clamps, latches, bifold kit, hose gear)
# ---------------------------------------------------------------------------

MISC_HARDWARE: dict[str, MiscHardwareSpec] = {
    "WOOD-SCREW-4X35": MiscHardwareSpec(
        catalog_id="WOOD-SCREW-4X35", name="4x35 countersunk wood screw", supplier="DIY store PT", product_code="WOOD-SCREW-4X35", category="fasteners", mass_kg=0.003,
        unit_price_eur=RangeValue(min=0.03, nominal=0.05, max=0.09, unit="EUR", provenance="assumed"), provenance="assumed", notes="Plywood to pine, 29 mm into the pine.",
    ),
    "PC-SCREW-4X30": MiscHardwareSpec(
        catalog_id="PC-SCREW-4X30", name="4x30 pan-head screw with 16 mm EPDM washer", supplier="DIY store PT", product_code="PC-SCREW-4X30", category="fasteners", mass_kg=0.004,
        unit_price_eur=RangeValue(min=0.08, nominal=0.15, max=0.3, unit="EUR", provenance="assumed"), provenance="assumed", notes="Drill the clear sheet 8 mm so it can expand. Do not overtighten.",
    ),
    "TRIM-SCREW-4X35": MiscHardwareSpec(
        catalog_id="TRIM-SCREW-4X35", name="4x35 countersunk wood screw (cover strips)", supplier="DIY store PT", product_code="TRIM-SCREW-4X35", category="fasteners", mass_kg=0.003,
        unit_price_eur=RangeValue(min=0.04, nominal=0.06, max=0.1, unit="EUR", provenance="assumed"), provenance="assumed", notes="Cover strip through the clear sheet into the door frame; 8 mm holes in the clear sheet.",
    ),
    "HINGE-SCREW-4X30": MiscHardwareSpec(
        catalog_id="HINGE-SCREW-4X30", name="4x30 countersunk wood screw", supplier="DIY store PT", product_code="HINGE-SCREW-4X30", category="fasteners", mass_kg=0.003,
        unit_price_eur=RangeValue(min=0.03, nominal=0.05, max=0.09, unit="EUR", provenance="assumed"), provenance="assumed", notes="Three per hinge plate.",
    ),
    "KNOB-INSERT-M6": MiscHardwareSpec(
        catalog_id="KNOB-INSERT-M6", name="M6x25 star knob with M6 threaded insert for wood", supplier="DIY store PT", product_code="KNOB-INSERT-M6", category="fasteners", mass_kg=0.03,
        unit_price_eur=RangeValue(min=1.2, nominal=2.2, max=3.8, unit="EUR", provenance="assumed"), provenance="assumed", notes="Glue the insert into the post. Hand-tight.",
    ),
    "DOOR-FOAM-M": MiscHardwareSpec(
        catalog_id="DOOR-FOAM-M", name="Self-adhesive closed-cell EPDM foam 10x6 mm (per metre)", supplier="DIY store PT", product_code="DOOR-FOAM-M", category="sealing", mass_kg=0.01,
        unit_price_eur=RangeValue(min=0.4, nominal=0.8, max=1.5, unit="EUR", provenance="assumed"), provenance="assumed", notes="Squeezed from 6 to 3 mm behind doors and rear panels.",
    ),
    "WOOD-CATCH": MiscHardwareSpec(
        catalog_id="WOOD-CATCH", name="Magnetic cupboard catch with strike plate", supplier="DIY store PT", product_code="WOOD-CATCH", category="hardware", mass_kg=0.03,
        unit_price_eur=RangeValue(min=1.0, nominal=2.0, max=4.0, unit="EUR", provenance="assumed"), provenance="assumed", notes="One per door.",
    ),
    "TURN-LATCH": MiscHardwareSpec(
        catalog_id="TURN-LATCH", name="Turn button: 70x30x5 steel bar on an M6 bolt and nyloc, with a pine block and two 5x70 screws", supplier="DIY store PT", product_code="TURN-LATCH", category="hardware", mass_kg=0.11,
        unit_price_eur=RangeValue(min=1.0, nominal=2.0, max=4.0, unit="EUR", provenance="assumed"), provenance="assumed",
        notes="Top and bottom of the door that opens first in each pair. Glue the block. A magnet alone lets a thrown offcut push the door open.",
    ),
    "WOOD-GLUE": MiscHardwareSpec(
        catalog_id="WOOD-GLUE", name="D3 wood glue, 750 g", supplier="DIY store PT", product_code="WOOD-GLUE", category="consumables", mass_kg=0.75,
        unit_price_eur=RangeValue(min=7.0, nominal=11.0, max=16.0, unit="EUR", provenance="assumed"), provenance="assumed", notes="Frames, leaf corners, sheet edges.",
    ),
    "VARNISH-2L5": MiscHardwareSpec(
        catalog_id="VARNISH-2L5", name="Water-based varnish, 2.5 l", supplier="DIY store PT", product_code="VARNISH-2L5", category="consumables", mass_kg=2.0,
        unit_price_eur=RangeValue(min=25.0, nominal=38.0, max=60.0, unit="EUR", provenance="assumed"), provenance="assumed", notes="Two coats on every face and edge, before assembly. Slows wood movement.",
    ),
    "TABLE-BOLT-SET": MiscHardwareSpec(
        catalog_id="TABLE-BOLT-SET", name="M6x90 bolt down through the front sill and table, wide washers and nyloc", supplier="DIY store PT",
        product_code="M6x90", category="fasteners", mass_kg=0.05, unit_price_eur=RangeValue(min=0.8, nominal=1.4, max=2.4, unit="EUR", provenance="assumed"),
        provenance="assumed", notes="Two in the front sill. Without them suction bows the sill about 12 mm.",
    ),
    "TABLE-ANGLE-SET": MiscHardwareSpec(
        catalog_id="TABLE-ANGLE-SET", name="40x40x40x3 steel angle, M6x45 bolt through the table, washers and nyloc", supplier="DIY store PT", product_code="TABLE-ANGLE-SET", category="fasteners", mass_kg=0.12,
        unit_price_eur=RangeValue(min=1.5, nominal=2.6, max=4.2, unit="EUR", provenance="assumed"), provenance="assumed", notes="Hold-downs along the left, right and back.",
    ),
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
        name="Elesa+Ganter GN 851-160-T2 draw latch (98×25.9×30 mm) / GN 115-SK-22 quarter-turn latch (A=22 mm)",
        supplier="Elesa+Ganter / TME / Misumi EU",
        product_code="GN 851-160-T2 / GN 115-SK-22",
        category="hardware",
        mass_kg=0.12,
        unit_price_eur=RangeValue(
            min=6.5, nominal=9.8, max=15.0, unit="EUR", provenance="datasheet-estimate",
            note="TME / Misumi EU pricing: GN 115-SK-22 zinc die-cast €8–€15, GN 851-160-T2 steel draw latch €8–€18",
        ),
        provenance="verified-spec",
        notes="Vendor STEPs verified in v4/assets/step/ (GN 851-160-T2: 98.0×25.9×30.0 mm fits 30 mm extrusion; GN 115-SK-22: 48.3×70.0×32.0 mm).",
    ),
    "VHB-EDGE-PULL-PAIR": MiscHardwareSpec(
        catalog_id="VHB-EDGE-PULL-PAIR",
        name="SO-TECH Blankett 200 mm anodized edge-pull handles (×2) + 3M VHB 5952F 19 mm tape (RS 184-8206)",
        supplier="RS Components / Farnell + SO-TECH / Gedotec EU",
        product_code="3M-5952F-19 + SOTECH-200",
        category="hardware",
        mass_kg=0.18,
        unit_price_eur=RangeValue(
            min=16.0, nominal=22.0, max=32.0, unit="EUR", provenance="datasheet-estimate",
            note="3M VHB 5952F 19mm×3m (~€23/roll at Farnell 3935787 / RS 184-8206, split across 2 doors) + 2× edge pulls",
        ),
        provenance="datasheet-estimate",
        notes="Bonds cleanly to polycarbonate edge with 3M VHB 5952F acrylic foam tape; zero holes in Lexan.",
    ),
    "SLIDING-TRACK-KIT": MiscHardwareSpec(
        catalog_id="SLIDING-TRACK-KIT",
        name="Slid'Up 180 / Hettich SlideLine 1.8 m anodized aluminium sliding track + ball-bearing hangers (30–40 kg)",
        supplier="Leroy Merlin / Mantion Slid'Up / Hettich EU",
        product_code="SLIDUP-180-1800 / HETTICH-40",
        category="mechanism",
        mass_kg=1.85,
        unit_price_eur=RangeValue(
            min=45.0, nominal=62.0, max=99.0, unit="EUR", provenance="datasheet-estimate",
            note="Leroy Merlin / Amazon EU retail: Hettich 1.8m rail+rollers €40–€55, Slid'Up 180/1000 1.8m kit €45–€100",
        ),
        provenance="datasheet-estimate",
        notes="Bolts directly to outer T-slots; zero swing clearance and zero on-site metal tapping.",
    ),
    "MAG-LATCH-KIT": MiscHardwareSpec(
        catalog_id="MAG-LATCH-KIT",
        name="Elesa M.443 technopolymer bridge handle + Motedis Magnetschnäpper 30/40/45 magnetic catch",
        supplier="Elesa+Ganter (TME) + Motedis EU",
        product_code="ELESA-M.443 + MOTEDIS-MAG30",
        category="hardware",
        mass_kg=0.14,
        unit_price_eur=RangeValue(
            min=4.5, nominal=6.8, max=9.5, unit="EUR", provenance="datasheet-estimate",
            note="Elesa M.443 (€1.50–€3.50 at TME) + Motedis magnetic catch 30/40/45 (€1.06) + M6 slot hardware",
        ),
        provenance="datasheet-estimate",
        notes="Optional upgrade to Elesa GN 565 anodized aluminium U-handle adds ~€8/door.",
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
    "HOSE-XY-TROLLEY-KIT": MiscHardwareSpec(
        catalog_id="HOSE-XY-TROLLEY-KIT",
        name="igus drylin W XY linear hose suspension (3.2 m WS-10-40 double rail + 3× WW-10-40 carriages + alum X-bridge)",
        supplier="igus EU / TME / RS Components",
        product_code="IGUS-WS-10-40 + WW-10-40",
        category="hose",
        mass_kg=4.2,
        unit_price_eur=RangeValue(
            min=320.0, nominal=395.0, max=490.0, unit="EUR", provenance="datasheet-estimate",
            note="igus EU list range: WS-10-40 rail €50–€85/m (~3.2m) + 3× WW-10-40 carriages €50–€75/pc",
        ),
        provenance="datasheet-estimate",
        notes="Industrial maintenance-free drylin W XY gantry; significantly pricier than the beam-mounted hose arm.",
    ),
    "AIR-INTAKE-LABYRINTH-KIT": MiscHardwareSpec(
        catalog_id="AIR-INTAKE-LABYRINTH-KIT",
        name="CNC-cut plywood 3-turn acoustic intake maze (from offcuts) + 15 mm self-adhesive acoustic foam + G4 200 g/m² filter mat + 3D-printed TPU 95A gasket & inside slide-in filter cassette",
        supplier="Leroy Merlin PT + 3D print (TPU 95A / PETG)",
        product_code="G4-MAT-200 + FOAM-15MM + TPU-GASKET",
        category="airflow",
        mass_kg=1.45,
        unit_price_eur=RangeValue(
            min=24.0, nominal=34.0, max=48.0, unit="EUR", provenance="datasheet-estimate",
            note="G4 200 g/m² filter mat (~€15–€25 at Leroy Merlin PT) + 15 mm adhesive acoustic foam 0.5 m² (~€18) + TPU/PETG filament (~€5); maze cut from plywood offcuts on Shapeoko",
        ),
        provenance="datasheet-estimate",
        notes="Low-profile 72 mm external right-wall maze clears 200–300 mm gap; G4 filter cassette slides out from INSIDE via back-right door.",
    ),
    "HOSE-COLLAR-BASIC": MiscHardwareSpec(
        catalog_id="HOSE-COLLAR-BASIC",
        name="3D-printed PETG + TPU 95A gasket 40 mm roof hose bulkhead + 90° swept osVAC exhaust elbow (Nilfisk 36/38 mm)",
        supplier="3D print (PETG + TPU 95A)",
        product_code="OSVAC-BULKHEAD-90-TPU",
        category="hose",
        mass_kg=0.28,
        unit_price_eur=RangeValue(
            min=10.0, nominal=16.0, max=24.0, unit="EUR", provenance="datasheet-estimate",
            note="PETG bulkhead + 90° swept elbow + TPU 95A roof flange seal (~120 g filament + M4 bolts)",
        ),
        provenance="datasheet-estimate",
        notes="90° swept elbow routes exterior Nilfisk hose cleanly toward rear-left without vertical ceiling kink.",
    ),
    "REAR-ELECTRICAL-KIT": MiscHardwareSpec(
        catalog_id="REAR-ELECTRICAL-KIT",
        name="Rear mounts: printed E-stop holder and cable grommet, M5 bolts, spacers and washers, two 25 mm straps",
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
    "TABLE-ANCHOR-MDF20-KIT": MiscHardwareSpec(
        catalog_id="TABLE-ANCHOR-MDF20-KIT",
        name="20 mm MDF tabletop anchoring kit: 8× Wolweiss CBR3030 interior hold-downs + 8× M6×45 through-bolts + 8× 60×30×4 mm underside spreader plates (or Ø30 DIN 9021 washers) + nyloc nuts + 7 m 30×4 mm EPDM base seal",
        supplier="Reiman Portugal + Leroy Merlin PT (DIN 933/985/9021)",
        product_code="8x-CBR3030 + 8x-M6x45-THRU + EPDM-30x4",
        category="fasteners",
        mass_kg=1.35,
        unit_price_eur=RangeValue(
            min=28.0,
            nominal=39.0,
            max=54.0,
            unit="EUR",
            provenance="datasheet-estimate",
            note="8× CBR3030 (€18–€24) + M6×45 bolts/nylocs/spreader plates (€8–€12) + 7 m 30×4 mm closed-cell EPDM strip (€10–€18); clamps 20 mm MDF strictly in compression (never bare wood screws)",
        ),
        provenance="datasheet-estimate",
        notes="Bolts 20 mm MDF strictly in compression with wide underside spreader plates (55 mm inward from frame outer edge to prevent MDF edge blowout). Fallback if table apron blocks underside: M6×15 flanged Rampa SKD330 inserts bonded with epoxy.",
    ),
    # Order-grade items. Prices are budget guesses until quoted.
    "SLOT8-M6X14-SET": MiscHardwareSpec(
        catalog_id="SLOT8-M6X14-SET",
        name="M6x14 button-head screw + washer + slot-8 M6 nut (CBR3030 brackets)",
        supplier="Reiman Portugal",
        product_code="M6x14 + slot 8 nut",
        category="fasteners",
        mass_kg=0.012,
        unit_price_eur=RangeValue(min=0.35, nominal=0.55, max=0.8, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Two per CBR3030.",
    ),
    "SLOT8-M6X10-SET": MiscHardwareSpec(
        catalog_id="SLOT8-M6X10-SET",
        name="M6x10 button-head screw + washer + slot-8 M6 nut (CJP3030L plates)",
        supplier="Reiman Portugal",
        product_code="M6x10 + slot 8 nut",
        category="fasteners",
        mass_kg=0.011,
        unit_price_eur=RangeValue(min=0.35, nominal=0.55, max=0.8, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Five per CJP3030L. A longer screw bottoms out in the slot.",
    ),
    "PANEL-SCREW-M6-CSK": MiscHardwareSpec(
        catalog_id="PANEL-SCREW-M6-CSK",
        name="M6x16 countersunk ISO 10642 + slot-8 M6 nut",
        supplier="Reiman / fastener retail",
        product_code="ISO10642 M6x16",
        category="fasteners",
        mass_kg=0.01,
        unit_price_eur=RangeValue(min=0.35, nominal=0.55, max=0.8, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Countersink flush: sliding doors pass 5 mm in front of these heads.",
    ),
    "STOP-SCREW-M6X18-CSK": MiscHardwareSpec(
        catalog_id="STOP-SCREW-M6X18-CSK",
        name="M6x18 countersunk ISO 10642 + slot-8 M6 nut",
        supplier="Reiman / fastener retail",
        product_code="ISO10642 M6x18",
        category="fasteners",
        mass_kg=0.011,
        unit_price_eur=RangeValue(min=0.35, nominal=0.6, max=0.9, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Front stop strips, through 9 mm ply and 3 mm tape.",
    ),
    "ROOF-SCREW-M6X18": MiscHardwareSpec(
        catalog_id="ROOF-SCREW-M6X18",
        name="M6x18 button-head screw + 18 mm washer + slot-8 M6 nut",
        supplier="Reiman / fastener retail",
        product_code="ISO7380 M6x18",
        category="fasteners",
        mass_kg=0.016,
        unit_price_eur=RangeValue(min=0.45, nominal=0.7, max=1.05, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Roof sheets; bolted, not hinged.",
    ),
    "HATCH-KNOB-M6X20": MiscHardwareSpec(
        catalog_id="HATCH-KNOB-M6X20",
        name="M6x20 star knob screw + wide washer + slot-8 M6 nut",
        supplier="Elesa+Ganter / fastener retail",
        product_code="DIN 6336 M6x20",
        category="fasteners",
        mass_kg=0.02,
        unit_price_eur=RangeValue(min=0.9, nominal=1.6, max=2.8, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Rear hatch, hand-tight. Use spring-loaded nuts so they stay put when the hatch is off.",
    ),
    "HINGE-BOLT-M8": MiscHardwareSpec(
        catalog_id="HINGE-BOLT-M8",
        name="M8x16 countersunk ISO 10642 + slot-8 M8 nut",
        supplier="Reiman / fastener retail",
        product_code="ISO10642 M8x16",
        category="fasteners",
        mass_kg=0.022,
        unit_price_eur=RangeValue(min=0.6, nominal=0.95, max=1.4, unit="EUR", provenance="assumed"),
        provenance="verified-spec",
        notes="GN 237-60 is drilled 8.3 mm countersunk for M8, not M6.",
    ),
    "DOOR-HANDLE-M443": MiscHardwareSpec(
        catalog_id="DOOR-HANDLE-M443",
        name="Elesa M.443 bridge handle",
        supplier="Elesa+Ganter / TME",
        product_code="M.443",
        category="hardware",
        mass_kg=0.05,
        unit_price_eur=RangeValue(min=1.5, nominal=2.5, max=4, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Bolts to the door stile slot.",
    ),
    "GN4470-CATCH": MiscHardwareSpec(
        catalog_id="GN4470-CATCH",
        name="GN 4470-50-C2-L3 magnetic catch with strike",
        supplier="Elesa+Ganter / TME",
        product_code="GN 4470-50-C2-L3",
        category="hardware",
        mass_kg=0.06,
        unit_price_eur=RangeValue(min=9, nominal=14, max=22, unit="EUR", provenance="assumed"),
        provenance="verified-spec",
        notes="Magnet on the header slot, strike on the door top rail.",
    ),
    "GLAZING-TAPE-M": MiscHardwareSpec(
        catalog_id="GLAZING-TAPE-M",
        name="EPDM glazing tape 6x1.5 mm, both pane faces (per metre)",
        supplier="Sealing retail PT/EU",
        product_code="EPDM-6x1.5",
        category="sealing",
        mass_kg=0.01,
        unit_price_eur=RangeValue(min=0.5, nominal=0.9, max=1.6, unit="EUR", provenance="assumed"),
        provenance="assumed",
        notes="Replaces FSP08, which is plasticised PVC and not approved against polycarbonate.",
    ),
    "SETTING-BLOCKS": MiscHardwareSpec(
        catalog_id="SETTING-BLOCKS",
        name="EPDM setting blocks 2.4 mm, set of 8 per pane",
        supplier="Sealing retail PT/EU",
        product_code="SETTING-2.4",
        category="sealing",
        mass_kg=0.01,
        unit_price_eur=RangeValue(min=1, nominal=2, max=4, unit="EUR", provenance="assumed"),
        provenance="assumed",
        notes="Centre the pane so no edge slides out of its slot.",
    ),
    "BASE-SEAL-M": MiscHardwareSpec(
        catalog_id="BASE-SEAL-M",
        name="EPDM closed-cell strip 30x4 mm (per metre)",
        supplier="Sealing retail PT/EU",
        product_code="EPDM-30x4",
        category="sealing",
        mass_kg=0.05,
        unit_price_eur=RangeValue(min=1.4, nominal=2.2, max=3.5, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Under the bottom rails.",
    ),
    "TABLE-ANCHOR-SET": MiscHardwareSpec(
        catalog_id="TABLE-ANCHOR-SET",
        name="M6x45 bolt, nyloc, 60x30x4 spreader plate and 4 mm rigid pad",
        supplier="Fastener retail + own CNC",
        product_code="M6x45-THRU",
        category="fasteners",
        mass_kg=0.09,
        unit_price_eur=RangeValue(min=1.2, nominal=2, max=3.2, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="One per CBR3030 hold-down. The pad fills the gap left by the base seal.",
    ),
    "RELIEF-MESH-60": MiscHardwareSpec(
        catalog_id="RELIEF-MESH-60",
        name="Steel mesh disc for the 60 mm pressure-relief hole",
        supplier="Metal retail",
        product_code="MESH-60",
        category="airflow",
        mass_kg=0.02,
        unit_price_eur=RangeValue(min=1, nominal=3, max=6, unit="EUR", provenance="assumed"),
        provenance="assumed",
        notes="Leave unfiltered. It limits suction if the inlet filter blocks.",
    ),
    "HOSE-ARM-KIT": MiscHardwareSpec(
        catalog_id="HOSE-ARM-KIT",
        name="Single 430 mm swinging hose arm: 160x160x5 adapter plate, 155 mm steel swivel, one 20x20x2 tube, hose clips",
        supplier="Hafele / Gedotec + metal retail",
        product_code="ALU160x5 + SWIVEL-155 + TUBE-20x20x2",
        category="hose",
        mass_kg=1.4,
        unit_price_eur=RangeValue(min=28.0, nominal=40.0, max=60.0, unit="EUR", provenance="assumed"),
        provenance="datasheet-estimate",
        notes="Leave 850 mm of hose hanging from the arm tip to the dust boot. Do not add a second arm.",
    ),
}


class SheetFastener(BaseModel):
    """Mechanics of a screw that holds a sheet to a bar."""

    model_config = ConfigDict(frozen=True)

    diameter_mm: float
    slip_load_n: float
    hole_mm: float
    into_wood: bool = False


# 450 N: friction slip of an M6 slot-8 fixing at about 5 Nm. 300 N: design shear of a 4 mm screw
# through 6 mm plywood into pine. Both are assumptions.
SLOT_FASTENER = SheetFastener(diameter_mm=6.0, slip_load_n=450.0, hole_mm=6.5)
SHEET_FASTENERS: dict[str, SheetFastener] = {
    "WOOD-SCREW-4X35": SheetFastener(diameter_mm=4.0, slip_load_n=300.0, hole_mm=4.5, into_wood=True),
    "TRIM-SCREW-4X35": SheetFastener(diameter_mm=4.0, slip_load_n=300.0, hole_mm=4.5, into_wood=True),
    "PC-SCREW-4X30": SheetFastener(diameter_mm=4.0, slip_load_n=300.0, hole_mm=8.0, into_wood=True),
    "KNOB-INSERT-M6": SheetFastener(diameter_mm=6.0, slip_load_n=300.0, hole_mm=7.0, into_wood=True),
}


def sheet_fastener(catalog_id: str) -> SheetFastener:
    return SHEET_FASTENERS.get(catalog_id, SLOT_FASTENER)
