"""Native run clock and event recorder."""

from embednotary._core import testing as testing


class EmbedNotaryError(Exception):
    pass

class InvalidStateError(EmbedNotaryError):
    pass

class BufferFullError(EmbedNotaryError):
    pass

class ClockError(EmbedNotaryError):
    pass

class Run:
    """A run on the desktop steady clock."""

    def __init__(self, capacity: int) -> None: ...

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
        """Nominal {numerator, denominator} seconds per tick."""

    @property
    def backend(self) -> str: ...
