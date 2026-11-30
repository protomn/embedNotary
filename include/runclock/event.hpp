#pragma once

#include <cstdint>

#include "conversion.hpp"
#include "label.hpp"

namespace runclock
{
    /// one accepted observation
    /// seq starts at 1 and gives the order in which the recorder accepts events
    /// no sub-tick information is stored
    struct Event
    {
        Nanoseconds t_ns{};
        uint64_t seq{};
        Label source;
        Label event;
    };
}   // namespace runclock