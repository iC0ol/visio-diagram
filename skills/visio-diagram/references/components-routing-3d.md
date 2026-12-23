# Parameterized Components, Native 3-D, and Connector Behavior

Use this reference when a scientific diagram contains feature tensors, padding
highlights, anisotropic kernels, channel stacks, thin perspective sheets,
fan-out/fan-in points, or residual bypasses.

## Representation order

Prefer, in order:

1. native parameterized components for geometry the compiler can express;
2. native Visio shapes with `rotation_3d` for independently editable sheets;
3. imported SVG/EMF for complex vector artwork that is replaceable as one unit;
4. raster only for photos, maps, measured outputs, or other inherently raster data.

Report editability honestly: native component members are individually editable;
imported vector assets are editable only as replaceable vector objects; raster
assets are replaceable raster objects.

## Tensor projection model

A `tensor` uses one shared front rectangle and one depth vector (`depth_dx`,
`depth_dy`). Front cells, top/side faces, repeated channel layers, and padding
highlights are all derived from that model. This prevents detached highlight
patches and inconsistent depth. Kernel variants are ordinary tensors with
`rows: 1, cols: 3` or `rows: 3, cols: 1`. A channel stack normally uses
`rows: 1`, `cols: 1`, multiple `depth_layers`, `channel_fills`, and optionally
`show_faces: false`.

Set `channel_layout: "adjacent"` when channels must form one contiguous volume
instead of offset cards. The compiler then derives adjacent front slices plus
matching top and visible-side grid cells from the same volume geometry.

The implementation was visually informed by the open-source tensordiagram
project (`hardik-vala/tensordiagram`, MIT), but emits native Visio polygons and
groups rather than copying its rendered SVGs. Preserve the URL, license, and
derivation note whenever those design ideas are used.

## Native 3-D rotation

`rotation_3d` maps to Visio's 3-D Rotation Properties cells:

- `RotationXAngle`, `RotationYAngle`, `RotationZAngle`;
- `Perspective`;
- `RotationType`;
- `KeepTextFlat` when supplied.

Angles are authored with explicit `deg` formulas. Visio stores angle results in
radians, so rendered QA converts `ResultIU` back to degrees before comparison.
Do not silently fall back to `angle`, skewed parallelograms, or a raster image if
the native cells cannot be created/read: treat the requested representation as
failed.

The SVG adapter reads final position, size, and 3-D cells from the saved VSDX,
validates a four-corner planar outline, and applies the measured affine type-1
basis as a transform on the original SVG primitive. This projects both the
actual contour and its stroke, preserving the parallelogram master's base
shear. Native text, style, and group identity remain in place. The formula
accepts planar Z=0 rectangles and parallelograms with X `[-65,0]` and Y
`[0,80]`, but this numeric domain is not a 0.10 mm accuracy certification.
In isolated Visio 16 probes, changing Perspective from 0 to 17 degrees under
RotationType 1 moved the native fill contour by 0.099 mm P95. The current affine
model does not include that effect. Projected SVG stroke widths must be checked
separately from visible fill contours and from Visio PDF output. Record actual
native-versus-browser and native-versus-PDF error for each pose; fail
publication acceptance when the requested tolerance fails.

Useful authoritative references:

- Microsoft 3-D Rotation Properties section;
- Microsoft `Perspective` and `RotationType` ShapeSheet cells.

## Ports, junctions, and merges

Declare normalized ports on shapes:

```json
"ports": {
  "left": {"x": 0.0, "y": 0.5},
  "right": {"x": 1.0, "y": 0.5},
  "upper_left": {"x": 0.08, "y": 0.75},
  "lower_left": {"x": 0.08, "y": 0.25}
}
```

Use `from_port` and `to_port` on connectors. A true branch point is a `junction`
component with one `common` port; every incident connector uses that port. A
merge operator should expose separate input ports so converging arrows remain
distinguishable.

Named ports are emitted as real `Connection` rows. Projected sheet X/Y cells
use the same affine basis as SVG with current Width, Height,
`RotationXAngle`, `RotationYAngle`, and `LineWeight`. They retain connection
identity during ordinary edits. Acceptance requires formula readback plus
exported endpoint-to-boundary measurement after angle and size edits; the
existence of `Page.Connects` alone is insufficient.

## Fixed bypasses and document settings

Use `edit_behavior: "preserve_orthogonal_channel"` for a bypass that must remain
orthogonal after endpoint edits. It selects a glued native dynamic connector,
sets route style 1, and performs one native reroute. Use fixed resolved
waypoints when a reference-authored channel must remain visually identical and
will not be certified as edit-stable. `shape_route_style` and `con_fixed_code`
alone do not prevent a `DrawPolyline` shape from rotating after an edit. Keep
exceptions pair-specific and bounded to the true shared junction/trunk.

Use `edit_behavior: "preserve_explicit_orthogonal_channel"` when an outer bypass
must retain exactly two reviewed waypoints on one horizontal channel. The
renderer keeps the three-leg path and stores its bends as formulas of the glued
Begin/End cells plus the fixed channel Y. A four-waypoint variant supports
horizontal/vertical/horizontal middle legs: first waypoint X follows BeginX,
last waypoint X follows EndX, and the inner lane coordinates remain fixed.
Each bend uses inverse page-to-connector ShapeSheet formulas. Other waypoint
counts or nonorthogonal middle legs fail closed. Verify every exported segment
after target movement and save/reopen; a route-style field is not evidence.

Use document-specific settings when needed.

```json
"document_settings": {
  "snap_enabled": true,
  "glue_enabled": true,
  "dynamic_grid_enabled": true,
  "snap_settings": 65847,
  "glue_settings": 9,
  "page_route_style": 1,
  "line_jump_code": 0
}
```

These values affect only the newly generated document. The quality report must
contain their readback plus native 1-D connector identity, glued endpoint cells,
`ShapeRouteStyle`, `ConFixedCode`, and `Page.Connects` targets.

After SVG export, only named connector groups are normalized. Consecutive
duplicate points are removed after parsing the actual file path and full affine
transform; real bends, subpaths, style, and marker attributes are preserved.
For `lend4` routes whose exported path endpoint is within 0.05 mm of the saved
VSDX `EndX`/`EndY`, the SVG adapter clones the marker with `refX=0` and attaches
that clone to the specific connector. Routes whose line endpoint stops short
retain the original Visio setback, even when their entry direction is enforced.
Compare rendered tips with native PNG/PDF; a correct path tangent or marker
attribute alone is insufficient.
The audit records removed indices and the transformed final tangent, and a
second pass must produce no further change.

## Acceptance evidence

For component/routing/3-D changes, keep all of the following:

- source spec and runtime manifest;
- VSDX plus SVG/PDF/PNG exports;
- native group/member audit;
- real-object 3-D cell readback and VSDX XML radians evidence;
- named-port and `Page.Connects` evidence;
- common-junction error (`<= 0.1 mm`);
- save/close/reopen edit test on a copied VSDX;
- independent visual review bound to final hashes before claiming publication pass.
