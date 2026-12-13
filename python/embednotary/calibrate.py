"""
measure steady clock's rate error against NTP server

    python -m embednotary.calibrate --server pool.ntp.org --duration 15m --out cal.json
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import timedelta
from pathlib import Path

from embednotary._calibration import (
    DEFAULT_ALLOWANCE_PPB,
    DEFAULT_POLL_S,
    CalibrationError,
    calibrate,
    write_calibration,
)
from embednotary._uncertainty import default_drift

_DURATION = re.compile(r"([0-9]+)([smh]?)")


def _seconds(text: str) -> int:
    match = _DURATION.fullmatch(text)
    if match is None:
        raise argparse.ArgumentTypeError(f"not a duration: {text!r} (try 900, 15m or 1h)")

    return int(match[1]) * {"": 1, "s": 1, "m": 60, "h": 3600}[match[2]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m embednotary.calibrate",
        description="Measure the steady clock's rate error against an NTP server",
    )

    parser.add_argument("--server", required=True, help="NTP server, e.g. pool.ntp.org")
    parser.add_argument("--duration", type=_seconds, default=900, help="e.g. 15m (default)")
    parser.add_argument("--interval", type=_seconds, default=DEFAULT_POLL_S, help="min 15 s")
    parser.add_argument(
        "--allowance-ppb",
        type=int,
        default=DEFAULT_ALLOWANCE_PPB,
        help="how far the server's own clock may run from true time (default 1000)",
    )
    parser.add_argument("--valid-for", type=_seconds, default=24 * 3600, help="default 24h")
    parser.add_argument("--out", type=Path, required=True, help="calibration file to write")
    args = parser.parse_args(argv)

    try:
        cal = calibrate(
            args.server,
            duration_s=args.duration,
            interval_s=args.interval,
            allowance_ppb=args.allowance_ppb,
            valid_for=timedelta(seconds=args.valid_for),
            progress=print,
        )
    except (CalibrationError, ValueError, OSError) as exc:
        print(f"calibration failed: {exc}", file=sys.stderr)
        return 1

    write_calibration(cal, args.out)
    default = default_drift(cal.backend, cal.platform)
    if default is not None and cal.bound_ppb >= default.bound_ppb:
        print(
            f"warning: looser than the {default.bound_ppb / 1000:g} ppm default; "
            "calibrate for longer or against a closer server",
            file=sys.stderr,
        )
    low, high = cal.rate_error_low_ppb / 1000, cal.rate_error_high_ppb / 1000
    print(f"rate error between {low:+.3f} and {high:+.3f} ppm against {cal.address}")
    print(f"drift bound {cal.bound_ppb / 1000:.3f} ppm, with {cal.allowance_ppb} ppb allowance")
    print(f"wrote {args.out}, valid until {cal.expires_utc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
