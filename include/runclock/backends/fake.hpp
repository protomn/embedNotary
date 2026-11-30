#pragma once

/// test and demo backend, lets a test place the clock at exact tick values
/// uses std::atomic<int64_t>, not suitable for MCU builds

#include <atomic>
#include <cstdint>
#include <string_view>

#include "../conversion.hpp"

namespace runclock
{
    /// a fake hardware counter, must outlive every FakeSource,
    /// and hence, the clock that refers to it
    class FakeTimeline
    {
        public:
            explicit FakeTimeline(TickPeriod period = {1, 1'000'000'000},
                                  int64_t start_ticks = 0) noexcept
                : ticks_(start_ticks), period_(period) {}

            void set(int64_t ticks) noexcept { ticks_.store(ticks); }
            void advance(int64_t delta) noexcept { ticks_.fetch_add(delta); }
            int64_t read() const noexcept { return ticks_.load(); }
            TickPeriod period() const noexcept { return period_; }

        private:
            std::atomic<int64_t> ticks_;
            TickPeriod period_;
    };

    class FakeSource
    {
        public:
            static constexpr std::string_view backend_name = "fake";

            explicit FakeSource(const FakeTimeline& timeline) noexcept : timeline_(&timeline) {}

            int64_t now_ticks() const noexcept { return timeline_->read(); }
            TickPeriod period() const noexcept { return timeline_->period(); }

        private:
            const FakeTimeline* timeline_;
    };
}   // namespace runclock