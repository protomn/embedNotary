"""
test interval() and verdict()
"""

import json

import pytest

from embednotary import (
    EventRow,
    InvalidMeasurementError,
    Measurement,
    Outcome,
    interval,
    interval_ns,
    load_run,
    verdict,
)
from embednotary.testing import FakeRun

MS = 1_000_000
PASS, FAIL, INCONCLUSIVE = Outcome.PASS, Outcome.FAIL, Outcome.INCONCLUSIVE
LINK_LOST = ("bench_sim", "remote_link_lost")
BRAKE = ("brake_rig", "brake_applied")


def measured(low_ms, high_ms, *, evidence="software_observed", schema_version=2):
    """a measurement with bounds in ms (None: unbounded)"""
    low = None if low_ms is None else round(low_ms * MS)
    high = None if high_ms is None else round(high_ms * MS)
    return Measurement(
        run_id="r1",
        evidence=evidence,
        schema_version=schema_version,
        start=EventRow(0, 1, *LINK_LOST),
        end=EventRow(1, 2, *BRAKE),
        nominal_ns=low if low is not None else (high or 0),
        low_ns=low,
        high_ns=high,
        terms=(),
    )


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (240, 250, PASS),
        (240, 500, PASS),  # touching the limit meets "within"
        (None, 250, PASS),
        (501, 510, FAIL),
        (501, None, FAIL),
        (499.7 - 1.0, 499.7 + 1.0, INCONCLUSIVE),  # the design doc's example
        (500, 510, INCONCLUSIVE),
        (240, None, INCONCLUSIVE),  # undeclared start latency
        (None, None, INCONCLUSIVE),
    ],
)
def test_upper_limit(low, high, expected):
    assert verdict(measured(low, high), max_ms=500, min_evidence="simulated").outcome == expected


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (100, 120, PASS),
        (50, 120, PASS),  # touching the limit meets "not sooner than"
        (100, None, PASS),
        (10, 49, FAIL),
        (None, 49, FAIL),
        (40, 60, INCONCLUSIVE),
        (10, 50, INCONCLUSIVE),
        (None, 60, INCONCLUSIVE),
    ],
)
def test_lower_limit(low, high, expected):
    assert verdict(measured(low, high), min_ms=50, min_evidence="simulated").outcome == expected


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (100, 200, PASS),
        (10, 40, FAIL),  # below the window
        (40, 600, INCONCLUSIVE),  # straddles both edges
        (501, None, FAIL),  # a FAIL on one side outranks INCONCLUSIVE on the other
        (None, 40, FAIL),
        (100, 600, INCONCLUSIVE),
    ],
)
def test_window(low, high, expected):
    v = verdict(measured(low, high), min_ms=50, max_ms=500, min_evidence="simulated")
    assert v.outcome == expected
    assert len(v.reasons) == 2


def test_reasons_name_the_bound_and_the_limit():
    v = verdict(measured(240, 245.028795), max_ms=500, min_evidence="simulated")
    assert v.reasons == ("high bound 245.028795 ms <= limit 500.000000 ms",)
    assert str(v) == "PASS: high bound 245.028795 ms <= limit 500.000000 ms"
    v = verdict(measured(498.7, 500.7), max_ms=500, min_evidence="simulated")
    assert v.reasons == ("bounds [498.700000 ms, 500.700000 ms] straddle limit 500.000000 ms",)


@pytest.mark.parametrize("bounds", [(240, 250), (501, 510)])
def test_weak_evidence_is_never_a_pass_or_a_fail(bounds):
    v = verdict(
        measured(*bounds, evidence="simulated"), max_ms=500, min_evidence="software_observed"
    )
    assert v.outcome == INCONCLUSIVE
    assert "evidence 'simulated' is weaker than the required 'software_observed'" in v.reasons


def test_stronger_evidence_than_required_is_fine():
    m = measured(240, 250, evidence="physically_measured")
    assert verdict(m, max_ms=500, min_evidence="software_observed").outcome == PASS


def test_version_1_records_are_inconclusive():
    v = verdict(measured(240, 250, schema_version=1), max_ms=500, min_evidence="simulated")
    assert v.outcome == INCONCLUSIVE
    assert "schema version 1 record has no uncertainty information" in v.reasons


def test_ms_and_ns_limits_agree():
    m = measured(499.999999, 500)
    assert verdict(m, max_ms=500, min_evidence="simulated").max_ns == 500 * MS
    assert verdict(m, max_ns=500 * MS, min_evidence="simulated").outcome == PASS
    assert verdict(m, max_ns=500 * MS - 1, min_evidence="simulated").outcome == INCONCLUSIVE


@pytest.mark.parametrize(
    "limits",
    [
        {},
        {"max_ms": 500, "max_ns": 500 * MS},
        {"min_ms": 600, "max_ms": 500},
        {"max_ms": 0.5},
        {"max_ms": True},
        {"max_ns": -1},
    ],
)
def test_invalid_limits_are_rejected(limits):
    with pytest.raises(ValueError):
        verdict(measured(240, 250), min_evidence="simulated", **limits)


def test_unknown_evidence_kind_is_rejected():
    with pytest.raises(ValueError, match="min_evidence"):
        verdict(measured(240, 250), max_ms=500, min_evidence="vibes")


def record_from(tmp_path, *, declare=None, scenario_complete=True):
    with FakeRun.create(8, run_id="r1", clock_id="c1") as run:
        if declare:
            declare(run)
        for t_ms, key in [(100, LINK_LOST), (345, BRAKE)]:
            run.set_ticks(t_ms * MS)
            run.mark(*key)
        run.finish()
        return run.export(tmp_path / "rec", scenario_complete=scenario_complete)


def test_interval_uses_each_events_own_latency(tmp_path):
    def declare(run):
        run.declare_latency("bench_sim", min_ns=1_000, max_ns=2_000)
        run.declare_latency("brake_rig", min_ns=0, max_ns=15_000)

    m = interval(load_run(record_from(tmp_path, declare=declare)), LINK_LOST, BRAKE)
    assert m.nominal_ns == 245 * MS
    # start seen 1..2 us late lengthens the interval; end seen 0..15 us late shortens it
    assert (m.low_ns, m.high_ns) == (245 * MS - 2 - 15_000 + 1_000, 245 * MS + 2 + 2_000)


def test_undeclared_latency_leaves_a_side_open(tmp_path):
    m = interval(load_run(record_from(tmp_path)), LINK_LOST, BRAKE)
    assert (m.low_ns, m.high_ns) == (None, None)
    v = verdict(m, max_ms=500, min_evidence="simulated")
    assert v.outcome == INCONCLUSIVE
    assert v.reasons == ("high bound is unbounded, limit 500.000000 ms",)


def test_interval_agrees_with_interval_ns(tmp_path):
    record = load_run(record_from(tmp_path))
    assert interval(record, LINK_LOST, BRAKE).nominal_ns == interval_ns(record, LINK_LOST, BRAKE)


def test_interval_refuses_what_interval_ns_refuses(tmp_path):
    record = load_run(record_from(tmp_path, scenario_complete=False))
    with pytest.raises(InvalidMeasurementError, match="not a complete capture"):
        interval(record, LINK_LOST, BRAKE)


def test_version_1_record_end_to_end(tmp_path):
    out = record_from(tmp_path, declare=lambda run: run.declare_latency("bench_sim", max_ns=0))
    path = out / "run.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["schema_version"] = 1
    del meta["uncertainty"]
    path.write_text(json.dumps(meta), encoding="utf-8")

    m = interval(load_run(out), LINK_LOST, BRAKE)
    assert (m.low_ns, m.high_ns) == (None, None)
    assert verdict(m, max_ms=500, min_evidence="simulated").outcome == INCONCLUSIVE


def test_explain_lists_every_term_with_its_basis(tmp_path):
    out = record_from(tmp_path, declare=lambda run: run.declare_latency("bench_sim", max_ns=5))
    text = interval(load_run(out), LINK_LOST, BRAKE).explain()
    # collapse the column padding
    lines = [" ".join(line.split()) for line in text.splitlines()]
    assert lines == [
        "245.000000 ms, worst case [unbounded, 245.000007 ms]",
        "quantisation -2 ns +2 ns derived step 1 ns",
        "drift +0 ns +0 ns exact 0 ppb simulated time",
        "read cost +0 ns +0 ns exact",
        "start latency +0 ns +5 ns declared",
        "end latency unbounded +0 ns unknown not declared",
    ]
