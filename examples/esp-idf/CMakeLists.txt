cmake_minimum_required(VERSION 3.22)
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../../ports/esp-idf")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(embednotary_esp_example)
