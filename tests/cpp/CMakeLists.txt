include(FetchContent)
FetchContent_Declare(Catch2
    GIT_REPOSITORY https://github.com/catchorg/Catch2.git
    GIT_TAG        v3.8.1
    GIT_SHALLOW    TRUE
    SYSTEM
    FIND_PACKAGE_ARGS 3)    # use an installed catch2, if one exists

FetchContent_MakeAvailable(Catch2)
list(APPEND CMAKE_MODULE_PATH ${catch2_SOURCE_DIR}/extras)

add_executable(runclock_tests
    test_conversion.cpp)
target_link_libraries(runclock_tests PRIVATE
    runclock::runclock runclock_warnings Catch2::Catch2WithMain)

include(Catch)
catch_discover_tests(runclock_tests)
