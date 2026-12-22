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
// Called only at a naturally occurring Unity setter entry on UnityMain.
// Returns 0 if the approved incoming target may be raised, 1 if unchanged,
// or a negative refusal. Never calls the Unity getter, setter or resolver.
enum ModavdUnityResult {
  MODAVD_UNITY_OK = 0,
  MODAVD_UNITY_UNCHANGED = 1,
  MODAVD_UNITY_INVALID = -1,
  MODAVD_UNITY_WRONG_PROCESS = -2,
  MODAVD_UNITY_PROTECTED = -3,
  MODAVD_UNITY_UNSUPPORTED = -4
};
MODAVD_REFRESH_EXPORT int modavd_unity_adjust_natural_v1(
    const char* package, int requested, unsigned approved_mask, int target,
    void* resolver, void* setter, int* adjusted);
#ifdef __cplusplus
}
#endif
#endif
