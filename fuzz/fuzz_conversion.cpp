/// TickConverter against 128-bit math

#include <cstddef>
#include <cstdint>
#include <numeric>

#include "embednotary/conversion.hpp"
#include "embednotary/status.hpp"
#include "fuzz_support.hpp"

extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size) {
    using embednotary::Status;
    using embednotary::fuzz::check;

    embednotary::fuzz::FuzzInput input(data, size);
    const auto num = input.take<int64_t>();
    const auto den = input.take<int64_t>();

    const auto converter = embednotary::TickConverter::make({num, den});
    if (num <= 0 || den <= 0) {
        check(!converter && converter.error() == Status::invalid_argument);
        return 0;
    }
    if (!converter) {
        check(converter.error() == Status::out_of_range);
        return 0;
    }

    const int64_t g = std::gcd(num, den);
    check(converter->period() == embednotary::TickPeriod{num / g, den / g});

    while (!input.empty()) {
        const auto ticks = input.take<int64_t>();
        const auto ns = converter->to_ns(ticks);
        if (ticks < 0) {
            check(!ns && ns.error() == Status::out_of_range);
            continue;
        }

        const auto expected = embednotary::fuzz::reference_to_ns(num, den, ticks);
        if (expected) {
            check(ns.has_value() && *ns == *expected);
        } else {
            check(!ns && ns.error() == Status::out_of_range);
        }
    }
    return 0;
}
