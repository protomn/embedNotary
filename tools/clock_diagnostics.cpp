/// numbers are build and load dependent, not to be taken as guarantees
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <print>

#include "runclock/backends/steady.hpp"
#include "runclock/run_clock.hpp"

// an exception that escapes here must end the tool.
// NOLINTNEXTLINE(bugprone-exception-escape)
int main()
{
    using runclock::RunClock;
    using runclock::SteadySource;
    using runclock::to_string;

    const auto clock = RunClock<SteadySource>::create();

    if(!clock)
    {
        std::println(stderr, "Clock creation failed: {}", to_string(clock.error()));
        return EXIT_FAILURE;
    }

    constexpr int kReads{1'000'000};
    int64_t first{};
    int64_t previous{};
    int64_t smallest_step = std::numeric_limits<int64_t>::max();
    int equal_reads{};

    for (int i{}; i < kReads; ++i)
    {
        const auto now = clock->now_ns();
        if (!now)
        {
            std::println(stderr, "Read {} failed: {}", i, to_string(now.error()));
            return EXIT_FAILURE;
        }

        if (i == 0)
            first = *now;
        else
        {
            const int64_t step = *now - previous;
            if (step == 0)
                ++equal_reads;
            else if (step < smallest_step)
                smallest_step = step;
        }

        previous = *now;
    }

    const auto period = clock->period();
    const double mean_read_ns = static_cast<double>(previous - first) / static_cast<double>(kReads - 1);

    std::println("backend            : {}", RunClock<SteadySource>::backend_name());
    std::println("nominal period     : {}/{} s per tick", period.num, period.den);
    std::println("consecutive reads  : {}", kReads);
    std::println("smallest step seen : {} ns", smallest_step);
    std::println("equal-value reads  : {}", equal_reads);
    std::println("mean time per read : {:.1f} ns", mean_read_ns);
    return EXIT_SUCCESS;
}