APP_ABI      := x86_64
APP_PLATFORM := android-30
APP_STL      := c++_static

ifeq ($(MODAVD_NEXT),1)
APP_SUPPORT_FLEXIBLE_PAGE_SIZES := true
endif
