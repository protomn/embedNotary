cmake_minimum_required(VERSION 3.25)
project(run_clock VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

option(RUNCLOCK_BUILD_TESTS "Build native tests" ${PROJECT_IS_TOP_LEVEL})
option(RUNCLOCK_BUILD_TOOLS "Build native diagnostics tool" ${PROJECT_IS_TOP_LEVEL})

# Header only core: consumers (desktop app, nanobind module, MCU Firmware)
add_library(runclock INTERFACE)
add_library(runclock::runclock ALIAS runclock)
target_include_directories(runclock INTERFACE
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
target_compile_features(runclock INTERFACE cxx_std_23)

# warnings for build targets only, never propagated to consumer
add_library(runclock_warnings INTERFACE)
if(MSVC)
    target_compile_options(runclock_warnings INTERFACE /W4 /permissive-)
else()
    target_compile_options(runclock_warnings INTERFACE
        -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Wshadow)
endif()

if(RUNCLOCK_BUILD_TESTS)
    enable_testing()
    add_subdirectory(tests/cpp)
endif()

if(RUNCLOCK_BUILD_TOOLS)
    add_subdirectory(tools)
endif()