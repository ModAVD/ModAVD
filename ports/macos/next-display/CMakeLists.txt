cmake_minimum_required(VERSION 3.25)
if(CMAKE_CURRENT_SOURCE_DIR STREQUAL CMAKE_CURRENT_BINARY_DIR)
  message(FATAL_ERROR "Use a separate build directory")
endif()
set(CMAKE_OSX_ARCHITECTURES arm64)
set(CMAKE_OSX_DEPLOYMENT_TARGET "13.0" CACHE STRING "Minimum macOS version")
# Configure builds OpenSSL. Ninja runs separately, so put the same values
# in the actual compiler, linker, archive, generator and Swift commands.
set(nd_epoch 1735689600)
set(ENV{ZERO_AR_DATE} 1)
set(ENV{SOURCE_DATE_EPOCH} ${nd_epoch})
set(nd_env /usr/bin/env ZERO_AR_DATE=1 SOURCE_DATE_EPOCH=${nd_epoch})
project(NextDisplay LANGUAGES C CXX)
if(NOT APPLE OR NOT CMAKE_HOST_SYSTEM_PROCESSOR STREQUAL "arm64")
  message(FATAL_ERROR "NextDisplay requires an Apple Silicon Mac")
endif()
foreach(lang C CXX)
  foreach(stage COMPILER LINKER)
    list(PREPEND CMAKE_${lang}_${stage}_LAUNCHER ${nd_env})
  endforeach()
  foreach(step CREATE APPEND FINISH)
    set(rule CMAKE_${lang}_ARCHIVE_${step})
    if(DEFINED ${rule} AND NOT "${${rule}}" STREQUAL "")
      list(TRANSFORM ${rule} PREPEND "/usr/bin/env ZERO_AR_DATE=1 SOURCE_DATE_EPOCH=${nd_epoch} ")
    endif()
  endforeach()
endforeach()
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_FIND_USE_PACKAGE_REGISTRY OFF)
set(CMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY OFF)
option(ND_EXPERIMENTAL_CLIPBOARD "Allow destructive clipboard tests in an isolated guest" OFF)
option(ND_TESTING "Include the local window test driver" OFF)
add_compile_options("-ffile-prefix-map=${CMAKE_BINARY_DIR}=." "-ffile-prefix-map=${CMAKE_SOURCE_DIR}=src")
set(src "${CMAKE_CURRENT_SOURCE_DIR}")
set(out "${CMAKE_CURRENT_BINARY_DIR}")
set(contract "${src}/../../../tests/contracts/window/v1")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
  "${contract}/manifest.json" "${contract}/control.json")
file(READ "${contract}/manifest.json" manifest)
file(READ "${contract}/control.json" profile)
string(JSON proto_sha256 GET "${manifest}" proto_sha256)
string(JSON descriptor_sha256 GET "${manifest}" descriptor_sha256)
include(Offline.cmake)

set(gen "${out}/generated")
file(MAKE_DIRECTORY "${gen}")
configure_file("${ND_PROTO}" "${gen}/emulator_controller.proto" COPYONLY)
set(controller "${gen}/emulator_controller")
add_custom_command(
  OUTPUT "${controller}.pb.cc" "${controller}.grpc.pb.cc"
         "${controller}.pb.h" "${controller}.grpc.pb.h" "${gen}/controller.pb"
  COMMAND ${nd_env} "$<TARGET_FILE:protobuf::protoc>" -I "${gen}" -I "${pb_src}/src" --include_imports
          "--descriptor_set_out=${gen}/controller.pb" "--cpp_out=${gen}" "--grpc_out=${gen}"
          "--plugin=protoc-gen-grpc=$<TARGET_FILE:grpc_cpp_plugin>" emulator_controller.proto
  DEPENDS protobuf::protoc grpc_cpp_plugin "${controller}.proto" "${pb_src}/src/google/protobuf/empty.proto"
  VERBATIM)
add_custom_target(verify_generated
  COMMAND "${CMAKE_COMMAND}" "-DGENERATED=${gen}" "-DDESCRIPTOR_SHA256=${descriptor_sha256}"
          -P "${src}/VerifyGenerated.cmake"
  DEPENDS "${gen}/controller.pb" "${controller}.pb.cc" "${controller}.grpc.pb.cc"
          "${controller}.pb.h" "${controller}.grpc.pb.h"
  VERBATIM)
add_library(controller STATIC "${controller}.pb.cc" "${controller}.grpc.pb.cc")
add_dependencies(controller verify_generated)
target_include_directories(controller PUBLIC "${gen}")
target_link_libraries(controller PUBLIC grpc++ libprotobuf z)
target_compile_options(controller PRIVATE -Wno-deprecated-declarations)

set(swift_files Main.swift ListenerArguments.swift FrameWait.swift Modifiers.swift Input.swift Gestures.swift Projection.swift MetalView.swift Metrics.swift)
if(ND_TESTING)
  list(APPEND swift_files ../../../tests/macos/NextDisplayLab.swift
                          ../../../tests/macos/testdata/NextDisplayModifiers.swift)
  set(swift_flags -D ND_TESTING -Xcc -DND_TESTING)
endif()
list(TRANSFORM swift_files PREPEND "${src}/")
set(obj "${out}/NextDisplay.swift.o")
add_custom_command(OUTPUT "${obj}"
  COMMAND ${nd_env} xcrun --sdk "${sdk}" swiftc -swift-version 5 -O -whole-module-optimization -parse-as-library
          -target arm64-apple-macos${CMAKE_OSX_DEPLOYMENT_TARGET} -module-name NextDisplay
          -file-prefix-map "${out}=." -file-prefix-map "${CMAKE_SOURCE_DIR}=src"
          -file-prefix-map "${src}/../../../tests=tests"
          -sdk "${sdk}" -module-cache-path "${out}/swiftcache" ${swift_flags}
          -import-objc-header "${src}/Bridge.h" -emit-object ${swift_files} -o "${obj}"
  DEPENDS ${swift_files} Bridge.h VERBATIM)
set_source_files_properties("${obj}" PROPERTIES EXTERNAL_OBJECT TRUE GENERATED TRUE)
add_executable(NextDisplay MACOSX_BUNDLE "${obj}" Bridge.cpp LocalEndpoint.cpp WindowWire.cpp WindowListener.cpp)
string(JSON engine_build GET "${manifest}" engine_build)
string(JSON custom_build GET "${profile}" custom_engine_build)
string(JSON engine_version GET "${profile}" engine_version)
string(JSON cli_id GET "${profile}" cli_identifier)
string(JSON manager_cli_id GET "${profile}" manager_cli_identifier)
string(JSON manager_id GET "${profile}" manager_identifier)
string(JSON display_id GET "${profile}" display_identifier)
string(JSON input_lock_prefix GET "${profile}" input_lock_prefix)
set(roles "${cli_id}" "${manager_cli_id}" "${manager_id}" "${display_id}")
list(REMOVE_DUPLICATES roles)
list(LENGTH roles role_count)
if(NOT custom_build MATCHES "^modavd-[1-9][0-9]*$" OR NOT engine_build MATCHES "^[1-9][0-9]*$" OR NOT engine_version MATCHES "^[0-9]+[.][0-9]+[.][0-9]+$" OR
   NOT input_lock_prefix MATCHES "^[a-z]+[.][a-z]+[.]$" OR
   NOT cli_id MATCHES "^[a-zA-Z0-9.-]+$" OR NOT display_id MATCHES "^[a-zA-Z0-9.-]+$" OR
   NOT manager_cli_id MATCHES "^[a-zA-Z0-9.-]+$" OR NOT manager_id MATCHES "^[a-zA-Z0-9.-]+$" OR
   NOT role_count EQUAL 4)
  message(FATAL_ERROR "Invalid window/v1 profile")
endif()
target_compile_definitions(NextDisplay PRIVATE ND_CLI_ID="${cli_id}" ND_DISPLAY_ID="${display_id}"
  ND_MANAGER_CLI_ID="${manager_cli_id}" ND_MANAGER_ID="${manager_id}"
  ND_CUSTOM_BUILD="${custom_build}" ND_ENGINE_VERSION="${engine_version}" ND_ENGINE_BUILD="${engine_build}" ND_INPUT_LOCK_PREFIX="${input_lock_prefix}")
if(ND_TESTING)
  target_compile_definitions(NextDisplay PRIVATE ND_TESTING)
endif()
if(ND_EXPERIMENTAL_CLIPBOARD)
  if(NOT ND_TESTING)
    message(FATAL_ERROR "Clipboard experiments require ND_TESTING")
  endif()
  target_compile_definitions(NextDisplay PRIVATE ND_EXPERIMENTAL_CLIPBOARD)
endif()
target_link_directories(NextDisplay PRIVATE "${sdk}/usr/lib/swift")
target_link_libraries(NextDisplay PRIVATE controller bsm "-framework Foundation" "-framework AppKit"
  "-framework Metal" "-framework QuartzCore" "-framework CoreGraphics"
  "-framework CoreFoundation" "-framework Security")
target_link_options(NextDisplay PRIVATE -Wl,-dead_strip)
set_target_properties(NextDisplay PROPERTIES
  BUILD_WITH_INSTALL_RPATH TRUE INSTALL_RPATH "/usr/lib/swift"
  MACOSX_BUNDLE_INFO_PLIST "${src}/Info.plist")
# Carry the notices for the static inputs in the local bundle.
function(notice name file)
  set(dest "${out}/legal/${name}.txt")
  configure_file("${file}" "${dest}" COPYONLY)
  set_source_files_properties("${dest}" PROPERTIES MACOSX_PACKAGE_LOCATION Resources/Legal)
  target_sources(NextDisplay PRIVATE "${dest}")
  set_property(TARGET NextDisplay APPEND PROPERTY LINK_DEPENDS "${dest}")
endfunction()
notice(grpc "${grpc_src}/LICENSE")
notice(grpc-NOTICE "${grpc_src}/NOTICE.txt")
notice(grpc-utf8_range "${grpc_src}/third_party/utf8_range/LICENSE")
notice(protobuf "${pb_src}/LICENSE")
notice(protobuf-utf8_range "${pb_src}/third_party/utf8_range/LICENSE")
notice(abseil "${absl_src}/LICENSE")
notice(re2 "${re2_src}/LICENSE")
notice(c-ares "${cares_src}/LICENSE.md")
notice(openssl "${openssl_src}/LICENSE.txt")

add_custom_command(TARGET NextDisplay POST_BUILD
  COMMAND /usr/bin/strip -S -x "$<TARGET_FILE:NextDisplay>"
  COMMAND /usr/bin/codesign --force --sign - --timestamp=none "$<TARGET_BUNDLE_DIR:NextDisplay>"
  COMMAND /usr/bin/codesign --verify --strict "$<TARGET_BUNDLE_DIR:NextDisplay>"
  VERBATIM)
