# Publication QA

The final report is written after all shapes, connectors, assets, exports, and
export audits are complete. Static validation is not the final quality gate.

## Status Values

- `draft`: checks were not configured for publication.
- `technical_pass`: no issues in a non-publication workflow.
- `publication_warning`: no critical failure, but warnings remain.
- `publication_pass`: publication mode, no issues, all floors met, assets embedded, rendered reference comparison passed where required, and independent artifact-bound visual review confirmed.
- `visual_review_required`: automated publication checks passed but visual review was not confirmed.
- `reference_render_review_required`: a reviewer signed the artifacts but rendered reference pixels still exceed the diagnostic comparison threshold; resolve or explicitly review the overlay/difference before claiming acceptance.
- `fail`: at least one critical issue exists.

## Critical Publication Issues

- effective text below the publication floor;
- line width below 0.5 pt;
- low raster effective DPI;
- asset aspect distortion above 1%;
- disabled asset aspect lock;
- missing assets or non-portable absolute asset paths;
- failed asset import or imported asset geometry mismatch;
- generated assets marked as measured results;
- text overflow;
- unresolved fonts or SVG/PDF font substitution;
- illegal shape overlap;
- unexplained rendered connector crossing, collinear overlap above `0.02 in`, or connector-through-node event;
- connector self-intersection, immediate backtracking, wrong-end arrow, target-port miss, protected page-edge route, excessive detour or bends, missing rendered geometry, or static-to-rendered mismatch;
- rendered connector visibility failures: missing connector shape, missing arrow, invisible line, tiny route fragment, or connector hidden below opaque panel content;
- missing or empty exports;
- rendered asset region outside the page, too small, blank/uniform, or abnormally oversized;
- imported asset actual geometry that differs from requested placement.
- reference image read errors, unsupported reference image formats, or invalid/missing reference dimensions;
- reference-rebuild evidence image hash/dimension/provenance/bbox validation failures;
- reference-rebuild panel, node, connector, reading-order, node-panel membership, panel bbox similarity, or position metrics below the effective publication floors;
- reference node semantic-type mismatches or missing/extra instances against exact `required_semantic_counts`;
- duplicate, unknown, missing, wrong-category, or non-one-to-one explicit `reference_id` mappings;
- connector reference identity/endpoints/direction mismatches;
- invalid group declarations or expected members not realized as native Visio group children.
- hard-constraint violations: CJK font/size, forbidden font shrink, formula mode,
  required native shape, or required connector glue;
- formula run mismatch, visible formula `_`/`^` syntax marker, missing
  character-level script/baseline evidence, unverified MathType OLE/MathML
  content, or a formula renderer failure.
- malformed or undeclared shape overlap exceptions; a permitted overlap must name
  the exact counterpart and include a nonempty reason.

## Required Report Evidence

The quality report must include:

- `target_width_mm`;
- `actual_page_size`;
- final text and line checks;
- raster export dimensions;
- per-asset pixel size, placed size, effective DPI, aspect distortion, hash, and embedding status;
- font resolution and SVG font audit;
- connector crossing and node-crossing checks;
- rendered connector visibility and z-order evidence in `connector_visibility`;
- rendered SVG path metrics and findings in `connector_routing`;
- `editability_summary`;
- `special_shape_audit` when cubes, cylinders, braces, switches, concat glyphs,
  or skip-connection glyphs are used. It must record actual native geometry,
  master when applicable, and grouped child shape evidence rather than relying
  on a schema semantic label;
- `provenance_summary`;
- `reference_audit` for reference rebuilds;
- `group_audit` when groups are declared;
- `formula_audit` and `formula_render` when formulas are declared;
- `hard_constraints` audit and the nine `quality_dimensions` entries:
  `file_export`, `layout`, `connection_topology`, `formula`,
  `formula_technical`, `formula_semantic`, `reference_structure`,
  `reference_similarity`, and `human_visual_review`;
- `reference_render` with PNG reference/export paths, normalized pixel MAE,
  threshold, overlay, difference image, OCR status, and stated limitations.
- explicit `visual_review` instructions and confirmation state.

For publication reference rebuilds, effective gates cannot be weakened below:
panel coverage `1.0`, required-node coverage `0.95`, major connector coverage
`0.95`, reading-order agreement `0.95`, mean normalized position deviation no
greater than `0.08`, per-required-node deviation no greater than `0.12`, panel
bbox IoU at least `0.70`, and node-to-panel membership `1.0`. The report records
requested and effective thresholds, actual values, per-item geometry deviations,
  evidence-file SHA, evidence schema version, provenance, and reference image
  hash/dimensions. When semantic classes are present, the report also records
  per-node semantic matches plus expected and actual exact counts. A
  `publication-floor-applied` info issue means a weak requested
threshold was raised, not accepted.

## Connector Routing Gate

`connector_visibility` proves that a Visio connector shape exists, is visible,
has the expected end arrow, remains glued, and is above opaque content. Under
`require_glued_connectors`, every expected edge must be native 1-D and have both
glued endpoint cells; presence of a line-like object is not enough.
`connector_routing` separately audits the actual final SVG path after grouping,
z-order repair, save, and export. Publication acceptance requires both sections
to pass.

For every connector, `connector_routing` records the ID, SVG geometry source,
ordered page-inch points/segments, source/target IDs, intended and rendered
ports, arrow end, route length, obstacle-aware Manhattan baseline, detour
ratio, bend/backtracking/self-intersection counts, unrelated-node findings,
pair crossings, collinear overlap, page-edge and obstacle clearance, static
render mismatch, and applied explicit exceptions. Pair findings name both
connectors and intersection coordinates.

Publication floors are fixed; user settings may be stricter but cannot weaken
them:

| Floor | Value |
| --- | ---: |
| protected page-edge clearance | `2.5 mm` (`0.098425 in`) |
| normal router lane/obstacle clearance | `2.0 mm` (`0.078740 in`) |
| maximum ordinary connector bends | `4` |
| maximum obstacle-aware detour ratio | `1.8` |
| target endpoint tolerance | `1.5 mm` (`0.059055 in`) |
| static-to-rendered route tolerance | `2.0 mm` (`0.078740 in`) |
| undeclared collinear overlap tolerance | `0.02 in` |

The detour denominator is the shortest deterministic obstacle-aware route
available to the same directed ports, falling back to direct Manhattan length
only when no obstacle route can be formed. SVG coordinates use the SVG
`viewBox`, full affine transforms, and the compiled page size to convert from
top-left SVG units to bottom-left Visio inches.

The following issue codes are critical in publication mode:
`connector-rendered-geometry-missing`, `connector-rendered-nonorthogonal`,
`connector-through-node`, `connector-crossing`, `connector-overlap`,
`connector-route-self-intersection`, `connector-route-backtracking`,
`connector-arrow-direction`, `connector-target-port-miss`,
`connector-page-edge`, `connector-detour-ratio`, `connector-bend-count`, and
`connector-static-render-mismatch`.

Dynamic Visio routing can change after grouping or reopening. Do not certify it
from a source-to-target diagonal substitute. Resolve it first or require final
render inspection. Inspect the final PNG and a rendered PDF at publication
width, then inspect the named SVG connector paths; JSON status alone is not a
visual review.

## Visible markers and PDF roles

`connector_routing.visible_markers` records every parsed marker and full
transforms, all marker/other-line minimum visible clearances, contact regions,
centerline interior lengths, stroke radii and exact effective exclusions.
`connector-visible-marker-overlap` and `connector-marker-unsupported` are
critical. Linear paths/polygons/rectangles with nested g/use are supported;
curved primitives, marker viewBox/clipping, masks, filters and marker-mid fail
closed rather than being silently ignored. Stroke bounds use the maximum
affine singular value; anisotropic or miter bounds may be conservative.

The optional `-PublicationPdf` export binds the native PDF as diagnostic and the
final-SVG-derived PDF as publication candidate. Inspect both roles separately.
Its single-page size, MediaBox/CropBox, uniform page/content correction, actual
text matrices (perpendicular glyph height; italic shear is not shrinking), and
recursive Image XObjects are recorded. Poppler independently renders at 600 DPI.
The 180 mm route still needs object-level P95/max errors and fixed pixel-center
and corner port measurements. This does not certify native PDF, fixture boundary
failures, non-180 mm pages or the full rotation/Perspective/size input domain.

## Visual Review

The spec cannot self-confirm visual review; the compiler removes
`quality.visual_review` from the generated v1 spec and records that it was
ignored. The renderer writes or refreshes
`<stem>-visual-review.json` beside the output. That file contains the current
VSDX/SVG/PDF/PNG hashes and PNG pixel dimensions. With `-PublicationPdf`,
the PDF role must point to `<stem>-publication.pdf`. The audit checks the
conversion record against the actual VSDX, final SVG, native PDF and converted
PDF. Short figures may use an enlarged intermediate print page to reduce
browser rounding. Check the final page and text metrics in the export report.

Inspect the final PNG/PDF/SVG for:

- reading order and information hierarchy;
- text legibility at final column width;
- connector visibility, direction, efficiency, crossings, and overlaps;
- asset sharpness and consistency;
- optical alignment and whitespace;
- grayscale and colorblind semantic distinction;
- the declared `accessibility_mode`: color output must not inherit fallback
  grayscale dashes, while grayscale output must retain role distinctions and
  explicit line-pattern overrides;
- no calibration background left in the VSDX.

`visual_review_required` is the expected automated success state before an
independent reviewer signs the exact current artifacts.

`reference_structure` validates manually transcribed semantic topology and
geometry. `reference_similarity` is a separate normalized PNG comparison only;
it writes overlay/difference images and cannot validate text or formulas. OCR
may be `not_run`, which means human text/formula inspection remains required.
The publication pixel-MAE ceiling is `0.20`; a spec can demand a stricter value
with `quality.reference_similarity_max_mae`, but cannot relax the ceiling.

To reach `publication_pass`, an independent reviewer must fill reviewer
metadata, method, timestamp, evidence, all seven score fields, and set
`confirmed: true` in `<stem>-visual-review.json`. Scores are finite numeric
integer or half-point values from `0` through `5`; every score must be at least
`4` and the total must be at least `29`. The review is valid only while every
recorded artifact hash and the PNG dimensions match the current VSDX/SVG/PDF/PNG
exports. If exports change, confirmed review becomes invalid; unconfirmed
templates are refreshed to the current hashes.

## Recheck an independent review

After the reviewer has completed the separate file, re-audit the exact render.
Avoid rerendering, which changes the files being reviewed. Set `$base` to the
absolute VSDX path without its extension and `$skill` to the skill directory.
The interim report preserves the original render checks and PDF conversion record.

```powershell
$plan = Get-Content -LiteralPath "$base-compiled-v1.json" -Encoding UTF8 -Raw | ConvertFrom-Json
$arguments = @(
    '--quality-in', "$base-render-audit.interim.json",
    '--quality-out', "$base-reviewed.json",
    '--compiled-spec', "$base-compiled-v1.json",
    '--asset-audit', "$base-asset-audit.json"
)
foreach ($export in $plan.exports) { $arguments += @('--export', $export) }
& $env:PYTHON (Join-Path $skill 'scripts/audit-render.py') @arguments
```

Read the resulting status and review problems. Use a new output filename to
retain previous assessments. Never reuse another drawing's review, infer a
signature from an exit code or change the reviewer's scores.
