"""
fake llm generated test case, take this with a grain of salt
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from embednotary._record import InvalidRecordError, load_run
from embednotary.analysis import (
    InvalidMeasurementError,
    Measurement,
    interval,
    verdict,
)
from embednotary.testing import FakeRun

MS = 1_000_000
SOURCE = "bench_sim"
SCRIPT = [(100, "remote_link_lost"), (140, "traction_inhibited"), (345, "brake_applied")]
BRAKE_LIMIT_MS = 500


def run_demo(out_dir: Path) -> tuple[Measurement, Measurement]:
    """Returns (link lost -> traction inhibit, link lost -> brake application)."""
    with FakeRun.create(capacity=8, run_id="demo-001", clock_id="demo-clock-001") as run:
        run.declare_latency(SOURCE, max_ns=0, note="simulated bench")
        for t_ms, event in SCRIPT:
            run.set_ticks(t_ms * MS)
            run.mark(SOURCE, event)
        run.finish()
        run.export(out_dir, scenario_complete=True, context={"scenario": "remote_link_loss"})

    record = load_run(out_dir)
    trigger = (SOURCE, "remote_link_lost")
    traction = interval(record, trigger, (SOURCE, "traction_inhibited"))
    brake = interval(record, trigger, (SOURCE, "brake_applied"))
    return traction, brake


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "out_dir", nargs="?", type=Path, help="new directory for the record (default: a temp dir)"
    )
    args = parser.parse_args(argv)
    out_dir = args.out_dir or Path(tempfile.mkdtemp(prefix="embednotary-demo-")) / "demo-001"

    try:
        traction, brake = run_demo(out_dir)
    except (InvalidRecordError, InvalidMeasurementError) as exc:
        print(f"INVALID MEASUREMENT: {exc}", file=sys.stderr)
        return 1

    brake_verdict = verdict(brake, max_ms=BRAKE_LIMIT_MS, min_evidence="simulated")
    print(f"{'record:':<32}{out_dir}")
    print(f"{'link lost -> traction inhibit:':<32}{traction}")
    print(f"{'link lost -> brake applied:':<32}{brake}")
    print(f"{f'brake within {BRAKE_LIMIT_MS} ms:':<32}{brake_verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
