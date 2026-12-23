# Visio Diagram Specification v2

Use UTF-8 JSON. Coordinates and dimensions are inches unless a field ends in `_mm`.
Paths are resolved relative to the spec file. Prefer relative paths.

## Top-level fields

| Field | Meaning |
|---|---|
| `version` | Required. Use `2`. |
| `mode` | `native`, `hybrid`, or `reference-rebuild`. If omitted, assets imply `hybrid`, `reference_image` implies `reference-rebuild`, otherwise `native`. |
| `output` | Required `.vsdx` destination. |
| `theme` | Bundled theme name. |
| `accessibility_mode` | `color` (default) or explicit `grayscale`; only grayscale enables a theme's fallback line-pattern distinctions. |
| `publication` | Final page size and output policy. |
| `quality` | Quality profile and report path. Visual review confirmation lives in `<stem>-visual-review.json`, not in the spec. |
| `assets` | Named raster/vector asset declarations. |
| `asset_instances` | Placement of named assets on the page. |
| `components` | Higher-level layout components compiled to shapes. |
| `document_settings` | Generated-document-only snap, glue, dynamic-grid, page route style, and line-jump policy; values are applied and read back during render. |
| `groups` | Declared native Visio groups with stable IDs, members, optional parent, and optional `reference_id`. |
| `grammar` | Optional executable scientific figure grammar. |
| `theme_tokens` | Optional deep-merge overrides for the selected theme. |
| `hard_constraints` | Fail-closed typography, formula, native-shape, and connector-glue requirements. |
| `reference_image` | Source image for `reference-rebuild` audits. |
| `reference_structure` | JSON evidence describing panels, nodes, connectors, rows, columns, and reading order. |
| `reference_evidence` | Optional report-facing evidence path/hash/schema metadata; generated benchmark specs use it to bind immutable evidence files. |
| `reference_viewport` | Optional page-space `{x,y,width,height}` rectangle in inches used to map page-safe drawing geometry back to reference evidence coordinates. |
| `shapes` | Native Visio shapes. v1 shape fields remain valid. |
| `connectors` | Native connectors or waypoint polylines. |
| `exports` | `.svg`, `.pdf`, `.emf`, `.png`, `.jpg`, `.tif` exports. |

The entrypoint compiles v2 to a generated v1-compatible file beside the output:
`<stem>-compiled-v1.json`, `<stem>-asset-manifest.json`,
`<stem>-asset-audit.json`, `<stem>-reference-audit.json` when applicable,
`<stem>-render-audit.json`, and `<stem>-visual-review.json`.
The compiled v1 resolves `output`, `input`, `template`, `exports`, and
`quality.report` against the source v2 spec before writing the generated file,
so changing the compiled spec directory cannot silently redirect exports.

## Publication defaults

Hybrid and reference-rebuild modes enable publication checks even when inferred. A publication profile or `-PublicationPdf` also enables them. Use JSON booleans. The stricter of the quality and publication settings applies, subject to these minimums.

- final text threshold: at least 8 pt;
- line threshold: at least 0.5 pt;
- raster asset effective DPI: at least 300;
- raster export DPI: 600 when lower or absent;
- asset aspect distortion: at most 1%;
- page margin threshold: at least 5 mm.

Lower configured values are recorded as `publication-floor-applied`; they do not
lower the final gate.

## Accessibility mode and semantic line styles

`accessibility_mode` is `color` by default. In this mode, the renderer preserves
the line patterns declared by each shape and connector role; it does not apply
`grayscale_fallback` simply because a theme contains one. Set
`"accessibility_mode": "grayscale"` to opt into that theme fallback for shapes
whose role has a declared grayscale pattern. An explicitly declared
`shape.line_pattern` always wins in either mode. This makes a color figure's
solid, dashed, and dotted lines a deliberate semantic choice while retaining a
reproducible grayscale rendition.

## Hard constraints, formulas, and transforms

`hard_constraints` is optional for ordinary drafts and enables rendered checks when supplied.
Invalid values or missing required evidence are critical. Preserve the required size, representation and content.

```json
{
  "hard_constraints": {
    "cjk_font_family": "SimSun",
    "cjk_font_size_pt": 12,
    "allow_font_shrink": false,
    "formula_mode": "native_rich_text",
    "require_native_shapes": true,
    "require_glued_connectors": true
  }
}
```

`formula_mode` is `none`, `native_rich_text`, `mathtype`, or `svg_asset`. A
native rich-text formula is a single editable shape whose `text` and
`formula.display_text` equal the concatenation of its runs. `formula.source` may
retain TeX-like syntax for provenance, but neither `text`, `display_text`, nor a
run may contain a visible unescaped `_` or `^`. Each run may declare `normal`,
`sub`, or `super`, `font_family`, `font_size_pt`, and `baseline_offset_pt`:

```json
{
  "id": "latent_input",
  "kind": "rectangle",
  "text": "zt",
  "formula": {
    "mode": "native_rich_text",
    "source": "z_t",
    "display_text": "zt",
    "runs": [
      {"text": "z", "script": "normal", "font_family": "Cambria Math", "font_size_pt": 10},
      {"text": "t", "script": "sub", "font_family": "Cambria Math", "font_size_pt": 7, "baseline_offset_pt": -2}
    ]
  }
}
```

`mathtype` requires a verified embedded `Equation.DSMT4` OLE object, its actual
MathML readback/hash, and rendered export evidence; an empty OLE placeholder or
plain-text fallback fails the quality gate. If the host cannot verify MathType
data transfer it fails closed rather than silently downgrading to text.
`svg_asset` is audited at compile time but deliberately fails closed during COM
rendering until a declared SVG/EMF formula asset renderer is available. Do not
use multiple ordinary text shapes positioned as a formula.

Shapes may declare `angle` or `rotation`, `flip_x`, `flip_y`, and
`keep_text_upright`. The compiled transform keeps geometry and text transforms as
separate records; with `keep_text_upright: true`, text remains horizontal and
forward while the editable shape geometry rotates or flips. Shape bounds and
local connector anchors are transformed through the same flip/rotation matrix,
so audit geometry continues to match Visio after a shape is rotated.

Native shapes may also declare `layer` (`background`, `content`, or
`foreground`) and numeric `z_index`. Stable IDs identify objects; these fields
independently control paint order. Shapes with `allows_children: true` default
to `background`, while other shapes default to `content`. Within an equal
background layer and z-index, larger containers are painted first so nested
panels remain behind their contents. The compiler records `_draw_order` in the
compiled spec, and the renderer reapplies that order after native grouping so a
group operation cannot move an opaque panel above its children.

Use `triangle`, `trapezoid`, `bow_tie`, `switch`, `brace`, `cube`, `cylinder`,
`concat`, `skip_connection`, `token`, and `u_net` for their native semantic
geometry rather than approximating them with overlapping rectangles or text
glyphs. Cubes and cylinders are compound editable Visio groups with distinct
faces/caps; braces are native Bezier geometry; switches and connector legends
are compound native geometry. `triangle_direction` and `trapezoid_direction`
accept `left`, `right`, `up`, or `down`; the defaults are `right` and `up`,
respectively. `brace_direction` accepts `left` or `right` and defaults to
`right`.
Connectors must declare stable endpoint IDs and, where needed, `from_side`,
`to_side`, `route: "orthogonal"`, and ordered `waypoints`; publication figures
with `require_glued_connectors: true` fail unless both rendered endpoints remain
glued to native Visio shapes.

`edit_behavior: "preserve_orthogonal_channel"` requests a native dynamic
connector for post-edit orthogonality. The renderer glues both endpoints,
applies route style 1, and reroutes once. Do not combine this promise with a
reference-authored fixed polyline unless its full move/scale/save-reopen matrix
has been exported and measured; cell readback alone is insufficient.

`edit_behavior: "preserve_explicit_orthogonal_channel"` is the constrained
outer-bypass variant. It requires exactly two waypoints with the same Y value,
keeps the authored three-leg route, and stores its bends as ShapeSheet formulas
of the glued Begin/End cells plus that fixed channel Y. Use it when the native
router would choose a visually invalid route through the figure. Four waypoints
are also supported for a horizontal/vertical/horizontal middle channel: the
first and last X follow the glued endpoints while the middle coordinates stay
fixed. This produces five orthogonal legs, certified only by saved edit tests.

`visio.ps1 -PublicationPdf` explicitly adds an SVG vector publication PDF without
changing `exports` or replacing the native diagnostic PDF. The generated
`<stem>-publication.export.json` binds source hashes, page normalization, tools,
text/vector inspection and an independent Poppler rendering. See SKILL.md for
dependencies. Unknown marker paint/geometry is a critical failure in the final
visible-marker gate, not an omitted arrow. Bounded pair exceptions must contain
the affected contact region; sharing any endpoint never exempts an entire pair.

Reference-rebuild publication mode also applies non-bypassable fidelity floors:
panel coverage `1.0`, required-node coverage `0.95`, required-major-connector
coverage `0.95`, reading-order agreement `0.95`, mean normalized node-center
deviation at most `0.08`, per-required-node deviation at most `0.12`, panel bbox
IoU at least `0.70`, and required node-to-panel membership `1.0`. Specs or
evidence may tighten these values but cannot loosen them.

## Assets

```json
{
  "assets": {
    "optical_result": {
      "type": "raster",
      "path": "assets/optical-result.png",
      "role": "measured_result",
      "fit": "contain",
      "lock_aspect": true,
      "min_effective_dpi": 300,
      "provenance": {
        "source": "experiment",
        "license": "project-owned"
      }
    }
  },
  "asset_instances": [
    {
      "id": "optical_panel",
      "asset": "optical_result",
      "x": 1.4,
      "y": 2.1,
      "width": 1.8,
      "height": 0.9,
      "layer": "content",
      "z_index": 10
    }
  ]
}
```

Supported asset types:

- raster: `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`;
- vector: `.svg`, `.emf`.

Supported fit modes:

- `contain`: preserve aspect ratio within the frame;
- `cover`: preserve aspect ratio and cover the frame;
- `crop`: preserve the declared frame while recording crop intent.

`lock_aspect` defaults to `true`. Disabling it in publication mode is critical.

Asset roles:

- `decorative`
- `schematic`
- `measured_result`
- `generated`

Editability categories in reports:

- `native`: original Visio shapes and text;
- `vector_asset`: movable/scalable SVG or EMF, optionally ungroupable by a user;
- `replaceable_raster`: movable/croppable/replaceable images whose pixels are not editable.

`layer` accepts `background`, `content`, or `foreground`; `z_index` breaks ties
within a layer. The renderer imports the image, sets requested geometry, reads
back actual Visio geometry and bounding box, and records size mismatches as
critical `asset-size-mismatch` issues.

`image_frame_treatment` or per-instance `frame_line` / `frame_line_width`
emits a native Visio rectangle around the imported asset after geometry is read
back. SVG imports use `Page.Import`; if an SVG import fails and a same-stem EMF
exists, the renderer imports that EMF and records an `asset-import-fallback`
info issue. Without a usable fallback, import failure is critical.

The final PNG is also sampled at every non-background asset region. Blank,
uniform, out-of-bounds, or abnormally oversized rendered asset regions are
critical publication issues.

## Scientific grammars and theme tokens

Executable grammars expand to native shapes/connectors before v1 validation.
Supported names are:

- `hierarchical_attention_stack`
- `training_data_algorithm_milestone_matrix`
- `remote_sensing_multisource_to_multitask`
- `vla_horizontal_pipeline`

Example:

```json
{
  "theme": "research-hybrid-systems",
  "theme_tokens": {
    "stroke_scale_pt": {"trunk": 1.25},
    "connector_treatment": {"route": "orthogonal"}
  },
  "grammar": {
    "name": "vla_horizontal_pipeline",
    "slots": {
      "inputs": ["language instruction", "visual observation", "robot state"],
      "backbone": "Vision-language-action backbone",
      "action_head": "Action expert",
      "outputs": ["trajectory", "gripper"]
    }
  }
}
```

The compiled spec records `_grammar` metadata with the registry version,
parameters, slots, layers, connection rules, and consumed theme tokens.

## Reference rebuild evidence

For `reference-rebuild`, supply both paths. The examples show the structure. Replace sample dimensions, hash and provenance with independently verified values.

```json
{
  "reference_image": "reference/figure.png",
  "reference_structure": "reference/structure.json"
}
```

`reference_structure` may be an object or a relative JSON path. For publication
reference rebuilds, use schema version 3 evidence. It must describe the source
figure, not the intended output, and it must be authored independently from the
target spec or fixture generator. Required evidence fields include:

- `schema_version`;
- `reference_image.path`, `sha256`, `width_px`, and `height_px`;
- `analysis_provenance.method`, `created_by`, `created_at`, `tool_version`, and boolean `independent_from_target_spec: true`;
- `coordinate_system`;
- stable `panels`, `nodes`, `major_connectors`, `reading_order`, and applicable `rows` / `columns`.

Each panel and node needs a finite normalized `[x, y, width, height]` bbox inside
`[0,1]`; each node declares `panel_id` when applicable; each connector declares
source/target node reference IDs and whether it is directed or bidirectional.
Complex reference figures should also assign independently transcribed
`semantic_type` values to required nodes and declare exact
`required_semantic_counts`. The target shape must carry the same semantic type;
both per-node mismatches and missing/extra instances fail closed.
All panels and semantic connectors are required in publication mode. At least
90 percent of declared nodes must be required, and optional items need an
`optional_reason`.

```json
{
  "schema_version": 3,
  "reference_image": {
    "path": "figure.png",
    "sha256": "abcdef...",
    "width_px": 5167,
    "height_px": 1442
  },
  "analysis_provenance": {
    "method": "manual visual decomposition",
    "created_by": "diagram-reviewer",
    "created_at": "2026-07-22T00:00:00Z",
    "tool_version": "manual-transcription-1",
    "independent_from_target_spec": true
  },
  "coordinate_system": {"origin": "top-left", "units": "normalized_bbox"},
  "panels": [
    {"id": "ref_model_panel", "label": "Model", "bbox": [0.30, 0.20, 0.30, 0.25]}
  ],
  "nodes": [
    {
      "id": "ref_pretrained_vlm",
      "label": "pre-trained VLM",
      "aliases": ["VLM backbone"],
      "required": true,
      "bbox": [0.35, 0.30, 0.16, 0.12],
      "panel_id": "ref_model_panel",
      "semantic_type": "backbone"
    }
  ],
  "required_semantic_counts": {"backbone": 1},
  "major_connectors": [
    {"id": "ref_language_to_vlm", "from": "ref_language", "to": "ref_pretrained_vlm", "directed": true}
  ],
  "reading_order": ["ref_language", "ref_pretrained_vlm"]
}
```

Compiled shapes and groups map to this evidence with `reference_id`:

```json
{"id": "vla_backbone", "reference_id": "ref_pretrained_vlm"}
```

Every required reference node maps to exactly one compiled shape. Required
panels map to exactly one compiled panel shape or exactly one declared group,
never both. Duplicate shape/group mappings, unknown IDs, missing required
mappings, wrong node-panel membership, and panel geometry below the bbox IoU
floor are critical.

Every required connector maps to exactly one compiled connector. A connector
with an explicit `reference_id` must also have endpoints whose shapes map to the
evidence connector's source and target. Correct endpoints with the wrong
connector ID fail; correct ID with wrong endpoints fails; reversed endpoints fail
unless the evidence connector is bidirectional.

Intentional shape overlaps use a narrow allow-list on either participating
shape. Each entry names exactly one other shape and explains the semantic need:

```json
{
  "id": "legend_icon",
  "overlap_exceptions": [
    {"target_id": "legend_label", "reason": "Compound native legend item."}
  ]
}
```

Unknown, empty, wildcard, or self targets and empty reasons are invalid. The
exception applies only to that exact pair; it does not disable other layout
checks.

Reference image decoding is bounded by a finite trusted-image pixel limit. Read
errors, unsupported formats, unsafe dimensions, SHA mismatch, dimension mismatch,
missing provenance, invalid bboxes, duplicate evidence IDs, and weak requested
thresholds are recorded in the reference audit. The compiled spec and final
quality report record the evidence schema version, evidence-file SHA, reference
image SHA/dimensions, requested thresholds, and effective thresholds.

Use `reference_viewport` when a publication page needs margins around a
reference coordinate system:

```json
{
  "reference_viewport": {"x": 0.2069, "y": 0.2069, "width": 6.6729, "height": 1.7517}
}
```

The renderer places shapes in page coordinates, but the reference audit
normalizes them through this viewport before comparing to evidence bboxes.

## Components

Components compile into native shape lists before Visio rendering.

Supported `type` values:

- `group`, `panel`, `container`, `inset`
- `row`, `column`, `stack`, `grid`
- `legend`
- `token_stream`
- `tensor`: editable native group derived from one front/depth projection model;
- `junction`: invisible semantic host with a named common port;
- `sheet_3d`: native Visio sheet with fail-closed 3-D rotation cells.

`tensor` accepts `x`, `y`, `width`, `height`, `rows`, `cols`,
`depth_layers`/`channels`, `depth_dx`, `depth_dy`, face fills,
`channel_fills`, `{row,col}` `highlights`, `top_highlights`,
`side_highlights`, two-dimensional `top_highlight_cells` `{depth,col}` and
`side_highlight_cells` `{row,depth}`, `depth_cells`, and `label_inside`. The
legacy one-dimensional face highlights remain supported. All faces use the
same parameters. The compiler creates one semantic host plus native member
faces under `<id>__group`; an inside label is editable and receives only the
exact face overlap exceptions it needs.

`junction` accepts `width`/`height` (or `size`) for reference mapping and exposes
`ports.common` at the shared point. Its host may remain visually transparent,
but connectors glue to the same common connection cell instead of separate box
edges.

`sheet_3d` accepts normal shape fields plus:

```json
{
  "id": "tilted_sheet",
  "type": "sheet_3d",
  "kind": "rectangle",
  "x": 3.2,
  "y": 2.0,
  "width": 0.45,
  "height": 0.9,
  "rotation_3d": {
    "x_deg": 315,
    "y_deg": 35,
    "z_deg": 0,
    "perspective_deg": 24,
    "type": 1,
    "keep_text_flat": true
  }
}
```

The renderer writes explicit degree formulas to Visio, immediately reads native
cell values back in radians, converts them to degrees for the audit, and fails
closed if a required cell is unavailable or mismatched.

The compiled shape includes an affine `projection_3d` approximation and four
named ports. Port formulas use current size, X/Y rotation, and line weight.
SVG adaptation reads the saved VSDX, validates a four-point linear outline,
and projects its actual master vertices once; element type alone is not proof
of correctness. Nonzero Perspective changes native type-1 contours in measured
Visio output and is not yet modeled by the affine formula. Check independent
native-versus-browser contour and port error before publication acceptance.

`token_stream` creates one native token shape per item. Token objects retain
their supplied `id`, `reference_id`, `semantic_type`, typography, line pattern,
and optional native rich-text `formula` metadata. Use this instead of a single
text box labelled "token strip" when a reference figure shows addressable prompt,
history, object, or action tokens.

Example:

```json
{
  "components": [
    {
      "id": "encoder_stack",
      "type": "column",
      "x": 3.0,
      "y": 2.2,
      "width": 1.4,
      "height": 2.4,
      "gap": 0.08,
      "items": [
        {"id": "enc_1", "text": "Patch embed"},
        {"id": "enc_2", "text": "Self attention"},
        {"id": "enc_3", "text": "Cross attention"}
      ]
    }
  ]
}
```

## Groups

Declare real Visio groups with `groups`:

```json
{
  "groups": [
    {
      "id": "g_policy_stack",
      "members": ["policy_panel", "encoder", "decoder"],
      "reference_id": "ref_policy_panel"
    }
  ]
}
```

Members must be shape IDs. A shape can belong to only one group. Nested groups
use `parent`, not group IDs in `members`. Cycles, missing groups, nonexistent
members, duplicate ownership, and illegal nesting are critical. The renderer
creates native Visio groups, preserves stable `NameU` values, updates lookup
maps for grouped children, and records `group_audit` with native group count,
expected and actual members, ungrouped expected members, and issues.

## Connectors

v1 connector fields remain valid. v2 also supports:

- `from_port`, `to_port`: named normalized ports declared on source/target shapes;
- `waypoints`: absolute points `{ "x": ..., "y": ... }`;
- `shape_route_style`: explicit `ShapeRouteStyle` value;
- `con_fixed_code`: explicit `ConFixedCode` in the supported range `0..3`;
- `label_offset`: reserved for label positioning metadata;
- `label_background`: reserved for label styling metadata;
- `routing_exceptions`: explicit narrow exceptions described below.

Publication compilation resolves `from_anchor`, `to_anchor`, `from_side`, and
`to_side` to page coordinates. The ordered polyline is written to
`resolved_points` in the compiled connector and to
`<stem>-resolved-routes.json`. Duplicate and zero-length points are normalized.
Every orthogonal segment must be axis aligned within `0.00001 in`; immediate
backtracking, self-intersection, or a route that cannot be deterministically
resolved is critical.

An ordinary publication connector must be one of:

1. an explicit validated waypoint polyline;
2. a polyline from the deterministic Manhattan/A* router, which considers port
   direction, opaque obstacles, page margins, existing routes, crossings,
   overlaps, bends, detour, and connector-ID tie breaking; or
3. a trivial direct same-row or same-column route.

Visio-only dynamic orthogonal routing is reported as unresolved rather than
modeled as a certified diagonal. Manual benchmark lanes use the same audits as
router-generated lanes.

The final SVG pass parses the actual exported path of every named connector,
applies its full transform for tangent evidence, and removes consecutive
zero-length points only. This fixes marker orientation without changing valid
turns or styles and is required to be idempotent.

`routing_exceptions` is an array. Every entry requires `type`, exact
`target_id`, and a nonempty `reason`:

```json
{
  "routing_exceptions": [
    {
      "type": "crossing",
      "target_id": "declared_other_connector",
      "reason": "Semantic feedback edge crosses the feed-forward lane.",
      "region": {"x": 2.1, "y": 1.4, "width": 0.2, "height": 0.2}
    },
    {
      "type": "shared_trunk",
      "target_id": "declared_branch",
      "reason": "Both outputs use the labeled distribution trunk.",
      "max_overlap_length": 0.35,
      "region": {"x": 4.0, "y": 1.0, "width": 0.4, "height": 0.2}
    }
  ]
}
```

Supported types are `crossing`, `shared_trunk`, and `node_pass_through`.
Crossing/shared-trunk targets are connector IDs; node-pass-through targets are
shape IDs. `region` uses bottom-left page coordinates in inches. A
`shared_trunk` also requires a positive `max_overlap_length` in inches.
Wildcards, empty targets, missing reasons, unknown IDs, and legacy
`intentional_crossing`/`intentional_overlap` flags are critical in publication
mode. An exception suppresses only its exact finding; it never suppresses bend,
detour, endpoint, page-edge, direction, node, backtracking, or self-intersection
checks. Applied exceptions are recorded, and generated fixtures must not infer
them from route length or any other heuristic.

Set `connector_obstacle: false` only on nonsemantic chrome shapes such as panel
title labels that should not block connector geometry checks. Ordinary content
nodes remain connector obstacles.

Connectors with resolved waypoints render as native 1-D Visio polylines with
the same line, arrow, text styling, and glued endpoints. They remain glued after
grouping and reopening. Other connectors use the legacy glued connector path.
After grouping and asset import, the renderer brings connectors forward when
needed and records `quality.connector_visibility`: connector ID, stable Visio
`NameU`, z-order, route bounds, line/arrow cells, glued endpoint coordinates,
and glue/connect counts.
Missing arrows, invisible lines, missing connector shapes, and tiny rendered
fragments are critical publication issues.

When `require_glued_connectors` is true, final evidence must show every expected
connector as a native 1-D shape with both endpoints glued. The report records stable
connector identity, source/target IDs and ports, `BeginX`/`EndX` cell evidence,
`connector_count_1d`, and `line_or_connector_count`.

For semantic junctions, the rendered audit groups every incident connector end
and enforces a maximum common-point error of `0.1 mm`. The routing audit also
records `ShapeRouteStyle`, `ConFixedCode`, exact `Page.Connects` target
shape/cell names, and endpoint formulas. Fixed bypass policy is therefore
verified from the final Visio objects rather than inferred from the source spec.

After final export, `<stem>-connector-routing.json` parses each named connector
path from the SVG, applies its full SVG affine transform, converts it to
bottom-left page inches, and compares it with the resolved polyline and the
Visio `BeginX/BeginY/EndX/EndY` cells. Missing or unsupported geometry fails
closed. See [publication-qa.md](publication-qa.md) for metrics and floors.

## Text

Shape and connector text supports the v1 font fields. Use:

- `font_family` for Latin text;
- `asian_font_family` for CJK;
- `complex_font_family` for complex scripts;
- `font_style`, `bold`, `font_color`, and `font_size` for local styling.

For mathematical formulas, prefer the editable `native_rich_text` schema above. A
future high-fidelity `svg_asset` formula must be a declared SVG/EMF asset with
provenance and an explicit asset instance; it is not equivalent to several ordinary
text boxes.

## Quality dimensions

In addition to the aggregate `status`, rendered quality reports expose independent
fail-closed dimensions:

- `file_export`: VSDX and declared exports exist and are nonempty;
- `layout`: page margins, text/line floors, overlap, and overflow checks;
- `connection_topology`: expected edge count, native visibility/glue, rendered route;
- `formula`: schema audit plus actual formula renderer evidence;
- `reference_similarity`: schema-v3 reference evidence and geometry gates, when applicable;
- `human_visual_review`: `required`, `confirmed`, or `invalid` based on the artifact-bound review file.

For reference rebuilds, `quality.reference_similarity_max_mae` may lower the
rendered PNG comparison threshold. Publication mode caps it at `0.20`; this
diagnostic never replaces semantic structure checks or artifact-bound review.

These dimensions are intentionally separate. `visual_review_required` is the normal
automated success state until a human binds scores to the exact VSDX/SVG/PDF/PNG
hashes.

## Visual review

Publication specs must not self-approve by setting `quality.visual_review`.
The compiler removes any `quality.visual_review` object from the compiled spec
and records an informational audit issue. After export, the renderer writes or refreshes an unconfirmed
`<stem>-visual-review.json` template containing current VSDX/SVG/PDF/PNG hashes
and PNG pixel dimensions. `publication_pass` requires an independent reviewer to
fill reviewer metadata, method, ISO-like timestamp, evidence, and exactly these
score fields:

- `information_hierarchy`
- `semantic_completeness_reference`
- `layout_alignment_whitespace`
- `typography_publication_readability`
- `connector_clarity`
- `asset_rendering_style`
- `visio_editability`

Scores must be finite numeric values from `0` through `5`; integer and
half-point values are accepted. Strings, booleans, NaN, infinity, negative
values, values above `5`, missing fields, and extra fields invalidate review.
Every score must be at least `4` and the total must be at least `29`. The review
must include unique artifact roles and paths for VSDX, SVG, PDF, and PNG; a
missing, empty, renamed, changed, or hash-mismatched artifact invalidates it.
If artifacts change, a confirmed review becomes invalid; an unconfirmed
template is refreshed.
