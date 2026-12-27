# Order evidence: `hybrid-3060-sliding`

What the order-grade design rests on, and how far each number can be trusted.
Only this variant has `detail_level: "order"`. Every other preset is a
comparison concept and can never pass the order gate.

## Measured or read from a supplier file

| Item | Value used | Source |
|---|---|---|
| CBR3030 seat | 2.12 mm lugs sit inside the slot; bolt 9.25-17.75 mm from the heel | Supplier STEP |
| CJP3030L | 88 x 88 x 2 mm, five holes at 30 mm pitch, corner hole 13 mm in | Supplier STEP |
| Slot 8 | 8.3 mm mouth, 8.4 mm deep | Supplier STEP |
| GN 237-ZD-60-60 | 36 mm hole pitch, M8 countersunk, 160 g, **no load rating published** | [Datasheet](https://reiman.pt/pub/media/technical_data/GANTER/datasheets/GN%20237.pdf) |
| Mantion MA40B | 40 kg per door, 26.4 x 32.1 mm track, fixings every 440 mm, 21-24 mm door gap | [Catalogue 113, p. 14-15](https://www.mantion.com/wp-content/uploads/2020/07/cata-113-GB-2025_compressed.pdf) |

## Assumed

Bracket stiffness and slip, hinge strength, seal drag, seam leakage, filter and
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
| Invented sliding kit | Mantion MA40B with modelled brackets, guide, trims and overlaps | The old rail floated 13 mm off the frame |
| Hinged, clamped roof | Two sheets screwed to the frame | The roof was counted as bracing but nothing held it |
| No front door stop | Ply stop strips and a meeting strip | Suction could pull the doors inward |
| Two-arm hose boom | One 430 mm arm, 850 mm of hanging hose | Two passive arms jam and yank the gantry |
| No relief opening | 60 mm unfiltered hole, right wall | Caps suction if the filter blocks |
| 8 table hold-downs | 12 | Mid-span rails bowed under suction |
| Controller and E-stop inside | Roof, and outside front-left | They were in the dust; the controller was in the machine's path |

## How the results are checked

- **Frame:** rebuilt in PyNite, a separate solver. Displacements agree within
  0.01 % once our shear flexibility is switched off (1.4-3.8 % with it on).
  This checks the mathematics, not the assumed joint stiffness.
- **Brackets:** supplier STEP solids placed in OpenCascade. All 136 bracket/bar
  pairs touch (gap under 0.001 mm) and none intersect. Shifting one by 1 mm fails.
- **Other parts:** compared as boxes. Doors are swept through their full travel.
- **Panels:** large-deflection plate solution, checked against Navier at small load.
- **Doors and hose:** MuJoCo. A solver reset now fails the check; before, it
  passed silently. Guide and hose peaks are averaged over 50 ms, because
  shorter contact spikes depend on the solver settings.

## Not simulated

Noise, dust escape, creep, vibration loosening, the gantry's own shape under the
hanging hose, supplier tolerances beyond the pane cut, and assembly access.
