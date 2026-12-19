# Observability and CI Drift Auditing

ReleaseLens includes standalone, zero-dependency utilities for production telemetry and automated release-to-release documentation drift checks. Both modules are additive and do not alter existing ingestion, retrieval, or review-trail data.

## Telemetry Registry (`releaselens.telemetry`)

`TelemetryRegistry` provides thread-safe counters, gauges, and latency histograms with Prometheus text exposition export.

```python
from releaselens.telemetry import registry

registry.inc("queries_total", labels={"mode": "hybrid", "release": "2.1"})
registry.set_gauge("review_queue_depth", 3)

with registry.track_latency("retrieval_latency_ms"):
    pass

metrics_text = registry.export_prometheus()
```

### Recommended Metrics

| Metric | Type | Purpose |
| --- | --- | --- |
| `releaselens_queries_total` | Counter | Track request volume by ranking mode and exact release |
| `releaselens_review_queue_depth` | Gauge | Monitor saved answers awaiting human review after source updates |
| `releaselens_retrieval_latency_ms` | Histogram | Measure end-to-end scoped retrieval latency against SLO budgets |

## CI Release-Drift Audit (`releaselens.cli_audit`)

Use the drift audit CLI in CI pipelines to separate formatting-only edits from semantic section changes between two release snapshots:

```bash
python -m releaselens.cli_audit docs_v1.md docs_v2.md --max-drift-ratio 0.25
```

- Exits `0` when drift is within threshold (or only formatting changed).
- Exits `2` when `--fail-on-semantic` is set and semantic changes are found, or when `drift_ratio` exceeds `--max-drift-ratio`.
- Emits a structured JSON report suitable for CI artifacts and automated PR comments.
