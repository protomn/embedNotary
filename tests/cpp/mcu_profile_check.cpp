#include <cstdint>
#include <string_view>

#include "../include/runclock/conversion.hpp"
#include "../include/runclock/run_clock.hpp"
#include "../include/runclock/status.hpp"
#include "../include/runclock/time_source.hpp"

namespace mcu_profile_check
{
    struct RegisterSource
    {
        static constexpr std::string_view backend_name = "mcu_profile_check";

        int64_t now_ticks() const noexcept { return counter; }
        runclock::TickPeriod period() const noexcept { return {1, 24'000'000}; }

        static inline int64_t counter = 0;
    };

    static_assert(runclock::TimeSource<RegisterSource>);
}   // namespace mcu_profile_check

// compiles every number under the restricted flag
template class runclock::RunClock<mcu_profile_check::RegisterSource>;