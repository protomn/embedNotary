"""
testing runclock.Run, export, and reader
"""
import csv
import json
import pytest

from runclock import (
    BufferFullError,
    InvalidRecordError,
    InvalidStateError,
    Run,
    load_run
)

from runclock.testing import FakeRun

MS = 1_000_000

def make_finished_fake(capacity=8, **ids):
    run = FakeRun.create(capacity, **ids)
    for t_ms, event in [(100, "remote_link_lost"), (140, "traction_inhibited"),
                        (345, "brake_applied")]:
        run.set_ticks(t_ms * MS)
        run.mark("bench_sim", event)
    run.finish()
    return run

def test_ids_are_generated_unique_and_valid():
    a, b = Run.create(4), Run.create(4)
    assert a.run_id != b.run_id and a.clock_id != b.clock_id
    assert a.run_id.startswith("run-") and a.clock_id.startswith("clock-")


def test_explicit_ids_are_validated():
    run = Run.create(4, run_id="bench-sim-001", clock_id="laptop-clock-1")
    assert (run.run_id, run.clock_id) == ("bench-sim-001", "laptop-clock-1")
    with pytest.raises(ValueError):
        Run.create(4, run_id="has space")


def test_context_manager_closes_the_native_run():
    with Run.create(4) as run:
        run.mark("src", "ev")
    assert run.closed
    with pytest.raises(InvalidStateError):
        run.now_ns()


def test_context_manager_closes_on_exception():
    with pytest.raises(RuntimeError):
        with Run.create(4) as run:
            raise RuntimeError("scenario aborted")
    assert run.closed


def test_steady_run_round_trip(tmp_path):
    with Run.create(4) as run:
        stamp = run.mark("bench_sim", "remote_link_lost")
        run.finish()
        out = run.export(tmp_path / "steady", scenario_complete=True,
                         evidence="software_observed")
    record = load_run(out)
    assert record.clock_backend == "std::chrono::steady_clock"
    assert record.events[0].t_ns == stamp
    assert record.evidence == "software_observed"

def test_export_matches_the_design_doc_example(tmp_path):
    with make_finished_fake(run_id="demo-001", clock_id="demo-clock-001") as run:
        out = run.export(tmp_path / "demo", scenario_complete=True)

    lines = (out / "events.csv").read_text(encoding="utf-8").splitlines()
    assert lines == [
        "run_id,clock_id,t_ns,seq,source,event",
        "demo-001,demo-clock-001,100000000,1,bench_sim,remote_link_lost",
        "demo-001,demo-clock-001,140000000,2,bench_sim,traction_inhibited",
        "demo-001,demo-clock-001,345000000,3,bench_sim,brake_applied",
    ]
    meta = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert meta["schema_version"] == 1
    assert meta["clock_backend"] == "fake"
    assert meta["tick_period_s"] == {"num": 1, "den": 1_000_000_000}
    assert (meta["accepted"], meta["dropped"], meta["capture_complete"]) == (3, 0, True)
    assert meta["evidence"] == "simulated"
    assert not (out / "run.json.tmp").exists()


def test_export_requires_finish(tmp_path):
    with FakeRun.create(2) as run:
        with pytest.raises(InvalidStateError):
            run.export(tmp_path / "x", scenario_complete=True)


def test_export_refuses_an_existing_directory(tmp_path):
    with make_finished_fake() as run:
        run.export(tmp_path / "once", scenario_complete=True)
        with pytest.raises(FileExistsError):
            run.export(tmp_path / "once", scenario_complete=True)
        run.export(tmp_path / "retry", scenario_complete=True)  # fresh dir works


def test_incomplete_scenario_is_exported_but_marked(tmp_path):
    with make_finished_fake() as run:
        out = run.export(tmp_path / "x", scenario_complete=False)
    assert load_run(out).capture_complete is False


def test_drops_force_capture_incomplete(tmp_path):
    with FakeRun.create(1) as run:
        run.mark("src", "kept")
        with pytest.raises(BufferFullError):
            run.mark("src", "dropped")
        run.finish()
        out = run.export(tmp_path / "x", scenario_complete=True)
    record = load_run(out)
    assert (record.accepted, record.dropped, record.capture_complete) == (1, 1, False)


def test_fake_run_cannot_claim_real_evidence(tmp_path):
    with make_finished_fake() as run:
        with pytest.raises(ValueError, match="simulated"):
            run.export(tmp_path / "x", scenario_complete=True, evidence="physically_measured")


def test_unknown_evidence_kind_is_rejected(tmp_path):
    with Run.create(1) as run:
        run.finish()
        with pytest.raises(ValueError):
            run.export(tmp_path / "x", scenario_complete=True, evidence="vibes")
    assert not (tmp_path / "x").exists()  


def test_large_timestamp_round_trips_exactly(tmp_path):
    big = 2**53 + 1
    with FakeRun.create(1) as run:
        run.set_ticks(big)
        run.mark("src", "ev")
        run.finish()
        out = run.export(tmp_path / "x", scenario_complete=True)
    assert load_run(out).events[0].t_ns == big


def test_path_with_spaces(tmp_path):
    with make_finished_fake() as run:
        out = run.export(tmp_path / "bench runs" / "run 001", scenario_complete=True)
    assert len(load_run(out).events) == 3


@pytest.fixture
def record_dir(tmp_path):
    with make_finished_fake(run_id="demo-001", clock_id="demo-clock-001") as run:
        return run.export(tmp_path / "rec", scenario_complete=True)


def rewrite_csv(directory, mutate):
    path = directory / "events.csv"
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    mutate(rows)
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)


def test_missing_metadata_is_rejected(record_dir):
    (record_dir / "run.json").unlink()
    with pytest.raises(InvalidRecordError, match="missing"):
        load_run(record_dir)


def test_mismatched_clock_id_is_rejected(record_dir):
    rewrite_csv(record_dir, lambda rows: rows[2].__setitem__(1, "other-clock"))
    with pytest.raises(InvalidRecordError, match="differ"):
        load_run(record_dir)


def test_discarded_row_is_rejected(record_dir):
    rewrite_csv(record_dir, lambda rows: rows.pop())
    with pytest.raises(InvalidRecordError, match="accepted"):
        load_run(record_dir)


def test_spreadsheet_mangled_timestamp_is_rejected(record_dir):
    rewrite_csv(record_dir, lambda rows: rows[1].__setitem__(2, "1.0E+08"))
    with pytest.raises(InvalidRecordError, match="not an integer"):
        load_run(record_dir)

def test_unknown_schema_version_is_rejected(record_dir):
    path = record_dir / "run.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["schema_version"] = 2
    path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(InvalidRecordError, match="schema_version"):
        load_run(record_dir)