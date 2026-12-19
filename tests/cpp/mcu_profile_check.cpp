#include <array>
#include <cstdint>
#include <string_view>

#include "embednotary/conversion.hpp"
#include "embednotary/event.hpp"
#include "embednotary/label.hpp"
#include "embednotary/lock.hpp"
#include "embednotary/recorder.hpp"
#include "embednotary/run_clock.hpp"
#include "embednotary/status.hpp"
#include "embednotary/time_source.hpp"
#include "embednotary/transcript.hpp"

namespace mcu_profile_check {
struct RegisterSource {
    static constexpr std::string_view backend_name = "mcu_profile_check";

    int64_t now_ticks() const noexcept { return counter; }
    embednotary::TickPeriod period() const noexcept { return {1, 24'000'000}; }

    static inline int64_t counter = 0;
};

static_assert(embednotary::TimeSource<RegisterSource>);

/// statically allocated event storage
inline std::array<embednotary::Event, 32> event_buffer{};

struct DiscardSink {
    void operator()(std::string_view) const noexcept {}
};
}  // namespace mcu_profile_check

// compiles every number under the restricted flag
template class embednotary::RunClock<mcu_profile_check::RegisterSource>;
template class embednotary::Recorder<mcu_profile_check::RegisterSource, embednotary::NullLock>;
template embednotary::Status embednotary::write_transcript(
    const embednotary::Recorder<mcu_profile_check::RegisterSource, embednotary::NullLock>&,
    const embednotary::Label&, const embednotary::Label&, mcu_profile_check::DiscardSink&);
