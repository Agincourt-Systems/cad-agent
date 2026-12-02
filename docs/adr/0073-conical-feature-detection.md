# ADR 0073 — Detection of full conical faces (countersinks, chamfers, tapers)

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-12-01, proposal A6

## Motivation

`inspector._detected_topology_features` reports planar faces and cylindrical
faces only. A countersink, a chamfer on the edge of a bore, and a tapered or
chamfered boss each have a conical face, and that face produces no feature.
An agent therefore cannot check a countersink's angle or its diameter at the
surface, and cannot tell a countersunk hole from a plain one: both reach
`spatial.json` as one `cylindrical_hole`.

## Decision

1. **Which faces.** A face whose surface is a cone is a feature when it is a
   full revolution about its axis. A partial cone is ignored, as a partial
   cylinder is unless it is a slot end. Fullness is read from the face's
   parametric range: the angular parameter of an OCCT cone runs over 2π for a
   full revolution (`BRepTools.UVBounds`, tolerance 1e-6 rad). Every quantity
   below comes from the cone surface (`BRepAdaptor_Surface.Cone()`, which
   applies the face location) and the face's parametric range, so the record
   is independent of how the part is posed.
   - This differs from the cylinder test, which compares the face's bounding
     box, measured in a frame whose Z is the axis, with one diameter. The span
     of a cone across its axis is its larger diameter, which itself has to
     come from the surface parameters; once those are read, the angular range
     answers fullness exactly and needs no transform of the face into a local
     frame. The requirement the cylinder method meets, that a tilted placement
     gives the same record, holds for this method too and is tested.

2. **Kinds.** `conical_hole` when the face is concave (material outside the
   cone surface) and `conical_boss` when it is convex, decided as for
   cylinders by `_is_convex`: the outward normal at the face's parametric
   midpoint against the radial direction from the axis. There is no
   `countersink` kind: a chamfer on a bore and a countersink are the same
   geometry.

3. **Fields.** All lengths in mm, angles in degrees.
   - `center`: the point on the axis at the middle of the face's axial
     extent, as for cylinders.
   - `axis`: unit vector pointing from the narrow end to the wide end. A
     cylinder's axis sense is arbitrary; a cone's is not, so the record says
     which way it opens. On a countersink it points out of the part.
   - `diameter_major`, `diameter_minor`: the diameters at the wide and narrow
     ends. `diameter_minor` is 0 for a cone that reaches its apex (a computed
     value below 1e-6 mm is written as 0).
   - `included_angle_deg`: the full apex angle (twice the OCCT semi-angle),
     so a standard countersink reads 82 or 90.
   - `depth` on a `conical_hole`, `height` on a `conical_boss`: the axial
     extent of the face.
   - `convex`, `source_object`, `detected: true`.
   - No `diameter` and no `through`. A cone has no single diameter, and
     `diameter` is what the DFM hole rules, `min_hole_diameter`, and the
     sheet-hole suppression read; leaving it off keeps conical features out of
     all of them. A countersink does not pass through anything; the coaxial
     bore's `through` answers that.

4. **`countersink_of`.** A `conical_hole` whose narrow end meets a coaxial
   detected `cylindrical_hole` of the same diameter in the same part records
   that hole's id as `countersink_of`. "Meets" means the axes are parallel,
   the two axis lines are within 1e-3 mm, the diameters differ by at most
   1e-3 mm, and the centre of the cone's narrow circle lies within 1e-3 mm of
   one end of the cylinder. The cylinder's record is not changed. A
   `conical_boss` never gets the key: a boss whose narrow end is exactly a
   hole's diameter has a knife edge and is not a countersink.

5. **Ids, BOM, merge.**
   - Detected ids are numbered per kind, so the two new kinds get their own
     sequences (`feat.auto_<label>_conical_hole_<n>`) and no existing id
     renumbers.
   - `bom._hole_count` counts `kind == "cylindrical_hole"` only, so a
     countersunk hole still counts once. `bom.py` is unchanged.
   - The ADR 0066 merge works for the new kinds. A publication of kind
     `conical_hole` or `conical_boss` matches a detection by axis line, as a
     cylinder does, so the publication may put its `center` at the surface.
     `diameter_major` and `diameter_minor` are compared within the existing
     0.05 mm tolerance, and `included_angle_deg` within 0.05 degrees, when
     both sides state them. The confirmed publication gains the detected
     facts it lacks, under the ADR 0066 rules.
   - When a detected `cylindrical_hole` is absorbed (by a confirming
     publication, or by the ADR 0051 sheet-hole suppression), a
     `countersink_of` naming it would point at an id that is not in
     `spatial.json`. The merge rewrites it to the id of the publication that
     absorbed the hole, and removes it when no feature took the hole's place.

6. **Renderer.** The contact sheet labels features with `id` and `kind` only,
   so the new kinds render with no change to `renderer.py`.

## Options considered

- **Fullness by bounding box in the axis frame** (the cylinder method). Works,
  but needs the larger radius from the surface anyway and a copy of the face
  transformed into a local frame. Rejected for the parametric range.
- **A `countersink` kind.** Rejected by the brief: it names an intent that the
  geometry cannot distinguish from a chamfer.
- **A single `diameter` on the cone** (for example the larger one). Would feed
  the hole rules a size that is not a bore and change `min_hole_diameter` and
  `hole_to_edge` results for every countersunk part.
- **Leave the merge alone for the new kinds.** A published countersink would
  then be counted twice, once as published and once as detected. Rejected.
- **Point-to-point matching for conical publications.** The detected centre
  is the middle of the face's axial extent, which an author rarely computes;
  axis-line matching accepts a centre at the surface. The cost is the one
  cylinders already pay: two identical cones on one axis in one part match
  the same publication.
- **Mark `countersink_of` on the cylinder instead.** Rejected by the brief:
  the cylinder record is unchanged.

## Success criteria

- A plate with a 90 degree countersunk through hole gives one
  `cylindrical_hole` and one `conical_hole` with the right diameters, angle,
  depth, and `countersink_of`; an 82 degree countersink reads 82.
- A chamfered boss gives a `conical_boss`; a cone that reaches its apex reads
  `diameter_minor` 0.
- Three tilted placements give the same summary as the unplaced part.
- A plate with no conical face gives the same records and ids as before.
- A conical publication is confirmed by its detection, and `countersink_of`
  never names an id missing from the merged list.
- The existing detection, merge, DFM, and BOM test files pass.

## Failure criteria

- An existing feature id renumbers, or a part without conical faces changes
  its `spatial.json`.
- A tilted placement changes a conical feature's kind or measurements.
- `cadx bom` hole counts change.
- Detection time on a 100-hole countersunk plate grows by more than a small
  multiple of the time before.
