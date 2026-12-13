"""
worst case timing bounds in int nanoseconds

each error term tells how far the true interval can sit below and
above the recorded one, and its basis.
None -> no bound could be established
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, get_args

Basis = Literal[
    "derived",
    "exact",
    "declared",
    "observed_max",
    "observed_min_step",
    "measured",
    "backend_default",
]

BASES: frozenset[str] = frozenset(get_args(Basis))

PPB = 1_000_000_000
NS_PER_S = 1_000_000_000


def ceil_div(numerator: int, denominator: int) -> int:
    """
    int ceiling for numerator / denominator, denominator > 0
    """
    return -(-numerator // denominator)


def _check_int(value: object, name: str, *, minimum: int = 0) -> int:
    # bool is a subclass of int, not to be accepted as a number
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value}")
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}, got {value}")
    return value


def _check_optional_int(value: object, name: str, *, minimum: int = 0) -> int | None:
    return None if value is None else _check_int(value, name, minimum=minimum)


def _check_text(value: object, name: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string, got {value!r}")


def _check_basis(basis: object, allowed: frozenset[str], name: str) -> None:
    if not isinstance(basis, str) or basis not in allowed:
        raise ValueError(f"{name} basis must be one of {sorted(allowed)}, got {basis!r}")


@dataclass(frozen=True)
class Resolution:
    """
    clock's real step
    rounded up to whole nanoseconds
    """

    value_ns: int
    basis: Basis
    samples: int | None = None

    def __post_init__(self) -> None:
        _check_int(self.value_ns, "resolution", minimum=1)
        _check_basis(self.basis, frozenset({"derived", "observed_min_step"}), "resolution")
        _check_optional_int(self.samples, "resolution samples", minimum=1)

    @classmethod
    def from_period(cls, period: tuple[int, int]) -> Resolution:
        """
        nominal tick period
        """
        return cls(nominal_ns(period), "derived")

    @classmethod
    def observed(cls, period: tuple[int, int], smallest_step_ns: int, samples: int) -> Resolution:
        """
        smallest non-zero step between consecutive readings
        not finer than nominal period
        """
        step = _check_int(smallest_step_ns, "smallest step", minimum=1)
        value = max(nominal_ns(period), step + 1)
        return cls(value, "observed_min_step", _check_int(samples, "samples", minimum=1))

    @property
    def quantisation_ns(self) -> int:
        """
        a read lies between [t, t + q]
        """
        return self.value_ns + 1


@dataclass(frozen=True)
class ReadCost:
    """
    time from the mark() call to counter read
    """

    max_ns: int
    basis: Basis
    samples: int | None = None
    median_ns: int | None = None
    p99_ns: int | None = None

    def __post_init__(self) -> None:
        _check_int(self.max_ns, "read cost max")
        _check_basis(self.basis, frozenset({"exact", "observed_max"}), "read cost")
        _check_optional_int(self.samples, "read cost samples", minimum=1)

        median = _check_optional_int(self.median_ns, "read cost median")
        p99 = _check_optional_int(self.p99_ns, "read cost p99")

        if (median is None) != (p99 is None):
            raise ValueError("read cost median and p99 must be given together")
        if median is not None and p99 is not None and not median <= p99 <= self.max_ns:
            raise ValueError("read cost must satisfy median <= p99 <= max")


_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class CalibrationRef:
    """
    calibration file and what it was measured against
    """

    reference: str
    calibrated_utc: str
    duration_s: int
    sha256: str

    def __post_init__(self) -> None:
        _check_text(self.reference, "calibration reference")
        _check_text(self.calibrated_utc, "calibration time")
        _check_int(self.duration_s, "calibration duration", minimum=1)
        _check_text(self.sha256, "calibration sha256")

        if _SHA256.fullmatch(self.sha256) is None:
            raise ValueError(
                f"calibration sha256 must be 64 lower case hex digits, got {self.sha256!r}"
            )


@dataclass(frozen=True)
class Drift:
    """
    clock's rate error is at most bound ppb parts per billion
    """

    bound_ppb: int
    basis: Basis
    note: str = ""
    calibration: CalibrationRef | None = None

    def __post_init__(self) -> None:
        _check_int(self.bound_ppb, "drift bound")
        if self.bound_ppb >= PPB:
            raise ValueError(f"drift bound must be below {PPB}, got {self.bound_ppb}")

        _check_basis(
            self.basis, frozenset({"exact", "declared", "measured", "backend_default"}), "drift"
        )
        _check_text(self.note, "drift note")

    def widening_ns(self, span_ns: int) -> int:
        """
        how far a drift can move a clock span of span_ns
        """
        return ceil_div(abs(span_ns) * self.bound_ppb, PPB - self.bound_ppb)


@dataclass(frozen=True)
class Latency:
    """
    physical event
    """

    min_ns: int
    max_ns: int
    basis: Basis
    note: str = ""

    def __post_init__(self) -> None:
        _check_int(self.min_ns, "latency min")
        _check_int(self.max_ns, "latency max")

        if self.min_ns > self.max_ns:
            raise ValueError(f"Latency min {self.min_ns} exceeds max {self.max_ns}")
        _check_basis(self.basis, frozenset({"exact", "declared", "observed_max"}), "latency")

        _check_text(self.note, "latency note")


STEADY_BACKEND = "std::chrono::steady_clock"

# std::chrono::steady_clock reads a counter that nothing on
# macOS (mach_absolute_time or CLOCK_MONOTONIC_RAW) or
# Windows (QueryPerformanceCounter). Elsewhere, it is
# CLOCK_MONOTONIC, whose rate is changed by the time daemon
# at will, so no default bound holds there
_UNADJUSTED_STEADY = frozenset({"darwin", "win32"})


def default_drift(backend: str, platform: str = sys.platform) -> Drift | None:
    """
    drift bound a run gets when it doesn't declare one
    """
    if backend == "fake":
        return Drift(0, "exact", "simulated time")
    if backend == STEADY_BACKEND and platform in _UNADJUSTED_STEADY:
        return Drift(600_000, "backend_default", "unadjusted counter, oscillator allowance")
    return None


def nominal_ns(period: tuple[int, int]) -> int:
    """
    tick period in seconds (num, den), rounded up to whole nanoseconds
    """
    num, den = period
    _check_int(num, "period numerator", minimum=1)
    _check_int(den, "period denominator", minimum=1)
    return ceil_div(num * NS_PER_S, den)


@dataclass(frozen=True)
class Term:
    """
    One contribution to the interval's bounds
    True interval lies at least below_ns under, at most above_ns over
    """

    name: str
    below_ns: int | None
    above_ns: int | None
    basis: str | None
    note: str = ""


@dataclass(frozen=True)
class Bounds:
    nominal_ns: int
    low_ns: int | None
    high_ns: int | None
    terms: tuple[Term, ...]


def interval_bounds(
    start_ns: int,
    end_ns: int,
    *,
    resolution: Resolution | None,
    read_cost: ReadCost | None,
    drift: Drift | None,
    start_latency: Latency | None,
    end_latency: Latency | None,
) -> Bounds:
    """
    worst case bounds on the true time between two physical events from their
    recorded timestamps on one clock.
    """
    nominal = end_ns - start_ns
    terms: list[Term] = []

    if resolution is None:
        terms.append(Term("quantisation", None, None, None, "clock resolution unknown"))
    else:
        q = resolution.quantisation_ns
        terms.append(Term("quantisation", q, q, resolution.basis, f"step {resolution.value_ns} ns"))

    if drift is None or resolution is None:
        terms.append(Term("drift", None, None, None, "drift unknown"))
    else:
        q = resolution.quantisation_ns
        d = drift.widening_ns(max(abs(nominal - q), abs(nominal + q)))
        note = f"{drift.bound_ppb} ppb {drift.note}".strip()
        terms.append(Term("drift", d, d, drift.basis, note))

    if read_cost is None:
        terms.append(Term("read cost", None, None, None, "read cost unknown"))
    else:
        c = read_cost.max_ns
        terms.append(Term("read cost", c, c, read_cost.basis))

    if start_latency is None:
        terms.append(Term("start latency", 0, None, None, "not declared"))
    else:
        terms.append(
            Term(
                "start latency",
                -start_latency.min_ns,
                start_latency.max_ns,
                start_latency.basis,
                start_latency.note,
            )
        )

    if end_latency is None:
        terms.append(Term("end latency", None, 0, None, "not declared"))
    else:
        terms.append(
            Term(
                "end latency",
                end_latency.max_ns,
                -end_latency.min_ns,
                end_latency.basis,
                end_latency.note,
            )
        )

    below = [t.below_ns for t in terms]
    above = [t.above_ns for t in terms]
    low = None if None in below else nominal - sum(b for b in below if b is not None)
    high = None if None in above else nominal + sum(a for a in above if a is not None)
    return Bounds(nominal, low, high, tuple(terms))


@dataclass(frozen=True)
class Uncertainty:
    """
    error terms from a run, stored in run.json
    """

    resolution: Resolution | None = None
    read_cost: ReadCost | None = None
    drift: Drift | None = None
    latency: Mapping[str, Latency] = field(default_factory=dict)
