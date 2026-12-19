#include <array>
#include <cinttypes>
#include <cstdio>
#include <string_view>

#include "embednotary/backends/esp_idf.hpp"
#include "embednotary/recorder.hpp"
#include "embednotary/transcript.hpp"
#include "esp_random.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

namespace {
using ESPRecorder =
    embednotary::Recorder<embednotary::ESPTimerSource, embednotary::ESPCriticalLock>;

std::array<embednotary::Event, 64> storage{};

void report(std::string_view what, embednotary::Status status) {
    const auto why = embednotary::to_string(status);
    std::printf("%.*s failed: %.*s\n", static_cast<int>(what.size()), what.data(),
                static_cast<int>(why.size()), why.data());
}

void mark(ESPRecorder& recorder, std::string_view source, std::string_view event) {
    if (const auto t = recorder.mark(source, event); !t) report("mark", t.error());
}

/// fresh id per boot
embednotary::Label random_id(const char* prefix) {
    std::array<char, 32> text{};
    std::snprintf(text.data(), text.size(), "%s-%08" PRIx32 "%08" PRIx32, prefix, esp_random(),
                  esp_random());

    return *embednotary::Label::make(text.data());
}

struct ConsoleSink {
    void operator()(std::string_view line) const noexcept {
        std::fwrite(line.data(), 1, line.size(), stdout);
    }
};
}  // namespace

extern "C" void app_main(void) {
    auto clock = embednotary::RunClock<embednotary::ESPTimerSource>::create();
    if (!clock) {
        report("clock", clock.error());
        return;
    }
    ESPRecorder recorder{std::move(*clock), storage};

    mark(recorder, "bench_sim", "remote_link_lost");
    vTaskDelay(pdMS_TO_TICKS(40));
    mark(recorder, "bench_sim", "traction_inhibited");
    vTaskDelay(pdMS_TO_TICKS(200));
    mark(recorder, "brake_rig", "brake_applied");
    recorder.finish();

    ConsoleSink sink;
    const auto status =
        embednotary::write_transcript(recorder, random_id("run"), random_id("clock"), sink);
    std::fflush(stdout);
    if (status != embednotary::Status::ok) report("transcript", status);
}
