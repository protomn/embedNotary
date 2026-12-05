#include <catch2/catch_test_macros.hpp>

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <expected>
#include <mutex>
#include <set>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "embednotary/backends/fake.hpp"
#include "embednotary/recorder.hpp"

using embednotary::Event;
using embednotary::FakeSource;
using embednotary::FakeTimeline;
using embednotary::Recorder;
using embednotary::RunClock;
using embednotary::Status;

namespace {
using FakeRecorder = Recorder<FakeSource, std::mutex>;

constexpr int64_t kMs = 1'000'000;

RunClock<FakeSource> fake_clock(const FakeTimeline& timeline) {
    auto clock = RunClock<FakeSource>::create(FakeSource{timeline});
    REQUIRE(clock.has_value());
    return *clock;
}

template <class T>
Status error_of(const std::expected<T, Status>& result) {
    REQUIRE_FALSE(result.has_value());
    return result.error();
}
}  // namespace

TEST_CASE("marks get sequence numbers from 1 and the clock's timestamps") {
    FakeTimeline timeline;
    std::vector<Event> storage(8);
    FakeRecorder recorder{fake_clock(timeline), storage};

    timeline.set(100 * kMs);
    CHECK(recorder.mark("bench_sim", "remote_link_lost").value() == 100 * kMs);
    timeline.set(140 * kMs);
    CHECK(recorder.mark("bench_sim", "traction_inhibited").value() == 140 * kMs);
    timeline.set(345 * kMs);
    CHECK(recorder.mark("bench_sim", "brake_applied").value() == 345 * kMs);

    recorder.finish();
    const auto snap = recorder.snapshot();
    REQUIRE(snap.has_value());
    REQUIRE(snap->events.size() == 3);
    CHECK(snap->dropped == 0);

    CHECK(snap->events[0].seq == 1);
    CHECK(snap->events[0].t_ns == 100 * kMs);
    CHECK(snap->events[0].source.view() == "bench_sim");
    CHECK(snap->events[0].event.view() == "remote_link_lost");
    CHECK(snap->events[1].seq == 2);
    CHECK(snap->events[1].t_ns == 140 * kMs);
    CHECK(snap->events[2].seq == 3);
    CHECK(snap->events[2].event.view() == "brake_applied");
}

TEST_CASE("same-tick marks are all kept with distinct sequence numbers") {
    FakeTimeline timeline;
    std::vector<Event> storage(4);
    FakeRecorder recorder{fake_clock(timeline), storage};

    timeline.set(5);
    REQUIRE(recorder.mark("a", "x").has_value());
    REQUIRE(recorder.mark("b", "x").has_value());
    recorder.finish();

    const auto snap = recorder.snapshot().value();
    REQUIRE(snap.events.size() == 2);
    CHECK(snap.events[0].t_ns == snap.events[1].t_ns);
    CHECK(snap.events[0].seq == 1);
    CHECK(snap.events[1].seq == 2);
}

TEST_CASE("exactly full is fine; one over is buffer_full and counted as dropped") {
    FakeTimeline timeline;
    std::vector<Event> storage(3);
    FakeRecorder recorder{fake_clock(timeline), storage};

    for (int i = 0; i < 3; ++i) {
        REQUIRE(recorder.mark("src", "ev").has_value());
    }
    CHECK(error_of(recorder.mark("src", "ev")) == Status::buffer_full);
    CHECK(error_of(recorder.mark("src", "ev")) == Status::buffer_full);
    recorder.finish();

    const auto snap = recorder.snapshot().value();
    CHECK(snap.events.size() == 3);
    CHECK(snap.dropped == 2);
}

TEST_CASE("an empty storage span drops every mark") {
    FakeTimeline timeline;
    FakeRecorder recorder{fake_clock(timeline), {}};
    CHECK(recorder.capacity() == 0);
    CHECK(error_of(recorder.mark("src", "ev")) == Status::buffer_full);
    recorder.finish();
    CHECK(recorder.snapshot().value().dropped == 1);
}

TEST_CASE("invalid labels are rejected without recording or dropping") {
    FakeTimeline timeline;
    std::vector<Event> storage(2);
    FakeRecorder recorder{fake_clock(timeline), storage};

    CHECK(error_of(recorder.mark("bad label", "ev")) == Status::invalid_argument);
    CHECK(error_of(recorder.mark("src", "")) == Status::invalid_argument);
    recorder.finish();

    const auto snap = recorder.snapshot().value();
    CHECK(snap.events.empty());
    CHECK(snap.dropped == 0);
}

TEST_CASE("a clock fault is returned and counted as dropped") {
    FakeTimeline timeline{{1, 1'000'000'000}, 1'000};
    std::vector<Event> storage(2);
    FakeRecorder recorder{fake_clock(timeline), storage};

    timeline.set(999);  // backwards past the origin
    CHECK(error_of(recorder.mark("src", "ev")) == Status::clock_fault);
    recorder.finish();

    const auto snap = recorder.snapshot().value();
    CHECK(snap.events.empty());
    CHECK(snap.dropped == 1);
}

TEST_CASE("finish is idempotent and closes the run to new marks") {
    FakeTimeline timeline;
    std::vector<Event> storage(2);
    FakeRecorder recorder{fake_clock(timeline), storage};

    REQUIRE(recorder.mark("src", "before").has_value());
    CHECK_FALSE(recorder.is_finished());
    recorder.finish();
    recorder.finish();
    CHECK(recorder.is_finished());

    CHECK(error_of(recorder.mark("src", "after")) == Status::invalid_state);
    const auto snap = recorder.snapshot().value();
    CHECK(snap.events.size() == 1);
    CHECK(snap.dropped == 0);  // a mark on a closed run is not a drop
}

TEST_CASE("snapshot is unavailable until finish") {
    FakeTimeline timeline;
    std::vector<Event> storage(1);
    FakeRecorder recorder{fake_clock(timeline), storage};
    CHECK(error_of(recorder.snapshot()) == Status::invalid_state);
}

TEST_CASE("clock reads keep working after finish") {
    FakeTimeline timeline;
    std::vector<Event> storage(1);
    FakeRecorder recorder{fake_clock(timeline), storage};
    recorder.finish();
    timeline.set(77);
    CHECK(recorder.now_ns().value() == 77);
    CHECK(recorder.backend_name() == "fake");
}

TEST_CASE("concurrent producers: every accepted mark appears exactly once") {
    constexpr int kThreads = 4;
    constexpr int kMarksPerThread = 2'000;
    constexpr std::size_t kCapacity = 5'000;  // smaller than 8'000 attempts

    FakeTimeline timeline;
    std::vector<Event> storage(kCapacity);
    FakeRecorder recorder{fake_clock(timeline), storage};

    std::atomic<int> accepted_calls{0};
    std::atomic<int> full_calls{0};
    {
        /// uses std::thread instead of std::jthread to maintain compatibility
        /// with Xcode 16, which provides std::jthread with -fexperimental-library
        std::vector<std::thread> producers;
        for (int t = 0; t < kThreads; ++t) {
            producers.emplace_back([&, t] {
                const std::string source = "producer" + std::to_string(t);
                for (int i = 0; i < kMarksPerThread; ++i) {
                    timeline.advance(1);
                    const auto r = recorder.mark(source, "e" + std::to_string(i));
                    if (r) {
                        ++accepted_calls;
                    } else if (r.error() == Status::buffer_full) {
                        ++full_calls;
                    }
                }
            });
        }
        for (auto& producer : producers) producer.join();
    }
    recorder.finish();

    const auto snap = recorder.snapshot().value();
    CHECK(snap.events.size() == kCapacity);
    CHECK(accepted_calls.load() == static_cast<int>(kCapacity));
    CHECK(full_calls.load() == kThreads * kMarksPerThread - static_cast<int>(kCapacity));
    CHECK(snap.dropped == static_cast<std::uint64_t>(full_calls.load()));

    std::set<std::pair<std::string, std::string>> seen;
    for (std::size_t i = 0; i < snap.events.size(); ++i) {
        const Event& e = snap.events[i];
        REQUIRE(e.seq == i + 1);
        REQUIRE(seen.emplace(std::string{e.source.view()}, std::string{e.event.view()}).second);
    }
}

TEST_CASE("finish racing with producers: results stay consistent") {
    FakeTimeline timeline;
    std::vector<Event> storage(100'000);
    FakeRecorder recorder{fake_clock(timeline), storage};

    std::atomic<bool> started{false};
    std::atomic<int> accepted_calls{0};
    std::atomic<int> full_calls{0};
    std::atomic<bool> unexpected_error{false};  // Catch2 assertions are not thread-safe
    {
        std::thread producer([&] {
            for (;;) {
                const auto r = recorder.mark("src", "ev");
                started = true;
                if (r) {
                    ++accepted_calls;
                } else if (r.error() == Status::buffer_full) {
                    /// producer can fill the buffer before finish() wins the lock
                    /// keep going until the run closes
                    ++full_calls;
                } else {
                    unexpected_error = r.error() != Status::invalid_state;
                    break;  // run closed; stop producing
                }
            }
        });
        while (!started) {
            std::this_thread::yield();
        }
        recorder.finish();
        producer.join();
    }

    CHECK_FALSE(unexpected_error.load());
    const auto snap = recorder.snapshot().value();
    CHECK(snap.events.size() == static_cast<std::size_t>(accepted_calls.load()));
    CHECK(snap.dropped == static_cast<uint64_t>(full_calls.load()));
}
