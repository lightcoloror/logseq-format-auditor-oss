"""Read user-selected Markdown files. Diagnostic locations use input order."""

from __future__ import annotations

import argparse
import json
import stat
from pathlib import Path

from .checker import DEFAULT_LARGE_BLOCK_CHARS, check_text

MAX_INPUT_BYTES = 8 * 1024 * 1024


def read_markdown(path: Path) -> str:
    info = path.lstat()
    if (
        path.suffix.lower() != ".md"
        or not stat.S_ISREG(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("Expected a Markdown file")
    if info.st_size > MAX_INPUT_BYTES:
        raise ValueError("Input too large")
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) != info.st_size or b"\0" in raw:
        raise ValueError("Invalid input")
    return raw.decode("utf-8-sig")


def audit_paths(paths: list[Path], *, large_block_chars: int = DEFAULT_LARGE_BLOCK_CHARS) -> dict:
    if not paths or type(large_block_chars) is not int or large_block_chars < 1:
        raise ValueError("Expected input files and a positive threshold")
    results = []
    counts = {"checked": 0, "files_with_issues": 0, "errors": 0}
    for index, path in enumerate(paths, start=1):
        try:
            issues = check_text(read_markdown(path), large_block_chars)
        except (OSError, ValueError):
            issues = [
                {"kind": "read_error", "line": 1, "message": "Cannot read this Markdown input."}
            ]
            counts["errors"] += 1
        else:
            counts["checked"] += 1
            if issues:
                counts["files_with_issues"] += 1
        if issues:
            results.append({"file": f"input-{index}.md", "issues": issues})
        for issue in issues:
            kind = issue["kind"]
            counts[kind] = counts.get(kind, 0) + 1
    return {"ok": counts["errors"] == 0, "counts": counts, "problem_files": results}


def to_sarif(audit: dict) -> dict:
    results = []
    rules = set()
    for record in audit["problem_files"]:
        for issue in record["issues"]:
            kind = issue["kind"]
            rules.add(kind)
            results.append(
                {
                    "ruleId": kind,
                    "level": "error" if kind == "read_error" else "warning",
                    "message": {"text": issue["message"]},
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": record["file"]},
                                "region": {"startLine": issue["line"]},
                            }
                        }
                    ],
                    "properties": {
                        k: v for k, v in issue.items() if k in {"lines", "chars", "risk"}
                    },
                }
            )
    driver = {"name": "logseq-format-auditor", "rules": [{"id": k} for k in sorted(rules)]}
    return {"version": "2.1.0", "runs": [{"tool": {"driver": driver}, "results": results}]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check explicitly named Logseq Markdown files.")
    parser.add_argument("paths", type=Path, nargs="+")
    parser.add_argument("--format", choices=("json", "sarif"), default="json")
    parser.add_argument("--large-block-chars", type=int, default=DEFAULT_LARGE_BLOCK_CHARS)
    args = parser.parse_args(argv)
    if args.large_block_chars < 1:
        parser.error("The threshold must be positive")
    audit = audit_paths(args.paths, large_block_chars=args.large_block_chars)
    print(json.dumps(to_sarif(audit) if args.format == "sarif" else audit, indent=2))
    if not audit["ok"]:
        return 2
    return 1 if audit["counts"]["files_with_issues"] else 0
