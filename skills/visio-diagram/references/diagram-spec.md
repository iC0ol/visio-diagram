# Visio diagram specification v1

Use UTF-8 JSON. Paths may be absolute or relative to the specification file.
Coordinates and dimensions are inches unless a field includes `_mm`. Visio's
origin is bottom-left.

When inspecting these UTF-8 files in Windows PowerShell 5.1, use
`Get-Content -Encoding UTF8`; its default decoding can display Chinese text and
range punctuation incorrectly even though the file bytes are valid UTF-8.

## Contents

- Top-level fields
- Academic themes
- Publication and quality
- Shapes
- Connectors
- Exports
- Academic example

## Top-level fields

| Field | Required | Meaning |
|---|---:|---|
| `version` | yes | Must be `1`. |
| `output` | yes | Destination `.vsdx`. |
| `input` | no | Existing `.vsdx` or `.vsd` used as a base. |
| `template` | no | `.vstx` or `.vst` for a new document. |
| `overwrite` | no | Default `false`. |
| `visible` | no | Show the automation process. Default `false`. |
| `keep_open` | no | Leave successful output open. Default `false`. |
| `clear_page` | no | Default `true` for new files and `false` for existing files. |
| `auto_layout` | no | Ask Visio to arrange the page. Default `false`. |
| `theme` | no | Bundled publication theme name. |
| `publication` | no | Physical size, fonts, and raster export policy. |
| `quality` | no | Static, rendered, and export checks. |
| `page` | no | `name`, `width`, and `height`. |
| `shapes` | yes | Shape definitions. |
| `connectors` | no | Connector definitions. |
| `exports` | no | Export paths selected by extension. |

## Academic themes

| Theme | Use |
|---|---|
| `academic-flowchart-light` | Formal flowcharts with decisions and input/output symbols. |
| `academic-schematic-mono` | General paper method schematics; mostly white and gray with one blue accent. |
| `academic-architecture-light` | Module and system architecture figures using mostly rectangular nodes. |
| `academic-colorblind` | Color-blind-safe data, decision, reject, and feedback accents. |
| `academic-light` | Backward-compatible alias-style theme for existing flowchart specifications. |

For general method and architecture figures, prefer rectangles and restrained
grouping. Use diamonds only for real decisions and special flowchart geometry
only when the geometry carries meaning.

## Publication and quality

`publication` accepts:

- `column`: `single` or `double`. If `width_mm` is absent, these select 85 mm
  or 180 mm respectively.
- `width_mm`, `height_mm`: page dimensions when `page.width` or `page.height`
  is absent.
- `target_width_mm`: final printed width used to calculate effective font size.
  Use it when a drawing will be placed at a width different from its page.
- `font_size_pt`: default shape font size.
- `min_font_size_pt`: quality threshold at final printed width.
- `min_line_width_pt`: quality threshold for shape and connector lines.
- `margin_mm`: page-margin quality threshold.
- `export_dpi`: 72–2400; applies to PNG, JPG, and TIFF.
- `raster_extent`: `page`, `drawing`, or `drawing_with_padding`.
- `raster_padding_mm`: padding for `drawing_with_padding`; default 3 mm.

For exact publication dimensions, use `raster_extent: page`. The exporter adds
a temporary borderless page background, requests exact pixel dimensions, then
removes the background without saving it in the VSDX. Expected pixels are
`round(width_mm / 25.4 * export_dpi)` by
`round(height_mm / 25.4 * export_dpi)`.

`quality` accepts:

- `enabled`: run checks and write the report.
- `report`: optional JSON path; defaults beside the VSDX.
- `check_overlap`: default `true`.
- `check_fonts`: default `true`; checks Visio resolution and SVG substitution.
- `check_text_overflow`: default `true`; compares rendered text and shape bounds.
- `min_content_width_ratio`, `min_content_height_ratio`: optional page-use
  thresholds from greater than 0 through 1.

Checks cover page margins, axis-aligned overlap, final effective font size,
minimum line width, content coverage, text/fill contrast, rendered text
overflow, font resolution, SVG font substitution, and raster pixel dimensions.
They do not yet prove that connector crossings or routing through nodes are
absent; inspect the preview.

`-ValidateOnly` runs only the static subset and does not write the report file.
The returned `quality_report` field names the path that a real render will
write. Rendered overflow, resolved fonts, SVG substitution, raster dimensions,
and visual inspection are required before calling a figure publication-ready.

## Shapes

Required fields:

- `id`: stable and unique ignoring case.
- `kind`: `rectangle`, `rounded_rectangle`, `ellipse`, `diamond`,
  `parallelogram`, `hexagon`, or aliases `process`, `terminator`, `decision`,
  `input_output`.
- `x`, `y`, `width`, `height`.

Optional fields:

- `text`
- `role`: `input`, `process`, `model`, `storage`, `decision`, or `output`
- `fill`, `line`, `font_color`: `#RRGGBB`; `fill` may be `none`
- `font_size`, `font_family`, `asian_font_family`, `complex_font_family`
- `font_style`, `text_margin`, `align`, `vertical_align`
- `line_width`, `line_pattern`
- `rounding`, `bold`, `shadow`

Font fields may be a name or fallback array. `font_family` controls Latin text,
`asian_font_family` controls CJK text, and `complex_font_family` controls
complex-script text. If the latter two are absent, they inherit
`font_family`. `font_style` accepts `regular`, `bold`, `italic`, or
`bold_italic`. `align` accepts `left`, `center`, or `right`;
`vertical_align` accepts `top`, `middle`, or `bottom`.

## Connectors

Required fields:

- `from`, `to`: shape IDs.

Recommended fields:

- `id`: stable connector identifier.
- `role`: `flow`, `dependency`, `reject`, `config`, or `feedback`.
- `from_side`, `to_side`: `auto`, `left`, `right`, `top`, or `bottom`.
- `route`: `auto`, `orthogonal`, or `straight`.

Other optional fields:

- `from_anchor`, `to_anchor`: normalized `{ "x": 0..1, "y": 0..1 }`
  positions on the source or target shape; these override the side.
- `text`
- `line`, `line_width`
- `line_pattern`: `solid`, `dashed`, `dotted`, `dash_dot`, `long_dash`, or Visio pattern integer
- `begin_arrow`, `end_arrow`: Visio arrow integers
- `arrow_size`: `very_small`, `small`, `medium`, `large`, `very_large`,
  `jumbo`, `colossal`, or integer 0–6
- `font_size`, `font_family`, `asian_font_family`, `complex_font_family`,
  `font_style`
- `from_cell`, `to_cell`: advanced fallback when the corresponding side is
  `auto`

Explicit sides create connection points at the selected edge midpoint.
Normalized anchors support ports away from the midpoint. Waypoints and manual
label offsets are not supported in this version.

## Exports

Supported extensions:

- Vector/publication: `.svg`, `.pdf`, `.emf`
- Raster: `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`
- Editable source is always the `.vsdx` output.

PDF exports the active page using print intent. SVG exports preserve text and
are audited for actual font families. For Word, prefer EMF. Use page-extent
PNG only when a journal or downstream tool requires raster output.

## Academic layout guidance

- Create at the final column width. Do not shrink a 180 mm figure to 85 mm.
- Use a 2 mm conceptual grid.
- Use approximately 2–2.5 mm internal node padding, 12–16 mm column gaps,
  8–12 mm row gaps, and 4–6 mm group padding.
- Keep most nodes rectangular in method and architecture figures.
- Use color, line pattern, and labels redundantly; do not encode meaning by
  color alone.
- Keep full figure titles in the paper caption. Use `(a)` and `(b)` only for
  actual multi-panel figures.

## Academic example

```json
{
  "version": 1,
  "theme": "academic-architecture-light",
  "publication": {
    "column": "double",
    "height_mm": 90,
    "target_width_mm": 180,
    "font_size_pt": 9,
    "min_font_size_pt": 8,
    "min_line_width_pt": 0.5,
    "margin_mm": 5,
    "export_dpi": 600,
    "raster_extent": "page"
  },
  "quality": {
    "enabled": true,
    "report": "figure-quality.json",
    "check_fonts": true,
    "check_text_overflow": true,
    "min_content_height_ratio": 0.55
  },
  "output": "figure.vsdx",
  "overwrite": false,
  "shapes": [
    {
      "id": "input",
      "kind": "rectangle",
      "role": "input",
      "text": "输入数据 Input",
      "x": 1.0,
      "y": 2.5,
      "width": 1.4,
      "height": 0.7
    },
    {
      "id": "model",
      "kind": "rectangle",
      "role": "model",
      "text": "模型推理 Model",
      "x": 3.2,
      "y": 2.5,
      "width": 1.5,
      "height": 0.8
    }
  ],
  "connectors": [
    {
      "id": "input-to-model",
      "role": "flow",
      "from": "input",
      "to": "model",
      "from_side": "right",
      "to_side": "left",
      "route": "straight"
    }
  ],
  "exports": [
    "figure.svg",
    "figure.pdf",
    "figure.png"
  ]
}
```
