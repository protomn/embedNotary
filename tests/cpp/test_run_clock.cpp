#include <catch2/catch_test_macros.hpp>

#include <cstdint>
#include <limits>
#include <expected>
#include <string_view>

#include "../include/runclock/backends/fake.hpp"
#include "../include/runclock/backends/steady.hpp"
#include "../include/runclock/run_clock.hpp"
#include "../include/runclock/time_source.hpp"
#include "runclock/conversion.hpp"
#include "runclock/status.hpp"

using runclock::FakeSource;
using runclock::FakeTimeline;
using runclock::RunClock;
using runclock::Status;
using runclock::SteadySource;
using runclock::TickPeriod;
using runclock::TimeSource;

namespace
{
    constexpr int64_t kMin = std::numeric_limits<int64_t>::min();
    constexpr int64_t kMax = std::numeric_limits<int64_t>::max();
    constexpr TickPeriod kNanosecond{1, 1'000'000'000};

    template <class T>
    Status error_of(const std::expected<T, Status>& result)
    {
        REQUIRE_FALSE(result.has_value());
        return result.error();
    }

    RunClock<FakeSource> fake_clock(const FakeTimeline& timeline)
    {
        auto clock = RunClock<FakeSource>::create(FakeSource{timeline});
        REQUIRE(clock.has_value());
        return *clock;
    }
} // namespace

namespace concept_checks
{
    /// if a source's read throws, it is rejected at compile time
    struct ThrowingSource
    {
        static constexpr std::string_view backend_name = "throwing";
        int64_t now_ticks() const { return 0; }
        TickPeriod period() const noexcept { return {1, 1'000'000'000}; }
    };
}   // namespace concept_checks

static_assert(TimeSource<SteadySource>);
static_assert(TimeSource<FakeSource>);
static_assert(!TimeSource<concept_checks::ThrowingSource>);
static_assert(!TimeSource<int>);

TEST_CASE("origin is captured at creation, not at zero ticks") {
    FakeTimeline timeline{kNanosecond, 1'000};
    const auto clock = fake_clock(timeline);

    CHECK(clock.now_ns().value() == 0);
    timeline.set(1'001);
    CHECK(clock.now_ns().value() == 1);
    timeline.set(1'000 + 345'000'000);
    CHECK(clock.now_ns().value() == 345'000'000);
}

TEST_CASE("repeated reads without a tick are equal") {
    FakeTimeline timeline{kNanosecond, 42};
    const auto clock = fake_clock(timeline);
    timeline.advance(7);
    CHECK(clock.now_ns().value() == 7);
    CHECK(clock.now_ns().value() == 7);
}

TEST_CASE("non-nanosecond backend is converted after subtracting the origin") {
    const TickPeriod mhz24{1, 24'000'000};
    FakeTimeline timeline{mhz24, 5};
    const auto clock = fake_clock(timeline);

    timeline.advance(24'000'000);
    CHECK(clock.now_ns().value() == 1'000'000'000);
    CHECK(clock.period() == mhz24);
    CHECK(clock.backend_name() == "fake");
}

TEST_CASE("a backward step is a clock fault") {
    FakeTimeline timeline{kNanosecond, 1'000};
    const auto clock = fake_clock(timeline);
    timeline.set(999);
    CHECK(error_of(clock.now_ns()) == Status::clock_fault);
}

TEST_CASE("elapsed ticks that overflow int64 are out of range") {
    FakeTimeline timeline{kNanosecond, kMin};
    const auto clock = fake_clock(timeline);
    timeline.set(-1);
    CHECK(clock.now_ns().value() == kMax);  // largest representable elapsed time
    timeline.set(0);
    CHECK(error_of(clock.now_ns()) == Status::out_of_range);
}

TEST_CASE("an invalid backend period fails creation") {
    FakeTimeline timeline{{0, 1}, 0};
    CHECK(error_of(RunClock<FakeSource>::create(FakeSource{timeline})) ==
          Status::invalid_argument);
}

TEST_CASE("independent clocks have independent origins") {
    FakeTimeline timeline{kNanosecond, 0};
    const auto first = fake_clock(timeline);
    timeline.set(500);
    const auto second = fake_clock(timeline);
    timeline.set(800);
    CHECK(first.now_ns().value() == 800);
    CHECK(second.now_ns().value() == 300);
}

TEST_CASE("steady clock smoke test: valid period and nondecreasing reads") {
    const auto created = RunClock<SteadySource>::create();
    REQUIRE(created.has_value());
    const auto& clock = *created;

    const auto period = clock.period();
    CHECK(period.num > 0);
    CHECK(period.den > 0);
    CHECK(clock.backend_name() == "std::chrono::steady_clock");

    std::int64_t previous = clock.now_ns().value();
    CHECK(previous >= 0);
    for (int i = 0; i < 100'000; ++i) {
        const std::int64_t now = clock.now_ns().value();
        REQUIRE(now >= previous);
        previous = now;
    }
}