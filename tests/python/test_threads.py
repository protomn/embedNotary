"""Concurrency tests. They matter most on free-threaded Python (3.14t),
where no GIL serialises calls into the native module, but must pass on
every build."""

import sys
import sysconfig
import threading

import pytest

from runclock import BufferFullError, InvalidStateError, _core

FREE_THREADED = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))


@pytest.mark.skipif(not FREE_THREADED, reason="free-threaded interpreters only")
def test_importing_runclock_keeps_the_gil_disabled():
    # A module not declared free-threading safe makes CPython re-enable the
    # GIL on import (with a RuntimeWarning). Ours must not.
    assert not sys._is_gil_enabled()


def test_parallel_marks_are_all_recorded_once():
    threads, marks = 8, 2_000
    run = _core.testing.FakeRun(threads * marks)
    start = threading.Barrier(threads)

    def produce(t):
        start.wait()
        for i in range(marks):
            run.advance(1)
            run.mark(f"t{t}", f"e{i}")

    workers = [threading.Thread(target=produce, args=(t,)) for t in range(threads)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()

    run.finish()
    events, dropped = run.snapshot()
    assert dropped == 0
    assert [e[1] for e in events] == list(range(1, threads * marks + 1))
    assert len({(e[2], e[3]) for e in events}) == threads * marks


def test_close_racing_with_producers_is_safe():
    for _ in range(20):
        run = _core.Run(10_000)
        start = threading.Barrier(5)

        def produce():
            start.wait()
            while True:
                try:
                    run.mark("src", "ev")
                except BufferFullError:
                    continue
                except InvalidStateError:
                    return  # closed underneath us: the expected way out

        workers = [threading.Thread(target=produce) for _ in range(4)]
        for w in workers:
            w.start()
        start.wait()
        run.close()
        for w in workers:
            w.join()
        assert run.closed