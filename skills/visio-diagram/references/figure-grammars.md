# Scientific Figure Grammars

Use a grammar when the figure matches a supported structure. Compare the result with supplied reference material.

## Executable Grammars

The registry lives at `assets/components/figure-grammars.json`. These names are
compiled by `scripts/visio_core/grammar.py` before v1 validation:

1. **`hierarchical_attention_stack`**: prompt/token lanes, stacked
   self-attention/cross-attention bands, object/history encoders, policy head,
   and action tokens. Use for VIMA-style or transformer control figures.
2. **`training_data_algorithm_milestone_matrix`**: stage rows and Data /
   Algorithms / Milestone columns with horizontal flow and stage progression.
   Use for embodied-AI training roadmaps and experiment-program summaries.
3. **`remote_sensing_multisource_to_multitask`**: multisource input panel,
   preprocessing, foundation encoder, adapters, multitask outputs, and optional
   output thumbnails. Use for remote-sensing AI pipelines.
4. **`vla_horizontal_pipeline`**: task/data inputs, token or latent
   representation, VLA backbone, action expert/head, robot/action outputs, and
   auxiliary memory/config flow. Use for VLA and embodied-control architectures.

Each grammar records `_grammar` metadata in the compiled spec: registry version,
resolved parameters, slots, semantic layers, connection rules, and theme tokens.

## Manual composition patterns

Compose these patterns from shapes or components.

- encoder-decoder;
- central model to multitask outputs;
- pretrain vs finetune comparison;
- multi-panel result figure;
- taxonomy pyramid;
- technical roadmap / complex flowchart.

## Theme System

A complete theme should define:

- `palette`: semantic colors for input, process, model, output, warning, neutral, and background;
- `typography`: Latin, CJK, and complex-script stacks plus title/body/caption sizes;
- `spacing_scale_mm`: grid, panel padding, row gap, column gap, and inset gap;
- `stroke_scale_pt`: hairline, normal, emphasis, and trunk;
- `corner_radius`: panel, node, and token radii;
- `panel_treatment`: container fill, header style, separators, and labels;
- `icon_treatment`: line icon size, stroke, and color;
- `connector_treatment`: route defaults, arrows, bridge policy, and label background;
- `image_frame_treatment`: contain/cover policy, border, caption, and measured-result styling;
- `grayscale_fallback`: line patterns or labels that preserve meaning without color;
- `colorblind_fallback`: safe palette and redundant encodings.

The compiler currently consumes typography, spacing scale, stroke scale, corner
radius, connector treatment, image frame treatment, and grayscale line-pattern
fallbacks. The renderer consumes those compiled values as native Visio shape,
connector, image, and frame properties.

## Composition Rules

- Make panels carry hierarchy, not decoration.
- Use native Visio text for labels; reserve images for actual image content.
- Repeat spacing and type scales across the figure.
- Prefer straight connectors in same-row flows and orthogonal connectors across lanes.
- Keep legends compact and close to the visual encoding they explain.
- Use measured-result assets only when their provenance is real and recorded.
