"""Thread-safe observability and Prometheus-compatible metrics for ReleaseLens."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator

DEFAULT_LATENCY_BUCKETS_MS: tuple[float, ...] = (
    5.0,
    10.0,
    25.0,
    50.0,
    100.0,
    250.0,
    500.0,
    1000.0,
    2500.0,
)


@dataclass
class HistogramSummary:
    """Point-in-time snapshot of a latency histogram."""

    count: int
    total_ms: float
    buckets: dict[float, int]
    min_ms: float | None = None
    max_ms: float | None = None

    @property
    def mean_ms(self) -> float:
        return self.total_ms / self.count if self.count else 0.0


@dataclass
class TelemetryRegistry:
    """In-memory, thread-safe metrics registry with Prometheus text export."""

    latency_buckets: tuple[float, ...] = DEFAULT_LATENCY_BUCKETS_MS
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _counters: dict[tuple[str, tuple[tuple[str, str], ...]], int] = field(
        default_factory=lambda: defaultdict(int), init=False, repr=False
    )
    _gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = field(
        default_factory=dict, init=False, repr=False
    )
    _hist_counts: dict[str, int] = field(
        default_factory=lambda: defaultdict(int), init=False, repr=False
    )
    _hist_sums: dict[str, float] = field(
        default_factory=lambda: defaultdict(float), init=False, repr=False
    )
    _hist_buckets: dict[str, dict[float, int]] = field(
        default_factory=dict, init=False, repr=False
    )
    _hist_min: dict[str, float] = field(default_factory=dict, init=False, repr=False)
    _hist_max: dict[str, float] = field(default_factory=dict, init=False, repr=False)

    def inc(self, name: str, amount: int = 1, labels: dict[str, str] | None = None) -> None:
        key = (name, _normalize_labels(labels))
        with self._lock:
            self._counters[key] += amount

    def set_gauge(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        key = (name, _normalize_labels(labels))
        with self._lock:
            self._gauges[key] = float(value)

    def observe_ms(self, name: str, duration_ms: float) -> None:
        with self._lock:
            self._hist_counts[name] += 1
            self._hist_sums[name] += duration_ms
            if name not in self._hist_buckets:
                self._hist_buckets[name] = {b: 0 for b in self.latency_buckets}
            for bound in self.latency_buckets:
                if duration_ms <= bound:
                    self._hist_buckets[name][bound] += 1
            prev_min = self._hist_min.get(name)
            prev_max = self._hist_max.get(name)
            self._hist_min[name] = duration_ms if prev_min is None else min(prev_min, duration_ms)
            self._hist_max[name] = duration_ms if prev_max is None else max(prev_max, duration_ms)

    @contextmanager
    def track_latency(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            self.observe_ms(name, elapsed_ms)

    def counter_value(self, name: str, labels: dict[str, str] | None = None) -> int:
        key = (name, _normalize_labels(labels))
        with self._lock:
            return self._counters.get(key, 0)

    def gauge_value(self, name: str, labels: dict[str, str] | None = None) -> float | None:
        key = (name, _normalize_labels(labels))
        with self._lock:
            return self._gauges.get(key)

    def histogram_summary(self, name: str) -> HistogramSummary:
        with self._lock:
            return HistogramSummary(
                count=self._hist_counts.get(name, 0),
                total_ms=self._hist_sums.get(name, 0.0),
                buckets=dict(self._hist_buckets.get(name, {b: 0 for b in self.latency_buckets})),
                min_ms=self._hist_min.get(name),
                max_ms=self._hist_max.get(name),
            )

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._hist_counts.clear()
            self._hist_sums.clear()
            self._hist_buckets.clear()
            self._hist_min.clear()
            self._hist_max.clear()

    def export_prometheus(self) -> str:
        """Render all recorded metrics in Prometheus text exposition format."""
        lines: list[str] = []
        with self._lock:
            for (name, labels), value in sorted(self._counters.items()):
                lines.append(f"releaselens_{name}{_format_labels(labels)} {value}")
            for (name, labels), value in sorted(self._gauges.items()):
                lines.append(f"releaselens_{name}{_format_labels(labels)} {value}")
            for name in sorted(self._hist_counts):
                buckets = self._hist_buckets.get(name, {})
                for bound in self.latency_buckets:
                    count = buckets.get(bound, 0)
                    lines.append(f'releaselens_{name}_bucket{{le="{bound}"}} {count}')
                total_count = self._hist_counts[name]
                lines.append(f'releaselens_{name}_bucket{{le="+Inf"}} {total_count}')
                lines.append(f"releaselens_{name}_sum {self._hist_sums[name]:.4f}")
                lines.append(f"releaselens_{name}_count {total_count}")
        return "\n".join(lines) + ("\n" if lines else "")


def _normalize_labels(labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
    if not labels:
        return ()
    return tuple(sorted((str(k), str(v)) for k, v in labels.items()))


def _format_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    pairs = ",".join(f'{k}="{_escape_label(v)}"' for k, v in labels)
    return f"{{{pairs}}}"


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


registry = TelemetryRegistry()
