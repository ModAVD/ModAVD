cmake_minimum_required(VERSION 3.22)
project(KeymapSequenceDragTest LANGUAGES CXX)
enable_testing()
find_package(Qt6 REQUIRED COMPONENTS Widgets)
set(QEMU_SOURCE_DIR "" CACHE PATH "Patched ModAVDQemu source")
set(MODAVD_CLI "" CACHE FILEPATH "ModAVD CLI supporting keymap sequences")
set(modules "${QEMU_SOURCE_DIR}/android/android-ui/modules")
set(src "${modules}/aemu-ui-qt/src")
set(qt "${src}/android/skin/qt")
set(CMAKE_AUTOMOC ON)
add_executable(sequence-drag-test drag-test.cpp stubs/android/skin/qt/emulator-qt-window.h
    "${qt}/modavd-keymap-editor.cpp" "${qt}/modavd-keymap-capture.cpp"
    "${qt}/modavd-keymap-save.cpp" "${qt}/modavd-keymap.cpp")
target_compile_features(sequence-drag-test PRIVATE cxx_std_17)
target_compile_options(sequence-drag-test PRIVATE /utf-8 /Zc:__cplusplus /permissive-)
target_include_directories(sequence-drag-test PRIVATE stubs "${src}" "${modules}/aemu-ui-common/include")
target_link_libraries(sequence-drag-test PRIVATE Qt6::Widgets user32)
add_test(NAME sequence-drag COMMAND sequence-drag-test "${MODAVD_CLI}")
set_tests_properties(sequence-drag PROPERTIES
    TIMEOUT 45
    ENVIRONMENT_MODIFICATION "PATH=path_list_prepend:$<TARGET_FILE_DIR:Qt6::Core>"
    ENVIRONMENT "QT_PLUGIN_PATH=$<TARGET_FILE_DIR:Qt6::Core>/../plugins")
