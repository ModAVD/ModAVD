LOCAL_PATH := $(call my-dir)

include $(CLEAR_VARS)
LOCAL_SRC_FILES := native_to_guest_companion.cc
ifeq ($(MODAVD_NEXT),1)
LOCAL_MODULE    := modavd_gate_next
else
LOCAL_MODULE    := modavd_gate
# The experimental chainer (bridge/chain), off unless modavd.chain=1. Same rule as
# below: no thread_local in any of these files.
LOCAL_SRC_FILES += ../../chain/chain_runtime.cc ../../chain/chain_scan.cc ../../chain/chain_table.cc
LOCAL_SRC_FILES += ../../chain/chain_patch.cc
endif
# DO NOT add -ftls-model=initial-exec here. It was tried and it bricks the device's
# arm64 support outright: a dlopened library carrying initial-exec TLS relocations is
# rejected by the linker —
#   nativebridge: Failed to load native bridge implementation: dlopen failed:
#   TLS symbol "(null)" in dlopened "/system/lib64/libmodavd_gate.so"
# — so the whole native bridge fails to load and no arm64 app starts at all.
# The one byte of dynamic TLS (g_in_trigger) is for normal-context trigger
# recursion only. No TLS in the signal handler: it uses the tid table instead.
LOCAL_CPPFLAGS  := -std=c++17 -fvisibility=hidden -O2 -Wall -Wextra -fno-exceptions -fno-rtti
ifeq ($(MODAVD_NEXT),1)
LOCAL_CPPFLAGS += -DMODAVD_NEXT=1
endif
LOCAL_LDLIBS    := -llog
include $(BUILD_SHARED_LIBRARY)
