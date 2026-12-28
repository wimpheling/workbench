# Order evidence: `hybrid-3060-hinged`

What the order-grade design rests on, and how far each number can be trusted.
This and the two plywood variants ([PLYWOOD.md](PLYWOOD.md)) have `detail_level: "order"`.
Every other preset is a comparison concept and can never pass the order gate.

## Measured or read from a supplier file

| Item | Value used | Source |
|---|---|---|
| CBR3030 seat | 2.12 mm lugs sit inside the slot; bolt 9.25-17.75 mm from the heel | Supplier STEP |
| CJP3030L | 88 x 88 x 2 mm, five holes at 30 mm pitch, corner hole 13 mm in | Supplier STEP |
| Slot 8 | 8.3 mm mouth, 8.4 mm deep | Supplier STEP |
| GN 237-ZD-60-60 | 36 mm hole pitch, M8 countersunk, 160 g, **no load rating published** | [Datasheet](https://reiman.pt/pub/media/technical_data/GANTER/datasheets/GN%20237.pdf) |
| Aisles | 800 mm left, 450 mm behind before the enclosure grew 100 mm, so 350 mm is used | Owner, recorded in `tasks/in-progress/bifold-door-mechanism.md` |

## Assumed

Bracket stiffness and slip, hinge strength, magnetic catch force, E-stop pendant size, seam leakage, filter and
hose losses, hose bending stiffness, swivel friction, screw slip load (450 N),
60x60 beam section properties, machine overhangs and height, and all prices of
the new items. Vacuum curve figures come from listings for the AERO 21-21 class.

## Design changes made for ordering

| Was | Now | Why |
|---|---|---|
| 1649 mm deep | 1749 mm | Room for the machine's front and rear overhang |
| Panes cut to daylight size | 6 mm slot engagement per edge | They had none and would have fallen out |
| FSP08 glazing strip | EPDM tape and setting blocks | FSP08 is plasticised PVC, not approved against polycarbonate |
| M6 hinge screws | M8 countersunk | The 60 mm hinge is drilled for M8 |
| Sliding side and rear doors | Hinged left door, lift-off plywood rear hatch | The sliding doors cost more, and the rear one passed over the controller's place on the back wall |
| 830 mm left opening | 712 mm, middle post moved back 118 mm | One hinged door has to swing in an 800 mm aisle. The roof beam stays central: moving it raised hose drag to 53 N |
| Hinged, clamped roof | Two sheets screwed to the frame | The roof was counted as bracing but nothing held it |
| No front door stop | Ply stop strips and a meeting strip | Suction could pull the doors inward |
| Two-arm hose boom | One 430 mm arm, 850 mm of hanging hose | Two passive arms jam and yank the gantry |
| No relief opening | 60 mm unfiltered hole, right wall | Caps suction if the filter blocks |
| 8 table hold-downs | 12 | Mid-span rails bowed under suction |
| Controller and E-stop inside | Outside the back wall, as in V3 | They were in the dust. An interim version put the E-stop holder off the front-left corner, attached to nothing |
| Filter cassette 33 mm off the wall | Screwed to the wall | Nothing held it |

## How the results are checked

- **Frame:** rebuilt in PyNite, a separate solver. Displacements agree within
  0.01 % once our shear flexibility is switched off (1.4-3.8 % with it on).
  This checks the mathematics, not the assumed joint stiffness.
- **Brackets:** supplier STEP solids placed in OpenCascade. All 132 bracket/bar
  pairs touch (gap under 0.001 mm) and none intersect. Shifting one by 1 mm fails.
- **Other parts:** compared as boxes. Doors are swept through their full travel, and the
  hatch is lifted straight out.
- **Attachment:** every part must trace back to the frame through contact, screws or a
  declared mount. This check was added after the floating E-stop holder passed all others.
- **Panels:** large-deflection plate solution, checked against Navier at small load.
- **Doors and hose:** MuJoCo. A solver reset now fails the check; before, it
  passed silently. Hose peaks are averaged over 50 ms, because
  shorter contact spikes depend on the solver settings.

## Not simulated

Noise, dust escape, creep, vibration loosening, the gantry's own shape under the
hanging hose, supplier tolerances beyond the pane cut, and assembly access.
