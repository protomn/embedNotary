"""Deterministic fake-clock runs."""



class FakeRun:
    """A run whose clock the caller sets."""

    def __init__(self, capacity: int, period_num: int = 1, period_den: int = 1000000000, start_ticks: int = 0) -> None: ...

    def now_ns(self) -> int:
        """Elapsed int nanoseconds since this run's origin."""

    def mark(self, source: str, event: str) -> int:
        """Record an event and return its timestamp in nanoseconds."""

    def finish(self) -> None:
        """Close the recording to new marks. Safe to call twice."""

    def snapshot(self) -> tuple[list[tuple[int, int, str, str]], int]:
        """After finish(): ([(t_ns, seq, source, event), ...], dropped)."""

    def close(self) -> None:
        """Destroy the native run. Later calls raise InvalidStateError."""

    @property
    def finished(self) -> bool: ...

    @property
    def closed(self) -> bool: ...

    @property
    def capacity(self) -> int: ...

    @property
    def period(self) -> tuple[int, int]:
        """Nomimal {numerator, denominator} seconds per tick."""

    @property
    def backend(self) -> str: ...

    def set_ticks(self, ticks: int) -> None: ...

    def advance(self, delta: int) -> None: ...

    @property
    def ticks(self) -> int: ...
