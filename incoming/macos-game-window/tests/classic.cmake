# Compile the actual Classic translation units. No emulator link or guest boot.
find_package(Qt6 REQUIRED COMPONENTS Network OpenGLWidgets SvgWidgets)
set(qemu "${CLASSIC_ROOT}/qemu")
set(modules "${qemu}/android/android-ui/modules")
set(qt "${AEMU_UI_SRC}/android/skin/qt")
set(pages "${modules}/aemu-ext-pages")
qt6_wrap_ui(forms
    "${qt}/tools.ui"
    "${qt}/virtualscene-info-dialog.ui"
    "${modules}/aemu-ui-widgets/src/android/skin/qt/touchpad-holder.ui"
    "${pages}/camera/src/android/skin/qt/extended-pages/virtual-sensors-page.ui"
    "${pages}/display/src/android/skin/qt/extended-pages/multi-display-page.ui"
    "${pages}/microphone/src/android/skin/qt/extended-pages/microphone-page.ui"
    "${pages}/snapshot/src/android/skin/qt/extended-pages/snapshot-page.ui")
set(entry "${qemu}/android-qemu2-glue/main.cpp")
add_library(classic-config INTERFACE)
add_library(classic-window OBJECT ${forms}
    "${qt}/emulator-qt-window.cpp" "${qt}/emulator-container.cpp" "${qt}/tool-window.cpp"
    "${entry}")
add_library(classic-headless OBJECT "${entry}")
# Match both ARM64 variants in android/build/cmake/android.cmake.
set_source_files_properties("${entry}" PROPERTIES
    COMPILE_DEFINITIONS "NEED_CPU_H;CONFIG_ANDROID")
target_compile_features(classic-config INTERFACE cxx_std_17)
target_compile_definitions(classic-config INTERFACE
    __STDC_LIMIT_MACROS=1 __STDC_FORMAT_MACROS=1 _FILE_OFFSET_BITS=64 _LARGEFILE_SOURCE)
target_compile_options(classic-config INTERFACE -fno-exceptions -Wno-extern-c-compat)
target_compile_definitions(classic-headless PRIVATE CONFIG_HEADLESS)
target_link_libraries(classic-headless PRIVATE classic-config)
target_link_libraries(classic-window PRIVATE classic-config Qt6::Widgets Qt6::Network Qt6::OpenGLWidgets Qt6::SvgWidgets)

find_path(PROTOBUF_INCLUDE google/protobuf/message.h REQUIRED)
find_path(GRPC_INCLUDE grpcpp/grpcpp.h REQUIRED)
find_path(AVCODEC_INCLUDE libavcodec/avcodec.h REQUIRED)
target_include_directories(classic-config INTERFACE
    "${CMAKE_CURRENT_BINARY_DIR}" "${CLASSIC_ROOT}/generated"
    "${AEMU_UI_SRC}" "${modules}/aemu-ui-qt/include" "${modules}/aemu-ui-common/include"
    "${modules}/aemu-ui-window/include" "${modules}/aemu-recording/include"
    "${modules}/aemu-gl-bridge/src" "${modules}/aemu-ui-headless/include"
    "${modules}/aemu-ui-widgets/src" "${qemu}/android/emu/cmdline/include"
    "${qemu}" "${qemu}/android-qemu2-glue/config/darwin-aarch64"
    "${qemu}/android-qemu2-glue/config/target-arm64" "${qemu}/android/android-net"
    "${qemu}/android/android-emu" "${qemu}/android/android-emu-base"
    "${qemu}/android/android-emu/android/ver/include" "${qemu}/android/third_party/modem-simulator"
    "${qemu}/android/android-grpc/client/include" "${qemu}/android/android-grpc/utils/include"
    "${CLASSIC_ROOT}/aemu/base/include" "${CLASSIC_ROOT}/aemu/host-common/include"
    "${CLASSIC_ROOT}/gfx/host/include" "${CLASSIC_ROOT}/gfx/host/features/include"
    "${CLASSIC_ROOT}/gfx/third_party/glm/include" "${CLASSIC_ROOT}/gfx/third_party/opengl/include"
    "${CLASSIC_ROOT}/crash" "${CLASSIC_ROOT}/crash/third_party/mini_chromium/mini_chromium"
    "${PROTOBUF_INCLUDE}" "${GRPC_INCLUDE}" "${AVCODEC_INCLUDE}" "${qemu}/include")
foreach(part adb/interface agents avd base check crashreport feature files gps hardware
             host-common metrics sockets telephony utils)
    target_include_directories(classic-config INTERFACE "${qemu}/android/emu/${part}/include")
endforeach()
foreach(page camera car display microphone settings snapshot telephony)
    target_include_directories(classic-config INTERFACE "${pages}/${page}/src")
endforeach()

if(APPLE)
    # Classic's Darwin toolchain uses this for the host camera headers.
    target_compile_definitions(classic-config INTERFACE _DARWIN_C_SOURCE=1)
    # Only the graphical entry point may reference the Qt capture hook.
    foreach(target classic-window classic-headless)
        add_test(NAME ${target}-imports COMMAND "${CMAKE_NM}" -u
            $<TARGET_OBJECTS:${target}> COMMAND_EXPAND_LISTS)
    endforeach()
    set_tests_properties(classic-window-imports PROPERTIES PASS_REGULAR_EXPRESSION "androidQtCaptureGameWindowGate")
    set_tests_properties(classic-headless-imports PROPERTIES FAIL_REGULAR_EXPRESSION "androidQtCaptureGameWindowGate")

    enable_language(OBJCXX)
    add_executable(game-window-cocoa game-window-cocoa.mm
        "${modules}/aemu-ui-common/src/android/skin/qt/mac-native-window.mm")
    set_target_properties(game-window-cocoa PROPERTIES OBJCXX_STANDARD 17 OBJCXX_STANDARD_REQUIRED ON)
    target_compile_options(game-window-cocoa PRIVATE -UNDEBUG)
    target_include_directories(game-window-cocoa PRIVATE
        "${AEMU_UI_SRC}" "${modules}/aemu-ui-common/include" "${qemu}/android/android-emu-base")
    target_link_libraries(game-window-cocoa PRIVATE Qt6::Widgets "-framework Cocoa" "-framework Carbon")
    add_test(NAME qt-cocoa COMMAND game-window-cocoa)
    set_tests_properties(qt-cocoa PROPERTIES TIMEOUT 25 ENVIRONMENT "QT_QPA_PLATFORM=cocoa")
endif()
