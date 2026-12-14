#include <cinttypes>
#include <cstdio>

#include "embednotary/backends/esp_idf.hpp"
#include "embednotary/recorder.hpp"

using ESPRecorder =
    embednotary::Recorder<embednotary::ESPTimerSource, embednotary::ESPCriticalLock>;
static_assert(sizeof(ESPRecorder) > 0);  /// recorder accepts this backend and lock

extern "C" void app_main(void) {
    embednotary::ESPTimerSource source{};
    int64_t previous = source.now_ticks();

    for (int i{}; i < 5; ++i) {
        const int64_t now = source.now_ticks();
        std::printf("esp_timer %" PRId64 " us (+%" PRId64 ")\n", now, now - previous);
        previous = now;
    }
}
