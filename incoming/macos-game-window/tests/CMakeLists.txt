cmake_minimum_required(VERSION 3.20)
project(game_window_test LANGUAGES CXX)

find_package(QT NAMES Qt6 Qt5 REQUIRED COMPONENTS Widgets)
find_package(Qt${QT_VERSION_MAJOR} REQUIRED COMPONENTS Widgets)
foreach(name gate qt)
    add_executable(game-window-${name} game-window-${name}.cpp)
    target_include_directories(game-window-${name} PRIVATE "${AEMU_UI_SRC}")
    target_compile_features(game-window-${name} PRIVATE cxx_std_17)
    target_compile_options(game-window-${name} PRIVATE -Wall -Wextra -Werror -UNDEBUG)
endforeach()
target_link_libraries(game-window-qt PRIVATE Qt${QT_VERSION_MAJOR}::Widgets)

enable_testing()
add_test(NAME lock COMMAND game-window-gate)
add_test(NAME qt-unlock COMMAND game-window-qt)
add_test(NAME qt-cold-timeout COMMAND game-window-qt --cold)
set_tests_properties(qt-unlock qt-cold-timeout PROPERTIES TIMEOUT 55 ENVIRONMENT "QT_QPA_PLATFORM=offscreen")

if(DEFINED CLASSIC_ROOT)
    include(classic.cmake)
endif
