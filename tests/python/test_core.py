import pytest

from embednotary import _core
from embednotary._core import (
    BufferFullError,
    ClockError,
    EmbedNotaryError,
    InvalidStateError,
)

FakeRun = _core.testing.FakeRun
MS = 1_000_000


def test_exceptions_share_a_base():
    for exc in (InvalidStateError, BufferFullError, ClockError):
        assert issubclass(exc, EmbedNotaryError)


def test_steady_run_records_and_snapshots():
    run = _core.Run(16)
    assert run.backend == "std::chrono::steady_clock"
    num, den = run.period
    assert num > 0 and den > 0
    assert run.capacity == 16

    before = run.now_ns()
    stamp = run.mark("bench_sim", "remote_link_lost")
    assert isinstance(stamp, int)
    assert 0 <= before <= stamp <= run.now_ns()

    run.finish()
    events, dropped = run.snapshot()
    assert events == [(stamp, 1, "bench_sim", "remote_link_lost")]
    assert dropped == 0


def test_capacity_must_be_positive():
    with pytest.raises(ValueError):
        _core.Run(0)
    with pytest.raises(TypeError):
        _core.Run(-1)


def test_invalid_labels_raise_value_error():
    run = _core.Run(4)
    for source, event in [("bad label", "ev"), ("src", ""), ("_x", "ev"), ("src", "café")]:
        with pytest.raises(ValueError, match="labels must be"):
            run.mark(source, event)
    run.finish()
    assert run.snapshot() == ([], 0)


def test_buffer_full_raises_and_counts_drops():
    run = FakeRun(2)
    run.mark("src", "a")
    run.mark("src", "b")
    with pytest.raises(BufferFullError):
        run.mark("src", "c")
    run.finish()
    events, dropped = run.snapshot()
    assert [e[3] for e in events] == ["a", "b"]
    assert dropped == 1


def test_lifecycle_errors():
    run = FakeRun(2)
    with pytest.raises(InvalidStateError):
        run.snapshot()  # before finish
    run.finish()
    run.finish()  # idempotent
    assert run.finished
    with pytest.raises(InvalidStateError):
        run.mark("src", "late")
    assert run.snapshot() == ([], 0)  # a late mark is not a drop


def test_close_is_idempotent_and_blocks_further_calls():
    run = _core.Run(2)
    run.close()
    run.close()
    assert run.closed
    for call in (run.now_ns, run.finish, run.snapshot, lambda: run.mark("a", "b")):
        with pytest.raises(InvalidStateError, match="closed"):
            call()
    assert run.backend == "std::chrono::steady_clock"  # static info stays readable


def test_snapshot_survives_close():
    run = FakeRun(1)
    run.mark("src", "ev")
    run.finish()
    events, _ = run.snapshot()
    run.close()
    assert events == [(0, 1, "src", "ev")]


def test_fake_demo_timeline_is_exact():
    run = FakeRun(8)
    for t_ms, event in [
        (100, "remote_link_lost"),
        (140, "traction_inhibited"),
        (345, "brake_applied"),
    ]:
        run.set_ticks(t_ms * MS)
        assert run.mark("bench_sim", event) == t_ms * MS
    run.finish()
    events, dropped = run.snapshot()
    assert events == [
        (100 * MS, 1, "bench_sim", "remote_link_lost"),
        (140 * MS, 2, "bench_sim", "traction_inhibited"),
        (345 * MS, 3, "bench_sim", "brake_applied"),
    ]
    assert dropped == 0


def test_fake_24mhz_origin_and_conversion():
    run = FakeRun(1, period_num=1, period_den=24_000_000, start_ticks=5)
    assert run.now_ns() == 0
    run.advance(24_000_000)
    assert run.ticks == 24_000_005
    assert run.now_ns() == 1_000_000_000
    assert run.period == (1, 24_000_000)
    assert run.backend == "fake"


def test_timestamps_beyond_float_precision_stay_exact():
    big = 2**53 + 1  # not representable as a binary64 float
    run = FakeRun(1)
    run.set_ticks(big)
    assert run.mark("src", "ev") == big
    run.finish()
    assert run.snapshot()[0][0][0] == big


def test_clock_fault_raises_and_counts_as_drop():
    run = FakeRun(2, start_ticks=1_000)
    run.set_ticks(999)
    with pytest.raises(ClockError):
        run.now_ns()
    with pytest.raises(ClockError):
        run.mark("src", "ev")
    run.finish()
    assert run.snapshot() == ([], 1)
