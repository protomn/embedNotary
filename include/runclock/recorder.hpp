#pragma once

#include <cstddef>
#include <cstdint>
#include <expected>
#include <span>
#include <string_view>
#include <utility>

#include "conversion.hpp"
#include "event.hpp"
#include "label.hpp"
#include "lock.hpp"
#include "run_clock.hpp"
#include "status.hpp"
#include "time_source.hpp"

namespace runclock
{
    /// result of a finished reading
    struct Snapshot
    {
        std::span<const Event> events;      /// order events[i].seq == i + 1
        uint64_t dropped{};
    };
    
    /// record all events against one RunClock into storage
    /// storage to be supplied by the caller
    /// storage is borrowed, either a static array, or a vector, and must outlive the recorder
    /// recorder does not allocate
    /// mark(), finish() and snapshot() may race with each other
    /// now_ns() takes no lock
    template <TimeSource Source, Lockable Lock>
    class Recorder
    {
        static constexpr bool kNoexceptLock = noexcept(std::declval<Lock&>().lock());

        public:
            /// an empty span gives a recorder that drops every mark
            Recorder(RunClock<Source> clock, std::span<Event> storage) noexcept
                : clock_(std::move(clock)), storage_(storage) {}

            Recorder(const Recorder&) = delete;
            Recorder& operator=(const Recorder&) = delete;

            /// record an event, then return its timestamp
            /// invalid_state -> run has finished (not counted as dropped)
            /// buffer_full -> no space left (counted in dropped)
            /// clock_fault, out_of_range -> no valid time could be produced (counted in dropped)
            std::expected<Nanoseconds, Status> mark(const Label& source,
                                                    const Label& event) noexcept(kNoexceptLock)
            {
                /// sample at the call to prevent timestamp delay due to contention
                const auto t = clock_.now_ns();

                const ScopedLock guard{lock_};
                if (finished_)
                    return std::unexpected(Status::invalid_state);

                if (!t)
                {
                    ++dropped_;
                    return std::unexpected(t.error());
                }

                if (accepted_ == storage_.size())
                {
                    ++dropped_;
                    return std::unexpected(Status::buffer_full);
                }

                storage_[accepted_] = Event{*t, static_cast<uint64_t>(accepted_) + 1, source, event};
                ++accepted_;
                return *t;
            }

            /// reject invalid label before the clock is read and don't count as a drop
            std::expected<Nanoseconds, Status> mark(std::string_view source,
                                                    std::string_view event) noexcept(kNoexceptLock)
            {
                const auto source_label = Label::make(source);
                const auto event_label = Label::make(event);

                if (!source_label || !event_label)
                    return std::unexpected(Status::invalid_argument);

                return mark(*source_label, *event_label);
            }

            /// close recording to new marks
            void finish() noexcept(kNoexceptLock)
            {
                const ScopedLock guard{lock_};
                finished_ = true;
            }

            bool is_finished() const noexcept(kNoexceptLock)
            {
                const ScopedLock guard{lock_};
                return finished_;
            }

            /// once finished, storage is not written to again
            /// the returned span can be read without a lock
            std::expected<Snapshot, Status> snapshot() const noexcept(kNoexceptLock)
            {
                const ScopedLock guard{lock_};
                if (!finished_)
                    return std::unexpected(Status::invalid_state);

                return Snapshot{storage_.first(accepted_), dropped_};
            }

            /// any clock read after finish() is valid
            std::expected<Nanoseconds, Status> now_ns() const noexcept
            {
                return clock_.now_ns();
            }

            TickPeriod period() const noexcept { return clock_.period(); }
            static constexpr std::string_view backend_name() noexcept { return Source::backend_name; }
            size_t capacity() const noexcept { return storage_.size(); }

        private:
            mutable Lock lock_;
            RunClock<Source> clock_;
            std::span<Event> storage_;
            size_t accepted_{};
            uint64_t dropped_{};
            bool finished_{false};
    };
}   // namespace runclock
