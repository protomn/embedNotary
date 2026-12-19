#pragma once

/// A finished run as text lines, for boards whose only way out is the console.
//
/// Every line is ASCII, starts with "@EN1" and ends with "*".
//
///     @EN1 begin <run_id> <clock_id> <backend> <period_num> <period_den> <capacity> *<crc>
///     @EN1 event <seq> <t_ns> <source> <event> *<crc>     ; one per accepted event, in
///     sequential order
///     @EN1 end <accepted> <dropped> *<crc>
//
/// Other console outputs may sit in between lines. Host skips anything
/// without the tag, checksum catches corrupted lines.

#include <array>
#include <charconv>
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <string_view>
#include <system_error>

#include "label.hpp"
#include "lock.hpp"
#include "recorder.hpp"
#include "status.hpp"
#include "time_source.hpp"

namespace embednotary {
inline constexpr std::string_view kTranscriptTag = "@EN1 ";

inline constexpr size_t kMaxTranscriptLine{320};

/// called once per line
template <class S>
concept LineSink = std::invocable<S&, std::string_view>;

namespace detail {
/// CRC-32/ISO-HDLC
constexpr uint32_t crc32(std::string_view bytes) noexcept {
    uint32_t crc = 0xFFFF'FFFFu;
    for (const char c : bytes) {
        crc ^= static_cast<uint8_t>(c);
        for (int bit{}; bit < 8; ++bit) crc = (crc >> 1) ^ (0xEDB8'8320u & (0u - (crc & 1u)));
    }

    return ~crc;
}

static_assert(crc32("123456789") == 0xCBF4'3926u, "CRC-32 check value");

/// lines split on spaces
constexpr bool is_transcript_token(std::string_view text) noexcept {
    if (text.empty() || text.size() > kMaxLabelLength) return false;

    for (const char c : text) {
        if (c <= ' ' || c > '~') return false;
    }

    return true;
}

class TranscriptLine {
public:
    TranscriptLine() noexcept { append(kTranscriptTag); }

    void word(std::string_view text) noexcept {
        append(text);
        append(" ");
    }

    template <std::integral T>
    void number(T value) noexcept {
        std::array<char, 24> digits{};
        const auto [end, error] =
            std::to_chars(digits.data(), digits.data() + digits.size(), value);
        if (error != std::errc{}) {
            overflow_ = true;
            return;
        }

        word({digits.data(), static_cast<size_t>(end - digits.data())});
    }

    /// false: line did not fit and nothing was written
    template <class Sink>
    bool emit(Sink& sink) {
        uint32_t crc = crc32({chars_.data(), size_ - 1});
        append("*");

        constexpr std::string_view kHex = "0123456789abcdef";
        std::array<char, 8> hex{};

        for (size_t i{hex.size()}; i-- > 0;) {
            hex[i] = kHex[crc & 0xFu];
            crc >>= 4;
        }

        append({hex.data(), hex.size()});
        append("\n");

        if (overflow_) return false;
        sink(std::string_view{chars_.data(), size_});
        return true;
    }

private:
    void append(std::string_view text) noexcept {
        if (text.size() > chars_.size() - size_) {
            overflow_ = true;
            return;
        }

        for (const char c : text) chars_[size_++] = c;
    }

    std::array<char, kMaxTranscriptLine> chars_{};
    size_t size_{};
    bool overflow_{false};
};
}  // namespace detail

/// write a finished run to sink, one line per call
template <TimeSource Source, Lockable Lock, class Sink>
    requires LineSink<Sink>
Status write_transcript(const Recorder<Source, Lock>& recorder, const Label& run_id,
                        const Label& clock_id, Sink& sink) {
    static_assert(detail::is_transcript_token(Source::backend_name),
                  "backend_name must be 1-63 printable ASCII characters without spaces");

    if (run_id.view().empty() || clock_id.view().empty()) return Status::invalid_argument;

    const auto snap = recorder.snapshot();
    if (!snap) return snap.error();

    detail::TranscriptLine begin;
    begin.word("begin");
    begin.word(run_id.view());
    begin.word(clock_id.view());
    begin.word(Source::backend_name);
    begin.number(recorder.period().num);
    begin.number(recorder.period().den);
    begin.number(recorder.capacity());

    if (!begin.emit(sink)) return Status::internal_error;

    for (const Event& e : snap->events) {
        detail::TranscriptLine line;
        line.word("event");
        line.number(e.seq);
        line.number(e.t_ns);
        line.word(e.source.view());
        line.word(e.event.view());
        if (!line.emit(sink)) return Status::internal_error;
    }

    detail::TranscriptLine end;
    end.word("end");
    end.number(snap->events.size());
    end.number(snap->dropped);
    if (!end.emit(sink)) return Status::internal_error;

    return Status::ok;
}
}  // namespace embednotary
