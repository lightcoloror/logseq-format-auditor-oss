"""Line-based checks for the structure of Logseq Markdown, without rendering content."""

from __future__ import annotations

import re
from typing import Any

PROPERTY_RE = re.compile(r"^[^\s:][^:\r\n]{0,80}::(?:\s|$).*")
BULLET_RE = re.compile(r"^([ \t]*)-(?:[ \t]+|$)(.*)$")
RAW_HEADING_RE = re.compile(r"^#{1,6}\s+")
RAW_LIST_RE = re.compile(r"^(?:[-*+]\s+|\d+\.\s+)")
DEFAULT_LARGE_BLOCK_CHARS = 2000


def is_property_line(text: str) -> bool:
    return bool(PROPERTY_RE.match(text.strip()))


def strip_bullet(line: str) -> tuple[str, str] | None:
    match = BULLET_RE.match(line)
    if not match:
        return None
    return match.group(1), match.group(2)


def is_continuation_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if not line[:1].isspace() and (RAW_HEADING_RE.match(stripped) or RAW_LIST_RE.match(stripped)):
        return False
    return strip_bullet(line) is None


def protected_line_numbers(lines: list[str]) -> set[int]:
    """Protect paired front matter and fences, including a fence in a bullet."""
    protected: set[int] = set()
    if lines and lines[0].strip() == "---":
        for end, line in enumerate(lines[1:], start=2):
            if line.strip() in {"---", "..."}:
                protected.update(range(1, end + 1))
                break
    fence = ""
    for index, line in enumerate(lines, start=1):
        if index in protected:
            continue
        stripped = line.strip()
        if fence:
            protected.add(index)
            if len(stripped) >= len(fence) and set(stripped) == {fence[0]}:
                fence = ""
            continue
        bullet = strip_bullet(line)
        candidate = bullet[1].lstrip() if bullet else stripped
        marker = re.match(r"(`{3,}|~{3,})", candidate)
        if marker:
            fence = marker.group()
            protected.add(index)
    return protected


def collect_multiline_blocks(
    lines: list[str], protected_lines: set[int] | None = None
) -> list[tuple[int, list[str]]]:
    blocks: list[tuple[int, list[str]]] = []
    current_start: int | None = None
    current_lines: list[str] = []

    for index, line in enumerate(lines, start=1):
        if protected_lines and index in protected_lines:
            continue
        bullet = strip_bullet(line)
        if bullet is not None:
            if current_start is not None:
                blocks.append((current_start, current_lines))
            current_start = index
            current_lines = [bullet[1]]
            continue
        if current_start is not None and not line.strip():
            current_lines.append("")
        elif current_start is not None and is_continuation_line(line):
            current_lines.append(line.strip())
        elif current_start is not None:
            blocks.append((current_start, current_lines))
            current_start = None
            current_lines = []

    if current_start is not None:
        blocks.append((current_start, current_lines))
    return blocks


def check_text(
    text: str, large_block_chars: int = DEFAULT_LARGE_BLOCK_CHARS
) -> list[dict[str, Any]]:
    if type(large_block_chars) is not int or large_block_chars <= 0:
        raise ValueError("Expected a positive threshold")
    issues: list[dict[str, Any]] = []
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    protected_lines = protected_line_numbers(lines)

    for line_no, line in enumerate(lines, start=1):
        if line_no in protected_lines:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        bullet = strip_bullet(line)
        has_leading_indent = line[:1] in (" ", "\t")
        if (
            bullet is None
            and not has_leading_indent
            and (RAW_HEADING_RE.match(stripped) or RAW_LIST_RE.match(stripped))
        ):
            issues.append(
                {
                    "kind": "raw_markdown_outside_block",
                    "line": line_no,
                    "message": "Raw Markdown heading/list line is not a Logseq block.",
                }
            )

    previous_property_line = 0
    previous_property_indent = -1
    property_run: list[int] = []
    for line_no, line in enumerate(lines, start=1):
        if line_no in protected_lines:
            continue
        bullet = strip_bullet(line)
        content = bullet[1].strip() if bullet is not None else line.strip()
        current_indent = len(line) - len(line.lstrip(" \t"))
        has_children_marker = False
        if bullet is not None and is_property_line(content):
            for next_index in range(line_no, len(lines)):
                if next_index + 1 in protected_lines or not lines[next_index].strip():
                    continue
                next_bullet = strip_bullet(lines[next_index])
                if next_bullet is None:
                    continue
                next_indent = len(lines[next_index]) - len(lines[next_index].lstrip(" \t"))
                has_children_marker = next_indent > current_indent
                break

        if bullet is not None and is_property_line(content) and has_children_marker:
            issues.append(
                {
                    "kind": "property_parent_with_children",
                    "line": line_no,
                    "message": "Property-looking block owns child blocks; review it as a structural title and do not merge it as a leaf property.",
                    "risk": "high",
                }
            )

        if bullet is not None and is_property_line(content) and not has_children_marker:
            if (
                previous_property_line
                and line_no == previous_property_line + 1
                and current_indent == previous_property_indent
            ):
                property_run.append(line_no)
            else:
                if len(property_run) >= 2:
                    issues.append(
                        {
                            "kind": "split_property_run",
                            "line": property_run[0],
                            "message": "Consecutive property lines are separate blocks; merge them into continuation property lines under the same parent block.",
                            "lines": property_run,
                        }
                    )
                property_run = [line_no]
            previous_property_line = line_no
            previous_property_indent = current_indent
        else:
            if len(property_run) >= 2:
                issues.append(
                    {
                        "kind": "split_property_run",
                        "line": property_run[0],
                        "message": "Consecutive property lines are separate blocks; merge them into continuation property lines under the same parent block.",
                        "lines": property_run,
                    }
                )
            property_run = []
            previous_property_line = 0
            previous_property_indent = -1
    if len(property_run) >= 2:
        issues.append(
            {
                "kind": "split_property_run",
                "line": property_run[0],
                "message": "Consecutive property lines are separate blocks; merge them into continuation property lines under the same parent block.",
                "lines": property_run,
            }
        )

    for start, block_lines in collect_multiline_blocks(lines, protected_lines):
        content = "\n".join(block_lines).strip()
        if "\n" not in content:
            continue
        content_lines = [line.strip() for line in content.splitlines() if line.strip()]
        if content_lines and all(is_property_line(line) for line in content_lines):
            continue
        if len(content) >= large_block_chars:
            issues.append(
                {
                    "kind": "large_multiline_block",
                    "line": start,
                    "message": "Multiline block is large enough to risk Logseq edit/search degradation.",
                    "chars": len(content),
                }
            )
        raw_structural = [
            line
            for line in content_lines[1:]
            if RAW_HEADING_RE.match(line) or RAW_LIST_RE.match(line)
        ]
        if raw_structural:
            issues.append(
                {
                    "kind": "raw_markdown_inside_block",
                    "line": start,
                    "message": "Block continuation contains raw heading/list Markdown; convert it into child blocks.",
                }
            )

    return sorted(issues, key=lambda item: (item["line"], item["kind"]))
