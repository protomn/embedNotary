include(FetchContent)
FetchContent_Declare(Catch2
    GIT_REPOSITORY https://github.com/catchorg/Catch2.git
    GIT_TAG        v3.8.1
    GIT_SHALLOW    TRUE
    SYSTEM
    FIND_PACKAGE_ARGS 3)    # use an installed catch2, if one exists

FetchContent_MakeAvailable(Catch2)
list(APPEND CMAKE_MODULE_PATH ${catch2_SOURCE_DIR}/extras)

find_package(Threads REQUIRED)

add_executable(runclock_tests
    test_conversion.cpp
    test_run_clock.cpp
    test_label.cpp
    test_recorder.cpp)
target_link_libraries(runclock_tests PRIVATE
    runclock::runclock runclock_warnings Catch2::Catch2WithMain Threads::Threads)   # Threads::Threads is needed by Linux

include(Catch)
catch_discover_tests(runclock_tests)

# portable core must compile with the restrictions used by a standard
# MCU firmware build. if core picks up a desktop-only dependency, the
# target breaks
add_library(runclock_mcu_profile_check OBJECT mcu_profile_check.cpp)
target_link_libraries(runclock_mcu_profile_check PRIVATE
                      runclock::runclock runclock_warnings)
if(NOT MSVC)
    target_compile_options(runclock_mcu_profile_check PRIVATE -fno-exceptions -fno-rtti)
endif()
