#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <mutex>
#include <string>
#include <string_view>
#include <vector>

#include "embednotary/backends/fake.hpp"
#include "embednotary/recorder.hpp"
#include "embednotary/transcript.hpp"

using embednotary::Event;
using embednotary::FakeSource;
using embednotary::FakeTimeline;
using embednotary::Label;
using embednotary::Recorder;
using embednotary::RunClock;
using embednotary::Status;
using embednotary::write_transcript;

namespace {
using FakeRecorder = Recorder<FakeSource, std::mutex>;

constexpr int64_t kMs = 1'000'000;

struct Lines {
    std::vector<std::string> lines;
    void operator()(std::string_view line) { lines.emplace_back(line); }
};

RunClock<FakeSource> fake_clock(const FakeTimeline& timeline) {
    auto clock = RunClock<FakeSource>::create(FakeSource{timeline});
    REQUIRE(clock.has_value());
    return *clock;
}

Label label(std::string_view text) {
    const auto made = Label::make(text);
    REQUIRE(made.has_value());
    return *made;
}

/// checks a line's frame and checksum, returns the text the checksum covers
std::string body_of(const std::string& line) {
    constexpr size_t kTail = 11;  // " *", 8 hex digits, "\n"
    REQUIRE(line.size() > kTail);
    REQUIRE(line.starts_with(embednotary::kTranscriptTag));
    REQUIRE(line.substr(line.size() - kTail, 2) == " *");
    REQUIRE(line.back() == '\n');

    std::string body = line.substr(0, line.size() - kTail);
    std::array<char, 9> hex{};
    std::snprintf(hex.data(), hex.size(), "%08x",
                  static_cast<unsigned>(embednotary::detail::crc32(body)));
    CHECK(line.substr(line.size() - 9, 8) == std::string_view{hex.data(), 8});
    return body;
}

std::vector<std::string> bodies(const Lines& sink) {
    std::vector<std::string> out;
    for (const auto& line : sink.lines) out.push_back(body_of(line));
    return out;
}
}  // namespace

TEST_CASE("crc32 is zlib's CRC-32") {
    STATIC_REQUIRE(embednotary::detail::crc32("") == 0u);
    STATIC_REQUIRE(embednotary::detail::crc32("123456789") == 0xCBF4'3926u);
}

TEST_CASE("a transcript has begin, every event in seq order, then end") {
    FakeTimeline timeline;
    std::vector<Event> storage(8);
    FakeRecorder recorder{fake_clock(timeline), storage};

    timeline.set(100 * kMs);
    REQUIRE(recorder.mark("bench_sim", "remote_link_lost").has_value());
    timeline.set(140 * kMs);
    REQUIRE(recorder.mark("bench_sim", "traction_inhibited").has_value());
    timeline.set(345 * kMs);
    REQUIRE(recorder.mark("brake_rig", "brake_applied").has_value());
    recorder.finish();

    Lines sink;
    REQUIRE(write_transcript(recorder, label("r1"), label("c1"), sink) == Status::ok);
    CHECK(bodies(sink) == std::vector<std::string>{
                              "@EN1 begin r1 c1 fake 1 1000000000 8",
                              "@EN1 event 1 100000000 bench_sim remote_link_lost",
                              "@EN1 event 2 140000000 bench_sim traction_inhibited",
                              "@EN1 event 3 345000000 brake_rig brake_applied",
                              "@EN1 end 3 0",
                          });
}

TEST_CASE("the end line counts drops") {
    FakeTimeline timeline;
    std::vector<Event> storage(1);
    FakeRecorder recorder{fake_clock(timeline), storage};

    REQUIRE(recorder.mark("a", "x").has_value());
    CHECK_FALSE(recorder.mark("a", "y").has_value());
    recorder.finish();

    Lines sink;
    REQUIRE(write_transcript(recorder, label("r1"), label("c1"), sink) == Status::ok);
    const auto b = bodies(sink);
    REQUIRE(b.size() == 3);
    CHECK(b.front() == "@EN1 begin r1 c1 fake 1 1000000000 1");
    CHECK(b.back() == "@EN1 end 1 1");
}

TEST_CASE("an unfinished run has no transcript") {
    FakeTimeline timeline;
    std::vector<Event> storage(4);
    FakeRecorder recorder{fake_clock(timeline), storage};
    REQUIRE(recorder.mark("a", "x").has_value());

    Lines sink;
    CHECK(write_transcript(recorder, label("r1"), label("c1"), sink) == Status::invalid_state);
    CHECK(sink.lines.empty());
}

TEST_CASE("empty ids are rejected before anything is written") {
    FakeTimeline timeline;
    std::vector<Event> storage(4);
    FakeRecorder recorder{fake_clock(timeline), storage};
    recorder.finish();

    Lines sink;
    CHECK(write_transcript(recorder, Label{}, label("c1"), sink) == Status::invalid_argument);
    CHECK(write_transcript(recorder, label("r1"), Label{}, sink) == Status::invalid_argument);
    CHECK(sink.lines.empty());
}

TEST_CASE("the longest labels and the largest timestamp fit in a line") {
    const std::string longest(63, 'a');
    FakeTimeline timeline;
    std::vector<Event> storage(1);
    FakeRecorder recorder{fake_clock(timeline), storage};

    timeline.set(std::numeric_limits<int64_t>::max());
    REQUIRE(recorder.mark(longest, longest).has_value());
    recorder.finish();

    Lines sink;
    REQUIRE(write_transcript(recorder, label(longest), label(longest), sink) == Status::ok);
    const auto b = bodies(sink);
    REQUIRE(b.size() == 3);
    CHECK(b[1] == "@EN1 event 1 9223372036854775807 " + longest + " " + longest);
    for (const auto& line : sink.lines) CHECK(line.size() <= embednotary::kMaxTranscriptLine);
}
