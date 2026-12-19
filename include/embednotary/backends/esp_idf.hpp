#pragma once

/// ESP-IDF backend for every chip supported by ESP-IDF 5.x (Xtensa: ESP32, S2, S3;
/// RISC-V: C2, C3, C5, C6, H2, P4). Needs ESP-IDF headers.
//
/// esp_timer counts microseconds since boot in a signed 64-bit int. One hardware
/// timer serves every core. Readings taken on either core compare directly.
/// Safe to call from tasks and ISRs, not set or slewed by anything.

/// WARNING: light sleep breaks the drift bound. On wake, ESP-IDF moves esp_timer
/// forward by the sleep time measured on the RTC slow clock, which can be off by
/// percent, not ppm. Keep power management and light sleep off during a run.

#include <cstdint>
#include <string_view>

#include "../conversion.hpp"
#include "../lock.hpp"
#include "../time_source.hpp"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"

namespace embednotary {
struct ESPTimerSource {
    static constexpr std::string_view backend_name = "esp_timer";

    int64_t now_ticks() const noexcept { return esp_timer_get_time(); }
    TickPeriod period() const noexcept { return {1, 1'000'000}; }
};

/// takes spinlock and masks interrupts on this core
/// usable from tasks and ISRs on either core
class ESPCriticalLock {
public:
    void lock() noexcept { portENTER_CRITICAL_SAFE(&mux_); }
    void unlock() noexcept { portEXIT_CRITICAL_SAFE(&mux_); }

private:
    portMUX_TYPE mux_ = portMUX_INITIALIZER_UNLOCKED;
};

static_assert(TimeSource<ESPTimerSource>);
static_assert(Lockable<ESPCriticalLock>);
}  // namespace embednotary
