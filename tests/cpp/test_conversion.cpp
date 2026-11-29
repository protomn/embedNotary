
#include <catch2/catch_test_macros.hpp>

#include <cstdint>
#include <expected>
#include <limits>

#include "../../include/runclock/conversion.hpp"

using runclock::Status;
using runclock::TickConverter;
using runclock::TickPeriod;

namespace
{
    constexpr int64_t kMax = std::numeric_limits<int64_t>::max();

    /// fail the test if the result holds a value, else return its error
    template <class T>
    Status error_of(const std::expected<T, Status>& result)
    {
        REQUIRE_FALSE(result.has_value());
        return result.error();
    }

    TickConverter make_or_fail(TickPeriod period)
    {
        auto converter = TickConverter::make(period);
        REQUIRE(converter.has_value());
        return *converter;
    }
}   // namespace

/// compile time proof that conversion works in constexpr
static_assert(TickConverter::make({1, 1'000'000'000}) -> to_ns(5) == 5);

TEST_CASE("nanosecond period converts one to one")
{
    const auto c = make_or_fail({1, 1'000'000'000});
    CHECK(c.to_ns(0).value() == 0);
    CHECK(c.to_ns(1).value() == 1);
    CHECK(c.to_ns(1'000'000'000).value() == 1'000'000'000);
    CHECK(c.to_ns(kMax).value() == kMax);
}

TEST_CASE("24 MHz MCU timer converts exactly and rounds down")
{
    const auto c = make_or_fail({1, 24'000'000});
    CHECK(c.to_ns(1).value() == 41);       // 41.67 ns, floored
    CHECK(c.to_ns(3).value() == 125);
    CHECK(c.to_ns(24'000'000).value() == 1'000'000'000);
    CHECK(c.to_ns(3 * (kMax / 125)).value() == kMax / 125 * 125);
    CHECK(error_of(c.to_ns(kMax)) == Status::out_of_range);

    const TickPeriod want{1, 24'000'000};
    CHECK(c.period() == want);
}

TEST_CASE("100 ns period overflows exactly at the int64 boundary") {
    const auto c = make_or_fail({1, 10'000'000});
    CHECK(c.to_ns(1).value() == 100);
    CHECK(c.to_ns(kMax / 100).value() == kMax / 100 * 100);
    CHECK(error_of(c.to_ns(kMax / 100 + 1)) == Status::out_of_range);
}

TEST_CASE("period is stored reduced") {
    const TickPeriod want{1, 1'000'000'000};
    CHECK(make_or_fail({2, 2'000'000'000}).period() == want);
}

TEST_CASE("invalid periods are rejected") {
    CHECK(error_of(TickConverter::make({0, 1})) == Status::invalid_argument);
    CHECK(error_of(TickConverter::make({1, 0})) == Status::invalid_argument);
    CHECK(error_of(TickConverter::make({-1, 1})) == Status::invalid_argument);
    CHECK(error_of(TickConverter::make({kMax, 1})) == Status::out_of_range);
}

TEST_CASE("negative elapsed ticks are rejected") {
    const auto c = make_or_fail({1, 1'000'000'000});
    CHECK(error_of(c.to_ns(-1)) == Status::out_of_range);
}
