#pragma once

#include <cstdint>
#include <expected>
#include <limits>
#include <numeric>

#include "status.hpp"

namespace runclock
{
    /// Elapsed time on a run's timeline, in int nanoseconds from the origin
    using Nanoseconds = int64_t;

    /// Seconds per tick as the fraction
    struct TickPeriod
    {
        int64_t num;
        int64_t den;

        friend constexpr bool operator==(const TickPeriod&, const TickPeriod&) = default;
    };

    namespace detail
    {
        inline constexpr int64_t kNsPerSecond = 1'000'000'000;
        inline constexpr int64_t kInt64Max = std::numeric_limits<int64_t>::max();

        // Both helpers assume non-negative operands as the converter doesn't handle negative values.
        constexpr bool checked_mul(int64_t a, int64_t b, int64_t& out) noexcept
        {
            if (a != 0 && b > kInt64Max/a)
                return false;
            
            out = a * b;
            return true;
        }

        constexpr bool checked_add(int64_t a, int64_t b, int64_t& out) noexcept
        {
            if (b > kInt64Max - a)
                return false;

            out = a + b;
            return true;
        }
    }   // namespace detail

    class TickConverter
    {
        public:
            static constexpr std::expected<TickConverter, Status> make(TickPeriod period) noexcept
            {
                if (period.num <= 0 || period.den <= 0)
                    return std::unexpected(Status::invalid_argument);

                const int64_t g = std::gcd(period.num, period.den);
                const TickPeriod reduced{period.num / g, period.den / g};

                const int64_t h = std::gcd(detail::kNsPerSecond, reduced.den);
                const int64_t ns_den = reduced.den / h;

                int64_t ns_num{};
                int64_t worst_remainder{};

                // Reject periods whose remainder step in to_ns() could overflow,
                // so to_ns() can only fail for unrepresentable timestamps
                if (!detail::checked_mul(reduced.num, detail::kNsPerSecond / h, ns_num) ||
                    !detail::checked_mul(ns_den - 1, ns_num, worst_remainder))
                    return std::unexpected(Status::out_of_range);

                return TickConverter(reduced, ns_num, ns_den);
            }

            /// Split the ticks into whole multiples of ns_den plus a remainder
            /// to keep every intermediate product in range.
            constexpr std::expected<Nanoseconds, Status> to_ns(int64_t ticks) const noexcept
            {
                if (ticks < 0)
                    return std::unexpected(Status::out_of_range);

                const int64_t whole = ticks / ns_den_;
                const int64_t rest = ticks % ns_den_;
                int64_t whole_ns{};
                int64_t total{};

                if (!detail::checked_mul(whole, ns_num_, whole_ns) ||
                    !detail::checked_add(whole_ns, rest * ns_num_ / ns_den_, total))
                    return std::unexpected(Status::out_of_range);

                return total;
            }

            // Nominal period in seconds per tick, reduced.
            constexpr TickPeriod period() const noexcept { return period_; }

        private:
            constexpr TickConverter(TickPeriod period, int64_t ns_num, int64_t ns_den) noexcept
                    : period_(period), ns_num_(ns_num), ns_den_(ns_den) {}

            TickPeriod period_;
            int64_t ns_num_;
            int64_t ns_den_;
    };
}   // namespace runclock
