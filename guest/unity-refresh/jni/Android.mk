LOCAL_PATH := $(call my-dir)
include $(CLEAR_VARS)
LOCAL_MODULE := modavd_unity_refresh
LOCAL_MODULE_FILENAME := libmodavd_unity_refresh.modavdunity
LOCAL_SRC_FILES := ../src/native.cpp
LOCAL_C_INCLUDES := $(LOCAL_PATH)/../include
LOCAL_CPPFLAGS := -std=c++17 -fvisibility=hidden -Wall -Wextra -Werror
LOCAL_LDFLAGS := -Wl,--no-undefined -Wl,--build-id=none -Wl,-z,max-page-size=16384
LOCAL_LDLIBS := -ldl
include $(BUILD_SHARED_LIBRARY)
