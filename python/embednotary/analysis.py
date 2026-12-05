"""
interval measurements
"""

from __future__ import annotations

from embednotary._record import EventRow, RunRecord


class InvalidMeasurementError(ValueError):
    """
    Record does not support this measurement.
    """


def interval_ns(
    record: RunRecord,
    start: tuple[str, str],
    end: tuple[str, str],
    *,
    start_seq: int | None = None,
    end_seq: int | None = None,
) -> int:
    """
    Elapsed nanoseconds from the start event to the end event.

    start and end: (source, event) pairs
    """
    if not record.capture_complete:
        raise InvalidMeasurementError(
            f"Run {record.run_id} is not a complete capture "
            f"(dropped={record.dropped}); exclude it from pass/fail evidence"
        )

    first = _select(record, start, start_seq, "start")
    second = _select(record, end, end_seq, "end")
    elapsed = second.t_ns - first.t_ns

    if elapsed < 0:
        raise InvalidMeasurementError(
            f"negative interval: {end} (seq {second.seq}) precedes {start} (seq {first.seq})"
        )

    return elapsed


def format_ms(ns: int) -> str:
    """
    decimal millisecond format
    """
    sign = "-" if ns < 0 else ""
    whole, frac = divmod(abs(ns), 1_000_000)
    return f"{sign}{whole}.{frac:06d} ms"


def _select(record: RunRecord, key: tuple[str, str], seq: int | None, role: str) -> EventRow:
    matches = [e for e in record.events if (e.source, e.event) == key]

    if seq is not None:
        matches = [e for e in matches if e.seq == seq]
    if not matches:
        where = f" with seq {seq}" if seq is not None else ""
        raise InvalidMeasurementError(f"{role} event {key}{where} not found")
    if len(matches) > 1:
        seqs = ", ".join(str(e.seq) for e in matches)
        raise InvalidMeasurementError(
            f"{role} event {key} is ambiguous (seq {seqs}); select one with {role}_seq"
        )

    return matches[0]
