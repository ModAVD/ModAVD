# Optional Unity native refresh compatibility developer component

[简体中文](README.md) | **English**

This component is an independently built Android native shared library, not the ARM translation bridge, an interpolator, or a default app injector. It is intended for explicitly authorized test applications on an isolated developer-owned Next instance. Nothing is installed or enabled by default.

## Native interface

The application-specific operation lives in `libmodavd_unity_refresh.modavdunity.so`. The C ABI exports only `modavd_unity_apply_v1` and `modavd_unity_restore_v1`. The caller supplies the exact selected Android package, desired FPS and the address of the loaded IL2CPP exported resolver. It must call on the actual `UnityMain` thread. The module checks the process identity, thread, known security components, exported resolver and both Unity method pointers against executable ELF segments. It uses only the named Unity target-frame-rate getter/setter, not offsets or patches. If the setter does not round-trip it rolls back; restoration preserves a newer application-selected value. An app restart discards the in-memory session. It does not continuously override applications or hook engine code.

An app may use the API explicitly in its own Unity native plugin. A separate manual developer loader uses the standard Frida API only to attach to a user-selected already running process, load the native library and call its two exports. It is not a replacement implementation of the Unity setter. Requires a legitimately exposed developer library, explicitly authorized root/debug facility, official matching Frida client/server and an existing per-instance loopback ADB forward. It does not install Frida, change app/root settings, patch APKs, bypass any protection or try alternate loading routes. A known protection component or access rejection ends the experiment; the list of names is not an assurance of absence of other protection. Use only with application-owner approval. The loader is not connected to manager/UI/startup or app auto-discovery. The test transport uses Frida Process.runOnThread: running on UnityMain is not equivalent to synchronizing with a known safe Unity player-loop callback. A suspended thread may hold engine/loader locks; the call may deadlock or crash the test app. Treat this transport as developer-only until proven at a safe frame boundary, preferably via an application-owned callback. Do not ship an automatic production toggle based on this transport. On a stall or crash stop the session and restart the disposable test app normally.

## Offline build and optional deployment

Use Android NDK r28c (28.2.13676358) and PowerShell on Windows:

```powershell
./guest/unity-refresh/build.ps1 -Ndk <ndk-directory> -OutDir <external-output-directory>
```

This builds both native guest ABIs (x86_64 and arm64-v8a), API 30+, 16 KiB alignment. The build outputs under `libs/<abi>/` are pinned in `payload.SHA256SUMS.txt`. Do not commit binaries. To include the explicitly selected payload in an engine release, see [optional packaging](../../tools/pubrel/UNITY-REFRESH.en.md). The arm64 library is for a native ARM64 Android guest, not proof of Android-on-x86 translated ARM compatibility. The current Next engine's ARM translator cannot load this into a native x86_64 app automatically.

For an authorized developer image, Android's [manufacturer public library namespace mechanism](https://source.android.com/docs/core/permissions/namespaces_libraries) supports the additive path `/system/lib64/libmodavd_unity_refresh.modavdunity.so` and the matching `/system/etc/public.libraries-modavdunity.txt`. An app targeting API 31+ must explicitly declare `<uses-native-library>` in its own manifest; do not modify another app's manifest, override linker namespaces or change SELinux to circumvent that requirement. An unmodified stock Google Play image does not contain these files. A legitimate developer image may supply those files, with the platform's required public-library labeling and permissions. The optional archive builder creates an additive [KernelSU module](https://kernelsu.org/guide/module.html):

```text
python guest/unity-refresh/build-overlay.py --payload <output>/libs --abi x86_64 --output <external-output>/unity-refresh.zip
```

The archive contains only metadata, a collision/ABI guard, LICENSE/NOTICE at its root and those two mounted files. It requires an already supported system-mount metamodule, such as official meta-overlayfs, when the installed KernelSU version uses metamodules. It does not enable/install any metamodule, mount or root by itself. A developer consciously chooses a disposable instance and can use ModAVD's documented `ksu <i> module install <zip>` and `ksu <i> module remove modavd-unity-refresh` workflow. Install/remove require an instance restart and are not automatically performed here. If either public library path already exists, the module aborts; no shared image or existing system file is replaced. The file labeling/namespace exposure must be checked on the authorized image, and if unavailable stop. An overlay build is not evidence of an actually working guest installation.

## Manual developer session

The optional loader currently supports only the verified x86_64 server binary and is deliberately bounded (1–300 seconds) and requires an already-running authorized application with a unique process, one installed APK whose SHA-256 was explicitly selected and active high-refresh Android display. Use a separately installed official Frida 17.32.1 client (see `requirements.txt`, the Windows x64 wheel pinned by hash) and official Android server. The prior QA used the official Android x86_64 server release archive SHA-256 `8f3ae0a4218fb02122ff5a193597d65c301538010ecceaa30b6e2a342c6dd2bb`, unpacked SHA-256 `b1b2eadc628290ceec15b16b9baf02d18a907a0ca90f17351a05486a55111ec4`. Neither server nor client is distributed here. Follow the official [Frida developer documentation](https://frida.re/docs/android/) only for the ordinary authorized attachment facility; do not use techniques that obscure tools or evade a game's security. Bind the guest server to loopback only on port 27042. The loader checks the listening process and executable SHA-256 before attachment. The existing private ADB forward must connect the chosen instance's server to a local loopback port. Remove it and the server when finished.

```text
python guest/unity-refresh/loader.py --root <modavd-root> --instance <test-index> --package <authorized-app> --apk-sha256 <selected-digest> --guest-library /system/lib64/libmodavd_unity_refresh.modavdunity.so --library-sha256 <payload-digest> --frida-port <existing-loopback-port> --fps 240 --seconds 30 --authorized-app
```

The loader does not launch or stop apps. It rejects an unexpected AVD, non-local/private transport, changed process, wrong APK/library digest (the latter must also match the source-controlled ABI pin), disabled SELinux, missing Unity exports or known protection component. It attempts restoration on session end; if a security rejection, process exit or access failure prevents verified restoration, stop attaching and restart the selected test app normally. The library does not execute automatically on loaded or restarted apps. The tool needs an explicit new session for every process restart. Loading or selecting an app does not grant permission to instrument unrelated apps.

## Tests and limits

```text
python -I -B guest/unity-refresh/tests/test_loader.py
python -I -B guest/unity-refresh/tests/test_overlay.py
node guest/unity-refresh/tests/test_loader.js
```

The native policy fixture in `tests/policy_test.cpp` can be compiled as ordinary C++17 with `include/` on the include path. These tests never access an emulator. Two builds with the pinned NDK produced identical outputs in separate build directories; inspect ELF64 machine, SONAME, exported symbols and LOAD alignment. The native payload/overlay/loader has not been tested live. In earlier QA, an original unmodified Unity game rendered approximately 29.84 → 195.25 → 29.59 actual EGL FPS on its initial pre-agreement screen, with matching Vulkan and SurfaceFlinger, using a separate direct runtime experiment. That evidence does not validate this new shared library, game login/combat, all engines, translated ARM or stable 240 FPS. The target API may be absent, incompatible, or reset by the app. Never report a target or display refresh count as measured application FPS.
