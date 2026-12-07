"""
fake clock runs as tests
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from embednotary import _core
from embednotary._record import Evidence
from embednotary._run import Run
from embednotary._uncertainty import ReadCost, Resolution


class FakeRun(Run):
    """
    a Run whose clock moves only when the caller moves it

    no probe: step is the nominal period and a mark costs no simulated time
    """

    def __init__(
        self,
        native: _core.testing.FakeRun,
        *,
        run_id: str | None = None,
        clock_id: str | None = None,
    ) -> None:
        super().__init__(
            native,
            run_id=run_id,
            clock_id=clock_id,
            resolution=Resolution.from_period(native.period),
            read_cost=ReadCost(0, "exact"),
        )
        self._fake = native

    @classmethod
    def create(
        cls,
        capacity: int = 128,
        *,
        period: tuple[int, int] = (1, 1_000_000_000),
        start_ticks: int = 0,
        run_id: str | None = None,
        clock_id: str | None = None,
        probe_samples: int = 0,
    ) -> FakeRun:
        if probe_samples != 0:
            raise ValueError("a fake clock is not probed: probe_samples must be 0")

        native = _core.testing.FakeRun(capacity, period[0], period[1], start_ticks)
        return cls(native, run_id=run_id, clock_id=clock_id)

    def set_ticks(self, ticks: int) -> None:
        self._fake.set_ticks(ticks)

    def advance(self, delta: int) -> None:
        self._fake.advance(delta)

    @property
    def ticks(self) -> int:
        return self._fake.ticks

    def export(
        self,
        directory: str | os.PathLike[str],
        *,
        scenario_complete: bool,
        evidence: Evidence = "simulated",
        context: Mapping[str, Any] | None = None,
    ) -> Path:

        # synthetic timestamps are not filed as real measurements
        if evidence != "simulated":
            raise ValueError("a fake-clock run can only be exported as 'simulated' evidence")
        return super().export(
            directory, scenario_complete=scenario_complete, evidence=evidence, context=context
        )
