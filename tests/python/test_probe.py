"""
Start-up clock probe
"""

import pytest

from embednotary import Run, _core
from embednotary._probe import (
    DEFAULT_SAMPLES,
    probe_native,
    read_cost_from_pairs,
    resolution_from_readings,
)
from embednotary._uncertainty import Resolution, nominal_ns

NS = (1, 1_000_000_000)


def test_resolution_is_the_smallest_step_plus_one():
    # an Apple Silicon steady_clock: 1 ns claimed, 41.67 ns real
    resolution = resolution_from_readings(NS, [0, 0, 41, 83, 83, 125])
    assert (resolution.value_ns, resolution.samples) == (42, 6)
    assert resolution.basis == "observed_min_step"


def test_reads_slower_than_a_tick_overestimate_the_step():
    resolution = resolution_from_readings((1, 10_000_000), [0, 300, 500, 900])
    assert resolution.value_ns == 201  # real step 100: conservative


def test_a_clock_that_never_moves_has_unknown_resolution():
    assert resolution_from_readings(NS, [7, 7, 7]) is None


def test_a_clock_going_backwards_is_rejected():
    with pytest.raises(ValueError, match="backwards"):
        resolution_from_readings(NS, [0, 50, 40])
    with pytest.raises(ValueError, match="backwards"):
        read_cost_from_pairs([(100, 90)], Resolution(42, "observed_min_step", 10))


def test_read_cost_statistics():
    pairs = [(1_000 * i, 1_000 * i + gap) for i, gap in enumerate(range(1, 101))]
    cost = read_cost_from_pairs(pairs, Resolution(42, "observed_min_step", 100))
    assert (cost.median_ns, cost.p99_ns, cost.samples) == (50, 99, 100)
    assert cost.max_ns == 100 + 43  # the largest gap plus one quantisation step
    assert cost.basis == "observed_max"


def test_probe_closes_its_throwaway_run():
    made = []

    def make(capacity):
        made.append(_core.Run(capacity))
        return made[-1]

    probe_native(make, 100)
    assert made[0].closed


def test_probe_of_a_stopped_clock_leaves_both_terms_unknown():
    probed = probe_native(_core.testing.FakeRun, 100)
    assert probed.resolution is None
    assert probed.read_cost is None


def test_zero_samples_skips_the_probe():
    def make(capacity):
        raise AssertionError("no throwaway run should be made")

    assert probe_native(make, 0) == (None, None)
    with pytest.raises(ValueError):
        probe_native(make, -1)


def test_real_clock_probe():
    with Run.create(4) as run:
        resolution, cost = run.uncertainty.resolution, run.uncertainty.read_cost
        assert resolution.value_ns >= nominal_ns(run.period)
        assert resolution.samples == DEFAULT_SAMPLES
        assert cost.samples == DEFAULT_SAMPLES
        assert 0 <= cost.median_ns <= cost.p99_ns <= cost.max_ns


def test_probe_can_be_skipped():
    with Run.create(4, probe_samples=0) as run:
        assert run.uncertainty.resolution is None
        assert run.uncertainty.read_cost is None
