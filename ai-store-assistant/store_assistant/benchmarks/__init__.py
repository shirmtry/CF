"""Benchmark package (lazy export to keep `python -m ...benchmark` clean)."""


def __getattr__(name: str):
    if name == "run_benchmark":
        from store_assistant.benchmarks.benchmark import run_benchmark

        return run_benchmark
    raise AttributeError(name)


__all__ = ["run_benchmark"]
