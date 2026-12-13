"""
measure steady clock's rate error against an NTP server

SNTP client queries one server address every 16 s. Each
query keeps the local clock's reading just before the
request is sent and just after the reply arrives.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import secrets
import socket
import struct
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Protocol

from embednotary import _core
from embednotary._probe import probe_native
from embednotary._record import _exact_keys
from embednotary._uncertainty import (
    NS_PER_S,
    PPB,
    STEADY_BACKEND,
    CalibrationRef,
    Drift,
    _check_int,
    ceil_div,
)

FORMAT = "embednotary-calibration"
FORMAT_VERSION = 1
NTP_PORT = 123
MIN_POLL_S = 15
DEFAULT_POLL_S = 16
DEFAULT_ALLOWANCE_PPB = 1_000
DEFAULT_VALID_FOR = timedelta(hours=24)

# platforms where steadt_clock is a counter, no re-rate after calibration
CALIBRATABLE_PLATFORMS = frozenset({"darwin", "win32"})

_PACKET = struct.Struct("!BBbbII4sQQQQ")
_REQUEST_HEADER = bytes([0x23]) + bytes(39)  # leap 0, version 4, mode 3 (client)
_MODE_SERVER = 4
_KISS_STOP = frozenset({b"DENY", b"RSTR", b"RATE"})


class CalibrationError(Exception):
    """
    clock could not be calibrated/calibration could not be used
    """


class LocalClock(Protocol):
    def now_ns(self) -> int: ...


@dataclass(frozen=True)
class Sample:
    sent_ns: int  # local clock, read just before the request was sent
    received_ns: int  # local clock, read just after the reply arrives
    server_rx: int  # T1, when the server received the request
    precision_ns: int  # server clock precision, rounded
    stratum: int

    @property
    def round_trip_ns(self) -> int:
        return self.received_ns - self.sent_ns


def query(sock: socket.socket, clock: LocalClock, *, timeout_s: float = 2.0) -> Sample | None:
    """
    one SNTP exchange on a connected UDP socket, None if the reply is lost/unstable
    """

    nonce = secrets.token_bytes(8)  # transmit time, echoed back as origin
    sock.settimeout(timeout_s)
    sent = clock.now_ns()
    sock.send(_REQUEST_HEADER + nonce)

    while True:
        try:
            data = sock.recv(512)
        except TimeoutError:
            return None

        received = clock.now_ns()
        if len(data) < _PACKET.size:
            continue

        first, stratum, _poll, precision, _delay, _disp, refid, _ref, origin, rx, tx = (
            _PACKET.unpack_from(data)
        )

        if origin.to_bytes(8, "big") != nonce:
            continue  # late reply

        leap, version, mode = first >> 6, (first >> 3) & 7, first & 7
        if stratum == 0 and refid in _KISS_STOP:
            code = refid.decode("ascii", "replace")
            raise CalibrationError(f"the server sent kiss-o'-death {code}: stop querying it")

        unsynchronised = leap == 3 or not 1 <= stratum <= 15
        if mode != _MODE_SERVER or version not in (3, 4) or unsynchronised:
            return None
        if rx == 0 or tx == 0 or precision >= 0:
            return None
        return Sample(sent, received, rx, ceil_div(NS_PER_S, 2**-precision), stratum)


@dataclass(frozen=True)
class Estimate:
    """
    local clock shows (1+e) ns per server ns, low <= e <= high
    """

    low: Fraction
    high: Fraction
    pairs: int


def estimate_rate(samples: Sequence[Sample], quantisation_ns: int) -> Estimate:
    """
    server reads T1 at a local clock value in [sent, received + q]
    q is the quantisation step
    reading after the reply can sit up to one q below the clock
    """

    ordered = sorted(samples, key=lambda s: _ntp_ns(samples[0].server_rx, s.server_rx))
    server = [_ntp_ns(ordered[0].server_rx, s.server_rx) for s in ordered]
    window = server[-1] - server[0] if server else 0

    low: Fraction | None = None
    high: Fraction | None = None
    pairs = 0
    for (i, a), (j, b) in combinations(enumerate(ordered), 2):
        gap = server[j] - server[i]
        slack = a.precision_ns + b.precision_ns
        if 2 * gap < window or gap <= slack:
            continue

        local_min = b.sent_ns - (a.received_ns + quantisation_ns)
        local_max = b.received_ns + quantisation_ns - a.sent_ns
        pair_low = Fraction(local_min) / (gap + slack) - 1
        pair_high = Fraction(local_max) / (gap - slack) - 1
        low = pair_low if low is None else max(low, pair_low)
        high = pair_high if high is None else min(high, pair_high)
        pairs += 1

    if low is None or high is None:
        raise CalibrationError("no two samples are at least half the window apart")
    if low > high:
        raise CalibrationError(
            "the samples disagree on the clock's rate: the server or the local clock "
            "was adjusted during calibration"
        )

    return Estimate(low, high, pairs)


def bound_ppb(estimate: Estimate, allowance_ppb: int) -> int:
    """
    local clock against true time, when the server clock is within
    allowance_ppb of true time over the window
    """

    a = Fraction(_check_int(allowance_ppb, "allowance"), PPB)
    corners = [(1 + e) * (1 + s) - 1 for e in (estimate.low, estimate.high) for s in (-a, a)]
    return math.ceil(max(abs(c) for c in corners) * PPB)


@dataclass(frozen=True)
class Calibration:
    backend: str
    platform: str
    machine: str
    server: str
    address: str
    stratum: int
    started_utc: str
    duration_s: int
    samples: int
    pairs: int
    rate_error_low_ppb: int
    rate_error_high_ppb: int
    allowance_ppb: int
    bound_ppb: int
    expires_utc: str


def check_calibratable(backend: str, platform_name: str = sys.platform) -> None:
    """
    check if the backend and platform are calibratable
    """
    if backend != STEADY_BACKEND:
        raise CalibrationError(f"only {STEADY_BACKEND} can be calibrated, not {backend}")
    if platform_name not in CALIBRATABLE_PLATFORMS:
        raise CalibrationError(
            f"on {platform_name}, {STEADY_BACKEND} is CLOCK_MONOTONIC, which the time daemon "
            "re-rates at will, calibration will not hold, declare drift instead"
        )


def calibrate(
    server: str,
    *,
    duration_s: int,
    interval_s: int = DEFAULT_POLL_S,
    allowance_ppb: int = DEFAULT_ALLOWANCE_PPB,
    valid_for: timedelta = DEFAULT_VALID_FOR,
    port: int = NTP_PORT,
    clock: LocalClock | None = None,
    quantisation_ns: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda _: None,
) -> Calibration:
    """
    query one address of server for duration_s and bound the steady_clock's rate error
    """
    _check_int(duration_s, "duration")
    _check_int(interval_s, "interval", minimum=MIN_POLL_S)

    if duration_s < 2 * interval_s:
        raise ValueError(f"duration must be at least two intervals ({2 * interval_s} s)")
    if clock is None:
        check_calibratable(STEADY_BACKEND)

    # a pool name resolves to different servers
    family, kind, proto, _, address = socket.getaddrinfo(server, port, type=socket.SOCK_DGRAM)[0]
    started = datetime.now(UTC)
    native = None

    try:
        if clock is None:
            native = _core.Run(1)
            clock = native
        if quantisation_ns is None:
            resolution = probe_native(_core.Run, 10_000).resolution
            if resolution is None:
                raise CalibrationError("the clock did not move during the probe")

            quantisation_ns = resolution.quantisation_ns

        samples: list[Sample] = []
        polls = duration_s // interval_s + 1
        with socket.socket(family, kind, proto) as sock:
            sock.connect(address)
            for n in range(polls):
                if n:
                    sleep(interval_s)
                sample = query(sock, clock)
                if sample is None:
                    progress(f"query {n + 1}/{polls}: no usable reply")
                    continue
                samples.append(sample)
                progress(f"query {n + 1}/{polls}: round trip {sample.round_trip_ns / 1e6:.1f} ms")
    finally:
        if native is not None:
            native.close()

    if len(samples) < 2:
        raise CalibrationError(f"only {len(samples)} usable replies from {server}")

    estimate = estimate_rate(samples, quantisation_ns)
    span = _ntp_ns(samples[0].server_rx, samples[-1].server_rx)

    low_ppb, high_ppb = math.floor(estimate.low * PPB), math.ceil(estimate.high * PPB)

    return Calibration(
        backend=STEADY_BACKEND,
        platform=sys.platform,
        machine=machine_id(),
        server=server,
        address=str(address[0]),
        stratum=max(s.stratum for s in samples),
        started_utc=started.isoformat(timespec="seconds"),
        duration_s=max(1, math.ceil(span / NS_PER_S)),
        samples=len(samples),
        pairs=estimate.pairs,
        rate_error_low_ppb=low_ppb,
        rate_error_high_ppb=high_ppb,
        allowance_ppb=allowance_ppb,
        bound_ppb=_bound_from_ppb(low_ppb, high_ppb, allowance_ppb),
        expires_utc=(started + valid_for).isoformat(timespec="seconds"),
    )


def write_calibration(calibration: Calibration, path: str | os.PathLike[str]) -> Path:
    out = Path(path)
    text = json.dumps(
        {"format": FORMAT, "version": FORMAT_VERSION, **asdict(calibration)}, indent=2
    )

    temporary = out.with_name(out.name + ".tmp")
    temporary.write_text(text + "\n", encoding="utf-8")
    os.replace(temporary, out)
    return out


def load_calibration(
    path: str | os.PathLike[str],
    *,
    backend: str,
    platform_name: str = sys.platform,
    now: datetime | None = None,
) -> Drift:
    """
    measured drift for a run on this machine and backend
    refuses calibration that has expired or made elsewhere
    """
    check_calibratable(backend, platform_name)
    raw = Path(path).read_bytes()

    try:
        names = list(Calibration.__dataclass_fields__)
        meta = _exact_keys(json.loads(raw), "calibration", "format", "version", *names)

        if (meta["format"], meta["version"]) != (FORMAT, FORMAT_VERSION):
            raise ValueError(f"not a version {FORMAT_VERSION} {FORMAT} file")

        cal = Calibration(**{name: meta[name] for name in names})
        for name in ("backend", "platform", "machine", "server", "address"):
            if not isinstance(getattr(cal, name), str):
                raise ValueError(f"{name} must be a string")

        for name in ("stratum", "duration_s", "samples", "pairs", "allowance_ppb", "bound_ppb"):
            _check_int(getattr(cal, name), name)

        _check_int(cal.rate_error_low_ppb, "rate_error_low_ppb", minimum=-PPB)
        _check_int(cal.rate_error_high_ppb, "rate_error_high_ppb", minimum=-PPB)
        low, high = cal.rate_error_low_ppb, cal.rate_error_high_ppb

        if not low <= high or cal.bound_ppb != _bound_from_ppb(low, high, cal.allowance_ppb):
            raise ValueError("bound_ppb does not follow from the rate error and allowance")
        if cal.bound_ppb >= PPB:
            raise ValueError(f"bound_ppb must be below {PPB}")

        calibrated = datetime.fromisoformat(cal.started_utc)
        expires = datetime.fromisoformat(cal.expires_utc)
        if calibrated.tzinfo is None or expires.tzinfo is None:
            raise ValueError("time must carry UTC offset")

    except (ValueError, TypeError) as err:
        raise CalibrationError(f"{path}: invalid calibration: {err}") from err

    if (cal.backend, cal.platform) != (backend, platform_name):
        raise CalibrationError(
            f"{path}: calibrated {cal.backend} on {cal.platform}, not {backend} on {platform_name}"
        )

    if cal.machine != machine_id():
        raise CalibrationError(f"{path}: calibrated on another machine")

    now = now or datetime.now(UTC)
    if not calibrated <= now <= expires:
        raise CalibrationError(f"{path}: valid from {cal.started_utc} until {cal.expires_utc}")

    return Drift(
        cal.bound_ppb,
        "measured",
        f"NTP calibration, {cal.allowance_ppb} ppb server allowance",
        CalibrationRef(
            reference=f"{cal.server} ({cal.address})",
            calibrated_utc=cal.started_utc,
            duration_s=cal.duration_s,
            sha256=hashlib.sha256(raw).hexdigest(),
        ),
    )


def _bound_from_ppb(low_ppb: int, high_ppb: int, allowance_ppb: int) -> int:
    return bound_ppb(Estimate(Fraction(low_ppb, PPB), Fraction(high_ppb, PPB), 0), allowance_ppb)


def machine_id() -> str:
    """
    pseudonym id for this machine
    """
    node = uuid.getnode()
    hardware = f"{node:012x}" if not node & (1 << 40) else ""
    return hashlib.sha256(f"{platform.node()}|{hardware}".encode()).hexdigest()[:16]


def _ntp_ns(base: int, stamp: int) -> Fraction:
    """
    nanoseconds from one 32.32 NTP timestamp to another
    """
    diff = (stamp - base) % 2**64
    if diff >= 2**63:
        diff -= 2**64

    return Fraction(diff * NS_PER_S, 2**32)
