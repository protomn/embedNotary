/// numbers are build and load dependent, not to be taken as guarantees
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <format>
#include <limits>
#include <string>
#include <utility>

#include "embednotary/backends/steady.hpp"
#include "embednotary/run_clock.hpp"

namespace {
/// std::format to maintain compatibility with GCC 13
template <class... Args>
void println(std::FILE* out, std::format_string<Args...> fmt, Args&&... args) {
    const std::string line = std::format(fmt, std::forward<Args>(args)...);
    std::fwrite(line.data(), 1, line.size(), out);
    std::fputc('\n', out);
}
}  // namespace

// an exception that escapes here must end the tool.
// NOLINTNEXTLINE(bugprone-exception-escape)
int main() {
    using embednotary::RunClock;
    using embednotary::SteadySource;
    using embednotary::to_string;

    const auto clock = RunClock<SteadySource>::create();

    if (!clock) {
        println(stderr, "Clock creation failed: {}", to_string(clock.error()));
        return EXIT_FAILURE;
    }

    constexpr int kReads{1'000'000};
    int64_t first{};
    int64_t previous{};
    int64_t smallest_step = std::numeric_limits<int64_t>::max();
    int equal_reads{};

    for (int i{}; i < kReads; ++i) {
        const auto now = clock->now_ns();
        if (!now) {
            println(stderr, "Read {} failed: {}", i, to_string(now.error()));
            return EXIT_FAILURE;
        }

        if (i == 0)
            first = *now;
        else {
            const int64_t step = *now - previous;
            if (step == 0)
                ++equal_reads;
            else if (step < smallest_step)
                smallest_step = step;
        }

        previous = *now;
    }

    const auto period = clock->period();
    const double mean_read_ns =
        static_cast<double>(previous - first) / static_cast<double>(kReads - 1);

    println(stdout, "backend            : {}", RunClock<SteadySource>::backend_name());
    println(stdout, "nominal period     : {}/{} s per tick", period.num, period.den);
    println(stdout, "consecutive reads  : {}", kReads);
    println(stdout, "smallest step seen : {} ns", smallest_step);
    println(stdout, "equal-value reads  : {}", equal_reads);
    println(stdout, "mean time per read : {:.1f} ns", mean_read_ns);
    return EXIT_SUCCESS;
}
