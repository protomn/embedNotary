"""
version 2 uncertainty block
"""

import json

import pytest

from embednotary import InvalidRecordError, Run, load_run
from embednotary._uncertainty import Drift, Latency, Uncertainty
from embednotary.testing import FakeRun

MHZ_24 = (1, 24_000_000)


def export_fake(tmp_path, *, period=(1, 1_000_000_000), declare=None):
    with FakeRun.create(4, period=period, run_id="r1", clock_id="c1") as run:
        if declare:
            declare(run)
        run.mark("bench_sim", "remote_link_lost")
        run.finish()
        return run.export(tmp_path / "rec", scenario_complete=True)


def rewrite_json(directory, mutate):
    path = directory / "run.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    mutate(meta)
    path.write_text(json.dumps(meta), encoding="utf-8")


def test_fake_run_terms_are_exact():
    with FakeRun.create(1, period=MHZ_24) as run:
        u = run.uncertainty
    assert (u.resolution.value_ns, u.resolution.basis) == (42, "derived")
    assert (u.read_cost.max_ns, u.read_cost.basis) == (0, "exact")
    assert u.drift == Drift(0, "exact", "simulated time")
    assert u.latency == {}


def test_steady_run_has_the_backend_default_drift():
    with Run.create(1, probe_samples=0) as run:
        assert run.uncertainty.drift.bound_ppb == 600_000
        assert run.uncertainty.drift.basis == "backend_default"


def test_fake_run_cannot_be_probed():
    with pytest.raises(ValueError, match="not probed"):
        FakeRun.create(1, probe_samples=100)


def test_declarations():
    with FakeRun.create(1) as run:
        run.declare_latency("bench_sim", max_ns=15_000, note="ISR budget")
        run.declare_latency("brake_rig", min_ns=1_000, max_ns=2_000)
        run.declare_drift(ppb=50_000, note="crystal datasheet")
        u = run.uncertainty
    assert u.latency == {
        "bench_sim": Latency(0, 15_000, "declared", "ISR budget"),
        "brake_rig": Latency(1_000, 2_000, "declared"),
    }
    assert u.drift == Drift(50_000, "declared", "crystal datasheet")


@pytest.mark.parametrize(
    "declare",
    [
        lambda run: run.declare_latency("has space", max_ns=1),
        lambda run: run.declare_latency("src", min_ns=5, max_ns=1),
        lambda run: run.declare_latency("src", max_ns=-1),
        lambda run: run.declare_latency("src", max_ns=1.5),
        lambda run: run.declare_drift(ppb=10**9),
        lambda run: run.declare_drift(ppb=True),
    ],
)
def test_invalid_declarations_are_rejected(declare):
    with FakeRun.create(1) as run, pytest.raises(ValueError):
        declare(run)


def test_latency_is_declared_once_per_source():
    with FakeRun.create(1) as run:
        run.declare_latency("src", max_ns=10)
        with pytest.raises(ValueError, match="already declared"):
            run.declare_latency("src", max_ns=20)


def test_uncertainty_block_is_written(tmp_path):
    out = export_fake(tmp_path)
    meta = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert meta["schema_version"] == 2
    assert meta["uncertainty"] == {
        "resolution_ns": {"value": 1, "basis": "derived", "samples": None},
        "read_cost_ns": {"max": 0, "median": None, "p99": None, "basis": "exact", "samples": None},
        "drift_ppb": {"bound": 0, "basis": "exact", "note": "simulated time"},
        "latency_ns": {},
    }


def test_every_field_round_trips(tmp_path):
    with Run.create(4, run_id="r1", clock_id="c1") as run:
        run.declare_latency("bench_sim", min_ns=3, max_ns=15_000, note="ISR budget")
        run.declare_drift(ppb=50_000, note="crystal datasheet")
        run.mark("bench_sim", "remote_link_lost")
        run.finish()
        out = run.export(tmp_path / "rec", scenario_complete=True, evidence="software_observed")
        written = run.uncertainty
    record = load_run(out)
    assert record.schema_version == 2
    assert record.uncertainty == written
    assert record.uncertainty.read_cost.samples == 10_000


def test_unknown_terms_round_trip(tmp_path):
    with Run.create(1, run_id="r1", clock_id="c1", probe_samples=0) as run:
        run.finish()
        out = run.export(tmp_path / "rec", scenario_complete=True, evidence="software_observed")
    u = load_run(out).uncertainty
    assert (u.resolution, u.read_cost) == (None, None)


def test_version_1_records_still_load(tmp_path):
    out = export_fake(tmp_path)

    def downgrade(meta):
        meta["schema_version"] = 1
        del meta["uncertainty"]

    rewrite_json(out, downgrade)
    record = load_run(out)
    assert record.schema_version == 1
    assert record.uncertainty == Uncertainty()


def test_version_1_cannot_carry_an_uncertainty_block(tmp_path):
    out = export_fake(tmp_path)
    rewrite_json(out, lambda meta: meta.update(schema_version=1))
    with pytest.raises(InvalidRecordError, match="no uncertainty block"):
        load_run(out)


@pytest.mark.parametrize("version", [3, 0, True, "2"])
def test_unknown_schema_versions_are_rejected(tmp_path, version):
    out = export_fake(tmp_path)
    rewrite_json(out, lambda meta: meta.update(schema_version=version))
    with pytest.raises(InvalidRecordError, match="schema_version"):
        load_run(out)


_DELETE = object()


def _set(*path_and_value):
    *path, key, value = path_and_value

    def mutate(meta):
        node = meta["uncertainty"]
        for step in path:
            node = node[step]
        if value is _DELETE:
            del node[key]
        else:
            node[key] = value

    return mutate


@pytest.mark.parametrize(
    "mutate",
    [
        lambda meta: meta.pop("uncertainty"),
        lambda meta: meta.update(uncertainty=[]),
        _set("extra", 1),
        _set("resolution_ns", _DELETE),
        _set("resolution_ns", "value", 42.0),
        _set("resolution_ns", "value", True),
        _set("resolution_ns", "value", 0),
        _set("resolution_ns", "basis", "declared"),
        _set("resolution_ns", "samples", 0),
        _set("read_cost_ns", "max", -1),
        _set("read_cost_ns", "basis", ["exact"]),
        _set("read_cost_ns", "median", 5),
        _set("drift_ppb", "bound", 10**9),
        _set("drift_ppb", "note", 5),
        _set("drift_ppb", "unit", "ppb"),
        _set("latency_ns", []),
        _set("latency_ns", "has space", {"min": 0, "max": 1, "basis": "declared", "note": ""}),
        _set("latency_ns", "bench_sim", "min", 20_000),
        _set("latency_ns", "bench_sim", "note", _DELETE),
        _set("latency_ns", "bench_sim", "basis", "measured"),
    ],
)
def test_malformed_uncertainty_is_rejected(tmp_path, mutate):
    out = export_fake(tmp_path, declare=lambda run: run.declare_latency("bench_sim", max_ns=15_000))
    rewrite_json(out, mutate)
    with pytest.raises(InvalidRecordError, match="uncertainty"):
        load_run(out)


def test_resolution_finer_than_the_tick_period_is_rejected(tmp_path):
    out = export_fake(tmp_path, period=MHZ_24)
    rewrite_json(out, _set("resolution_ns", "value", 41))
    with pytest.raises(InvalidRecordError, match="finer than the tick period"):
        load_run(out)
