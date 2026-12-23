---
name: visio-diagram
description: Create, rebuild, check and export editable Microsoft Visio diagrams (.vsdx) on Windows. Use for Visio flowcharts, scientific figures, architecture diagrams, reference redraws, native shapes and routed connectors. 适用于 Visio 可编辑流程图、论文架构图、参考图重绘、连线检查与导出。
metadata:
  version: "5.3.1"
---

# Visio Diagram

Use the requested language and page size. Keep the editable UTF-8 JSON source, assets and resulting VSDX together. For new work, start with a copy of [pipeline.json](assets/examples/pipeline.json) in a fresh project directory. Paths in the spec resolve relative to that file.

## Choose the operation

- **Native** for shapes, groups, text, rich-text formulas and connectors. Use [v2 fields](references/diagram-spec-v2.md) and [shape and style fields](references/diagram-spec.md). Coordinates are shape centers in inches from the bottom left. Physical page settings use mm.
- **Hybrid** for replaceable artwork or data. Keep labels, structure and routes native. Follow [asset handling](references/asset-pipeline.md) for source, license, dimensions and editability. Never invent measured results or provenance.
- **Reference rebuild** for a supplied figure. Inspect the reference first. Map stable IDs and endpoints against independent schema-v3 evidence as described in [reference evidence](references/diagram-spec-v2.md#reference-rebuild-evidence). Preserve that evidence. Without it, offer an unverified draft and explain the gap. Remove calibration backgrounds from the final drawing.
- **Existing VSDX**. Prefer the user's latest edited copy. For additive work set `input`, `clear_page: false` and a distinct `output`. Existing shape IDs are not automatically linked to new spec IDs. For targeted edits to arbitrary existing shapes or embedded equations, inspect the copy first. Preserve untouched pages, groups, connections and OLE objects. Avoid replacing manual work by rerendering an old spec.

For tensors, 3-D sheets, junctions, named ports and edit-stable bypasses see [components and routing](references/components-routing-3d.md). Use [scientific layouts](references/figure-grammars.md) only when a grammar matches the figure. For formulas, distinguish editable runs from verified MathType OLE. Report unavailable capabilities explicitly.

## Run

Use Windows PowerShell 5.1 or PowerShell 7 with desktop Visio. Set `PYTHON` to a Python 3.10+ interpreter with Pillow. For `-PublicationPdf`, add pypdf, Edge and Poppler's pdftoppm. Set `VISIO_EDGE` or `VISIO_POPPLER` to executable paths if needed. See [Python dependencies](requirements.txt).

Set `$skill` to this directory and `$spec` to the project JSON. Run these commands individually and check each result before proceeding.

```powershell
$entry = Join-Path $skill 'scripts/visio.ps1'
powershell.exe -NoProfile -File $entry -SpecPath $spec -ValidateOnly -Summary
powershell.exe -NoProfile -File $entry -HealthCheck
powershell.exe -NoProfile -File $entry -SpecPath $spec -Summary
```

- Validation compiles v2 and writes intermediate evidence without opening Visio. Keep `overwrite` false unless replacement was requested. Never feed a stale compiled plan back as the source. Use [v1](references/diagram-spec.md) for legacy inputs.
- Run the health check once before rendering. It covers registration, activation, drawing and cleanup. Use `-RegistrationCheck` to isolate installation issues. If Visio is unavailable, report what was validated and which exports remain unavailable.
- Include `-PublicationPdf` in both validation and render commands for SVG-derived PDF. Request one SVG, one native PDF and a PNG. Deliver `*-publication.pdf` as the candidate and label the native PDF diagnostic. Check geometry per figure, especially for 3-D projections.
- Read the JSON summary. Exit 1 indicates a tool or input error. Inspect stderr for stage, item and message. Exit 2 indicates failed checks. Inspect `issue_codes`, `asset_audit` and `quality_report`. Correct the source and rerun in a fresh directory. Omit `-Summary` for details.

## Verify and deliver

Inspect the rendered PNG and PDF at final size. Check text, arrows, whitespace, grouping and connector endpoints. When editability matters, move objects in a copy and reopen it. Check SVG routing separately from Visio glue. Compare reference overlays and differences for rebuilds.

Return source, VSDX, requested exports and the actual status. State any unverified properties. Follow [publication QA](references/publication-qa.md) for thresholds and review. `technical_pass` covers technical checks only. A clean publication run normally returns `visual_review_required`. Never sign your own output or claim publication acceptance without a valid independent review of the exact files and `publication_pass`.
