"""
record of the run, events.csv + run.json
"""

from __future__ import annotations

import csv
import json
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, NamedTuple, get_args

from embednotary._uncertainty import (
    CalibrationRef,
    Drift,
    Latency,
    ReadCost,
    Resolution,
    Uncertainty,
    nominal_ns,
)

SCHEMA_VERSION = 2  # loader also reads version 1
READABLE_VERSIONS = frozenset({1, 2})
CSV_COLUMNS = ("run_id", "clock_id", "t_ns", "seq", "source", "event")
EVENTS_FILE = "events.csv"
METADATA_FILE = "run.json"

Evidence = Literal["simulated", "software_observed", "physically_measured"]
EVIDENCE_KINDS: frozenset[str] = frozenset(get_args(Evidence))

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")
_INTEGER = re.compile(r"-?[0-9]+")


class InvalidRecordError(ValueError):
    """
    record is either missing, corrupt or inconsistent
    """


class EventRow(NamedTuple):
    t_ns: int
    seq: int
    source: str
    event: str


@dataclass(frozen=True)
class RunRecord:
    """
    valid run record that can be loaded from disk
    """

    directory: Path
    run_id: str
    clock_id: str
    clock_backend: str
    tick_period: tuple[int, int]
    accepted: int
    dropped: int
    capture_complete: bool
    evidence: str
    events: tuple[EventRow, ...]
    started_utc: str | None = None
    context: Mapping[str, Any] = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION
    # version 1 record carries no uncertainty information
    uncertainty: Uncertainty = field(default_factory=Uncertainty)


def is_identifier(text: str) -> bool:
    return _IDENTIFIER.fullmatch(text) is not None


def write_record(
    directory: str | os.PathLike[str],
    *,
    run_id: str,
    clock_id: str,
    clock_backend: str,
    tick_period: tuple[int, int],
    events: Iterable[EventRow],
    dropped: int,
    scenario_complete: bool,
    evidence: str,
    started_utc: str | None,
    context: Mapping[str, Any] | None,
    uncertainty: Uncertainty,
) -> Path:
    """
    write a record into a new directory
    """
    if evidence not in EVIDENCE_KINDS:
        raise ValueError(f"Evidence must be one of {sorted(EVIDENCE_KINDS)}, got {evidence!r}")

    rows = list(events)
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "clock_id": clock_id,
        "clock_backend": clock_backend,
        "tick_period_s": {"num": tick_period[0], "den": tick_period[1]},
        "accepted": len(rows),
        "dropped": dropped,
        "capture_complete": bool(scenario_complete) and dropped == 0,
        "evidence": evidence,
        "started_utc": started_utc,
        "context": dict(context or {}),
        "uncertainty": _uncertainty_to_json(uncertainty),
    }

    metadata_text = json.dumps(metadata, indent=2) + "\n"

    out = Path(directory)
    out.mkdir(parents=True, exist_ok=False)

    with open(out / EVENTS_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for row in rows:
            writer.writerow([run_id, clock_id, row.t_ns, row.seq, row.source, row.event])

        f.flush()
        os.fsync(f.fileno())

    # run.json is written only after the csv is written to disk (atomic)
    temporary = out / (METADATA_FILE + ".tmp")
    with open(temporary, "w", encoding="utf-8") as f:
        f.write(metadata_text)
        f.flush()
        os.fsync(f.fileno())

    os.replace(temporary, out / METADATA_FILE)

    return out


def load_run(directory: str | os.PathLike[str]) -> RunRecord:
    """
    read and validate a record
    """
    root = Path(directory)
    metadata_path = root / METADATA_FILE
    events_path = root / EVENTS_FILE
    if not metadata_path.is_file():
        raise InvalidRecordError(f"{metadata_path}: missing (export incomplete or failed)")
    if not events_path.is_file():
        raise InvalidRecordError(f"{events_path}: missing")

    try:
        meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise InvalidRecordError(f"{metadata_path}: not valid JSON ({exc})") from exc
    if not isinstance(meta, dict):
        raise InvalidRecordError(f"{metadata_path}: expected a JSON object.")

    version = _require(meta, "schema_version", int)
    if version not in READABLE_VERSIONS:
        raise InvalidRecordError(f"{metadata_path}: unsupported schema_version {version}")

    run_id = _require(meta, "run_id", str)
    clock_id = _require(meta, "clock_id", str)
    accepted = _require(meta, "accepted", int)
    dropped = _require(meta, "dropped", int)
    capture_complete = _require(meta, "capture_complete", bool)
    evidence = _require(meta, "evidence", str)
    period = _require(meta, "tick_period_s", dict)
    tick_period = (_require(period, "num", int), _require(period, "den", int))

    if evidence not in EVIDENCE_KINDS:
        raise InvalidRecordError(f"{metadata_path}: unknown evidence kind {evidence!r}")
    if accepted < 0 or dropped < 0:
        raise InvalidRecordError(f"{metadata_path}: negative event count")
    if capture_complete and dropped:
        raise InvalidRecordError(f"{metadata_path}: complete capture cannot have drops")

    events = tuple(_read_events(events_path, run_id, clock_id))
    if len(events) != accepted:
        raise InvalidRecordError(
            f"{events_path}: {len(events)} rows but run.json says {accepted} accepted."
        )

    if version == 1:
        if "uncertainty" in meta:
            raise InvalidRecordError(f"{metadata_path}: schema_version 1 has no uncertainty block")
        uncertainty = Uncertainty()
    else:
        try:
            uncertainty = _uncertainty_from_json(meta.get("uncertainty"))
            resolution = uncertainty.resolution
            if resolution is not None and resolution.value_ns < nominal_ns(tick_period):
                raise ValueError("resolution_ns is finer than the tick period")
        except ValueError as exc:
            raise InvalidRecordError(f"{metadata_path}: uncertainty: {exc}") from exc

    started = meta.get("started_utc")
    context = meta.get("context") or {}
    return RunRecord(
        directory=root,
        run_id=run_id,
        clock_id=clock_id,
        clock_backend=_require(meta, "clock_backend", str),
        tick_period=tick_period,
        accepted=accepted,
        dropped=dropped,
        capture_complete=capture_complete,
        evidence=evidence,
        events=events,
        started_utc=started if isinstance(started, str) else None,
        context=context if isinstance(context, dict) else {},
        schema_version=version,
        uncertainty=uncertainty,
    )


def _uncertainty_to_json(u: Uncertainty) -> dict[str, Any]:
    r, c, d = u.resolution, u.read_cost, u.drift
    return {
        "resolution_ns": None
        if r is None
        else {"value": r.value_ns, "basis": r.basis, "samples": r.samples},
        "read_cost_ns": None
        if c is None
        else {
            "max": c.max_ns,
            "median": c.median_ns,
            "p99": c.p99_ns,
            "basis": c.basis,
            "samples": c.samples,
        },
        "drift_ppb": None if d is None else _drift_to_json(d),
        "latency_ns": {
            source: {"min": lat.min_ns, "max": lat.max_ns, "basis": lat.basis, "note": lat.note}
            for source, lat in sorted(u.latency.items())
        },
    }


def _uncertainty_from_json(value: object) -> Uncertainty:
    block = _exact_keys(
        value, "uncertainty", "resolution_ns", "read_cost_ns", "drift_ppb", "latency_ns"
    )

    resolution = None
    if block["resolution_ns"] is not None:
        r = _exact_keys(block["resolution_ns"], "resolution_ns", "value", "basis", "samples")
        resolution = Resolution(r["value"], r["basis"], r["samples"])

    read_cost = None
    if block["read_cost_ns"] is not None:
        c = _exact_keys(
            block["read_cost_ns"], "read_cost_ns", "max", "median", "p99", "basis", "samples"
        )
        read_cost = ReadCost(c["max"], c["basis"], c["samples"], c["median"], c["p99"])

    drift = None if block["drift_ppb"] is None else _drift_from_json(block["drift_ppb"])

    table = block["latency_ns"]
    if not isinstance(table, dict):
        raise ValueError("latency_ns must be a JSON object")

    latency = {}
    for source, entry in table.items():
        if not is_identifier(source):
            raise ValueError(f"latency_ns: invalid source label {source!r}")
        e = _exact_keys(entry, f"latency_ns.{source}", "min", "max", "basis", "note")
        latency[source] = Latency(e["min"], e["max"], e["basis"], e["note"])

    return Uncertainty(resolution, read_cost, drift, latency)


def _drift_to_json(d: Drift) -> dict[str, Any]:
    out: dict[str, Any] = {"bound": d.bound_ppb, "basis": d.basis, "note": d.note}
    if d.calibration is not None:
        out["calibration"] = asdict(d.calibration)

    return out


def _drift_from_json(value: object) -> Drift:
    keys = ["bound", "basis", "note"]
    if isinstance(value, dict) and "calibration" in value:
        keys.append("calibration")
    d = _exact_keys(value, "drift_ppb", *keys)

    calibration = None
    if "calibration" in d:
        c = _exact_keys(
            d["calibration"],
            "drift_ppb.calibration",
            "reference",
            "calibrated_utc",
            "duration_s",
            "sha256",
        )

        calibration = CalibrationRef(
            c["reference"], c["calibrated_utc"], c["duration_s"], c["sha256"]
        )

    drift = Drift(d["bound"], d["basis"], d["note"], calibration)
    if (drift.basis == "measured") != (calibration is not None):
        raise ValueError("drift_ppb: only a measured drift names its calibration")

    return drift


def _exact_keys(value: object, name: str, *keys: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    if set(value) != set(keys):
        raise ValueError(f"{name} must have exactly the keys {', '.join(sorted(keys))}")

    return value


def _read_events(path: Path, run_id: str, clock_id: str) -> Iterable[EventRow]:
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if header is None or tuple(header) != CSV_COLUMNS:
            raise InvalidRecordError(f"{path}: header must be {','.join(CSV_COLUMNS)}")

        for index, row in enumerate(reader):
            line = index + 2
            if len(row) != len(CSV_COLUMNS):
                raise InvalidRecordError(f"{path}:{line}: expectedc {len(CSV_COLUMNS)} fields")

            row_run, row_clock, t_text, seq_text, source, event = row
            if row_run != run_id or row_clock != clock_id:
                raise InvalidRecordError(f"{path}:{line} run_id/clock_id differ from run.json")

            t_ns = _parse_int(t_text, path, line, "t_ns")
            seq = _parse_int(seq_text, path, line, "seq")
            if t_ns < 0:
                raise InvalidRecordError(f"{path}:{line}: negative t_ns")
            if seq != index + 1:
                raise InvalidRecordError(f"{path}:{line}: seq {seq} out of order")
            if not (is_identifier(source) and is_identifier(event)):
                raise InvalidRecordError(f"{path}:{line}: invalid source or event label")

            yield EventRow(t_ns, seq, source, event)


def _parse_int(text: str, path: Path, line: int, column: str) -> int:
    if _INTEGER.fullmatch(text) is None:
        raise InvalidRecordError(f"{path}:{line}: {column} is not an integer: {text!r}")
    return int(text)


def _require(mapping: Mapping[str, Any], key: str, kind: type) -> Any:
    value = mapping.get(key)

    # don't accept bool when int is required, since bool is an int subclass
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise InvalidRecordError(f"field {key!r} missing or not {kind.__name__}")

    return value
