"""
The bounds always contain the true interval.

Two physical events happen at known true times. Each is marked some latency later
and read some read cost after that, on a clock that runs fast or slow by a fixed
error rate and is floored to whole ticks. The true interval must lie in between
interval()'s [low, high]. If this fails, the bounds are wrong.
"""

import math
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from hypothesis import assume, example, given, settings
from hypothesis import strategies as st

from embednotary import Run, _core, interval, load_run
from embednotary._uncertainty import ReadCost, Resolution

NS_PER_S = 1_000_000_000
PPB = 1_000_000_000
PERIODS = [(1, NS_PER_S), (1, 24_000_000), (1, 10_000_000), (3, 7_000_000), (1, 32_768)]
START, END = ("start_src", "go"), ("end_src", "stop")


@dataclass(frozen=True)
class Latency:
    declared: bool
    min_ns: int
    max_ns: int
    actual_ns: int  # within [min_ns, max_ns] if declared, else any value >= 0


@dataclass(frozen=True)
class Scenario:
    period: tuple[int, int]
    drift_ppb: int
    rate_error: Fraction  # the clock shows (1 + rate_error) ns per true ns
    offset_ns: Fraction  # what the clock shows at true time 0
    start_ns: int  # true time of the start event
    true_interval_ns: Fraction
    start_latency: Latency
    end_latency: Latency
    read_cost_max_ns: int
    start_cost_ns: int
    end_cost_ns: int


@st.composite
def latencies(draw):
    declared = draw(st.booleans())
    low = draw(st.integers(0, 50_000))
    high = draw(st.integers(low, low + 50_000))
    actual = draw(st.integers(low, high) if declared else st.integers(0, 10**9))
    return Latency(declared, low, high, actual)


@st.composite
def scenarios(draw):
    p = draw(st.integers(0, 1_000_000))  # up to 1000 ppm
    cost = draw(st.integers(0, 5_000))
    return Scenario(
        period=draw(st.sampled_from(PERIODS)),
        drift_ppb=p,
        rate_error=Fraction(draw(st.integers(-p * 1000, p * 1000)), PPB * 1000),
        offset_ns=Fraction(draw(st.integers(0, 10**12))),
        start_ns=draw(st.integers(0, 10 * NS_PER_S)),
        true_interval_ns=Fraction(draw(st.integers(0, 10 * NS_PER_S))),
        start_latency=draw(latencies()),
        end_latency=draw(latencies()),
        read_cost_max_ns=cost,
        start_cost_ns=draw(st.integers(0, cost)),
        end_cost_ns=draw(st.integers(0, cost)),
    )


def pinned(*, longest, period, drift_ppb=600_000):
    """
    every term at the limit that pushes the true interval furthest from the recorded
    one: rate error exactly -p (longest) or +p (shortest), latencies and read costs
    at their limits, and each read exactly on, or a hair before, a tick edge chosen
    so that flooring the reading to whole ns loses nothing or the most it can
    """
    p = drift_ppb
    e = Fraction(-p if longest else p, PPB)
    tick = Fraction(period[0] * NS_PER_S, period[1])
    hair = Fraction(1, 10**6)
    start_latency, start_cost = (15_000, 1_500) if longest else (5_000, 0)
    end_latency, end_cost = (5_000, 0) if longest else (15_000, 1_500)

    def lost(j):
        """the fraction of a ns lost flooring tick j to whole ns"""
        return j * tick - math.floor(j * tick)

    def edge(clock, *, lossy):
        """a tick edge past clock; lossy: the tick just before it loses the most"""
        first = math.floor(clock / tick) + 10
        candidates = range(first, first + tick.denominator)
        if lossy:
            return max(candidates, key=lambda j: lost(j - 1)) * tick
        return next(j for j in candidates if lost(j) == 0) * tick

    # longest: the start read loses nothing to the floors and the end read the most
    start_ns = 1_000_000
    read_start = start_ns + start_latency + start_cost
    clock_start = read_start * (1 + e)
    start_edge = edge(clock_start, lossy=not longest)
    offset = start_edge - clock_start - (0 if longest else hair)
    clock_end = edge(offset + (read_start + 10 * NS_PER_S) * (1 + e), lossy=longest)
    clock_end -= hair if longest else 0
    read_end = (clock_end - offset) / (1 + e)

    return Scenario(
        period=period,
        drift_ppb=p,
        rate_error=e,
        offset_ns=offset,
        start_ns=start_ns,
        true_interval_ns=read_end - end_cost - end_latency - start_ns,
        start_latency=Latency(True, 5_000, 15_000, start_latency),
        end_latency=Latency(True, 5_000, 15_000, end_latency),
        read_cost_max_ns=1_500,
        start_cost_ns=start_cost,
        end_cost_ns=end_cost,
    )


def ticks_at(s, true_ns):
    """the counter the drifted clock shows at a true time, floored to whole ticks"""
    clock_ns = s.offset_ns + true_ns * (1 + s.rate_error)
    return math.floor(clock_ns / Fraction(s.period[0] * NS_PER_S, s.period[1]))


def measure(s):
    read_start = s.start_ns + s.start_latency.actual_ns + s.start_cost_ns
    read_end = s.start_ns + s.true_interval_ns + s.end_latency.actual_ns + s.end_cost_ns
    start_ticks, end_ticks = ticks_at(s, read_start), ticks_at(s, read_end)
    assume(start_ticks <= end_ticks)  # reads in the other order: interval() refuses it

    native = _core.testing.FakeRun(2, *s.period)
    run = Run(
        native,
        run_id="prop",
        clock_id="prop-clock",
        resolution=Resolution.from_period(s.period),
        read_cost=ReadCost(s.read_cost_max_ns, "observed_max"),
    )
    with run, tempfile.TemporaryDirectory() as tmp:
        run.declare_drift(ppb=s.drift_ppb)
        for (source, _), lat in [(START, s.start_latency), (END, s.end_latency)]:
            if lat.declared:
                run.declare_latency(source, min_ns=lat.min_ns, max_ns=lat.max_ns)
        native.set_ticks(start_ticks)
        run.mark(*START)
        native.set_ticks(end_ticks)
        run.mark(*END)
        run.finish()
        out = run.export(Path(tmp) / "rec", scenario_complete=True, evidence="simulated")
        return interval(load_run(out), START, END)


@settings(max_examples=300, deadline=None)
@given(scenarios())
@example(pinned(longest=True, period=(1, NS_PER_S)))
@example(pinned(longest=False, period=(1, NS_PER_S)))
@example(pinned(longest=True, period=(1, 24_000_000)))  # a tick is 41.666... ns
@example(pinned(longest=False, period=(1, 24_000_000)))
@example(pinned(longest=True, period=(1, 32_768)))  # a tick is 30517.578125 ns
@example(pinned(longest=False, period=(1, 32_768)))
# no drift: nothing else absorbs the sub-ns floor of a non-integer tick
@example(pinned(longest=True, period=(1, 24_000_000), drift_ppb=0))
@example(pinned(longest=False, period=(1, 24_000_000), drift_ppb=0))
@example(pinned(longest=True, period=(1, 32_768), drift_ppb=0))
@example(pinned(longest=False, period=(1, 32_768), drift_ppb=0))
def test_true_interval_is_always_inside_the_bounds(s):
    m = measure(s)
    if m.low_ns is not None:
        assert m.low_ns <= s.true_interval_ns
    if m.high_ns is not None:
        assert s.true_interval_ns <= m.high_ns
    # an undeclared latency opens exactly one side
    assert (m.high_ns is None) == (not s.start_latency.declared)
    assert (m.low_ns is None) == (not s.end_latency.declared)
