"""CLI utility for auditing release-to-release documentation drift in CI pipelines."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

_WHITESPACE_RE = re.compile(r"\s+")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


@dataclass(frozen=True)
class SectionChange:
    """Represents a logical-section delta between two release snapshots."""

    heading: str
    change_type: str
    semantic_change: bool
    old_hash: str | None
    new_hash: str | None


@dataclass(frozen=True)
class DriftReport:
    """Summary report for release-to-release documentation drift."""

    base_label: str
    target_label: str
    total_sections: int
    semantic_changes: int
    formatting_only_changes: int
    added_sections: int
    removed_sections: int
    drift_ratio: float
    changes: list[SectionChange]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, sort_keys=True)


def normalize_semantic_text(text: str) -> str:
    """Collapse formatting whitespace so formatting-only edits hash identically."""
    return _WHITESPACE_RE.sub(" ", text).strip()


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def parse_markdown_sections(markdown_text: str) -> dict[str, str]:
    """Split a Markdown document into heading -> body logical sections."""
    sections: dict[str, list[str]] = {}
    current_heading = "_root"
    sections[current_heading] = []

    for line in markdown_text.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            current_heading = match.group(2).strip()
            sections.setdefault(current_heading, [])
        else:
            sections[current_heading].append(line)

    return {
        heading: "\n".join(lines).strip()
        for heading, lines in sections.items()
        if heading != "_root" or any(line.strip() for line in lines)
    }


def compare_snapshots(
    base_text: str,
    target_text: str,
    *,
    base_label: str = "base",
    target_label: str = "target",
) -> DriftReport:
    """Compare two Markdown snapshots and classify semantic vs formatting-only drift."""
    base_sections = parse_markdown_sections(base_text)
    target_sections = parse_markdown_sections(target_text)
    all_headings = sorted(set(base_sections) | set(target_sections))

    changes: list[SectionChange] = []
    semantic_count = 0
    formatting_count = 0
    added_count = 0
    removed_count = 0

    for heading in all_headings:
        old_body = base_sections.get(heading)
        new_body = target_sections.get(heading)

        if old_body is None and new_body is not None:
            added_count += 1
            semantic_count += 1
            changes.append(
                SectionChange(
                    heading=heading,
                    change_type="added",
                    semantic_change=True,
                    old_hash=None,
                    new_hash=content_hash(normalize_semantic_text(new_body)),
                )
            )
            continue

        if new_body is None and old_body is not None:
            removed_count += 1
            semantic_count += 1
            changes.append(
                SectionChange(
                    heading=heading,
                    change_type="removed",
                    semantic_change=True,
                    old_hash=content_hash(normalize_semantic_text(old_body)),
                    new_hash=None,
                )
            )
            continue

        assert old_body is not None and new_body is not None
        if old_body == new_body:
            continue

        old_norm = normalize_semantic_text(old_body)
        new_norm = normalize_semantic_text(new_body)
        is_semantic = old_norm != new_norm
        if is_semantic:
            semantic_count += 1
            change_type = "modified"
        else:
            formatting_count += 1
            change_type = "formatting_only"

        changes.append(
            SectionChange(
                heading=heading,
                change_type=change_type,
                semantic_change=is_semantic,
                old_hash=content_hash(old_norm),
                new_hash=content_hash(new_norm),
            )
        )

    total = len(all_headings)
    drift_ratio = round(semantic_count / total, 4) if total else 0.0
    return DriftReport(
        base_label=base_label,
        target_label=target_label,
        total_sections=total,
        semantic_changes=semantic_count,
        formatting_only_changes=formatting_count,
        added_sections=added_count,
        removed_sections=removed_count,
        drift_ratio=drift_ratio,
        changes=changes,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="releaselens-audit",
        description="Audit release-to-release Markdown documentation drift.",
    )
    parser.add_argument("base", type=Path, help="Path to the baseline release document")
    parser.add_argument("target", type=Path, help="Path to the target release document")
    parser.add_argument(
        "--fail-on-semantic",
        action="store_true",
        help="Exit with code 2 when any semantic section change is detected",
    )
    parser.add_argument(
        "--max-drift-ratio",
        type=float,
        default=None,
        help="Exit with code 2 when semantic drift_ratio exceeds this threshold",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    base_text = args.base.read_text(encoding="utf-8")
    target_text = args.target.read_text(encoding="utf-8")
    report = compare_snapshots(
        base_text,
        target_text,
        base_label=str(args.base),
        target_label=str(args.target),
    )
    print(report.to_json())

    if args.fail_on_semantic and report.semantic_changes > 0:
        return 2
    if args.max_drift_ratio is not None and report.drift_ratio > args.max_drift_ratio:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
