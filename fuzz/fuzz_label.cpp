/// Label::make accepts only labels allowed by the rules, stored losslessly

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string_view>

#include "embednotary/label.hpp"
#include "embednotary/status.hpp"
#include "fuzz_support.hpp"

extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size) {
    using embednotary::fuzz::check;

    const std::string_view text(reinterpret_cast<const char*>(data), size);
    const auto label = embednotary::Label::make(text);

    check(label.has_value() == embednotary::fuzz::reference_is_label(text));
    check(embednotary::is_valid_label(text) == label.has_value());

    if (!label) {
        check(label.error() == embednotary::Status::invalid_argument);
        return 0;
    }

    check(label->view() == text);
    check(std::strlen(label->c_str()) == text.size());
    check(*label == *embednotary::Label::make(text));
    return 0;
}
