cmake_minimum_required(VERSION 3.20)
project(apex_core LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

# Results must match the Python reference bit for bit, so no fused multiply-add and no
# fast-math reassociation.
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-Wall -Wextra -Wpedantic -ffp-contract=off)
elseif(MSVC)
  add_compile_options(/W4 /fp:precise)
endif()

add_library(apex_core STATIC src/lapsim.cpp src/strategy.cpp)
target_include_directories(apex_core PUBLIC include)

# Parallel loops over model draws when OpenMP is available; results do not depend on it.
find_package(OpenMP)
if(OpenMP_CXX_FOUND)
  target_link_libraries(apex_core PUBLIC OpenMP::OpenMP_CXX)
endif()

option(APEX_BUILD_TESTS "Build the C++ unit tests" ON)
if(APEX_BUILD_TESTS)
  enable_testing()
  add_executable(apex_core_tests tests/test_core.cpp)
  target_link_libraries(apex_core_tests PRIVATE apex_core)
  add_test(NAME apex_core_tests COMMAND apex_core_tests)
endif()

option(APEX_BUILD_PYTHON "Build the Python module apex.sim._apex_native" ON)
if(APEX_BUILD_PYTHON)
  find_package(Python 3.12 REQUIRED COMPONENTS Interpreter Development.Module)
  find_package(pybind11 CONFIG REQUIRED)
  pybind11_add_module(_apex_native bindings/module.cpp)
  target_link_libraries(_apex_native PRIVATE apex_core)
  if(APEX_PY_OUT)
    set_target_properties(_apex_native PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${APEX_PY_OUT}"
                                                  LIBRARY_OUTPUT_DIRECTORY_RELEASE "${APEX_PY_OUT}")
  endif()
endif()
