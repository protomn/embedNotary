cmake_minimum_required(VERSION 3.25)
project(run_clock VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

option(RUNCLOCK_BUILD_TESTS "Build native tests" ${PROJECT_IS_TOP_LEVEL})
option(RUNCLOCK_BUILD_TOOLS "Build native diagnostics tool" ${PROJECT_IS_TOP_LEVEL})
option(RUNCLOCK_BUILD_PYTHON "Build nanobind extension runclock._core" OFF)
option(RUNCLOCK_WARNINGS_AS_ERRORS "Treat warnings as errors" ${PROJECT_IS_TOP_LEVEL})

# Header only core: consumers (desktop app, nanobind module, MCU Firmware)
add_library(runclock INTERFACE)
add_library(runclock::runclock ALIAS runclock)
target_include_directories(
    runclock
    INTERFACE $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include> $<INSTALL_INTERFACE:include>
)
target_compile_features(runclock INTERFACE cxx_std_23)

# warnings for build targets only, never propagated to consumer
add_library(runclock_warnings INTERFACE)
if(MSVC)
    target_compile_options(runclock_warnings INTERFACE /W4 /permissive-)
else()
    target_compile_options(
        runclock_warnings
        INTERFACE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Wshadow
    )
endif()

if(RUNCLOCK_WARNINGS_AS_ERRORS)
    target_compile_options(runclock_warnings INTERFACE $<IF:$<CXX_COMPILER_ID:MSVC>,/WX,-Werror>)
endif()

set(RUNCLOCK_SANITIZE
    ""
    CACHE STRING
    "Sanitizers to build with, e.g. ASan, UBSan, or TSan (GCC/Clang only)"
)
option(RUNCLOCK_COVERAGE "Build with gcov coverage instrumentation (GCC/Clang only)" OFF)
if(RUNCLOCK_SANITIZE)
    if(MSVC)
        message(FATAL_ERROR "RUNCLOCK_SANITIZE is not supported with MSVC")
    endif()
    add_compile_options(
        -fsanitize=${RUNCLOCK_SANITIZE}
        -fno-omit-frame-pointer
        -fno-sanitize-recover=all
    )
    add_link_options(-fsanitize=${RUNCLOCK_SANITIZE})
endif()

if(RUNCLOCK_COVERAGE)
    if(MSVC)
        message(FATAL_ERROR "RUNCLOCK_COVERAGE is not supported with MSVC")
    endif()
    add_compile_options(--coverage -fprofile-update=atomic -O0)
    add_link_options(--coverage)
endif()

if(RUNCLOCK_BUILD_TESTS)
    enable_testing()
    add_subdirectory(tests/cpp)
endif()

if(RUNCLOCK_BUILD_TOOLS)
    add_subdirectory(tools)
endif()

if(RUNCLOCK_BUILD_PYTHON)
    find_package(
        Python
        3.12
        REQUIRED
        COMPONENTS Interpreter Development.Module ${SKBUILD_SABI_COMPONENT}
    )
    find_package(nanobind CONFIG REQUIRED)

    # abi3 wheel for CPython 3.12+
    # no-GIL build when compiled against 3.14t
    nanobind_add_module(_core STABLE_ABI FREE_THREADED NB_STATIC NB_SUPPRESS_WARNINGS src/bindings/core.cpp)
    target_link_libraries(_core PRIVATE runclock::runclock runclock_warnings)

    install(TARGETS _core LIBRARY DESTINATION runclock)
endif()

if(RUNCLOCK_BUILD_FUZZERS)
    if(MSVC)
        message(FATAL_ERROR "RUNCLOCK_BUILD_FUZZERS needs GCC or Clang")
    endif()
    enable_testing()
    add_subdirectory(fuzz)
endif()
