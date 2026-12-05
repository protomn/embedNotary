/// stand in for libFuzzer main() on compilers without it

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <span>
#include <vector>

extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size);

namespace {
void run_file(const std::filesystem::path& path) {
    std::ifstream file(path, std::ios::binary);
    const std::vector<char> bytes{std::istreambuf_iterator<char>(file),
                                  std::istreambuf_iterator<char>()};
    std::vector<uint8_t> input(bytes.begin(), bytes.end());
    LLVMFuzzerTestOneInput(input.data(), input.size());
}

int replay(std::span<char*> arguments) {
    LLVMFuzzerTestOneInput(nullptr, 0);
    size_t count{1};

    for (const char* argument : arguments) {
        const std::filesystem::path path(argument);
        if (!std::filesystem::is_directory(path)) {
            run_file(path);
            ++count;
            continue;
        }

        std::vector<std::filesystem::path> files;
        for (const auto& entry : std::filesystem::recursive_directory_iterator(path)) {
            if (entry.is_regular_file()) files.push_back(entry.path());
        }
        std::ranges::sort(files);  // a stable order, so failures reproduce
        for (const auto& file : files) {
            run_file(file);
            ++count;
        }
    }

    std::cout << "replayed " << count << " inputs\n";
    return EXIT_SUCCESS;
}
}  // namespace

int main(int argc, char** argv) {
    try {
        return replay(std::span(argv, static_cast<size_t>(argc)).subspan(1));
    } catch (const std::exception& error) {
        std::cerr << "replay failed: " << error.what() << '\n';
        return EXIT_FAILURE;
    }
}
