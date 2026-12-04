#include <array>
#include <cstdint>
#include <string_view>

#include "runclock/conversion.hpp"
#include "runclock/event.hpp"
#include "runclock/label.hpp"
#include "runclock/lock.hpp"
#include "runclock/recorder.hpp"
#include "runclock/run_clock.hpp"
#include "runclock/status.hpp"
#include "runclock/time_source.hpp"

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

    /// statically allocated event storage
    inline std::array<runclock::Event, 32> event_buffer{};
}   // namespace mcu_profile_check

// compiles every number under the restricted flag
template class runclock::RunClock<mcu_profile_check::RegisterSource>;
template class runclock::Recorder<mcu_profile_check::RegisterSource, runclock::NullLock>;