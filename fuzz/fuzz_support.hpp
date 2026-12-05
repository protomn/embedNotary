#pragma once

/// shared by fuzz targets

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <limits>
#include <optional>
#include <span>
#include <string_view>
#include <type_traits>

namespace embednotary::fuzz {
/// failed property must crash, libFuzzer then saves the input
inline void check(bool condition) noexcept {
    if (!condition) std::abort();
}

/// read fixed size values off the front of the input
/// zero once it runs out
class FuzzInput {
public:
    FuzzInput(const uint8_t* data, size_t size) noexcept : bytes_(data, size) {}

    template <class T>
        requires std::is_integral_v<T> && (!std::is_same_v<T, bool>)
    T take() noexcept {
        /// shift in 64-bits
        uint64_t value{};
        for (size_t i{}; i < sizeof(T) && !bytes_.empty(); ++i) {
            value = (value << 8U) | uint64_t{bytes_.front()};
            bytes_ = bytes_.subspan(1);
        }

        return static_cast<T>(static_cast<std::make_unsigned_t<T>>(value));
    }

    /// up to max_length raw bytes, length chosen by input
    std::string_view take_text(size_t max_length) noexcept {
        const size_t wanted = take<uint8_t>() % (max_length + 1);
        const size_t length = std::min(wanted, bytes_.size());
        const std::string_view text(reinterpret_cast<const char*>(bytes_.data()), length);
        bytes_ = bytes_.subspan(length);
        return text;
    }

    bool empty() const noexcept { return bytes_.empty(); }

private:
    std::span<const uint8_t> bytes_;
};

/// label rule restated with plain string searches
inline bool reference_is_label(std::string_view text) noexcept {
    constexpr std::string_view kAlnum =
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
    constexpr std::string_view kAllowed =
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-";
    return !text.empty() && text.size() <= 63 &&
           kAlnum.find(text.front()) != std::string_view::npos &&
           text.find_first_not_of(kAllowed) == std::string_view::npos;
}

/// floor(ticks * num * 1e9 / den) in 128-bit arithmetic
/// nullopt if the result doesn't fit in int64_t
/// all args must be non-negative
inline std::optional<int64_t> reference_to_ns(int64_t num, int64_t den, int64_t ticks) noexcept {
    __extension__ using u128 = unsigned __int128;
    constexpr u128 kLimit = std::numeric_limits<int64_t>::max();
    constexpr u128 kNsPerSecond = 1'000'000'000;

    const u128 scaled = static_cast<u128>(ticks) * static_cast<u128>(num);
    const u128 whole_seconds = scaled / static_cast<u128>(den);
    const u128 remainder = scaled % static_cast<u128>(den);
    if (whole_seconds > kLimit) return std::nullopt;

    const u128 total =
        whole_seconds * kNsPerSecond + remainder * kNsPerSecond / static_cast<u128>(den);
    if (total > kLimit) return std::nullopt;
    return static_cast<int64_t>(total);
}
}  // namespace embednotary::fuzz
