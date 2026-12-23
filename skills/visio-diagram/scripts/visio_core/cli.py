"""Command-line adapters for the standalone compile and audit scripts."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from .assets import audit_assets
from .common import load_json, load_theme, write_json
from .compiler import compile_spec
from .policy import apply_publication_floors
from .quality import finalize_quality


def write_regression_scores(path: Path, scores: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "id",
        "information_hierarchy",
        "layout_whitespace",
        "font_readability",
        "connector_quality",
        "asset_quality_consistency",
        "editability",
        "publication_size_fit",
        "total",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for score in scores:
            row = dict(score)
            row["total"] = sum(int(row[field]) for field in fields[1:-1])
            writer.writerow(row)


def main_compile(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", required=True)
    parser.add_argument("--out")
    parser.add_argument("--publication-pdf", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = compile_spec(
            Path(args.spec), Path(args.out) if args.out else None, publication_pdf=args.publication_pdf
        )
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        parser.exit(1, json.dumps({"stage": "compile", "message": str(error)}) + "\n")
    print(json.dumps(result, ensure_ascii=False))
    return 0


def main_audit_assets(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", required=True)
    parser.add_argument("--out")
    parser.add_argument("--manifest")
    args = parser.parse_args(argv)
    spec_path = Path(args.spec).resolve()
    spec = load_json(spec_path)
    issues: list[dict[str, Any]] = []
    policy = apply_publication_floors(spec, issues)
    theme = load_theme(spec.get("theme"), spec.get("theme_tokens") or {})
    audit, manifest = audit_assets(
        spec, spec_path, Path(args.manifest) if args.manifest else None, policy, theme=theme
    )
    if issues:
        audit["issues"] = issues + audit.get("issues", [])
        audit["issue_count"] = len(audit["issues"])
        audit["status"] = (
            "fail" if any(issue["severity"] == "critical" for issue in audit["issues"]) else audit["status"]
        )
    if args.out:
        write_json(Path(args.out), audit)
    if args.manifest:
        write_json(Path(args.manifest), manifest)
    print(json.dumps(audit, ensure_ascii=False))
    return 2 if audit["status"] == "fail" else 0


def main_audit_render(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quality-in", required=True)
    parser.add_argument("--quality-out", required=True)
    parser.add_argument("--compiled-spec", required=True)
    parser.add_argument("--asset-audit")
    parser.add_argument("--export", action="append", default=[])
    args = parser.parse_args(argv)
    quality = load_json(Path(args.quality_in))
    compiled = load_json(Path(args.compiled_spec))
    asset_audit = load_json(Path(args.asset_audit)) if args.asset_audit else None
    final = finalize_quality(quality, compiled, asset_audit, args.export)
    write_json(Path(args.quality_out), final)
    print(
        json.dumps(
            {
                "status": final["status"],
                "issue_count": final["issue_count"],
                "critical_issue_count": final["critical_issue_count"],
            },
            ensure_ascii=False,
        )
    )
    return 2 if final["status"] == "fail" else 0
