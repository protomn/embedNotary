"""Drift calibration against NTP"""

import hashlib
import json
import math
import socket
import struct
import sys
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from embednotary import CalibrationError, InvalidRecordError, Run, load_run
from embednotary._calibration import (
    CALIBRATABLE_PLATFORMS,
    Estimate,
    Sample,
    _ntp_ns,
    bound_ppb,
    calibrate,
    check_calibratable,
    estimate_rate,
    load_calibration,
    query,
    write_calibration,
)
from embednotary.calibrate import _seconds, main

NS_PER_S = 1_000_000_000
PPB = 1_000_000_000
STEADY = "std::chrono::steady_clock"
NTP_BASE = 3_900_000_000 << 32  # a 2023 NTP timestamp
PACKET = struct.Struct("!BBbbII4sQQQQ")


def ntp(true_ns):
    """true time in ns as a 32.32 NTP timestamp, floored"""
    return NTP_BASE + math.floor(Fraction(true_ns) * 2**32 / NS_PER_S)


def tick_floor(local_ns, tick):
    """a reading of a counter with this tick, floored to whole ns"""
    return math.floor(math.floor(local_ns / tick) * tick)


class World:
    """
    true time; a local clock that runs at (1 + rate_error) with a 24 MHz tick and
    takes step_ns of true time per read; a server whose clock is true time
    """

    def __init__(self, rate_error=Fraction(0), step_ns=1_000_000):
        self.true_ns = Fraction(10**12)
        self.rate_error = Fraction(rate_error)
        self.tick = Fraction(125, 3)
        self.step_ns = step_ns

    def now_ns(self):
        reading = tick_floor(5 * NS_PER_S + self.true_ns * (1 + self.rate_error), self.tick)
        self.true_ns += self.step_ns
        return reading

    def sleep(self, seconds):
        self.true_ns += seconds * NS_PER_S


def reply(request, *, rx, stratum=2, leap=0, mode=4, version=4, precision=-20, refid=b"GPS\0"):
    origin = int.from_bytes(request[40:48], "big")
    first = leap << 6 | version << 3 | mode
    return PACKET.pack(first, stratum, 4, precision, 0, 0, refid, rx, origin, rx, rx + 1)


@pytest.fixture
def server():
    """a UDP server on localhost; set .handle(request) -> list of replies"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))

    class Server:
        port = sock.getsockname()[1]
        handle = None

    def serve():
        while True:
            try:
                request, peer = sock.recvfrom(512)
            except OSError:
                return
            for data in Server.handle(request):
                sock.sendto(data, peer)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield Server
    sock.close()
    thread.join(timeout=5)


@pytest.fixture
def client(server):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(("127.0.0.1", server.port))
        yield sock


def test_query_reads_the_servers_receive_time(server, client):
    world = World()
    server.handle = lambda request: [reply(request, rx=ntp(world.true_ns))]
    sample = query(client, world)
    assert sample.round_trip_ns > 0
    assert sample.precision_ns == math.ceil(NS_PER_S / 2**20)
    assert sample.stratum == 2


def test_query_ignores_a_reply_to_an_earlier_request(server, client):
    world = World()

    def handle(request):
        stale = bytearray(reply(request, rx=ntp(0)))
        stale[24:32] = bytes(8)  # origin that is not our nonce
        return [bytes(stale), reply(request, rx=ntp(world.true_ns))]

    server.handle = handle
    sample = query(client, world)
    assert sample.server_rx != ntp(0)


@pytest.mark.parametrize(
    "fields",
    [
        {"leap": 3},  # the server's clock is unsynchronised
        {"stratum": 16},
        {"mode": 3},
        {"precision": 0},
    ],
)
def test_unusable_replies_are_skipped(server, client, fields):
    server.handle = lambda request: [reply(request, rx=ntp(10**12), **fields)]
    assert query(client, World()) is None


def test_lost_reply_is_skipped(server, client):
    server.handle = lambda request: []
    assert query(client, World(), timeout_s=0.2) is None


def test_kiss_of_death_stops_the_calibration(server, client):
    server.handle = lambda request: [reply(request, rx=ntp(10**12), stratum=0, refid=b"RATE")]
    with pytest.raises(CalibrationError, match="RATE"):
        query(client, World())


def make_samples(rate_error, offsets_s, *, out_ns, back_ns, tick, precision_ns, server_err):
    """server events at true times offsets_s; each request takes out_ns, each reply back_ns"""
    samples = []
    for k, at_s in enumerate(offsets_s):
        true = Fraction(at_s * NS_PER_S)

        def local(t):
            return tick_floor(7 * NS_PER_S + t * (1 + rate_error), tick)

        samples.append(
            Sample(
                sent_ns=local(true - out_ns[k]),
                received_ns=local(true + back_ns[k]),
                server_rx=ntp(true + server_err[k]),
                precision_ns=precision_ns,
                stratum=2,
            )
        )
    return samples


@st.composite
def calibration_runs(draw):
    # the first and last queries are always far enough apart to bound the rate
    offsets = [0, draw(st.integers(60, 3600))]
    offsets += draw(st.lists(st.integers(0, offsets[1]), max_size=28))
    n = len(offsets)
    precision_ns = math.ceil(NS_PER_S / 2 ** draw(st.integers(10, 25)))
    delay = st.integers(0, 50_000_000)
    return {
        "rate_error": Fraction(draw(st.integers(-1_000_000_000, 1_000_000_000)), PPB * 1000),
        "offsets_s": sorted(offsets),
        "out_ns": draw(st.lists(delay, min_size=n, max_size=n)),
        "back_ns": draw(st.lists(delay, min_size=n, max_size=n)),
        "tick": draw(st.sampled_from([Fraction(1), Fraction(125, 3), Fraction(1953125, 64)])),
        "precision_ns": precision_ns,
        # the server reads its clock within its precision, less 1 ns for 32.32 rounding
        "server_err": draw(
            st.lists(st.integers(-(precision_ns - 1), precision_ns - 1), min_size=n, max_size=n)
        ),
    }


@settings(max_examples=300, deadline=None)
@given(calibration_runs())
@example(
    {
        "rate_error": Fraction(-1, 1000),
        "offsets_s": [0, 900],
        "out_ns": [0, 50_000_000],
        "back_ns": [50_000_000, 0],
        "tick": Fraction(125, 3),
        "precision_ns": 954,
        "server_err": [953, -953],
    }
)
def test_true_rate_is_always_inside_the_estimate(run):
    q = math.ceil(run["tick"]) + 1
    estimate = estimate_rate(make_samples(**run), q)
    assert estimate.low <= run["rate_error"] <= estimate.high


def test_estimate_is_tight_with_short_round_trips():
    rate = Fraction(-12_345, PPB)
    offsets = list(range(0, 901, 16))
    n = len(offsets)
    samples = make_samples(
        rate,
        offsets,
        out_ns=[2_500_000] * n,
        back_ns=[2_500_000] * n,
        tick=Fraction(125, 3),
        precision_ns=954,
        server_err=[0] * n,
    )
    estimate = estimate_rate(samples, 43)
    assert estimate.low <= rate <= estimate.high
    # two 5 ms round trips over about 15 minutes: 11 ppm wide
    assert estimate.high - estimate.low < Fraction(12, 10**6)


def test_a_clock_adjusted_mid_window_is_refused():
    offsets = list(range(0, 901, 16))
    n = len(offsets)
    samples = make_samples(
        Fraction(0),
        offsets,
        out_ns=[100_000] * n,
        back_ns=[100_000] * n,
        tick=Fraction(1),
        precision_ns=954,
        server_err=[0] * n,
    )
    # the server's clock steps 50 ms forward halfway through
    stepped = [
        Sample(s.sent_ns, s.received_ns, s.server_rx + (50_000_000 << 32) // NS_PER_S, 954, 2)
        if k > n // 2
        else s
        for k, s in enumerate(samples)
    ]
    with pytest.raises(CalibrationError, match="disagree"):
        estimate_rate(stepped, 2)


def test_samples_too_close_together_are_refused():
    with pytest.raises(CalibrationError, match="half the window"):
        estimate_rate([Sample(0, 10, NTP_BASE, 954, 2)], 2)


def test_bound_adds_the_server_allowance():
    estimate = Estimate(Fraction(-10, 10**6), Fraction(5, 10**6), 1)
    # 1 - (1 - 10 ppm)(1 - 1 ppm) = 10.99999 ppm
    assert bound_ppb(estimate, 1_000) == 11_000
    assert bound_ppb(estimate, 0) == 10_000


def test_ntp_timestamps_across_the_2036_rollover():
    assert _ntp_ns(2**64 - 2**32, 2**32) == 2 * NS_PER_S
    assert _ntp_ns(2**32, 2**64 - 2**32) == -2 * NS_PER_S


@pytest.mark.parametrize(
    ("text", "seconds"), [("900", 900), ("15m", 900), ("1h", 3600), ("30s", 30)]
)
def test_durations(text, seconds):
    assert _seconds(text) == seconds


def test_only_an_unadjusted_steady_clock_can_be_calibrated():
    check_calibratable(STEADY, "darwin")
    check_calibratable(STEADY, "win32")
    with pytest.raises(CalibrationError, match="CLOCK_MONOTONIC"):
        check_calibratable(STEADY, "linux")
    with pytest.raises(CalibrationError, match="only"):
        check_calibratable("fake", "darwin")


def run_calibration(server, rate_error=Fraction(-23_456, PPB), **kwargs):
    world = World(rate_error)
    server.handle = lambda request: [reply(request, rx=ntp(world.true_ns))]
    return calibrate(
        "127.0.0.1",
        port=server.port,
        duration_s=900,
        clock=world,
        quantisation_ns=43,
        sleep=world.sleep,
        **kwargs,
    )


def test_calibrate_end_to_end(server):
    cal = run_calibration(server)
    assert cal.rate_error_low_ppb <= -23_456 <= cal.rate_error_high_ppb
    assert cal.samples == 57
    assert 896 <= cal.duration_s <= 897
    assert cal.bound_ppb >= 23_456 + 1_000
    assert cal.address == "127.0.0.1"


def test_stored_limits_are_rounded_outward(server, monkeypatch):
    estimate = Estimate(Fraction(-3, 2 * PPB), Fraction(5, 2 * PPB), 1)  # -1.5 and +2.5 ppb
    monkeypatch.setattr("embednotary._calibration.estimate_rate", lambda samples, q: estimate)
    cal = run_calibration(server, allowance_ppb=0)
    assert (cal.rate_error_low_ppb, cal.rate_error_high_ppb, cal.bound_ppb) == (-2, 3, 3)


def test_polling_faster_than_rfc_4330_allows_is_refused(server):
    with pytest.raises(ValueError, match="at least 15"):
        run_calibration(server, interval_s=5)


@pytest.fixture
def cal_file(server, tmp_path):
    """a calibration made on macOS, so the file tests run the same on every platform"""
    cal = replace(run_calibration(server), platform="darwin")
    return cal, write_calibration(cal, tmp_path / "cal.json")


def load(path, **kwargs):
    return load_calibration(path, **{"backend": STEADY, "platform_name": "darwin", **kwargs})


def test_load_gives_a_measured_drift(cal_file):
    cal, path = cal_file
    drift = load(path)
    assert (drift.bound_ppb, drift.basis) == (cal.bound_ppb, "measured")
    assert drift.calibration.reference == "127.0.0.1 (127.0.0.1)"
    assert drift.calibration.duration_s == cal.duration_s
    assert drift.calibration.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def test_expired_calibration_is_refused(cal_file):
    _, path = cal_file
    with pytest.raises(CalibrationError, match="valid from"):
        load(path, now=datetime.now(UTC) + timedelta(hours=25))


def test_calibration_made_elsewhere_is_refused(cal_file):
    cal, path = cal_file
    with pytest.raises(CalibrationError, match="CLOCK_MONOTONIC"):
        load(path, platform_name="linux")
    with pytest.raises(CalibrationError, match="only"):
        load(path, backend="fake")
    write_calibration(replace(cal, platform="win32"), path)
    with pytest.raises(CalibrationError, match="on win32"):
        load(path)
    write_calibration(replace(cal, machine="0" * 16), path)
    with pytest.raises(CalibrationError, match="another machine"):
        load(path)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda meta: meta.pop("bound_ppb"),
        lambda meta: meta.update(extra=1),
        lambda meta: meta.update(bound_ppb=True),
        lambda meta: meta.update(bound_ppb=12.5),
        lambda meta: meta.update(bound_ppb=10**9),
        lambda meta: meta.update(bound_ppb=meta["bound_ppb"] - 1),  # edited by hand
        lambda meta: meta.update(version=2),
        lambda meta: meta.update(expires_utc="2026-12-12T00:00:00"),  # no UTC offset
        lambda meta: meta.update(server=None),
    ],
)
def test_malformed_calibration_is_refused(cal_file, mutate):
    _, path = cal_file
    meta = json.loads(path.read_text(encoding="utf-8"))
    mutate(meta)
    path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(CalibrationError, match="invalid calibration"):
        load(path)


def test_run_declares_a_calibrated_drift(server, tmp_path):
    path = write_calibration(run_calibration(server), tmp_path / "cal.json")
    with Run.create(2, probe_samples=0) as run:
        if sys.platform not in CALIBRATABLE_PLATFORMS:
            with pytest.raises(CalibrationError, match="CLOCK_MONOTONIC"):
                run.declare_drift(calibration=path)
            return
        run.declare_drift(calibration=path)
        run.mark("src", "a")
        run.finish()
        out = run.export(tmp_path / "rec", scenario_complete=True, evidence="software_observed")
        drift = run.uncertainty.drift
    assert drift.basis == "measured"
    assert load_run(out).uncertainty.drift == drift


@pytest.mark.parametrize(
    "kwargs",
    [{}, {"ppb": 5, "calibration": "cal.json"}, {"note": "x", "calibration": "cal.json"}],
)
def test_declare_drift_takes_ppb_or_a_calibration(kwargs):
    with Run.create(1, probe_samples=0) as run, pytest.raises(ValueError):
        run.declare_drift(**kwargs)


CALIBRATION_BLOCK = {
    "reference": "pool.ntp.org (192.0.2.1)",
    "calibrated_utc": "2026-12-11T00:00:00+00:00",
    "duration_s": 900,
    "sha256": "0" * 64,
}


@pytest.mark.parametrize(
    ("basis", "calibration", "loads"),
    [
        ("measured", CALIBRATION_BLOCK, True),
        ("measured", None, False),  # a measured drift must name its calibration
        ("declared", CALIBRATION_BLOCK, False),  # and only a measured one may
        ("measured", {**CALIBRATION_BLOCK, "sha256": "not-a-hash"}, False),
        ("measured", {**CALIBRATION_BLOCK, "duration_s": 0}, False),
    ],
)
def test_record_drift_names_its_calibration(tmp_path, basis, calibration, loads):
    with Run.create(1, run_id="r1", clock_id="c1", probe_samples=0) as run:
        run.finish()
        out = run.export(tmp_path / "rec", scenario_complete=True, evidence="software_observed")
    drift = {"bound": 11_000, "basis": basis, "note": ""}
    if calibration is not None:
        drift["calibration"] = calibration
    path = out / "run.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["uncertainty"]["drift_ppb"] = drift
    path.write_text(json.dumps(meta), encoding="utf-8")
    if loads:
        assert load_run(out).uncertainty.drift.calibration.duration_s == 900
    else:
        with pytest.raises(InvalidRecordError, match="uncertainty"):
            load_run(out)


def test_cli_refuses_fast_polling(tmp_path, capsys):
    assert main(["--server", "127.0.0.1", "--interval", "5", "--out", str(tmp_path / "c")]) == 1
    assert "at least 15" in capsys.readouterr().err
