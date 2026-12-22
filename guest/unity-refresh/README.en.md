# Optional Unity native refresh compatibility developer component

[简体中文](README.md) | **English**

This independently built Android native shared library is an optional developer component; it is not the ARM translation bridge, interpolation or a default app injector. Nothing is installed, started or enabled by default.

## Native interface

The application-specific operation is implemented in `libmodavd_unity_refresh.modavdunity.so`. Its only exported C ABI functions are `modavd_unity_apply_v1` and `modavd_unity_restore_v1`. Call them on the actual UnityMain thread with an exact selected package and the loaded IL2CPP exported resolver. The library validates process identity, thread, known security components and executable ELF ownership of the resolver and Unity getter/setter. It uses only named Unity target-frame-rate calls, never offsets or patches; restores an original target or preserves a newer app-selected target. An app restart discards the in-memory state. It does not continuously override an app or hook engine code.

A cooperating app can explicitly use the C ABI in its own Unity plugin at an application-owned safe frame boundary. The manual CModule transport loads this same native ELF via Frida's documented binary [CModule API](https://frida.re/docs/javascript-api/#cmodule) in a user-approved developer session. It does not need a guest public library, filesystem overlay, linker changes or SELinux change, and never tries another mapper if the API refuses. See also [Frida 17.25 ELF mapper](https://frida.re/news/2026/10/30/frida-17-25-0-released/).

## Build and optional engine package

Use Android NDK r28c (28.2.13676358) and PowerShell on Windows:

```powershell
./guest/unity-refresh/build.ps1 -Ndk <ndk-directory> -OutDir <external-output-directory>
```

The API 30+ outputs for x86_64 and arm64-v8a have 16 KiB LOAD alignment and exact pins in `payload.SHA256SUMS.txt`. Do not commit binaries. Optional release assembly [packages the native payload and source-pinned host transport](../../tools/pubrel/UNITY-REFRESH.en.md); it does not install a guest component or Frida. The arm64 library targets a native ARM64 developer guest, not proof of Android-on-x86 translated ARM compatibility; the current external transport supports only Next x86_64 API 37.

## Explicit developer session (no guest mounting)

Use only a disposable developer-owned instance, an explicitly selected already-running app with app-operator permission, official matching Frida client/server (17.32.1), an authorized existing root/debug facility and a dedicated private manager ADB forward. Install the client in a trusted, user-selected Python environment with `pip install --require-hashes -r requirements.txt` to enforce the pinned wheel digest at installation. At runtime only the installed client version and the actual server executable digest are checked; the controller does not rehash the installed client environment. The prior QA used the official Android x86_64 server archive SHA-256 `8f3ae0a4218fb02122ff5a193597d65c301538010ecceaa30b6e2a342c6dd2bb`; unpacked SHA-256 `b1b2eadc628290ceec15b16b9baf02d18a907a0ca90f17351a05486a55111ec4`. No official Frida binary is bundled. Provision the verified server with a fresh authentication token and bind to guest loopback only on port 27042 through the supported root facility. The host session must receive the same 32-byte token as 64 lowercase hex in the environment variable `MODAVD_FRIDA_TOKEN` (never log it or put it in receipts). Stage the controller and its adjacent verified dependencies in a private session directory; set `MODAVD_FRIDA_CANCEL` to the absolute path of its initially absent `cancel` sentinel. Creating the sentinel requests cooperative cancellation. Remove the session-owned server and forward afterward. Follow [official Frida developer documentation](https://frida.re/docs/android/) only for ordinary authorized attachment; stop on any security restriction, do not conceal or evade it.

An app-owned debuggable build must explicitly export its own safe frame-boundary function in an app-owned native module and execute it on UnityMain. The transport verifies exact installed APK hash, selected process, foreground application, module provenance, named exported callback and executable location. By default the following command maps and disposes without a mutation; add `--apply` to request a bounded session:

```text
python loader-cmodule.py --root <modavd-root> --instance <test-index> --package <authorized-app> --apk-sha256 <selected-digest> --native-library <pinned-x86-library> --frida-port <existing-loopback-port> --fps 240 --seconds 15 --authorized-app --owned-boundary-module <app-owned-library.so> --owned-boundary-symbol <app-owned-frame-callback> [--apply]
```

For a separately authorized disposable developer diagnosis where no app-owned callback exists, replace the two boundary arguments with `--experimental-async-unity-main --activity <exactfullyqualified.ForegroundActivity>`. This is **not** a known safe player-loop callback: Frida Process.runOnThread may suspend UnityMain while it holds engine/loader locks, deadlock or crash the application. The async mode explicitly limits the intended session to at most 30 seconds (owned callback: 60 seconds, plus bounded setup/restore calls), and requires that exact activity in the foreground. These are nominal dwell limits, not hard bounds on how long the app remains modified: per-call setup/restore, a blocked native callback or a lost transport may prevent timely recovery. The sentinel is checked before attachment/mutation and during dwell; cancellation is cooperative, not a guest watchdog. Script unload/detach and server shutdown cannot guarantee restoration of an already changed target. A rejected authorization/status check is not retried; when no valid restore receipt is available, stop and restart the disposable application normally. No automatic app kill or unsafe unload-time callback is used. Do not expose this as automatic production compatibility. The loader does not launch apps, discover arbitrary targets, automatically change FPS or attach to restarted processes.

Check JSON receipts: `probe` must confirm mapped/disposed; `applied.code=0` confirms the requested target setter round-trip, `code=1` is unchanged; `restored.code=0` confirms original value, `code=1` no mutation, `code=2` a newer app-selected value preserved. Successful restoration requires `disposed=true`. This is target telemetry, **not measured FPS**. The loader checks the exact PID and APK hash, selected foreground activity, app module names, active display, enforcing SELinux, known protection components (not exhaustive), and exclusive private forwarded loopback. On changed identity, access rejection, protection, stalled call or failed restoration, stop and restart the disposable test app normally if needed. No APK or security modification, concealment or fallback is supported.

## Previous public-library experiment (not recommended)

Android's [manufacturer public-library mechanism](https://source.android.com/docs/core/permissions/namespaces_libraries) supports an additive system library and public list on an appropriate developer image. Apps targeting API 31+ must declare the library themselves. A stock Next Google Play guest does not ship the files. In a previous isolated test, the official KernelSU overlay dependency accepted the module archive but the files never appeared in the system or zygote namespace; both experimental components were removed. Therefore do not rely on this path. The retained `build-overlay.py` and `loader.py` public-library entry point are for prior offline/developer experiments only; neither is the recommended transport. The optional engine package includes `loader.py` only as the shared guard module imported by `loader-cmodule.py`; the old public-library `loader.js` and overlay builder are available only in the source checkout. Do not override namespaces, relabel policy, install an unsupported mount module or alter another app's manifest to make it work.

## Tests and known limits

```text
python -I -B guest/unity-refresh/tests/test_loader.py
python -I -B guest/unity-refresh/tests/test_overlay.py
python -I -B guest/unity-refresh/tests/test_cmodule_loader.py
node guest/unity-refresh/tests/test_loader.js
node guest/unity-refresh/tests/test_cmodule_loader.js
```

The C++17 policy fixture is in `tests/policy_test.cpp`. These tests do not access an emulator. Previous QA evidence on API 37 x86_64: the native ELF ran through an app-owned safe callback via the official CModule transport, approximately 59.48 → 206.08 → 60.00 actual EGL FPS with matching Vulkan/SurfaceFlinger, disposal verified. A separate bounded original, unmodified Unity app on its initial pre-agreement screen accepted the same native ELF and target setter -1 → 240 → -1; the surface was idle, so that does **not** establish actual FPS uplift. Earlier direct runtime diagnostics on a rendering initial screen measured approximately 29.84 → 195.25 → 29.59 FPS without this native transport. The new generic controller, authenticated server, release packaging and Manager orchestration have only offline tests so far. No evidence establishes game login/combat compatibility, safe async invocation in all contexts, all engines, translated ARM or steady 240 FPS. Target APIs can be absent, incompatible or subsequently reset by the app.
