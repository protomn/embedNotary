#pragma once

// this is a desktop backend. NOT FOR MCU builds, the code below references <chrono>'s std::chrono::steady_clock

#include <chrono>
#include <cstdint>
#include <string_view>
#include <type_traits>

#include "../conversion.hpp"

namespace runclock
{
    struct SteadySource
    {
        using clock = std::chrono::steady_clock;

        static_assert(clock::is_steady);
        static_assert(std::is_integral_v<clock::rep> && std::is_signed_v<clock::rep> &&
                      sizeof(clock::rep) == sizeof(int64_t),
                      "steady_clock must count in a signed 64-bit integer.");

        static constexpr std::string_view backend_name = "std::chrono::steady_clock";

        int64_t now_ticks() const noexcept
        {
            return static_cast<int64_t>(clock::now().time_since_epoch().count());
        }

        TickPeriod period() const noexcept
        {
            return {static_cast<int64_t>(clock::period::num),
                    static_cast<int64_t>(clock::period::den)};
        }
    };
}   // namespace runclock
