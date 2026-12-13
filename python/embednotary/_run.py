"""
python facing run
IDs, lifecycle, and export around a native run
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from embednotary import _core
from embednotary._calibration import load_calibration
from embednotary._probe import DEFAULT_SAMPLES, probe_native
from embednotary._record import EventRow, Evidence, is_identifier, write_record
from embednotary._uncertainty import (
    Drift,
    Latency,
    ReadCost,
    Resolution,
    Uncertainty,
    default_drift,
)


class Run:
    """
    One recording session on one clock.

    Use as a context manager. Leaving the block closes the native run.
    """

    def __init__(
        self,
        native: _core.Run | _core.testing.FakeRun,
        *,
        run_id: str | None = None,
        clock_id: str | None = None,
        resolution: Resolution | None = None,
        read_cost: ReadCost | None = None,
    ) -> None:
        self._native = native
        self._run_id = _checked_id(run_id, "run_id") if run_id else f"run-{uuid.uuid4()}"
        self._clock_id = _checked_id(clock_id, "clock_id") if clock_id else f"clock-{uuid.uuid4()}"

        # all timing uses the monotonic clock
        self._started_utc = datetime.now(UTC).isoformat(timespec="seconds")

        # None: unknown
        self._resolution = resolution
        self._read_cost = read_cost
        self._drift = default_drift(native.backend)
        self._latency: dict[str, Latency] = {}

    @classmethod
    def create(
        cls,
        capacity: int = 128,
        *,
        run_id: str | None = None,
        clock_id: str | None = None,
        probe_samples: int = DEFAULT_SAMPLES,
    ) -> Run:
        """
        Start a run on the desktop clock.
        """
        probed = probe_native(_core.Run, probe_samples)
        return cls(
            _core.Run(capacity),
            run_id=run_id,
            clock_id=clock_id,
            resolution=probed.resolution,
            read_cost=probed.read_cost,
        )

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def clock_id(self) -> str:
        return self._clock_id

    @property
    def started_utc(self) -> str:
        return self._started_utc

    @property
    def backend(self) -> str:
        return self._native.backend

    @property
    def period(self) -> tuple[int, int]:
        return self._native.period

    @property
    def capacity(self) -> int:
        return self._native.capacity

    @property
    def finished(self) -> bool:
        return self._native.finished

    @property
    def closed(self) -> bool:
        return self._native.closed

    @property
    def uncertainty(self) -> Uncertainty:
        return Uncertainty(self._resolution, self._read_cost, self._drift, dict(self._latency))

    def declare_latency(self, source: str, *, min_ns: int = 0, max_ns: int, note: str = "") -> None:
        """
        events from source are marked between min_ns and max_ns after they happen
        """
        if not is_identifier(source):
            raise ValueError(f"invalid source label {source!r}")
        if source in self._latency:
            raise ValueError(f"latency for {source!r} is already declared")
        self._latency[source] = Latency(min_ns, max_ns, "declared", note)

    def declare_drift(
        self,
        *,
        ppb: int | None = None,
        note: str = "",
        calibration: str | os.PathLike[str] | None = None,
    ) -> None:
        """
        replaces backend default clock error
        """
        if calibration is not None:
            if ppb is not None or note:
                raise ValueError("a calibration replaces ppb and note: give one or the other")
            self._drift = load_calibration(calibration, backend=self.backend)
        elif ppb is not None:
            self._drift = Drift(ppb, "declared", note)
        else:
            raise ValueError("give ppb or calibration")

    def now_ns(self) -> int:
        return self._native.now_ns()

    def mark(self, source: str, event: str) -> int:
        return self._native.mark(source, event)

    def finish(self) -> None:
        self._native.finish()

    def snapshot(self) -> tuple[list[EventRow], int]:
        events, dropped = self._native.snapshot()
        return [EventRow(*e) for e in events], dropped

    def export(
        self,
        directory: str | os.PathLike[str],
        *,
        scenario_complete: bool,
        evidence: Evidence,
        context: Mapping[str, Any] | None = None,
    ) -> Path:
        """
        writes events.csv and run.json into a new directory
        """
        events, dropped = self.snapshot()
        return write_record(
            directory,
            run_id=self._run_id,
            clock_id=self._clock_id,
            clock_backend=self.backend,
            tick_period=self.period,
            events=events,
            dropped=dropped,
            scenario_complete=scenario_complete,
            evidence=evidence,
            started_utc=self._started_utc,
            context=context,
            uncertainty=self.uncertainty,
        )

    def close(self) -> None:
        self._native.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def __repr__(self) -> str:
        state = "closed" if self.closed else ("finished" if self.finished else "open")
        return f"<embednotary.Run {self.run_id} {state}>"


def _checked_id(value: str, name: str) -> str:
    if not is_identifier(value):
        raise ValueError(
            f"{name} must be 1-63 characters from [A-Za-z0-9_.-], starting with a letter or a digit"
        )

    return value
