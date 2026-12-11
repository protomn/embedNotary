"""
interval measurements and verdicts against a requirement
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import get_args

from embednotary._record import EventRow, Evidence, RunRecord
from embednotary._uncertainty import Term, _check_int, interval_bounds

NS_PER_MS = 1_000_000
EVIDENCE_ORDER: tuple[str, ...] = get_args(Evidence)  # weakest first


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
    first, second = _select_pair(record, start, end, start_seq, end_seq)
    return second.t_ns - first.t_ns


@dataclass(frozen=True)
class Measurement:
    """
    an interval with the worst case bounds on the true time between two physical events
    """

    run_id: str
    evidence: str
    schema_version: int
    start: EventRow
    end: EventRow
    nominal_ns: int
    low_ns: int | None
    high_ns: int | None
    terms: tuple[Term, ...]

    def __str__(self) -> str:
        low = "unbounded" if self.low_ns is None else format_ms(self.low_ns)
        high = "unbounded" if self.high_ns is None else format_ms(self.high_ns)
        return f"{format_ms(self.nominal_ns)}, worst case [{low}, {high}]"

    def explain(self) -> str:
        """
        how far it moves the high and low bounds and its basis
        """
        lines = [str(self)]
        for t in self.terms:
            low = "unbounded" if t.below_ns is None else f"{-t.below_ns:+d} ns"
            high = "unbounded" if t.above_ns is None else f"{t.above_ns:+d} ns"
            basis = t.basis or "unknown"
            lines.append(f"{t.name:<14}{low:>14}{high:>14}      {basis}     {t.note}".rstrip())
        return "\n".join(lines)


def interval(
    record: RunRecord,
    start: tuple[str, str],
    end: tuple[str, str],
    *,
    start_seq: int | None = None,
    end_seq: int | None = None,
) -> Measurement:
    """
    interval_ns() with worst case bounds from uncertainty
    """
    first, second = _select_pair(record, start, end, start_seq, end_seq)
    u = record.uncertainty
    bounds = interval_bounds(
        first.t_ns,
        second.t_ns,
        resolution=u.resolution,
        read_cost=u.read_cost,
        drift=u.drift,
        start_latency=u.latency.get(first.source),
        end_latency=u.latency.get(second.source),
    )

    return Measurement(
        run_id=record.run_id,
        evidence=record.evidence,
        schema_version=record.schema_version,
        start=first,
        end=second,
        nominal_ns=bounds.nominal_ns,
        low_ns=bounds.low_ns,
        high_ns=bounds.high_ns,
        terms=bounds.terms,
    )


class Outcome(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class Verdict:
    outcome: Outcome
    reasons: tuple[str, ...]
    measurement: Measurement
    min_ns: int | None
    max_ns: int | None

    def __str__(self) -> str:
        return f"{self.outcome}: " + "; ".join(self.reasons)


def verdict(
    m: Measurement,
    *,
    min_evidence: Evidence,
    max_ns: int | None = None,
    min_ns: int | None = None,
    max_ms: int | None = None,
    min_ms: int | None = None,
) -> Verdict:
    """
    PASS only if every possible true interval satisfies the limits. FAIL only
    if none does, else INCONCLUSIVE
    weak evidence or v1 record can only be inconclusive
    """
    upper = _limit_ns(max_ns, max_ms, "max")
    lower = _limit_ns(min_ns, min_ms, "min")

    if upper is None and lower is None:
        raise ValueError("give a limit: max_ns, min_ns, max_ms or min_ms")
    if upper is not None and lower is not None and lower > upper:
        raise ValueError(f"min limit {format_ms(lower)} exceeds max limit {format_ms(upper)}")
    if min_evidence not in EVIDENCE_ORDER:
        raise ValueError(
            f"min_evidence must be one of {list(EVIDENCE_ORDER)}, got {min_evidence!r}"
        )

    checks = []
    if upper is not None:
        checks.append(_check_upper(m, upper))
    if lower is not None:
        checks.append(_check_lower(m, lower))

    outcomes = {outcome for outcome, _ in checks}
    reasons = [reason for _, reason in checks]

    if Outcome.FAIL in outcomes:
        outcome = Outcome.FAIL
    elif Outcome.INCONCLUSIVE in outcomes:
        outcome = Outcome.INCONCLUSIVE
    else:
        outcome = Outcome.PASS

    if EVIDENCE_ORDER.index(m.evidence) < EVIDENCE_ORDER.index(min_evidence):
        outcome = Outcome.INCONCLUSIVE
        reasons.append(f"evidence {m.evidence!r} is weaker than the required {min_evidence!r}")
    if m.schema_version == 1:
        outcome = Outcome.INCONCLUSIVE
        reasons.append("schema version 1 record has no uncertainty information")

    return Verdict(outcome, tuple(reasons), m, lower, upper)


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


def _limit_ns(ns: int | None, ms: int | None, name: str) -> int | None:
    if ns is not None and ms is not None:
        raise ValueError(f"give {name}_ns or {name}_ms, not both")
    if ms is not None:
        return _check_int(ms, f"{name}_ms") * NS_PER_MS
    if ns is not None:
        return _check_int(ns, f"{name}_ns")

    return None


def _check_upper(m: Measurement, limit: int) -> tuple[Outcome, str]:
    if m.high_ns is not None and m.high_ns <= limit:
        return Outcome.PASS, f"high bound {format_ms(m.high_ns)} <= limit {format_ms(limit)}"
    if m.low_ns is not None and m.low_ns > limit:
        return Outcome.FAIL, f"low bound {format_ms(m.low_ns)} > limit {format_ms(limit)}"
    if m.high_ns is None:
        return Outcome.INCONCLUSIVE, f"high bound is unbounded, limit {format_ms(limit)}"

    return Outcome.INCONCLUSIVE, f"bounds {_span(m)} straddle limit {format_ms(limit)}"


def _check_lower(m: Measurement, limit: int) -> tuple[Outcome, str]:
    if m.low_ns is not None and m.low_ns >= limit:
        return Outcome.PASS, f"low bound {format_ms(m.low_ns)} >= limit {format_ms(limit)}"
    if m.high_ns is not None and m.high_ns < limit:
        return Outcome.FAIL, f"high bound {format_ms(m.high_ns)} < limit {format_ms(limit)}"
    if m.low_ns is None:
        return Outcome.INCONCLUSIVE, f"low bound is unbounded, limit {format_ms(limit)}"

    return Outcome.INCONCLUSIVE, f"bounds {_span(m)} straddle limit {format_ms(limit)}"


def _span(m: Measurement) -> str:
    low = "unbounded" if m.low_ns is None else format_ms(m.low_ns)
    high = "unbounded" if m.high_ns is None else format_ms(m.high_ns)
    return f"[{low}, {high}]"


def _select_pair(
    record: RunRecord,
    start: tuple[str, str],
    end: tuple[str, str],
    start_seq: int | None,
    end_seq: int | None,
) -> tuple[EventRow, EventRow]:
    if not record.capture_complete:
        raise InvalidMeasurementError(
            f"Run {record.run_id} is not a complete capture "
            f"(dropped={record.dropped}); exclude it from pass/fail evidence"
        )

    first = _select(record, start, start_seq, "start")
    second = _select(record, end, end_seq, "end")
    if second.t_ns < first.t_ns:
        raise InvalidMeasurementError(
            f"negative interval: {end} (seq {second.seq}) precedes {start} (seq {first.seq})"
        )

    return first, second
