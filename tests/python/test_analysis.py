import pytest

from embednotary import InvalidMeasurementError, format_ms, interval_ns, load_run
from embednotary.demo import main, run_demo
from embednotary.testing import FakeRun

MS = 1_000_000
LINK_LOST = ("bench_sim", "remote_link_lost")
TRACTION = ("bench_sim", "traction_inhibited")
BRAKE = ("bench_sim", "brake_applied")


def record_from(tmp_path, script, *, scenario_complete=True, capacity=8):
    with FakeRun.create(capacity) as run:
        for t_ms, source, event in script:
            run.set_ticks(t_ms * MS)
            run.mark(source, event)
        run.finish()
        out = run.export(tmp_path / "rec", scenario_complete=scenario_complete)
    return load_run(out)


def test_demo_reproduces_40_and_245_ms(tmp_path):
    traction, brake = run_demo(tmp_path / "demo")
    assert (traction.nominal_ns, brake.nominal_ns) == (40 * MS, 245 * MS)
    # simulated time and zero declared latency leave only quantisation: +-2 ns
    assert (brake.low_ns, brake.high_ns) == (245 * MS - 2, 245 * MS + 2)


def test_demo_cli_prints_bounds_and_a_verdict(tmp_path, capsys):
    assert main([str(tmp_path / "demo")]) == 0
    out = capsys.readouterr().out
    assert "40.000000 ms, worst case [39.999998 ms, 40.000002 ms]" in out
    assert "245.000000 ms, worst case [244.999998 ms, 245.000002 ms]" in out
    assert "PASS: high bound 245.000002 ms <= limit 500.000000 ms" in out


def test_missing_event_is_invalid(tmp_path):
    record = record_from(tmp_path, [(100, *LINK_LOST), (345, *BRAKE)])
    with pytest.raises(InvalidMeasurementError, match="not found"):
        interval_ns(record, LINK_LOST, TRACTION)


def test_repeated_event_is_ambiguous_until_seq_is_given(tmp_path):
    record = record_from(tmp_path, [(100, *LINK_LOST), (200, *BRAKE), (300, *BRAKE)])
    with pytest.raises(InvalidMeasurementError, match="ambiguous"):
        interval_ns(record, LINK_LOST, BRAKE)
    assert interval_ns(record, LINK_LOST, BRAKE, end_seq=3) == 200 * MS


def test_negative_interval_is_invalid(tmp_path):
    record = record_from(tmp_path, [(100, *BRAKE), (200, *LINK_LOST)])
    with pytest.raises(InvalidMeasurementError, match="negative"):
        interval_ns(record, LINK_LOST, BRAKE)


def test_incomplete_capture_is_invalid(tmp_path):
    record = record_from(tmp_path, [(100, *LINK_LOST), (345, *BRAKE)], scenario_complete=False)
    with pytest.raises(InvalidMeasurementError, match="not a complete capture"):
        interval_ns(record, LINK_LOST, BRAKE)


def test_equal_timestamps_give_zero_interval(tmp_path):
    record = record_from(tmp_path, [(100, *LINK_LOST), (100, *BRAKE)])
    assert interval_ns(record, LINK_LOST, BRAKE) == 0


@pytest.mark.parametrize(
    ("ns", "text"),
    [
        (40 * MS, "40.000000 ms"),
        (499_700_000, "499.700000 ms"),
        (1, "0.000001 ms"),
        (2**53 + 1, "9007199254.740993 ms"),
    ],
)
def test_format_ms_is_exact(ns, text):
    assert format_ms(ns) == text
