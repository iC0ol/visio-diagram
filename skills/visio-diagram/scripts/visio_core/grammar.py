"""Expand scientific figure grammars and apply theme tokens."""

from __future__ import annotations

import json
import re
from typing import Any

from .common import (
    SpecError,
    _round,
    as_list,
    deep_merge,
    load_figure_grammars,
    mm_to_in,
    number,
)


def expand_scientific_grammar(source: dict[str, Any], theme: dict[str, Any]) -> dict[str, Any] | None:
    grammar_spec = source.get("grammar") or source.get("figure_grammar")
    if not grammar_spec:
        return None
    if isinstance(grammar_spec, str):
        grammar_spec = {"name": grammar_spec}
    if not isinstance(grammar_spec, dict):
        raise SpecError("grammar must be an object or string.")
    name = str(grammar_spec.get("name") or "").strip()
    grammars = load_figure_grammars()
    if name not in grammars:
        raise SpecError(f"Unsupported scientific figure grammar: {name}")
    slots = grammar_spec.get("slots") or {}
    params = deep_merge(grammars[name].get("parameters", {}), grammar_spec.get("parameters") or {})
    builder = {
        "hierarchical_attention_stack": _build_hierarchical_attention_stack,
        "training_data_algorithm_milestone_matrix": _build_training_matrix,
        "remote_sensing_multisource_to_multitask": _build_remote_sensing_multitask,
        "vla_horizontal_pipeline": _build_vla_horizontal_pipeline,
    }.get(name)
    if builder is None:
        raise SpecError(f"Grammar '{name}' is documented but not executable.")
    generated = builder(slots, params, theme)
    merged = json.loads(json.dumps(source, ensure_ascii=False))
    for key in ("assets",):
        merged.setdefault(key, {})
        merged[key].update(generated.get(key, {}))
    for key in ("components", "shapes", "connectors", "asset_instances"):
        merged[key] = as_list(generated.get(key)) + as_list(merged.get(key))
    merged["_grammar"] = {
        "name": name,
        "definition_version": grammars[name].get("version", 1),
        "parameters": params,
        "slots": slots,
        "layers": grammars[name].get("layers", []),
        "connection_rules": grammars[name].get("connection_rules", []),
        "theme_tokens": grammars[name].get("theme_tokens", []),
    }
    return merged


def _theme_palette(theme: dict[str, Any]) -> dict[str, str]:
    return theme.get("palette") or {}


def _theme_spacing(theme: dict[str, Any], name: str, default_mm: float) -> float:
    return _round(mm_to_in(number((theme.get("spacing_scale_mm") or {}).get(name), default_mm)), 4)


def _theme_stroke(theme: dict[str, Any], name: str, default_pt: float) -> float:
    return number((theme.get("stroke_scale_pt") or {}).get(name), default_pt)


def _role_style(theme: dict[str, Any], role: str) -> dict[str, Any]:
    return dict((theme.get("roles") or {}).get(role, {}))


def _shape(
    shape_id: str,
    text: str,
    x: float,
    y: float,
    width: float,
    height: float,
    role: str = "process",
    kind: str = "rounded_rectangle",
    group: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    item = {
        "id": shape_id,
        "kind": kind,
        "role": role,
        "text": text,
        "x": _round(x, 4),
        "y": _round(y, 4),
        "width": _round(width, 4),
        "height": _round(height, 4),
    }
    if group:
        item["group_id"] = group
        item["container_id"] = group
    item.update(extra)
    return item


def _connector(connector_id: str, src: str, dst: str, **extra: Any) -> dict[str, Any]:
    item = {
        "id": connector_id,
        "from": src,
        "to": dst,
        "from_side": extra.pop("from_side", "right"),
        "to_side": extra.pop("to_side", "left"),
        "route": extra.pop("route", "straight"),
        "role": extra.pop("role", "flow"),
    }
    item.update(extra)
    return item


def _as_text_list(value: Any, default: list[str]) -> list[str]:
    values = as_list(value)
    if not values:
        return default
    result = []
    for item in values:
        if isinstance(item, dict):
            result.append(
                str(item.get("text") or item.get("label") or item.get("stage") or item.get("task") or "")
            )
        else:
            result.append(str(item))
    return [item for item in result if item]


def _build_hierarchical_attention_stack(
    slots: dict[str, Any], params: dict[str, Any], theme: dict[str, Any]
) -> dict[str, Any]:
    page_w = number(params.get("page_width_in"), 7.0866)
    page_h = number(params.get("page_height_in"), 3.94)
    margin = _theme_spacing(theme, "panel_padding", 5)
    row_gap = _theme_spacing(theme, "row_gap", 4)
    token_w = 0.48
    token_h = 0.28
    prompt_tokens = _as_text_list(slots.get("prompt_tokens"), ["text", "image", "goal"])
    history_tokens = _as_text_list(slots.get("history_tokens"), ["obs1", "act1", "obs2", "act2"])
    encoders = _as_text_list(slots.get("object_encoders"), ["object encoder A", "object encoder B"])
    actions = _as_text_list(slots.get("actions"), ["pose", "grip", "plan", "stop"])
    groups = max(2, int(params.get("attention_groups", max(2, len(as_list(slots.get("attention_groups")))))))
    shapes: list[dict[str, Any]] = []
    connectors: list[dict[str, Any]] = []
    left_x = margin + 0.75
    center_x = page_w / 2 + 0.1
    right_x = page_w - margin - 0.75
    stack_w = 2.15
    shapes.append(
        _shape(
            "attention_prompt_panel",
            str(slots.get("prompt", "Multimodal prompt")),
            left_x,
            page_h * 0.48,
            1.25,
            0.72,
            "input",
            group="attention_prompt",
        )
    )
    shapes.append(
        _shape(
            "attention_policy_head",
            str(slots.get("policy", "Policy controller")),
            right_x,
            page_h * 0.48,
            1.25,
            0.72,
            "output",
            group="attention_policy",
        )
    )
    for i, token in enumerate(prompt_tokens):
        shapes.append(
            _shape(
                f"attention_prompt_token_{i + 1}",
                token,
                margin + 0.25 + i * (token_w + 0.05),
                page_h - 0.68,
                token_w,
                token_h,
                "input",
                group="attention_prompt_tokens",
                kind="rounded_rectangle",
            )
        )
    start_x = page_w - margin - len(history_tokens) * (token_w + 0.05)
    for i, token in enumerate(history_tokens):
        shapes.append(
            _shape(
                f"attention_history_token_{i + 1}",
                token,
                start_x + i * (token_w + 0.05),
                page_h - 0.68,
                token_w,
                token_h,
                "storage",
                group="attention_history_tokens",
                kind="rounded_rectangle",
            )
        )
    y_top = page_h * 0.72
    layer_h = 0.34
    for index in range(groups):
        y_self = y_top - index * (layer_h * 2 + row_gap)
        y_cross = y_self - layer_h - row_gap
        shapes.append(
            _shape(
                f"attention_self_{index + 1}",
                f"Self attention {index + 1}",
                center_x,
                y_self,
                stack_w,
                layer_h,
                "model",
                group="attention_stack",
            )
        )
        shapes.append(
            _shape(
                f"attention_cross_{index + 1}",
                f"Cross attention {index + 1}",
                center_x,
                y_cross,
                stack_w,
                layer_h,
                "process",
                group="attention_stack",
            )
        )
        connectors.append(
            _connector(
                f"attention_self_to_cross_{index + 1}",
                f"attention_self_{index + 1}",
                f"attention_cross_{index + 1}",
                from_side="bottom",
                to_side="top",
                route="orthogonal",
            )
        )
        if index:
            connectors.append(
                _connector(
                    f"attention_cross_to_self_{index}",
                    f"attention_cross_{index}",
                    f"attention_self_{index + 1}",
                    from_side="bottom",
                    to_side="top",
                    route="orthogonal",
                )
            )
    encoder_x = center_x - 1.55
    for index, encoder in enumerate(encoders):
        shapes.append(
            _shape(
                f"attention_object_encoder_{index + 1}",
                encoder,
                encoder_x,
                y_top - 0.42 - index * 0.55,
                0.9,
                0.42,
                "process",
                group="attention_encoders",
                font_size=8.0,
            )
        )
        connectors.append(
            _connector(
                f"attention_encoder_{index + 1}_to_cross",
                f"attention_object_encoder_{index + 1}",
                "attention_cross_1",
            )
        )
    for i, action in enumerate(actions):
        shapes.append(
            _shape(
                f"attention_action_token_{i + 1}",
                action,
                center_x - 1.1 + i * 0.74,
                0.45,
                0.62,
                0.28,
                "output",
                group="attention_actions",
            )
        )
        connectors.append(
            _connector(
                f"attention_action_flow_{i + 1}",
                "attention_cross_2",
                f"attention_action_token_{i + 1}",
                from_side="bottom",
                to_side="top",
                route="orthogonal",
            )
        )
    connectors.append(
        _connector(
            "attention_prompt_to_self",
            "attention_prompt_panel",
            "attention_self_1",
            route="orthogonal",
            waypoints=[
                {"x": left_x + 0.62, "y": page_h - 0.88},
                {"x": center_x - stack_w / 2 + 0.08, "y": page_h - 0.88},
            ],
        )
    )
    connectors.append(
        _connector(
            "attention_cross_to_policy",
            "attention_cross_1",
            "attention_policy_head",
            route="orthogonal",
            waypoints=[{"x": right_x - 1.0, "y": y_top - layer_h - row_gap}],
        )
    )
    return {"shapes": shapes, "connectors": connectors}


def _build_training_matrix(
    slots: dict[str, Any], params: dict[str, Any], theme: dict[str, Any]
) -> dict[str, Any]:
    stages = as_list(slots.get("stages")) or [
        {
            "stage": "Human data",
            "data": ["video", "language"],
            "algorithms": ["imitation"],
            "milestone": "seed policy",
        },
        {"stage": "Task training", "data": ["teleop"], "algorithms": ["RL"], "milestone": "task skill"},
        {"stage": "World model", "data": ["simulation"], "algorithms": ["planning"], "milestone": "prediction"},
        {
            "stage": "Alignment",
            "data": ["feedback"],
            "algorithms": ["preference"],
            "milestone": "safe autonomy",
        },
    ]
    page_h = number(params.get("page_height_in"), 4.13)
    margin = _theme_spacing(theme, "panel_padding", 5)
    row_gap = _theme_spacing(theme, "row_gap", 4)
    header_y = page_h - margin - 0.55
    top_y = header_y - 0.45
    row_h = max(0.5, (top_y - margin) / max(1, len(stages)) - row_gap)
    xs = [0.85, 2.25, 4.0, 5.85]
    widths = [1.15, 1.25, 1.6, 1.25]
    headers = ["Training Stage", "Data", "Algorithms", "Milestone"]
    shapes = [
        _shape(
            f"matrix_header_{key}",
            label,
            xs[i],
            header_y,
            widths[i],
            0.3,
            "storage",
            kind="rectangle",
            fill="none",
            line="#FFFFFF",
            font_style="bold",
        )
        for i, (key, label) in enumerate(zip(["stage", "data", "algorithms", "milestone"], headers))
    ]
    connectors: list[dict[str, Any]] = []
    for row_index, stage in enumerate(stages):
        row = stage if isinstance(stage, dict) else {"stage": str(stage)}
        y = top_y - row_index * (row_h + row_gap)
        stage_id = f"matrix_stage_{row_index + 1}"
        shapes.append(
            _shape(
                stage_id,
                str(row.get("stage", f"Stage {row_index + 1}")),
                xs[0],
                y,
                widths[0],
                row_h,
                "input",
                group=f"matrix_row_{row_index + 1}",
            )
        )
        data_items = _as_text_list(row.get("data"), ["dataset"])
        algorithm_items = _as_text_list(row.get("algorithms"), ["algorithm"])
        for col_name, items, col_i, role in [
            ("data", data_items, 1, "storage"),
            ("algorithm", algorithm_items, 2, "model"),
        ]:
            cell_id = f"matrix_{col_name}_{row_index + 1}"
            shapes.append(
                _shape(
                    cell_id,
                    "\n".join(items),
                    xs[col_i],
                    y,
                    widths[col_i],
                    row_h,
                    role,
                    group=f"matrix_row_{row_index + 1}",
                )
            )
        milestone_id = f"matrix_milestone_{row_index + 1}"
        shapes.append(
            _shape(
                milestone_id,
                str(row.get("milestone", "milestone")),
                xs[3],
                y,
                widths[3],
                row_h,
                "output",
                group=f"matrix_row_{row_index + 1}",
            )
        )
        connectors.append(
            _connector(f"matrix_row_{row_index + 1}_stage_data", stage_id, f"matrix_data_{row_index + 1}")
        )
        connectors.append(
            _connector(
                f"matrix_row_{row_index + 1}_data_algorithm",
                f"matrix_data_{row_index + 1}",
                f"matrix_algorithm_{row_index + 1}",
            )
        )
        connectors.append(
            _connector(
                f"matrix_row_{row_index + 1}_algorithm_milestone",
                f"matrix_algorithm_{row_index + 1}",
                milestone_id,
            )
        )
        if row_index < len(stages) - 1:
            connectors.append(
                _connector(
                    f"matrix_stage_progress_{row_index + 1}",
                    stage_id,
                    f"matrix_stage_{row_index + 2}",
                    from_side="bottom",
                    to_side="top",
                    route="orthogonal",
                    role="dependency",
                )
            )
    return {"shapes": shapes, "connectors": connectors}


def _build_remote_sensing_multitask(
    slots: dict[str, Any], params: dict[str, Any], theme: dict[str, Any]
) -> dict[str, Any]:
    page_h = number(params.get("page_height_in"), 3.74)
    sources = _as_text_list(slots.get("sources"), ["optical", "SAR", "infrared", "multispectral"])
    preprocessing = _as_text_list(slots.get("preprocessing"), ["calibrate", "patch QC"])
    outputs = as_list(slots.get("outputs")) or [
        {"task": "Segmentation"},
        {"task": "Detection"},
        {"task": "Change"},
        {"task": "Report"},
    ]
    shapes = [
        _shape(
            "remote_inputs_panel",
            "Multisource inputs\n" + "\n".join(sources),
            1.05,
            page_h * 0.52,
            1.45,
            1.65,
            "input",
            group="remote_inputs",
        ),
        _shape(
            "remote_preprocess",
            "\n".join(preprocessing),
            2.45,
            page_h * 0.52,
            0.78,
            1.0,
            "process",
            group="remote_process",
        ),
        _shape(
            "remote_backbone",
            str(slots.get("backbone", "Foundation encoder")),
            3.75,
            page_h * 0.52,
            1.28,
            1.05,
            "model",
            group="remote_model",
        ),
        _shape(
            "remote_adapter",
            str(slots.get("adapters", "Adapters\nHeads")),
            4.95,
            page_h * 0.52,
            0.82,
            1.0,
            "process",
            group="remote_heads",
        ),
    ]
    connectors = [
        _connector("remote_inputs_to_preprocess", "remote_inputs_panel", "remote_preprocess"),
        _connector("remote_preprocess_to_backbone", "remote_preprocess", "remote_backbone"),
        _connector("remote_backbone_to_adapter", "remote_backbone", "remote_adapter"),
    ]
    assets: dict[str, Any] = {}
    asset_instances: list[dict[str, Any]] = []
    count = max(1, len(outputs))
    for index, output in enumerate(outputs):
        output = output if isinstance(output, dict) else {"task": str(output)}
        y = page_h - 0.65 - index * ((page_h - 1.2) / max(1, count - 1)) if count > 1 else page_h * 0.52
        out_id = f"remote_output_{index + 1}"
        task = str(output.get("task", f"Task {index + 1}"))
        shapes.append(_shape(out_id, task, 6.25, y, 1.1, 0.42, "output", group="remote_outputs"))
        connectors.append(
            _connector(
                f"remote_trace_{index + 1}_{_safe_id(task)}",
                "remote_adapter",
                out_id,
                route="orthogonal",
                waypoints=[{"x": 5.55, "y": page_h * 0.52}, {"x": 5.55, "y": y}],
            )
        )
        asset_id = output.get("asset")
        if asset_id:
            asset_instances.append(
                {
                    "id": f"remote_output_asset_{index + 1}",
                    "asset": asset_id,
                    "x": 6.95,
                    "y": y,
                    "width": 0.38,
                    "height": 0.24,
                    "z_index": 5,
                    "layer": "content",
                }
            )
    return {"shapes": shapes, "connectors": connectors, "assets": assets, "asset_instances": asset_instances}


def _build_vla_horizontal_pipeline(
    slots: dict[str, Any], params: dict[str, Any], theme: dict[str, Any]
) -> dict[str, Any]:
    shapes = [
        _shape(
            "vla_task_inputs",
            "\n".join(
                _as_text_list(slots.get("inputs"), ["language task", "visual observation", "robot state"])
            ),
            0.9,
            2.1,
            1.25,
            1.1,
            "input",
            group="vla_inputs",
        ),
        _shape(
            "vla_tokenizer",
            "Token / latent\nrepresentation",
            2.25,
            2.1,
            1.1,
            0.75,
            "process",
            group="vla_tokens",
        ),
        _shape(
            "vla_backbone",
            str(slots.get("backbone", "VLA model backbone")),
            3.75,
            2.1,
            1.35,
            1.05,
            "model",
            group="vla_model",
        ),
        _shape(
            "vla_action_expert",
            str(slots.get("action_head", "Action expert / head")),
            5.1,
            2.1,
            1.05,
            0.78,
            "process",
            group="vla_head",
        ),
        _shape(
            "vla_robot_outputs",
            "\n".join(_as_text_list(slots.get("outputs"), ["arm trajectory", "gripper", "mobile base"])),
            6.23,
            2.1,
            1.08,
            1.0,
            "output",
            group="vla_outputs",
        ),
        _shape(
            "vla_aux_memory",
            "context memory\nsafety constraints",
            3.75,
            0.8,
            1.6,
            0.46,
            "storage",
            group="vla_aux",
        ),
    ]
    connectors = [
        _connector("vla_inputs_to_tokens", "vla_task_inputs", "vla_tokenizer"),
        _connector("vla_tokens_to_backbone", "vla_tokenizer", "vla_backbone"),
        _connector("vla_backbone_to_head", "vla_backbone", "vla_action_expert"),
        _connector("vla_head_to_outputs", "vla_action_expert", "vla_robot_outputs"),
        _connector(
            "vla_aux_to_backbone",
            "vla_aux_memory",
            "vla_backbone",
            from_side="top",
            to_side="bottom",
            route="orthogonal",
            role="config",
        ),
    ]
    return {"shapes": shapes, "connectors": connectors}


def _safe_id(value: str) -> str:

    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "item"


def _apply_theme_to_shape(shape: dict[str, Any], theme: dict[str, Any]) -> dict[str, Any]:
    item = dict(shape)
    typography = theme.get("typography") or {}
    panel_treatment = theme.get("panel_treatment") or {}
    corner_radius = theme.get("corner_radius") or {}
    grayscale = theme.get("grayscale_fallback") or {}
    defaults = dict(theme.get("shape") or {})
    defaults.update(_role_style(theme, str(item.get("role", ""))))
    role = str(item.get("role", ""))
    is_panel = item.get("kind") in {"rounded_rectangle", "rectangle"} and item.get("allows_children")
    if is_panel:
        defaults.setdefault("fill", panel_treatment.get("fill", "#FFFFFF"))
    if "rounding" not in item:
        defaults["rounding"] = corner_radius.get(
            "panel" if is_panel else "node", defaults.get("rounding", 0.04)
        )
    if "font_size" not in item and typography.get("body_pt") is not None:
        defaults["font_size"] = typography["body_pt"]
    if "font_family" not in item and typography.get("latin") is not None:
        defaults["font_family"] = typography["latin"]
    if "asian_font_family" not in item and typography.get("cjk") is not None:
        defaults["asian_font_family"] = typography["cjk"]
    if "complex_font_family" not in item and typography.get("complex") is not None:
        defaults["complex_font_family"] = typography["complex"]
    if "line_width" not in item:
        defaults["line_width"] = _theme_stroke(theme, "normal", defaults.get("line_width", 0.75))
    # Grayscale distinctions are a fallback, not the default appearance of a
    # color figure.  An explicit shape line_pattern remains the highest-priority
    # semantic override in either mode.
    if (
        theme.get("_accessibility_mode", "color") == "grayscale"
        and role in grayscale
        and "line_pattern" not in item
    ):
        defaults["line_pattern"] = grayscale[role]
    for key, value in defaults.items():
        if value is not None:
            item.setdefault(key, value)
    return item


def _apply_theme_to_connector(connector: dict[str, Any], theme: dict[str, Any]) -> dict[str, Any]:
    item = dict(connector)
    typography = theme.get("typography") or {}
    treatment = theme.get("connector_treatment") or {}
    defaults = dict(theme.get("connector") or {})
    role = str(item.get("role", ""))
    defaults.update((theme.get("connector_roles") or {}).get(role, {}))
    if role == "flow":
        defaults["line_width"] = _theme_stroke(theme, "trunk", defaults.get("line_width", 0.9))
    if "route" not in item and treatment.get("route") is not None:
        defaults["route"] = treatment["route"]
    if "arrow_size" not in item and treatment.get("arrow_size") is not None:
        defaults["arrow_size"] = treatment["arrow_size"]
    if "font_size" not in item and typography.get("caption_pt") is not None:
        defaults["font_size"] = typography["caption_pt"]
    if "font_family" not in item and typography.get("latin") is not None:
        defaults["font_family"] = typography["latin"]
    if "asian_font_family" not in item and typography.get("cjk") is not None:
        defaults["asian_font_family"] = typography["cjk"]
    if "complex_font_family" not in item and typography.get("complex") is not None:
        defaults["complex_font_family"] = typography["complex"]
    for key, value in defaults.items():
        if value is not None:
            item.setdefault(key, value)
    return item
