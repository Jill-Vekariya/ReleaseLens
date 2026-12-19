"""Unit tests for telemetry registry and release-drift audit CLI."""

from __future__ import annotations

import json
from pathlib import Path

from releaselens.cli_audit import compare_snapshots, main
from releaselens.telemetry import TelemetryRegistry


def test_telemetry_counters_gauges_and_histograms() -> None:
    reg = TelemetryRegistry(latency_buckets=(10.0, 50.0, 100.0))
    reg.inc("queries_total", labels={"mode": "hybrid", "release": "2.1"})
    reg.inc("queries_total", amount=2, labels={"release": "2.1", "mode": "hybrid"})
    reg.set_gauge("review_queue_depth", 4)
    reg.observe_ms("retrieval_latency_ms", 8.5)
    reg.observe_ms("retrieval_latency_ms", 42.0)

    assert reg.counter_value("queries_total", labels={"mode": "hybrid", "release": "2.1"}) == 3
    assert reg.gauge_value("review_queue_depth") == 4.0

    summary = reg.histogram_summary("retrieval_latency_ms")
    assert summary.count == 2
    assert summary.min_ms == 8.5
    assert summary.max_ms == 42.0
    assert summary.buckets[10.0] == 1
    assert summary.buckets[50.0] == 2

    exported = reg.export_prometheus()
    assert 'releaselens_queries_total{mode="hybrid",release="2.1"} 3' in exported
    assert "releaselens_review_queue_depth 4.0" in exported
    assert 'releaselens_retrieval_latency_ms_bucket{le="+Inf"} 2' in exported

    reg.reset()
    assert reg.export_prometheus() == ""


def test_telemetry_track_latency_context_manager() -> None:
    reg = TelemetryRegistry()
    with reg.track_latency("ask_ms"):
        _ = sum(range(100))

    summary = reg.histogram_summary("ask_ms")
    assert summary.count == 1
    assert summary.min_ms is not None and summary.min_ms >= 0.0


def test_compare_snapshots_separates_formatting_and_semantic_changes() -> None:
    base = "# Overview\nDefault timeout is 30s.\n\n## Limits\nMax batch size is 100.\n"
    target = (
        "# Overview\nDefault   timeout\nis 30s.\n\n"
        "## Limits\nMax batch size is 250.\n\n"
        "## New Section\nAdded in v2.\n"
    )
    report = compare_snapshots(base, target, base_label="v1", target_label="v2")

    assert report.total_sections == 3
    assert report.formatting_only_changes == 1
    assert report.semantic_changes == 2
    assert report.added_sections == 1
    assert report.removed_sections == 0
    assert report.drift_ratio == round(2 / 3, 4)


def test_cli_audit_exit_codes(tmp_path: Path, capsys: object) -> None:
    base_file = tmp_path / "v1.md"
    target_file = tmp_path / "v2.md"
    base_file.write_text("# Config\nTimeout is 30s.\n", encoding="utf-8")
    target_file.write_text("# Config\nTimeout is 60s.\n", encoding="utf-8")

    exit_ok = main([str(base_file), str(target_file)])
    assert exit_ok == 0

    exit_fail = main([str(base_file), str(target_file), "--fail-on-semantic"])
    assert exit_fail == 2

    captured = capsys.readouterr()  # type: ignore[attr-defined]
    payload = json.loads(captured.out.strip().splitlines()[0])
    assert payload["semantic_changes"] == 1
