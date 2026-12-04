#include <nanobind/nanobind.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/string_view.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

/// C++ API adaptation for Python

#include <cstddef>
#include <expected>
#include <memory>
#include <mutex>
#include <new>
#include <shared_mutex>
#include <stdexcept>
#include <string>
#include <string_view>
#include <tuple>
#include <utility>
#include <vector>

#include "runclock/backends/fake.hpp"
#include "runclock/backends/steady.hpp"
#include "runclock/desktop/run.hpp"
#include "runclock/status.hpp"

namespace nb = nanobind;
using namespace nb::literals;

namespace
{
    using runclock::BasicRun;
    using runclock::FakeSource;
    using runclock::FakeTimeline;
    using runclock::Status;
    using runclock::SteadySource;
    using runclock::TickPeriod;
    using runclock::TimeSource;

    struct RunClockError : std::runtime_error { using std::runtime_error::runtime_error; };
    struct InvalidStateError : std::runtime_error { using std::runtime_error::runtime_error; };
    struct BufferFullError : std::runtime_error { using std::runtime_error::runtime_error; };
    struct ClockError : std::runtime_error { using std::runtime_error::runtime_error; };

    /// status to python exception translation
    [[noreturn]] void raise(Status status, std::string_view context)
    {
        std::string message{context};
        message += ": ";
        message += runclock::to_string(status);
        switch (status)
        {
            case Status::invalid_argument:          throw std::invalid_argument(message);
            case Status::invalid_state:             throw InvalidStateError(message);
            case Status::buffer_full:               throw BufferFullError(message);
            case Status::clock_fault:
            case Status::out_of_range:              throw ClockError(message);
            case Status::allocation_failure:        throw std::bad_alloc();
            case Status::ok:
            case Status::internal_error:            break;
        }

        throw RunClockError(message);
    }

    template <class T>
    T unwrap(std::expected<T, Status> result, std::string_view context)
    {
        if (!result)
            raise(result.error(), context);

        return std::move(*result);
    }

    using EventRow = std::tuple<int64_t, uint64_t, std::string, std::string>;
    using SnapshotRows = std::tuple<std::vector<EventRow>, uint64_t>;

    /// own one native run on behalf of a python object
    /// close() may race with any other call. on free-threaded python 3.14t
    /// gil is absent so there's no serialisation. lifetime_ is shared by
    /// every call so they can run in parallel. close() takes exclusively
    /// later calls raise InvalidStateError
    template <TimeSource Source>
    class OwnedRun
    {
        public:
            int64_t now_ns() const
            {
                return with_run([](auto& run) { return unwrap(run.recorder().now_ns(), "now_ns"); });
            }

            int64_t mark(std::string_view source, std::string_view event)
            {
                return with_run([&](auto& run)
                {
                auto stamp = run.recorder().mark(source, event);
                    if (!stamp && stamp.error() == Status::invalid_argument)
                        throw std::invalid_argument("mark: labels must be 1-63 ASCII characters from [A-Za-z0-9_.-], "
                                                    "starting with a letter or a digit.");
            
                    return unwrap(std::move(stamp), "mark");
                });
            }

            void finish()
            {
                with_run([](auto& run) { run.recorder().finish(); });
            }

            bool finished() const
            {
                return with_run([](auto& run) { return run.recorder().is_finished(); });
            }

            SnapshotRows snapshot() const
            {
                return with_run([](auto& run)
                {
                    const auto snap = unwrap(run.recorder().snapshot(), "unwrap");
                    std::vector<EventRow> rows;
                    rows.reserve(snap.events.size());
                    for (const auto& e : snap.events)
                    {
                        rows.emplace_back(e.t_ns, e.seq, std::string{e.source.view()}, std::string{e.event.view()});
                    }

                    return SnapshotRows{std::move(rows), snap.dropped};
                });
            }

            std::tuple<int64_t, int64_t> period() const
            {
                return with_run([](auto& run)
                {
                    const TickPeriod p = run.recorder().period();
                    return std::tuple<int64_t, int64_t>{p.num, p.den};
                });
            }

            size_t capacity() const
            {
                return with_run([](auto& run) { return run.recorder().capacity(); });
            }

            static std::string_view backend() noexcept
            {
                return Source::backend_name;
            }

            void close()
            {
                const std::unique_lock guard{lifetime_};
                run_.reset();
            }

            bool closed() const
            {
                const std::shared_lock guard{lifetime_};
                return run_ == nullptr;
            }

        protected:
            OwnedRun(Source source, uint32_t capacity)
                : run_(unwrap(BasicRun<Source>::create(std::move(source), capacity), "create run")) {}

        private:
            template <class F>
            decltype(auto) with_run(F&& f) const
            {
                const std::shared_lock guard{lifetime_};
                if (!run_)
                    throw InvalidStateError("run is closed");

                return std::forward<F>(f)(*run_);
            }
            
            mutable std::shared_mutex lifetime_;
            std::unique_ptr<BasicRun<Source>> run_;
    };

    class SteadyRun final : public OwnedRun<SteadySource>
    {
        public:
            explicit SteadyRun(uint32_t capacity) : OwnedRun(SteadySource{}, capacity) {}
    };

    struct TimelineHolder
    {
        std::unique_ptr<FakeTimeline> timeline;
    };

    class FakeRun final : private TimelineHolder, public OwnedRun<FakeSource>
    {
        public:
            FakeRun(uint32_t capacity, int64_t period_num, int64_t period_den, int64_t start_ticks)
                : TimelineHolder{std::make_unique<FakeTimeline>(TickPeriod{period_num, period_den}, start_ticks)},
                  OwnedRun(FakeSource{*timeline}, capacity) {}
            
            void set_ticks(int64_t ticks) noexcept { timeline->set(ticks); }
            void advance(int64_t delta) noexcept { timeline->advance(delta); }
            int64_t ticks() const noexcept { return timeline->read(); }
    };

    /// python surface
    template <class Handle>
    void bind_run_api(nb::class_<Handle>& cls)
    {
        cls.def("now_ns", [](const Handle& h) { return h.now_ns(); },
                "Elapsed int nanoseconds since this run's origin.")
            .def("mark", [](Handle& h, std::string_view source, std::string_view event)
                         {
                            return h.mark(source, event);
                         },
                        "source"_a, "event"_a,
                "Record an event and return its timestamp in nanoseconds.")
            .def("finish", [](Handle& h) { h.finish(); },
                "Close the recording to new marks. Safe to call twice.")
            .def("snapshot", [](const Handle& h) { return h.snapshot(); },
                "After finish(): ([(t_ns, seq, source, event), ...], dropped).")
            .def("close", [](Handle &h) { return h.close(); },
                "Destroy the native run. Later calls raise InvalidStateError.")
            .def_prop_ro("finished", [](const Handle& h) { return h.finished(); })
            .def_prop_ro("closed", [](const Handle& h) { return h.closed(); })
            .def_prop_ro("capacity", [](const Handle& h) { return h.capacity(); })
            .def_prop_ro("period", [](const Handle& h) { return h.period(); },
                        "Nomimal {numerator, denominator} seconds per tick.")
            .def_prop_ro("backend", [](const Handle&) { return Handle::backend(); });
    }
}   // namespace

// NOLINTNEXTLINE(bugprone-signed-bitwise,misc-use-anonymous-namespace): nanobind macro
NB_MODULE(_core, m)
{
    m.doc() = "Native run clock and event recorder.";

    // NOLINTBEGIN(bugprone-unused-raii,bugprone-throw-keyword-missing)
    const auto base = nb::exception<RunClockError>(m, "RunClockError");
    nb::exception<InvalidStateError>(m, "InvalidStateError", base);
    nb::exception<BufferFullError>(m, "BufferFullError", base);
    nb::exception<ClockError>(m, "ClockError", base);
    // NOLINTEND(bugprone-unused-raii,bugprone-throw-keyword-missing)

    nb::class_<SteadyRun> run(m, "Run", "A run on the desktop steady clock.");
    run.def(nb::init<uint32_t>(), "capacity"_a);
    bind_run_api(run);

    const auto testing = m.def_submodule("testing", "Deterministic fake-clock runs.");
    nb::class_<FakeRun> fake(testing, "FakeRun", "A run whose clock the caller sets.");
    fake.def(nb::init<std::uint32_t, std::int64_t, std::int64_t, std::int64_t>(),
             "capacity"_a, "period_num"_a = 1, "period_den"_a = 1'000'000'000,
             "start_ticks"_a = 0);
    bind_run_api(fake);
    fake.def("set_ticks", &FakeRun::set_ticks, "ticks"_a)
        .def("advance", &FakeRun::advance, "delta"_a)
        .def_prop_ro("ticks", &FakeRun::ticks);
}