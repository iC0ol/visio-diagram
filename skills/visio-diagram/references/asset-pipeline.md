# Asset Pipeline

Use assets when a figure needs photos, maps, real experiment results, model logos,
icons, equations, or complex vector material. Use native Visio for structure,
labels, grouping, and connectors.

## Pipeline

1. Put assets beside the spec or in a project-local `assets/` folder.
2. Declare each asset under `assets` with type, path, role, fit, aspect policy,
   minimum DPI, and provenance.
3. Place assets through `asset_instances`, including `layer`, `z_index`, and optional `frame_line` / `frame_line_width` when order or image borders matter.
4. Run `scripts/visio.ps1 -ValidateOnly` to compile v2 and produce the asset audit.
5. Render through `scripts/visio.ps1`. Assets are imported before rendered QA,
   saved into the VSDX, read back for actual geometry, then included in final
   quality classification.

## Rules

- Use relative paths. Absolute paths are critical in publication mode.
- `lock_aspect` defaults to `true`; disabling it is critical in publication mode.
- Raster assets must meet the declared or default 300 effective DPI after placement.
- SVG/EMF assets are classified as `vector_asset`; PNG/JPEG/TIFF assets are
  classified as `replaceable_raster`.
- Do not call a raster icon or imported PNG "fully editable".
- Record provenance for every external asset.
- Use `layer: "background"` only for intentional backgrounds. `content` is the
  default; `foreground` is for small overlays such as glyphs or badges.
- Do not rely on requested geometry alone. The renderer records actual Visio
  `PinX`, `PinY`, `Width`, `Height`, bounding box, shape type, layer, and
  `z_index` after import.

## Scientific Integrity

Roles:

- `decorative`: background illustration or visual accent.
- `schematic`: explanatory icon, diagram piece, or equation.
- `measured_result`: real experiment result, map, photo, detection output, or chart.
- `generated`: AI-generated material.

Publication mode rejects `measured_result` assets whose provenance source is
`generated`. AI-generated material can be used only for decorative, icon, or
clearly labeled schematic content.

## Manifest Fields

The compiler writes `<stem>-asset-manifest.json` with:

- `delete_ids`: native placeholders removed before asset import;
- `hide_ids`: native placeholders hidden before asset import;
- `images`: ordered asset placements with resolved path, fit, placed size,
  effective DPI, aspect distortion, hash, role, layer, and z-index.

The PowerShell renderer imports these with `Page.Import`, temporarily unlocks
aspect while setting the requested frame, restores `LockAspect`, applies
background/content/foreground ordering relative to native shapes, optionally
draws a native frame rectangle, then checks that actual Visio dimensions
match the compiled placement. SVG import can fall back to a same-stem EMF when
available. Size mismatches and import failures become critical
`asset-size-mismatch` issues.

## Rendered Asset QA

Final rendered QA samples every non-background asset region in the exported PNG.
It fails publication mode when an asset region is:

- outside the page;
- too small to audit;
- blank or visually uniform;
- abnormally oversized relative to the page.

This catches broken SVG imports, invisible raster exports, and accidental asset
scaling that a manifest-only audit would miss.
