"""
error terms and uncertainty bounds
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from embednotary._uncertainty import (
    Drift,
    Latency,
    ReadCost,
    Resolution,
    ceil_div,
    default_drift,
    interval_bounds,
    nominal_ns,
)

NS = (1, 1_000_000_000)
MHZ_24 = (1, 24_000_000)
MS = 1_000_000


def bounds(start, end, **overrides):
    terms = {
        "resolution": Resolution.from_period(NS),
        "read_cost": ReadCost(0, "exact"),
        "drift": Drift(0, "exact"),
        "start_latency": Latency(0, 0, "declared"),
        "end_latency": Latency(0, 0, "declared"),
    }
    terms.update(overrides)
    return interval_bounds(start, end, **terms)


@pytest.mark.parametrize(("a", "b", "expected"), [(10, 5, 2), (11, 5, 3), (0, 7, 0), (-11, 5, -2)])
def test_ceil_div(a, b, expected):
    assert ceil_div(a, b) == expected


@pytest.mark.parametrize(
    ("period", "expected"),
    [(NS, 1), (MHZ_24, 42), ((1, 10_000_000), 100), ((3, 2), 1_500_000_000)],
)
def test_nominal_period_rounds_up_to_whole_ns(period, expected):
    assert nominal_ns(period) == expected


def test_quantisation_is_one_step_plus_the_floor():
    assert Resolution.from_period(NS).quantisation_ns == 2
    assert Resolution.from_period(MHZ_24).quantisation_ns == 43


def test_observed_resolution_trusts_the_counter_not_the_nominal_period():
    # An Apple Silicon steady_clock claims 1 ns but steps every 41.67 ns.
    observed = Resolution.observed(NS, smallest_step_ns=41, samples=10_000)
    assert observed.value_ns == 42
    assert observed.basis == "observed_min_step"
    assert observed.quantisation_ns == 43


def test_observed_resolution_is_never_finer_than_nominal():
    assert Resolution.observed((1, 10_000_000), smallest_step_ns=3, samples=10).value_ns == 100


def test_drift_uses_the_slow_clock_divisor():
    # 10 s at 600 ppm: a clock running slow by exactly p shows 9_994_000_000 ns.
    drift = Drift(600_000, "declared")
    shown = 9_994_000_000
    true = Fraction(shown) / (1 - Fraction(600_000, 10**9))
    assert shown + drift.widening_ns(shown) >= true
    # the naive span * p / 1e9 form falls short here
    assert shown + ceil_div(shown * 600_000, 10**9) < true


def test_default_drifts():
    assert default_drift("fake") == Drift(0, "exact", "simulated time")
    for platform in ["darwin", "win32"]:
        steady = default_drift("std::chrono::steady_clock", platform)
        assert (steady.bound_ppb, steady.basis) == (600_000, "backend_default")
    # CLOCK_MONOTONIC: the time daemon can re-rate it, so no default holds
    assert default_drift("std::chrono::steady_clock", "linux") is None
    assert default_drift("some_new_backend", "darwin") is None


@pytest.mark.parametrize(
    "make",
    [
        lambda: Resolution(0, "derived"),
        lambda: Resolution(5, "declared"),
        lambda: ReadCost(-1, "observed_max"),
        lambda: ReadCost(10, "observed_max", median_ns=20, p99_ns=5),
        lambda: Drift(10**9, "declared"),
        lambda: Drift(True, "declared"),
        lambda: Drift(5, "observed_max"),
        lambda: Latency(10, 5, "declared"),
        lambda: Latency(-1, 5, "declared"),
        lambda: Latency(0, 5.0, "declared"),
        lambda: nominal_ns((0, 1)),
    ],
)
def test_invalid_terms_are_rejected(make):
    with pytest.raises(ValueError):
        make()


def test_exact_terms_leave_only_quantisation():
    b = bounds(100 * MS, 345 * MS)
    assert b.nominal_ns == 245 * MS
    assert (b.low_ns, b.high_ns) == (245 * MS - 2, 245 * MS + 2)


def test_design_doc_example():
    b = bounds(
        100 * MS,
        345 * MS,
        resolution=Resolution.observed(NS, 41, 10_000),
        read_cost=ReadCost(1501, "observed_max", 10_000, 125, 292),
        drift=Drift(50_000, "measured"),
        start_latency=Latency(0, 15_000, "declared"),
        end_latency=Latency(0, 15_000, "declared"),
    )
    assert (b.low_ns, b.high_ns) == (244_971_205, 245_028_795)


def test_minimum_latencies_shift_the_bounds():
    # start seen 5..7 us late, end seen 1..2 us late
    b = bounds(
        0,
        MS,
        start_latency=Latency(5_000, 7_000, "declared"),
        end_latency=Latency(1_000, 2_000, "declared"),
    )
    assert b.low_ns == MS - 2 - 2_000 + 5_000
    assert b.high_ns == MS + 2 - 1_000 + 7_000


def test_undeclared_start_latency_leaves_the_high_side_open():
    b = bounds(0, MS, start_latency=None)
    assert b.high_ns is None
    assert b.low_ns == MS - 2  # causality: latency is never negative


def test_undeclared_end_latency_leaves_the_low_side_open():
    b = bounds(0, MS, end_latency=None)
    assert b.low_ns is None
    assert b.high_ns == MS + 2


@pytest.mark.parametrize("unknown", ["resolution", "read_cost", "drift"])
def test_unknown_clock_terms_open_both_sides(unknown):
    b = bounds(0, MS, **{unknown: None})
    assert b.low_ns is None
    assert b.high_ns is None


def test_every_term_is_reported_with_its_basis():
    b = bounds(0, MS, end_latency=None)
    assert [t.name for t in b.terms] == [
        "quantisation",
        "drift",
        "read cost",
        "start latency",
        "end latency",
    ]
    assert b.terms[0].basis == "derived"
    assert b.terms[-1].basis is None
