include(FetchContent)
# builds Catch2 with the same standard as the tests
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

FetchContent_Declare(
    Catch2
    GIT_REPOSITORY https://github.com/catchorg/Catch2.git
    GIT_TAG v3.8.1
    GIT_SHALLOW TRUE
    SYSTEM
    FIND_PACKAGE_ARGS 3
) # use an installed catch2, if one exists

FetchContent_MakeAvailable(Catch2)
list(APPEND CMAKE_MODULE_PATH ${catch2_SOURCE_DIR}/extras)

find_package(Threads REQUIRED)

add_executable(
    embednotary_tests
    test_conversion.cpp
    test_run_clock.cpp
    test_label.cpp
    test_recorder.cpp
    test_transcript.cpp
)
target_link_libraries(
    embednotary_tests
    PRIVATE embednotary::embednotary embednotary_warnings Catch2::Catch2WithMain Threads::Threads
) # Threads::Threads is needed by Linux

include(Catch)
catch_discover_tests(embednotary_tests)

# portable core must compile with the restrictions used by a standard
# MCU firmware build. if core picks up a desktop-only dependency, the
# target breaks
add_library(embednotary_mcu_profile_check OBJECT mcu_profile_check.cpp)
target_link_libraries(
    embednotary_mcu_profile_check
    PRIVATE embednotary::embednotary embednotary_warnings
)
if(NOT MSVC)
    target_compile_options(embednotary_mcu_profile_check PRIVATE -fno-exceptions -fno-rtti)
endif()

# each public header compiles on its own, with one generated TU per header
file(
    GLOB_RECURSE embednotary_public_headers
    CONFIGURE_DEPENDS
    RELATIVE "${PROJECT_SOURCE_DIR}/include"
    "${PROJECT_SOURCE_DIR}/include/embednotary/*.hpp"
)

list(FILTER embednotary_public_headers EXCLUDE REGEX "/backends/esp_idf\\.hpp$")

set(header_check_sources "")
foreach(header IN LISTS embednotary_public_headers)
    string(MAKE_C_IDENTIFIER "${header}" name)
    set(source "${CMAKE_CURRENT_BINARY_DIR}/header_check/${name}.cpp")
    file(CONFIGURE OUTPUT "${source}" CONTENT "#include \"${header}\"\n#include \"${header}\"\n")
    list(APPEND header_check_sources "${source}")
endforeach()
add_library(embednotary_header_check OBJECT ${header_check_sources})
target_link_libraries(
    embednotary_header_check
    PRIVATE embednotary::embednotary embednotary_warnings
)
