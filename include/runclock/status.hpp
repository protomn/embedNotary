#pragma once

#include <cstdint>
#include <string_view>

namespace runclock
{
    // Standard numeric values part of the public contract: Python, logs, and any
    // future C or MCU consumer see them. Append new codes, DO NOT RENUMBER!
    enum class Status : std::uint32_t
    {
        ok = 0,
        invalid_argument = 1,       // bad label, zero capacity, invalid period, null input
        invalid_state = 2,          // something that shouldn't happen
        buffer_full = 3,            // event rejected, counted as dropped
        out_of_range = 4,           // bad index, or timestamp cannot fit inside int64_t ns (shouldn't happen, edge case)
        allocation_failure = 5,
        clock_fault = 6,            // backend contract broken
        internal_error = 7,         // unexpected native failure caught at boundary
    };

    constexpr std::string_view to_string(Status s) noexcept
    {
        switch (s)
        {
            case Status::ok:                    return "ok";
            case Status::invalid_argument:      return "invalid_argument";
            case Status::invalid_state:         return "invalid_state";
            case Status::buffer_full:           return "buffer_full";
            case Status::out_of_range:          return "out_of_range";
            case Status::allocation_failure:    return "allocation_failure";
            case Status::clock_fault:           return "clock_fault";
            case Status::internal_error:        return "internal_error";
        }

        return "unknown";
    }
} // namespace runclock
