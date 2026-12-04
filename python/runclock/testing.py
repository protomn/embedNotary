"""
fake clock runs as tests
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from runclock import _core
from runclock._record import Evidence
from runclock._run import Run

class FakeRun(Run):
    """
    a Run whose clock moves only when the caller moves it
    """
    def __init__(self, native: _core.testing.FakeRun,
                 *,
                 run_id: str | None = None,
                 clock_id: str | None = None) -> None:
        super().__init__(native, run_id=run_id, clock_id=clock_id)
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
    ) -> FakeRun:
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
        return super().export(directory, scenario_complete=scenario_complete,
                              evidence=evidence, context=context)