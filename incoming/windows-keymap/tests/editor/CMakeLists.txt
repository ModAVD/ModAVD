cmake_minimum_required(VERSION 3.25)
project(ModavdKeymapEditorTest LANGUAGES CXX)
enable_testing()
find_package(Qt6 REQUIRED COMPONENTS Widgets)
set(QEMU_SOURCE_DIR "" CACHE PATH "Patched ModAVDQemu checkout")
set(MODAVD_CLI "" CACHE FILEPATH "ModAVD CLI with keymap support")
set(ui "${QEMU_SOURCE_DIR}/android/android-ui/modules")
set(src "${ui}/aemu-ui-qt/src")
set(skin "${src}/android/skin/qt")
add_executable(keymap-editor-test editor-test.cpp host/android/skin/qt/emulator-qt-window.h
    "${skin}/lean-title-bar.cpp"
    "${ui}/aemu-ui-window/src/android/lean-title-bar-logic.cpp"
    "${ui}/aemu-ui-window/src/android/lean-window-frame.cpp"
    "${skin}/modavd-keymap-editor.cpp" "${skin}/modavd-keymap-capture.cpp"
    "${skin}/modavd-keymap-save.cpp" "${skin}/modavd-keymap.cpp")
set_target_properties(keymap-editor-test PROPERTIES AUTOMOC ON)
target_compile_features(keymap-editor-test PRIVATE cxx_std_17)
target_include_directories(keymap-editor-test PRIVATE host "${src}" "${ui}/aemu-ui-common/include"
    "${ui}/aemu-ui-window/include")
target_link_libraries(keymap-editor-test PRIVATE Qt6::Widgets)
if(MSVC)
    target_compile_options(keymap-editor-test PRIVATE /utf-8 /Zc:__cplusplus /permissive-)
endif()
add_test(NAME standalone-copy-enabled COMMAND "${CMAKE_COMMAND}" -E env
    "QT_QPA_PLATFORM=offscreen" "QT_PLUGIN_PATH=$<TARGET_FILE_DIR:Qt6::Core>/../plugins"
    --modify "PATH=path_list_prepend:$<TARGET_FILE_DIR:Qt6::Core>"
    "$<TARGET_FILE:keymap-editor-test>" "${MODAVD_CLI}")
set_tests_properties(standalone-copy-enabled PROPERTIES TIMEOUT 30)
