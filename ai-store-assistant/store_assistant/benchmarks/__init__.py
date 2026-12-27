"""Benchmark package (lazy exports to keep `python -m ...benchmark` clean)."""

from __future__ import annotations

_EXPORTS = {
    "run_benchmark",
    "run_evidence_benchmark",
    "run_full_benchmark",
    "run_queue_benchmark",
    "run_stability_benchmark",
}


def __getattr__(name: str):
    if name in _EXPORTS:
        from store_assistant.benchmarks import benchmark

        return getattr(benchmark, name)
    raise AttributeError(name)


__all__ = sorted(_EXPORTS)
