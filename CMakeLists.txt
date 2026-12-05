cmake_minimum_required(VERSION 3.25)
project(embednotary VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

option(EMBEDNOTARY_BUILD_TESTS "Build native tests" ${PROJECT_IS_TOP_LEVEL})
option(EMBEDNOTARY_BUILD_TOOLS "Build native diagnostics tool" ${PROJECT_IS_TOP_LEVEL})
option(EMBEDNOTARY_BUILD_PYTHON "Build nanobind extension embednotary._core" OFF)
option(EMBEDNOTARY_WARNINGS_AS_ERRORS "Treat warnings as errors" ${PROJECT_IS_TOP_LEVEL})

# Header only core: consumers (desktop app, nanobind module, MCU Firmware)
add_library(embednotary INTERFACE)
add_library(embednotary::embednotary ALIAS embednotary)
target_include_directories(
    embednotary
    INTERFACE $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include> $<INSTALL_INTERFACE:include>
)
target_compile_features(embednotary INTERFACE cxx_std_23)

# warnings for build targets only, never propagated to consumer
add_library(embednotary_warnings INTERFACE)
if(MSVC)
    target_compile_options(embednotary_warnings INTERFACE /W4 /permissive-)
else()
    target_compile_options(
        embednotary_warnings
        INTERFACE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Wshadow
    )
endif()

if(EMBEDNOTARY_WARNINGS_AS_ERRORS)
    target_compile_options(embednotary_warnings INTERFACE $<IF:$<CXX_COMPILER_ID:MSVC>,/WX,-Werror>)
endif()

set(EMBEDNOTARY_SANITIZE
    ""
    CACHE STRING
    "Sanitizers to build with, e.g. ASan, UBSan, or TSan (GCC/Clang only)"
)
option(EMBEDNOTARY_COVERAGE "Build with gcov coverage instrumentation (GCC/Clang only)" OFF)
if(EMBEDNOTARY_SANITIZE)
    if(MSVC)
        message(FATAL_ERROR "EMBEDNOTARY_SANITIZE is not supported with MSVC")
    endif()
    add_compile_options(
        -fsanitize=${EMBEDNOTARY_SANITIZE}
        -fno-omit-frame-pointer
        -fno-sanitize-recover=all
    )
    add_link_options(-fsanitize=${EMBEDNOTARY_SANITIZE})
endif()

if(EMBEDNOTARY_COVERAGE)
    if(MSVC)
        message(FATAL_ERROR "EMBEDNOTARY_COVERAGE is not supported with MSVC")
    endif()
    add_compile_options(--coverage -fprofile-update=atomic -O0)
    add_link_options(--coverage)
endif()

if(EMBEDNOTARY_BUILD_TESTS)
    enable_testing()
    add_subdirectory(tests/cpp)
endif()

if(EMBEDNOTARY_BUILD_TOOLS)
    add_subdirectory(tools)
endif()

if(EMBEDNOTARY_BUILD_PYTHON)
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
    target_link_libraries(_core PRIVATE embednotary::embednotary embednotary_warnings)

    install(TARGETS _core LIBRARY DESTINATION embednotary)
endif()

if(EMBEDNOTARY_BUILD_FUZZERS)
    if(MSVC)
        message(FATAL_ERROR "EMBEDNOTARY_BUILD_FUZZERS needs GCC or Clang")
    endif()
    enable_testing()
    add_subdirectory(fuzz)
endif()
