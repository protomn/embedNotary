#pragma once

/// allocates with std::vector and locks with std::mutex

#include <expected>
#include <memory>
#include <mutex>
#include <new>
#include <stdexcept>
#include <utility>
#include <vector>

#include "../event.hpp"
#include "../recorder.hpp"
#include "../run_clock.hpp"
#include "../status.hpp"
#include "../time_source.hpp"

namespace runclock
{
    /// single basic run
    /// owns the storage and a thread-safe recorder over it
    /// created on the heap
    /// native producer can be handed a pointer to the same run that Python owns, stable address
    template <TimeSource Source>
    class BasicRun
    {
        public:
            using RecorderType = Recorder<Source, std::mutex>;

            /// reserve buffer -> starts the clock: ensure allocation time
            /// falls outside the recorded timeline
            static std::expected<std::unique_ptr<BasicRun>, Status> create(Source source, uint32_t capacity) noexcept
            {
                if (capacity == 0)
                    return std::unexpected(Status::invalid_argument);

                try
                {
                    std::vector<Event> storage(capacity);
                    auto clock = RunClock<Source>::create(std::move(source));
                    if (!clock)
                        return std::unexpected(clock.error());

                    return std::unique_ptr<BasicRun>(new BasicRun(std::move(storage), std::move(*clock)));
                }

                catch (const std::bad_alloc&)
                {
                    return std::unexpected(Status::allocation_failure);
                }
                catch (const std::length_error&)
                {
                    /// capacity * sizeof(Event) exceeds vector capacity
                    /// reachable on 32-bit targets
                    return std::unexpected(Status::allocation_failure);
                }
            }

            BasicRun(const BasicRun&) = delete;
            BasicRun& operator=(const BasicRun&) = delete;

            RecorderType& recorder() noexcept { return recorder_; }
            const RecorderType& recorder() const noexcept { return recorder_; }

        private:
            BasicRun(std::vector<Event> storage, RunClock<Source> clock) noexcept
                : storage_(std::move(storage)), recorder_(std::move(clock), storage_) {}

            /// storage is constructed before and destroyed after the recorder that borrows it
            std::vector<Event> storage_;
            RecorderType recorder_;
    };
}   // namespace runclock
