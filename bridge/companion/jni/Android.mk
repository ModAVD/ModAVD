LOCAL_PATH := $(call my-dir)

include $(CLEAR_VARS)
LOCAL_MODULE    := modavd_gate
LOCAL_SRC_FILES := native_to_guest_companion.cc
# The experimental chainer (bridge/chain), off unless modavd.chain=1. Same rule as
# below: no thread_local in any of these files.
LOCAL_SRC_FILES += ../../chain/chain_runtime.cc ../../chain/chain_scan.cc ../../chain/chain_table.cc
LOCAL_SRC_FILES += ../../chain/chain_patch.cc
# The experimental pretranslator (bridge/pretrans), off unless modavd.pt is set.
# Same rule: no thread_local in any of these files.
LOCAL_SRC_FILES += ../../pretrans/pt_runtime.cc ../../pretrans/pt_format.cc ../../pretrans/pt_modules.cc
LOCAL_SRC_FILES += ../../pretrans/pt_record.cc ../../pretrans/pt_plan.cc
# DO NOT add -ftls-model=initial-exec here. It was tried and it bricks the device's
# arm64 support outright: libnativebridge dlopen()s the translator, we are its
# DT_NEEDED, and a dlopened library carrying initial-exec TLS relocations is
# rejected by the linker —
#   nativebridge: Failed to load native bridge implementation: dlopen failed:
#   TLS symbol "(null)" in dlopened "/system/lib64/libmodavd_gate.so"
# — so the whole native bridge fails to load and no arm64 app starts at all.
# The signal handler therefore uses a tid table instead of thread-local storage.
LOCAL_CPPFLAGS  := -std=c++17 -fvisibility=hidden -O2 -Wall -Wextra -fno-exceptions -fno-rtti
LOCAL_LDLIBS    := -llog
include $(BUILD_SHARED_LIBRARY)
