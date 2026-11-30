#pragma once

#include <array>
#include <cstddef>
#include <expected>
#include <string_view>

#include "status.hpp"

namespace runclock
{
    /// labels are short machine identifiers, starting with a letter or a digit
    inline constexpr size_t kMaxLabelLength{63};

    namespace detail
    {
        /// enfore not std::isalnum, depends on C locale
        constexpr bool is_ascii_alnum(char c) noexcept
        {
            return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9');
        }
    }   // namespace detail

    constexpr bool is_valid_label(std::string_view text) noexcept
    {
        if (text.empty() || text.size() > kMaxLabelLength || !detail::is_ascii_alnum(text.front()))
            return false;

        for (const char c : text)
        {
            if (!detail::is_ascii_alnum(c) && c != '_' && c != '-' && c != '.')
                return false;
        }

        return true;
    }

    /// store a valid label inline as a null-terminated string, so recording doesn't reallocates
    class Label
    {
        public: 
            /// event storage can be default-constructed
            constexpr Label() noexcept = default;

            static constexpr std::expected<Label, Status> make(std::string_view text) noexcept
            {
                if (!is_valid_label(text))
                    return std::unexpected(Status::invalid_argument);

                Label label;
                for (size_t i{}; i < text.size(); ++i)
                {
                    label.chars_[i] = text[i];
                }

                return label;
            }

            constexpr std::string_view view() const noexcept
            {
                size_t length{};
                while (chars_[length] != '\0')
                {
                    ++length;
                }

                return {chars_.data(), length};
            }

            constexpr const char* c_str() const noexcept { return chars_.data(); }

            friend constexpr bool operator==(const Label& a, const Label& b) noexcept
            {
                return a.view() == b.view();
            }

        private:
            std::array<char, kMaxLabelLength + 1> chars_{};
    };
}   // namespace runclock
