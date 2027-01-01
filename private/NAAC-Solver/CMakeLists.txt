# SPDX-License-Identifier: LicenseRef-NGPL-3.0
cmake_minimum_required(VERSION 3.21)
project(NAAC-Solver VERSION 0.9.7 LANGUAGES CXX)
find_package(Threads REQUIRED)

add_library(naac SHARED
    native/Contact.cpp
    native/Patch.cpp
    native/Preview.cpp
    native/Skin.cpp
    native/Separation.cpp
)
target_compile_features(naac PRIVATE cxx_std_17)
target_link_libraries(naac PRIVATE Threads::Threads)
set_target_properties(naac PROPERTIES
    OUTPUT_NAME "NAACSolver"
    PREFIX ""
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN YES
)
if(WIN32 AND MSVC AND CMAKE_SIZEOF_VOID_P EQUAL 8)
    target_compile_options(naac PRIVATE /utf-8 /EHsc)
    set_target_properties(naac PROPERTIES
        MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|amd64|AMD64)$")
    target_link_options(naac PRIVATE -Wl,--no-undefined)
else()
    message(FATAL_ERROR "Supported targets are Windows x64 (MSVC) and Linux x86_64")
endif()

install(TARGETS naac RUNTIME DESTINATION . LIBRARY DESTINATION .)
