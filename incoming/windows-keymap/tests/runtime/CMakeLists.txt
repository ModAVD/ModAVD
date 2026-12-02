cmake_minimum_required(VERSION 3.20)
project(ModavdKeymapRuntimeTest LANGUAGES CXX)
enable_testing()
find_package(Qt6 REQUIRED COMPONENTS Core)
set(QEMU_SOURCE_DIR "" CACHE PATH "Patched ModAVDQemu checkout")
set(ui "${QEMU_SOURCE_DIR}/android/android-ui/modules")
set(qt_src "${ui}/aemu-ui-qt/src")
add_executable(keymap-runtime-test runtime-test.cpp
    "${qt_src}/android/skin/qt/modavd-keymap.cpp")
target_compile_features(keymap-runtime-test PRIVATE cxx_std_17)
target_include_directories(keymap-runtime-test PRIVATE "${qt_src}" "${ui}/aemu-ui-common/include")
target_link_libraries(keymap-runtime-test PRIVATE Qt6::Core)
if(MSVC)
    target_compile_options(keymap-runtime-test PRIVATE /utf-8 /Zc:__cplusplus /permissive-)
endif()
if(WIN32)
    add_custom_command(TARGET keymap-runtime-test POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different "$<TARGET_FILE:Qt6::Core>"
            "$<TARGET_FILE_DIR:keymap-runtime-test>")
endif()
add_test(NAME keymap-runtime COMMAND keymap-runtime-test
    "${CMAKE_CURRENT_SOURCE_DIR}/example.modavd-keymap.json")

