#include <catch2/catch_test_macros.hpp>

#include <string>
#include <string_view>

#include "embednotary/label.hpp"

using embednotary::is_valid_label;
using embednotary::Label;
using embednotary::Status;

static_assert(is_valid_label("bench_sim"));
static_assert(!is_valid_label(""));
static_assert(Label::make("brake_applied")->view() == "brake_applied");
TEST_CASE("valid labels are accepted and stored exactly") {
    for (const std::string_view text :
         {"a", "Z", "7", "bench_sim", "remote_link_lost", "A.b-c_9", "ch0.brake-pressure"}) {
        INFO(text);
        const auto label = Label::make(text);
        REQUIRE(label.has_value());
        CHECK(label->view() == text);
        CHECK(std::string_view{label->c_str()} == text);
    }
}

TEST_CASE("label length limit is 63 characters") {
    const std::string longest(63, 'x');
    const std::string too_long(64, 'x');
    REQUIRE(Label::make(longest).has_value());
    CHECK(Label::make(longest)->view() == longest);
    CHECK(Label::make(too_long).error() == Status::invalid_argument);
}

TEST_CASE("invalid labels are rejected") {
    using namespace std::string_view_literals;
    for (const std::string_view text :
         {""sv, "_lead"sv, "-lead"sv, ".lead"sv, "has space"sv, "comma,sep"sv, "quote\""sv,
          "tab\t"sv, "nul\0inside"sv, "caf\xc3\xa9"sv}) {
        INFO(text);
        const auto label = Label::make(text);
        REQUIRE_FALSE(label.has_value());
        CHECK(label.error() == Status::invalid_argument);
    }
}

TEST_CASE("labels compare by content") {
    CHECK(*Label::make("a") == *Label::make("a"));
    CHECK_FALSE(*Label::make("a") == *Label::make("b"));
}
