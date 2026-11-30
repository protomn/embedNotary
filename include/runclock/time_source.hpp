#pragma once

#include <concepts>
#include <cstdint>
#include <string_view>
#include <type_traits>

#include "conversion.hpp"

namespace runclock
{
    /// new platform must only provide a time source
    /// implementation:
    /// now_ticks() returns a raw counter reading as int64_t. Readings are
    /// non-decreasing for the life of the source. Equal readings are allowed.
    /// Narrower hardware counters (int32_t) must be widened and wrap corrected
    /// by the backend before they reach the here.
    /// It may be called concurrently by every producer context the platform
    /// uses, never blocks, only allocates and throws
    /// period() returns the nominal seconds per tick ratio, which remains constant
    /// for the source's lifetime
    /// backend_name is a stable identifier written to run.json

    template <class S>
    concept TimeSource = 
        std::is_nothrow_copy_constructible_v<S> &&
        std::is_nothrow_move_constructible_v<S> &&
        requires(const S& source)
        {
            { source.now_ticks() } noexcept -> std::same_as<int64_t>;
            { source.period() } noexcept -> std::same_as<TickPeriod>;
            { S::backend_name } -> std::convertible_to<std::string_view>;
        };
}   // namespace runclock