// SPDX-License-Identifier: Apache-2.0
#ifndef MODAVD_UNITY_REFRESH_H
#define MODAVD_UNITY_REFRESH_H
#if defined(__GNUC__)
#define MODAVD_REFRESH_EXPORT __attribute__((visibility("default")))
#else
#define MODAVD_REFRESH_EXPORT
#endif
#ifdef __cplusplus
extern "C" {
#endif
// All calls must be on UnityMain of the explicitly selected package. No constructor,
// process discovery, persistent hook, or privileged operation is performed by this library.
enum ModavdUnityResult {
  MODAVD_UNITY_OK = 0,
  MODAVD_UNITY_UNCHANGED = 1,
  MODAVD_UNITY_APP_CHANGED = 2,
  MODAVD_UNITY_INVALID = -1,
  MODAVD_UNITY_WRONG_PROCESS = -2,
  MODAVD_UNITY_PROTECTED = -3,
  MODAVD_UNITY_UNSUPPORTED = -4,
  MODAVD_UNITY_ALREADY_ACTIVE = -5,
  MODAVD_UNITY_SET_FAILED = -6,
  MODAVD_UNITY_RESTORE_FAILED = -7
};
struct ModavdUnityRates {
  int before;
  int after;
};
MODAVD_REFRESH_EXPORT int modavd_unity_apply_v1(
    const char* package, int target, void* il2cpp_resolver, struct ModavdUnityRates* rates);
MODAVD_REFRESH_EXPORT int modavd_unity_restore_v1(
    const char* package, struct ModavdUnityRates* rates);
#ifdef __cplusplus
}
#endif
#endif
