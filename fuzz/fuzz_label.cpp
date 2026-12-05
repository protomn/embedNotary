/// Label::make accepts only labels allowed by the rules, stored losslessly

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string_view>

#include "fuzz_support.hpp"
#include "runclock/label.hpp"
#include "runclock/status.hpp"

extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size) {
    using runclock::fuzz::check;

    const std::string_view text(reinterpret_cast<const char*>(data), size);
    const auto label = runclock::Label::make(text);

    check(label.has_value() == runclock::fuzz::reference_is_label(text));
    check(runclock::is_valid_label(text) == label.has_value());

    if (!label) {
        check(label.error() == runclock::Status::invalid_argument);
        return 0;
    }

    check(label->view() == text);
    check(std::strlen(label->c_str()) == text.size());
    check(*label == *runclock::Label::make(text));
    return 0;
}
