cmake_minimum_required(VERSION 3.22)
project(KeymapSequenceEditorTest LANGUAGES CXX)
enable_testing()
find_package(Qt6 REQUIRED COMPONENTS Widgets)
set(QEMU_SOURCE_DIR "" CACHE PATH "Patched ModAVDQemu source")
set(MODAVD_CLI "" CACHE FILEPATH "ModAVD CLI supporting keymap sequences")
set(modules "${QEMU_SOURCE_DIR}/android/android-ui/modules")
set(src "${modules}/aemu-ui-qt/src")
set(qt "${src}/android/skin/qt")
set(CMAKE_AUTOMOC ON)
add_executable(sequence-editor-test editor-test.cpp stubs/android/skin/qt/emulator-qt-window.h
    "${qt}/modavd-keymap-editor.cpp" "${qt}/modavd-keymap-capture.cpp"
    "${qt}/modavd-keymap-save.cpp" "${qt}/modavd-keymap.cpp")
target_compile_features(sequence-editor-test PRIVATE cxx_std_17)
target_compile_options(sequence-editor-test PRIVATE /utf-8 /Zc:__cplusplus /permissive-)
target_include_directories(sequence-editor-test PRIVATE stubs "${src}" "${modules}/aemu-ui-common/include")
target_link_libraries(sequence-editor-test PRIVATE Qt6::Widgets)
add_test(NAME sequence-editor COMMAND sequence-editor-test "${MODAVD_CLI}")
set_tests_properties(sequence-editor PROPERTIES
    ENVIRONMENT_MODIFICATION "PATH=path_list_prepend:$<TARGET_FILE_DIR:Qt6::Core>"
    ENVIRONMENT "QT_PLUGIN_PATH=$<TARGET_FILE_DIR:Qt6::Core>/../plugins")
