"""
start-up clock probe: clock's real step and cost of a mark
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from itertools import pairwise
from typing import NamedTuple, Protocol

from embednotary._uncertainty import ReadCost, Resolution, _check_int, ceil_div

DEFAULT_SAMPLES = 10_000
_LABEL = "probe"


class ProbeClock(Protocol):
    @property
    def period(self) -> tuple[int, int]: ...

    def now_ns(self) -> int: ...

    def mark(self, source: str, event: str) -> int: ...

    def close(self) -> None: ...


class Probe(NamedTuple):
    resolution: Resolution | None
    read_cost: ReadCost | None


def resolution_from_readings(period: tuple[int, int], readings: Sequence[int]) -> Resolution | None:
    """
    smallest non-zero step between consecutive readings, or None
    """

    steps = [b - a for a, b in pairwise(readings)]
    if any(step < 0 for step in steps):
        raise ValueError("clock went backwards during the probe")

    moved = [step for step in steps if step > 0]
    if not moved:
        return None

    return Resolution.observed(period, min(moved), len(readings))


def read_cost_from_pairs(pairs: Sequence[tuple[int, int]], resolution: Resolution) -> ReadCost:
    """
    pairs: (now_ns() reading, timestamp of the mark() that followed it)

    gap also covers the return from now_ns(), this is an overestimation
    """
    gaps = sorted(marked - read for read, marked in pairs)
    if not gaps:
        raise ValueError("read cost needs at least one sample")
    if gaps[0] < 0:
        raise ValueError("clock went backwards during the probe")

    n = len(gaps)
    return ReadCost(
        max_ns=gaps[-1] + resolution.quantisation_ns,
        basis="observed_max",
        samples=n,
        median_ns=gaps[(n - 1) // 2],
        p99_ns=gaps[ceil_div(99 * n, 100) - 1],
    )


def probe(clock: ProbeClock, samples: int) -> Probe:
    """
    clock that can take samples mark
    """
    now, mark = clock.now_ns, clock.mark
    readings = [now() for _ in range(samples)]
    resolution = resolution_from_readings(clock.period, readings)
    if resolution is None:
        return Probe(None, None)

    pairs = []
    for _ in range(samples):
        read = now()
        pairs.append((read, mark(_LABEL, _LABEL)))

    return Probe(resolution, read_cost_from_pairs(pairs, resolution))


def probe_native(make: Callable[[int], ProbeClock], samples: int) -> Probe:
    """
    probe throwaway run
    """
    _check_int(samples, "probe samples")
    if samples == 0:
        return Probe(None, None)

    clock = make(samples)
    try:
        return probe(clock, samples)
    finally:
        clock.close()
