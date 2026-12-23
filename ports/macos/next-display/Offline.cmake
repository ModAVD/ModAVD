# Offline N0b inputs. Never write to the cache or the checkout.
set(ND_ARCHIVES "" CACHE PATH "Directory containing the six pinned source archives")
set(ND_PROTO "" CACHE FILEPATH "Local N11 emulator_controller.proto")
if(NOT ND_ARCHIVES OR NOT ND_PROTO OR NOT EXISTS "${ND_PROTO}")
  message(FATAL_ERROR "Set ND_ARCHIVES and ND_PROTO to local N0b inputs")
endif()
file(SHA256 "${ND_PROTO}" actual)
if(NOT actual STREQUAL "976605f326083d7a561b00a5ec6b82a53a623ef09654c626b57aec5755f8b56c")
  message(FATAL_ERROR "Unexpected N11 controller proto SHA-256")
endif()

set(deps "${CMAKE_CURRENT_BINARY_DIR}/sources")
function(unpack name directory digest)
  set(archive "${ND_ARCHIVES}/${name}.tar.gz")
  file(SHA256 "${archive}" actual)
  if(NOT actual STREQUAL digest)
    message(FATAL_ERROR "Unexpected ${name} archive SHA-256")
  endif()
  if(NOT EXISTS "${deps}/${directory}/.nd-${digest}")
    file(ARCHIVE_EXTRACT INPUT "${archive}" DESTINATION "${deps}")
    file(TOUCH "${deps}/${directory}/.nd-${digest}")
  endif()
  set(${name}_src "${deps}/${directory}" PARENT_SCOPE)
  set(${name}_digest "${digest}" PARENT_SCOPE)
endfunction()

unpack(absl abseil-cpp-20260526.0 6e1aee535473414164bf83e4ebc40240dec71a4701f8a642d906e95bea1aea0c)
unpack(re2 re2-2025-11-05 87f6029d2f6de8aa023654240a03ada90e876ce9a4676e258dd01ea4c26ffd67)
unpack(pb protobuf-35.1 f0b6838e7522a8da96126d487068c959bc624926368f3024ac8fd03abd0a1ac4)
unpack(grpc grpc-1.86.1 b53ea98ecd8f5faeb0243aa51e9890ebe2e3350c7c1fbb32b5704cea08d95f29)

# The source archive omits auxiliary protos from submodules. Skip only
# the unused copy in gRPC's CMake helper. Its runtime sources stay intact.
function(replace_once path old new)
  file(READ "${path}" value)
  string(FIND "${value}" "${new}" done)
  if(done EQUAL -1)
    string(REPLACE "${old}" "${new}" patched "${value}")
    if(patched STREQUAL value)
      message(FATAL_ERROR "Unexpected build rules in ${path}")
    endif()
    file(WRITE "${path}" "${patched}")
  endif()
endfunction()
replace_once("${grpc_src}/CMakeLists.txt"
  [[  file(COPY ${CMAKE_CURRENT_SOURCE_DIR}/${FILE_LOCATION} DESTINATION ${_gRPC_PROTO_SRCS_DIR}/${REL_DIR})]]
  [[  if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/${FILE_LOCATION}")
    file(COPY ${CMAKE_CURRENT_SOURCE_DIR}/${FILE_LOCATION} DESTINATION ${_gRPC_PROTO_SRCS_DIR}/${REL_DIR})
  endif()]])
unpack(cares c-ares-1.34.8 c222b6d681096f9444d2c4863d2c1174019e27cacca0a4a5c114d36dd7d7bf78)
unpack(openssl openssl-3.6.5 a2157c2830efdec3788939b00c9b0638306d3f0bbb76dc4832ee503bb397df98)
set(CARES_ROOT_DIR "${cares_src}")
set(gRPC_CARES_PROVIDER module CACHE STRING "" FORCE)
set(CARES_BUILD_TOOLS OFF CACHE BOOL "" FORCE)
# The macOS 27 SDK declares pipe2 even when targeting earlier runtimes.
# Use the portable pipe + fcntl implementation for every supported target.
set(HAVE_PIPE2 OFF CACHE INTERNAL "No pipe2 before macOS 27" FORCE)

# FindOpenSSL needs headers and archives at configure time. Use an isolated
# build per deployment target and SDK. Never fall back to the host prefix.
set(sdk "${CMAKE_OSX_SYSROOT}")
if(NOT sdk)
  set(sdk macosx)
endif()
if(NOT IS_ABSOLUTE "${sdk}")
  execute_process(COMMAND xcrun --sdk "${sdk}" --show-sdk-path OUTPUT_VARIABLE sdk
                  OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
endif()
if(NOT IS_DIRECTORY "${sdk}/usr/lib/swift")
  message(FATAL_ERROR "Expected a macOS SDK in CMAKE_OSX_SYSROOT")
endif()
# Configure builds from relative paths. OpenSSL stores CFLAGS verbatim in
# libcrypto, so an absolute -ffile-prefix-map here would leak the build root.
set(ssl_flags "-mmacosx-version-min=${CMAKE_OSX_DEPLOYMENT_TARGET} -O2")
string(SHA256 toolchain "${CMAKE_C_COMPILER}|${CMAKE_C_COMPILER_VERSION}|${sdk}|${ssl_flags}|${openssl_digest}")
string(SUBSTRING "${toolchain}" 0 12 toolchain_id)
set(ssl "${CMAKE_BINARY_DIR}/ssl-${toolchain_id}")
if(NOT EXISTS "${ssl}/.built" OR NOT EXISTS "${ssl}/libssl.a" OR NOT EXISTS "${ssl}/libcrypto.a")
  file(MAKE_DIRECTORY "${ssl}")
  execute_process(COMMAND "${CMAKE_COMMAND}" -E env "CC=${CMAKE_C_COMPILER}"
    "SDKROOT=${sdk}"
    "CFLAGS=${ssl_flags}"
    /usr/bin/perl "${openssl_src}/Configure" darwin64-arm64-cc no-shared no-tests no-module no-dso
    WORKING_DIRECTORY "${ssl}" COMMAND_ERROR_IS_FATAL ANY)
  execute_process(COMMAND "${CMAKE_COMMAND}" -E env "SDKROOT=${sdk}" /usr/bin/make -j 6 build_libs
    WORKING_DIRECTORY "${ssl}" COMMAND_ERROR_IS_FATAL ANY)
  file(TOUCH "${ssl}/.built")
endif()
set(OPENSSL_INCLUDE_DIR "${ssl}/include" CACHE PATH "" FORCE)
set(OPENSSL_SSL_LIBRARY "${ssl}/libssl.a" CACHE FILEPATH "" FORCE)
set(OPENSSL_CRYPTO_LIBRARY "${ssl}/libcrypto.a" CACHE FILEPATH "" FORCE)
include_directories("${openssl_src}/include")

set(ABSL_ROOT_DIR "${absl_src}")
set(RE2_ROOT_DIR "${re2_src}")
set(PROTOBUF_ROOT_DIR "${pb_src}")
set(OPENSSL_USE_STATIC_LIBS TRUE)
set(FETCHCONTENT_FULLY_DISCONNECTED ON CACHE BOOL "" FORCE)
set(protobuf_LOCAL_DEPENDENCIES_ONLY ON CACHE BOOL "" FORCE)
foreach(flag BUILD_SHARED_LIBS gRPC_DOWNLOAD_ARCHIVES gRPC_BUILD_TESTS gRPC_INSTALL
             protobuf_BUILD_TESTS protobuf_INSTALL protobuf_WITH_ZLIB ABSL_ENABLE_INSTALL RE2_INSTALL)
  set(${flag} OFF CACHE BOOL "" FORCE)
endforeach()
foreach(lang CSHARP NODE OBJECTIVE_C PHP PYTHON RUBY)
  set(gRPC_BUILD_GRPC_${lang}_PLUGIN OFF CACHE BOOL "" FORCE)
endforeach()
foreach(component SSL ZLIB)
  set(gRPC_${component}_PROVIDER package CACHE STRING "" FORCE)
endforeach()
add_subdirectory("${grpc_src}" third EXCLUDE_FROM_ALL)
