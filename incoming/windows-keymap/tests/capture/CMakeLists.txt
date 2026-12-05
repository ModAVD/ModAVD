cmake_minimum_required(VERSION 3.25)
project(ModavdKeymapCaptureTest LANGUAGES CXX)
enable_testing()
find_package(Qt6 REQUIRED COMPONENTS Widgets)
set(QEMU_SOURCE_DIR "" CACHE PATH "Patched ModAVDQemu checkout")
set(ui "${QEMU_SOURCE_DIR}/android/android-ui/modules")
set(src "${ui}/aemu-ui-qt/src")
add_executable(keymap-capture-test capture-test.cpp
    "${src}/android/skin/qt/modavd-keymap.cpp"
    "${src}/android/skin/qt/modavd-keymap-capture.cpp")
target_compile_features(keymap-capture-test PRIVATE cxx_std_17)
target_include_directories(keymap-capture-test PRIVATE "${src}" "${ui}/aemu-ui-common/include")
target_link_libraries(keymap-capture-test PRIVATE Qt6::Widgets)
if(MSVC)
    target_compile_options(keymap-capture-test PRIVATE /utf-8 /Zc:__cplusplus /permissive-)
endif()
foreach(scale IN ITEMS 1 1.5)
    add_test(NAME capture-scale-${scale} COMMAND "${CMAKE_COMMAND}" -E env
        "QT_QPA_PLATFORM=offscreen" "QT_SCALE_FACTOR=${scale}"
        "QT_PLUGIN_PATH=$<TARGET_FILE_DIR:Qt6::Core>/../plugins"
        --modify "PATH=path_list_prepend:$<TARGET_FILE_DIR:Qt6::Core>"
        "$<TARGET_FILE:keymap-capture-test>" ${scale})
    set_tests_properties(capture-scale-${scale} PROPERTIES TIMEOUT 15)
endforeach()
