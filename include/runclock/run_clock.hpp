#pragma once

#include <cstdint>
#include <expected>
#include <string_view>
#include <utility>

#include "conversion.hpp"
#include "status.hpp"
#include "time_source.hpp"

namespace runclock
{
    /// singular monotonic timeline with origin captured at creation
    /// template to choose backend at compile time
    template <TimeSource Source>
    class RunClock
    {
        public:
            /// validate the backend period, then capture origin
            static std::expected<RunClock, Status> create(Source source) noexcept
            {
                const auto converter = TickConverter::make(source.period());
                if (!converter)
                    return std::unexpected(converter.error());

                const int64_t origin = source.now_ticks();
                return RunClock(std::move(source), *converter, origin);
            }

            /// for stateless backends
            static std::expected<RunClock, Status> create() noexcept
                requires std::is_nothrow_default_constructible_v<Source>
            {
                return create(Source{});
            }

            /// elapsed nanoseconds from the origin, subtraction is done
            /// in raw ticks to avoid loss of precision
            std::expected<Nanoseconds, Status> now_ns() const noexcept
            {
                const int64_t ticks = source_.now_ticks();
                if (ticks < origin_)
                    return std::unexpected(Status::clock_fault);        // stepped back

                /// if ticks >= origin_, difference can only overflow if origin_ < 0
                /// and ticks is close to kInt64Max
                if (origin_ < 0 && ticks > detail::kInt64Max + origin_)
                    return std::unexpected(Status::out_of_range);

                return converter_.to_ns(ticks - origin_);
            }

            TickPeriod period() const noexcept { return converter_.period(); }

            static constexpr std::string_view backend_name() noexcept { return Source::backend_name; }

            const Source& source() const noexcept { return source_; }

        private:
            RunClock(Source source, TickConverter converter, int64_t origin) noexcept
                : source_(std::move(source)), converter_(converter), origin_(origin) { }

            Source source_;
            TickConverter converter_;
            int64_t origin_;
    };
}   // namespace runclock