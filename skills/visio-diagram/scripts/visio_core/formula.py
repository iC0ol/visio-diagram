"""Formula validation and declared hard constraints."""

from __future__ import annotations

import math
import re
from typing import Any

from .common import SpecError, _round, add_issue, number

CJK_TEXT_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]")


FORMULA_MODES = {"none", "native_rich_text", "mathtype", "svg_asset"}


FORMULA_SCRIPTS = {"normal", "sub", "super"}


FORMULA_MARKER_RE = re.compile(r"(?<!\\)[_^]")


def normalize_hard_constraints(raw: Any) -> dict[str, Any]:
    """Return the explicit, fail-closed constraints carried into v1 and audits."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SpecError("hard_constraints must be an object.")
    for field in ("allow_font_shrink", "require_native_shapes", "require_glued_connectors"):
        if field in raw and not isinstance(raw[field], bool):
            raise SpecError(f"hard_constraints.{field} must be a JSON boolean.")
    formula_mode = str(raw.get("formula_mode", "none") or "none").strip().lower()
    if formula_mode not in FORMULA_MODES:
        raise SpecError(f"hard_constraints.formula_mode must be one of {sorted(FORMULA_MODES)}.")
    normalized: dict[str, Any] = {
        "cjk_font_family": str(raw.get("cjk_font_family") or "").strip() or None,
        "cjk_font_size_pt": None,
        "allow_font_shrink": bool(raw.get("allow_font_shrink", True)),
        "formula_mode": formula_mode,
        "require_native_shapes": bool(raw.get("require_native_shapes", False)),
        "require_glued_connectors": bool(raw.get("require_glued_connectors", False)),
    }
    if raw.get("cjk_font_size_pt") is not None:
        value = number(raw.get("cjk_font_size_pt"))
        if not math.isfinite(value) or value <= 0:
            raise SpecError("hard_constraints.cjk_font_size_pt must be a finite positive number.")
        normalized["cjk_font_size_pt"] = _round(value, 3)
    return normalized


def _shape_formula_text(shape: dict[str, Any]) -> str:
    formula = shape.get("formula")
    if isinstance(formula, dict):
        return _formula_display_text(formula, shape)
    return str(shape.get("text") or "")


def _formula_display_text(formula: dict[str, Any], shape: dict[str, Any]) -> str:
    """Return the literal text that will be visible in a non-OLE formula shape.

    Formula source can contain TeX-like `_` and `^` syntax, but those markers are
    never display glyphs.  Native rich text therefore has a separate `display_text`
    contract; it is deliberately not inferred by deleting arbitrary characters.
    """
    if formula.get("display_text") is not None:
        return str(formula.get("display_text"))
    if formula.get("text") is not None:
        return str(formula.get("text"))
    return str(shape.get("text") or "")


def audit_formula_shapes(
    shapes: list[dict[str, Any]],
    hard_constraints: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Validate formula runs without expanding one formula into positioned text boxes."""
    constraints = hard_constraints or normalize_hard_constraints(None)
    expected_mode = str(constraints.get("formula_mode") or "none")
    formulas: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for shape in shapes:
        formula = shape.get("formula")
        if formula is None:
            continue
        shape_id = str(shape.get("id") or "")
        if not isinstance(formula, dict):
            add_issue(
                issues,
                "formula-schema-invalid",
                "critical",
                "formula must be an object with one rich-text or vector formula payload.",
                shape_id=shape_id,
            )
            continue
        mode = (
            str(formula.get("mode") or (expected_mode if expected_mode != "none" else "native_rich_text"))
            .strip()
            .lower()
        )
        source = str(
            formula.get("source")
            if formula.get("source") is not None
            else formula.get("text")
            if formula.get("text") is not None
            else shape.get("text") or ""
        )
        text = _formula_display_text(formula, shape)
        shape["text"] = text
        formula["mode"] = mode
        formula["source"] = source
        formula["display_text"] = text
        record: dict[str, Any] = {
            "shape_id": shape_id,
            "mode": mode,
            "source": source,
            "display_text": text,
            "editable": mode in {"native_rich_text", "mathtype"},
            "render_strategy": "single_shape_rich_text"
            if mode == "native_rich_text"
            else "native_ole_mathtype"
            if mode == "mathtype"
            else "embedded_vector_asset",
            "runs": [],
            "asset_id": formula.get("asset_id"),
            "asset_instance_id": formula.get("asset_instance_id"),
        }
        if mode not in FORMULA_MODES - {"none"}:
            add_issue(
                issues,
                "formula-mode-invalid",
                "critical",
                "Formula mode is not supported.",
                shape_id=shape_id,
                mode=mode,
            )
        if expected_mode != "none" and mode != expected_mode:
            add_issue(
                issues,
                "formula-mode-mismatch",
                "critical",
                "Formula mode does not satisfy hard_constraints.formula_mode.",
                shape_id=shape_id,
                expected=expected_mode,
                actual=mode,
            )
        runs = formula.get("runs")
        if mode == "native_rich_text":
            if not isinstance(runs, list) or not runs:
                add_issue(
                    issues,
                    "formula-runs-missing",
                    "critical",
                    "native_rich_text formulas require non-empty character runs.",
                    shape_id=shape_id,
                )
                runs = []
            cursor = 0
            concatenated: list[str] = []
            for run_index, run in enumerate(runs):
                if not isinstance(run, dict):
                    add_issue(
                        issues,
                        "formula-run-invalid",
                        "critical",
                        "Each formula run must be an object.",
                        shape_id=shape_id,
                        run_index=run_index,
                    )
                    continue
                run_text = str(run.get("text") or "")
                script = str(run.get("script") or "normal").strip().lower()
                if not run_text:
                    add_issue(
                        issues,
                        "formula-run-empty",
                        "critical",
                        "Formula runs must contain text.",
                        shape_id=shape_id,
                        run_index=run_index,
                    )
                if script not in FORMULA_SCRIPTS:
                    add_issue(
                        issues,
                        "formula-run-script-invalid",
                        "critical",
                        "Formula run script must be normal, sub, or super.",
                        shape_id=shape_id,
                        run_index=run_index,
                        script=script,
                    )
                for numeric_key in ("font_size_pt", "baseline_offset_pt"):
                    if run.get(numeric_key) is not None:
                        try:
                            numeric_value = float(run.get(numeric_key))
                        except (TypeError, ValueError):
                            numeric_value = math.nan
                        if not math.isfinite(numeric_value) or (
                            numeric_key == "font_size_pt" and numeric_value <= 0
                        ):
                            add_issue(
                                issues,
                                "formula-run-number-invalid",
                                "critical",
                                "Formula run numeric properties must be finite and valid.",
                                shape_id=shape_id,
                                run_index=run_index,
                                field=numeric_key,
                            )
                start = cursor
                cursor += len(run_text)
                concatenated.append(run_text)
                record["runs"].append(
                    {
                        "index": run_index,
                        "text": run_text,
                        "start": start,
                        "end": cursor,
                        "script": script,
                        "font_family": run.get("font_family"),
                        "font_size_pt": run.get("font_size_pt"),
                        "baseline_offset_pt": run.get("baseline_offset_pt"),
                    }
                )
            if "".join(concatenated) != text:
                add_issue(
                    issues,
                    "formula-run-text-mismatch",
                    "critical",
                    "Formula run text must concatenate exactly to formula.display_text; split coordinate text boxes are not accepted.",
                    shape_id=shape_id,
                    expected=text,
                    actual="".join(concatenated),
                )
            if FORMULA_MARKER_RE.search(text):
                add_issue(
                    issues,
                    "formula-display-syntax-marker",
                    "critical",
                    "Formula display_text contains a visible '_' or '^' syntax marker. Put syntax in formula.source and omit markers from display runs.",
                    shape_id=shape_id,
                    display_text=text,
                )
            for run_index, run in enumerate(runs):
                run_text = str(run.get("text") or "") if isinstance(run, dict) else ""
                if FORMULA_MARKER_RE.search(run_text):
                    add_issue(
                        issues,
                        "formula-display-syntax-marker",
                        "critical",
                        "Formula rich-text run contains a visible '_' or '^' syntax marker.",
                        shape_id=shape_id,
                        run_index=run_index,
                        text=run_text,
                    )
        elif mode == "mathtype":
            mathml = formula.get("mathml")
            latex = formula.get("latex")
            if not isinstance(mathml, str) or "<math" not in mathml:
                add_issue(
                    issues,
                    "formula-mathtype-mathml-missing",
                    "critical",
                    "mathtype formulas require a MathML source in formula.mathml; no silent plain-text fallback is allowed.",
                    shape_id=shape_id,
                )
            if latex is not None and not isinstance(latex, str):
                add_issue(
                    issues,
                    "formula-mathtype-latex-invalid",
                    "critical",
                    "formula.latex must be a string when supplied.",
                    shape_id=shape_id,
                )
            if FORMULA_MARKER_RE.search(text):
                add_issue(
                    issues,
                    "formula-display-syntax-marker",
                    "critical",
                    "MathType fallback display_text contains a visible '_' or '^' syntax marker.",
                    shape_id=shape_id,
                    display_text=text,
                )
        elif mode == "svg_asset" and not (formula.get("asset_id") or formula.get("asset_instance_id")):
            add_issue(
                issues,
                "formula-vector-asset-missing",
                "critical",
                "svg_asset formulas require asset_id or asset_instance_id.",
                shape_id=shape_id,
            )
        formulas.append(record)
    audit = {
        "schema_version": 1,
        "status": "fail" if any(issue.get("severity") == "critical" for issue in issues) else "pass",
        "formula_mode": expected_mode,
        "formula_count": len(formulas),
        "formulas": formulas,
        "issues": issues,
        "issue_count": len(issues),
    }
    return audit, issues


def hard_constraint_issues(
    shapes: list[dict[str, Any]],
    declared_shapes: list[dict[str, Any]],
    connectors: list[dict[str, Any]],
    hard_constraints: dict[str, Any],
    formula_audit: dict[str, Any],
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    expected_family = hard_constraints.get("cjk_font_family")
    expected_size = hard_constraints.get("cjk_font_size_pt")
    if expected_family or expected_size is not None:
        for shape in shapes:
            text = _shape_formula_text(shape)
            if not CJK_TEXT_RE.search(text):
                continue
            actual_family = shape.get("asian_font_family") or shape.get("font_family")
            if expected_family and str(actual_family or "").casefold() != str(expected_family).casefold():
                add_issue(
                    issues,
                    "hard-constraint-cjk-font",
                    "critical",
                    "CJK text does not use the required font family.",
                    shape_id=shape.get("id"),
                    expected=expected_family,
                    actual=actual_family,
                )
            actual_size = shape.get("font_size")
            if expected_size is not None and (
                actual_size is None or number(actual_size, 0) < float(expected_size)
            ):
                add_issue(
                    issues,
                    "hard-constraint-cjk-font-size",
                    "critical",
                    "CJK text is below the required font size; automatic shrinking is not permitted.",
                    shape_id=shape.get("id"),
                    expected=expected_size,
                    actual=actual_size,
                    allow_font_shrink=hard_constraints.get("allow_font_shrink"),
                )
            if not hard_constraints.get("allow_font_shrink", True):
                formula = shape.get("formula")
                for run in (formula or {}).get("runs", []) if isinstance(formula, dict) else []:
                    if (
                        CJK_TEXT_RE.search(str(run.get("text") or ""))
                        and run.get("font_size_pt") is not None
                        and number(run.get("font_size_pt"), 0) < float(expected_size or 0)
                    ):
                        add_issue(
                            issues,
                            "hard-constraint-cjk-font-size",
                            "critical",
                            "CJK formula run is shrunk below the hard size constraint.",
                            shape_id=shape.get("id"),
                            run_index=run.get("index"),
                            expected=expected_size,
                            actual=run.get("font_size_pt"),
                        )
    if hard_constraints.get("require_native_shapes"):
        for shape in declared_shapes:
            kind = str(shape.get("kind") or "").strip().lower().replace("-", "_")
            if kind in {"asset", "picture", "raster", "image"}:
                add_issue(
                    issues,
                    "hard-constraint-native-shape",
                    "critical",
                    "Semantic drawing content must be a native Visio shape under require_native_shapes.",
                    shape_id=shape.get("id"),
                    kind=kind,
                )
    expected_formula_mode = str(hard_constraints.get("formula_mode") or "none")
    if expected_formula_mode != "none":
        for record in formula_audit.get("formulas", []):
            if record.get("mode") != expected_formula_mode:
                add_issue(
                    issues,
                    "hard-constraint-formula-mode",
                    "critical",
                    "A formula does not satisfy the required formula mode.",
                    shape_id=record.get("shape_id"),
                    expected=expected_formula_mode,
                    actual=record.get("mode"),
                )
    return issues
