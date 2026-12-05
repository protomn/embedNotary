# With Clang, each target links libfuzzer; with any other compiler
# target links with replay_main().cpp
if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
    set(embednotary_libfuzzer ON)
else()
    set(embednotary_libfuzzer OFF)
endif()

foreach(target IN ITEMS fuzz_label fuzz_conversion fuzz_recorder)
    add_executable(${target} ${target}.cpp)
    target_link_libraries(${target} PRIVATE embednotary::embednotary embednotary_warnings)
    set(regressions "${CMAKE_CURRENT_SOURCE_DIR}/regressions/${target}")

    if(embednotary_libfuzzer)
        target_compile_options(${target} PRIVATE -fsanitize=fuzzer)
        target_link_options(${target} PRIVATE -fsanitize=fuzzer)
        # -runs=0 replays the directory; without it libFuzzer fuzzes forever
        add_test(NAME ${target}_regressions COMMAND ${target} -runs=0 "${regressions}")
    else()
        target_sources(${target} PRIVATE replay_main.cpp)
        add_test(NAME ${target}_regressions COMMAND ${target} "${regressions}")
    endif()
endforeach()
