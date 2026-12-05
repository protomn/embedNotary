#include <array>
#include <cstddef>
#include <cstdint>
#include <expected>
#include <limits>
#include <string_view>
#include <vector>

#include "embednotary/backends/fake.hpp"
#include "embednotary/event.hpp"
#include "embednotary/label.hpp"
#include "embednotary/lock.hpp"
#include "embednotary/recorder.hpp"
#include "embednotary/run_clock.hpp"
#include "embednotary/status.hpp"
#include "fuzz_support.hpp"

namespace {
using embednotary::Nanoseconds;
using embednotary::Status;
using embednotary::fuzz::check;

constexpr size_t kMaxCapacity{32};
constexpr size_t kMaxOperations{512};
constexpr std::array<std::string_view, 4> kLabels{"axle", "gate-1", "S.2_b", "0"};

struct ModelEvent {
    Nanoseconds t_ns;
    std::string_view source;
    std::string_view event;
};

/// what the recorder must do, kept with ordinary containers
struct Model {
    int64_t num;
    int64_t den;
    int64_t origin;
    int64_t ticks;
    size_t capacity;
    std::vector<ModelEvent> accepted;
    uint64_t dropped{};
    bool finished{false};

    std::expected<Nanoseconds, Status> now_ns() const {
        if (ticks < origin) return std::unexpected(Status::clock_fault);
        if (origin < 0 && ticks > std::numeric_limits<int64_t>::max() + origin)
            return std::unexpected(Status::out_of_range);
        const auto ns = embednotary::fuzz::reference_to_ns(num, den, ticks - origin);
        if (!ns) return std::unexpected(Status::out_of_range);
        return *ns;
    }

    std::expected<Nanoseconds, Status> mark(std::string_view source, std::string_view event) {
        if (!embednotary::fuzz::reference_is_label(source) ||
            !embednotary::fuzz::reference_is_label(event))
            return std::unexpected(Status::invalid_argument);
        if (finished) return std::unexpected(Status::invalid_state);

        const auto t = now_ns();
        if (!t) {
            ++dropped;
            return t;
        }
        if (accepted.size() == capacity) {
            ++dropped;
            return std::unexpected(Status::buffer_full);
        }
        accepted.push_back({*t, source, event});
        return t;
    }
};
}  // namespace

extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size) {
    embednotary::fuzz::FuzzInput input(data, size);

    // small periods, so most inputs get past TickConverter::make
    const int64_t num = int64_t{input.take<uint16_t>()} + 1;
    const int64_t den = int64_t{input.take<uint32_t>()} + 1;
    const auto capacity = static_cast<size_t>(input.take<uint8_t>()) % (kMaxCapacity + 1);
    const auto start = input.take<int64_t>();

    embednotary::FakeTimeline timeline({num, den}, start);
    auto clock =
        embednotary::RunClock<embednotary::FakeSource>::create(embednotary::FakeSource{timeline});
    if (!clock) {
        check(clock.error() == Status::out_of_range);
        return 0;
    }

    std::vector<embednotary::Event> storage(capacity);
    embednotary::Recorder<embednotary::FakeSource, embednotary::NullLock> recorder(*clock, storage);
    Model model{num, den, start, start, capacity, {}};

    for (size_t step{}; step < kMaxOperations && !input.empty(); ++step) {
        switch (input.take<uint8_t>() % 6) {
            case 0: {  // forward, wrapping like the atomic counter does
                const auto delta = input.take<uint32_t>();
                timeline.advance(delta);
                model.ticks = static_cast<int64_t>(static_cast<uint64_t>(model.ticks) + delta);
                break;
            }
            case 1: {  // anywhere, including backwards (a broken backend)
                const auto ticks = input.take<int64_t>();
                timeline.set(ticks);
                model.ticks = ticks;
                break;
            }
            case 2: {  // known-good labels
                const auto source = kLabels[input.take<uint8_t>() % kLabels.size()];
                const auto event = kLabels[input.take<uint8_t>() % kLabels.size()];
                check(recorder.mark(source, event) == model.mark(source, event));
                break;
            }
            case 3: {  // arbitrary bytes as labels
                const auto source = input.take_text(70);
                const auto event = input.take_text(70);
                check(recorder.mark(source, event) == model.mark(source, event));
                break;
            }
            case 4:
                recorder.finish();
                model.finished = true;
                break;
            default:
                check(recorder.now_ns() == model.now_ns());
                check(recorder.is_finished() == model.finished);
                check(recorder.snapshot().has_value() == model.finished);
                break;
        }
    }

    recorder.finish();
    const auto snapshot = recorder.snapshot();
    check(snapshot.has_value());
    check(snapshot->dropped == model.dropped);
    check(snapshot->events.size() == model.accepted.size());
    for (size_t i{}; i < model.accepted.size(); ++i) {
        const auto& got = snapshot->events[i];
        const auto& want = model.accepted[i];
        check(got.seq == i + 1);
        check(got.t_ns == want.t_ns);
        check(got.source.view() == want.source);
        check(got.event.view() == want.event);
    }
    return 0;
}
