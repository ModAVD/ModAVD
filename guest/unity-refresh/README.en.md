# Unity native high-refresh compatibility

[简体中文](README.md) | **English**

The optional engine component raises a target frame-rate argument only when a selected Unity application naturally resolves and invokes the named setter on UnityMain. Native code checks process identity, thread, executable ELF ownership, known protection modules and the approved original value. It never calls the Unity resolver/getter/setter, uses private offsets, scans arbitrary apps, edits APKs, mounts system files or conceals instrumentation.

## How it is used

Normal system high refresh is unchanged. High-refresh compatibility may be enabled per instance, but automatic sessions require an exact previously observed application profile. The ordinary user selects a running application for a local self-test; the engine checks the installed APK, x86_64 Unity and IL2CPP library fingerprints, foreground and security state. If a natural setter call requests an approved value (-1, 30 or 60), the engine can raise that argument to the configured target, capped by the verified current Android render rate (configured range 15–500 Hz, no artificial 240 Hz ceiling). Only observed setter paths are saved locally for that exact build. The shipped profile list is empty; unknown or changed applications are never attached automatically. After a matching local profile exists, the ordinary Manager app-launch action may start one bounded observer for that app. Launching directly from the Android home screen is not monitored automatically in this version.

If no eligible call is observed, including when the resolver was already cached, the test reports unsupported rather than invoking the setter itself. A selected application rejecting access or showing known protection is left alone. Detaching stops future argument changes, not necessarily the current target; the app may keep it until its next natural setter or normal restart. The local result measures target arguments, **not actual FPS or game compatibility**. Self-test sessions are bounded to 30 seconds; subsequent matching Manager launches may observe up to 10 minutes, with cooperative cancellation and separate cleanup. If the resolver was already cached or the target process is not ready, the session does not claim success.

Manager handles configuration, app selection and status; the engine owns the native payload, profile checks, private authenticated official Frida transport and cleanup through the existing Next developer-approved root facility. It stages the verified server only for the selected session, or uses the identical verified existing module asset when available. No default privileged daemon, extra mount module or root setting change. Official runtime acquisition is optional, component-local and not a default download.

## Build and test

```powershell
./guest/unity-refresh/build.ps1 -Ndk <ndk-r28c-directory> -OutDir <external-output-directory>
```

API 30+ x86_64 and arm64-v8a payloads are built with 16 KiB LOAD alignment and pinned in `payload.SHA256SUMS.txt`; external transport currently supports only Next x86_64 API37. No compiled binaries are checked in. See [optional engine packaging](../../tools/pubrel/UNITY-REFRESH.en.md) for runtime and source-file provenance.

```text
python -I -B guest/unity-refresh/tests/test_loader.py
python -I -B guest/unity-refresh/tests/test_cmodule_loader.py
node guest/unity-refresh/tests/test_cmodule_loader.js
```

The C++17 policy fixture is `tests/policy_test.cpp`. Tests are offline. Prior isolated QA of a different direct native setter diagnostic proved CModule transport (owned app actual 59.48 → 206.08 → 60.00 EGL FPS, raw game idle target -1 → 240 → -1); it did not prove the new natural-call approach. No general app profile, gameplay uplift, translated ARM, stable 240 FPS or packaged runtime end-to-end is established yet. The user-selected local self-test is intended to establish evidence without claiming universal support.
