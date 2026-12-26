# ModAVD Capture-V4 Black-Box Acceptance & Regression Test Plan

## Scope & Test Harness Layout
All standalone unit/GPU tests live under `incoming/engine/windows-gfxstream-owned-render-metadata/tests/v4_unit_tests/` (permitted by `scripts/checks.py` `check_incoming()`, scanned by `scripts/privacy.py`). Build outputs go strictly to an external temporary/scratch directory.

## Compiler & SDK Prerequisites Verified
- **Windows Host Compilers**: `clang-cl` (`clang-r596125` 22.0.2) and MSVC `cl` (19.52.37029) under VS 18 x64 `VsDevCmd.bat`
- **HLSL Shader Compiler**: Windows SDK `10.0.26100.0` `dxc.exe` (1.9, Shader Model `6_0`)
- **Streamline SDK**: `2.14.16` (`sl.h`, `sl_consts.h`, `sl_matrix_helpers.h`, `sl_dlss.h`, `sl_dlss_g.h`)
- **Vulkan Headers**: `hardware/google/gfxstream/third_party/vulkan/include/vulkan/vulkan_core.h` (`VK_NV_optical_flow` spec v1)
- **Hardware / Driver**: NVIDIA GeForce RTX 5060 (`nvofapi64.dll` present)
- **Ubuntu CI (`ubuntu-24.04`)**: `g++ -std=c++17` (platform-independent wire & projection math checks only; no Windows D3D12/DXC/Streamline)

---

## Milestone Test Matrix

### M1: Unified Capture-V4 Wire Contract & Repo Hygiene
1. **Repo Checks (`ModAVD`)**:
   - `python scripts/checks.py metadata --root .` exits 0 (`Incoming patches OK`, `Changelog fragments OK`).
   - `python scripts/privacy.py .` exits 0 (`0 failures`).
   - Legacy V1/V2/V3/guest-HAL/companion files removed; `host-present-build-lock.json` and `.github/workflows/guest-hal-qa.yml` cleanly reference only active V4 artifacts.
2. **Wire & Handshake Unit Tests (`v4_wire_test.cpp`)**:
   - `static_assert` wire packet sizes and `kVersion == 4`, magic constants (`kHelloMagic`, `kBundleMagic`, `kAckMagic`).
   - Encode/decode round-trip for `Hello`, `Request`, `Control` (`Challenge`/`Proof`/`Ready`/`ReadyAck`), `Bundle` (2 resources: `Role::Color` `RGBA8Unorm` + `Role::Depth` `R32Float`), and `Ack`.
   - `EngineHandshake` / `ReceiverHandshake` happy path (`Challenge` -> `Proof` verified OS handle -> `Ready` -> `ReadyAck` -> `admittedSession() != 0`).
   - Rejection of malformed inputs: truncated buffers, wrong magic/version/capabilities, `nonce == session`, zero/invalid handles, duplicate resource/fence IDs or receiver handles, `NaN`/`Inf` in metadata, missing `ActualRenderExecution | ActualAnbPost | DepthKnown`, `depthWriteDraws == 0`, out-of-range `slotIndex >= 3`, invalid handshake transitions (e.g. out-of-order `Ready` before `Proof` verification).
   - `Ledger` multi-slot (`kMaxPendingBundles == 3`) tracking: accepts up to 3 concurrent in-flight bundles keyed by `(token.capture, slotIndex)`, rejects 4th in-flight or non-monotonic capture ID, retires exact matching `Ack`, rejects mismatched `Ack`.

### M2: Goldfish/QEMU Pipe Plumbing & Gfxstream Color + Real Depth Producer
1. **Depth-Pass Classifier & Vulkan Flag Normalization Unit Tests (`v4_depth_classifier_test.cpp`)**:
   - Rejects square shadow maps (`w == h < 2048`) and post-rotation aspect mismatch `> 0.35` vs display.
   - Rejects passes with `depthWriteDraws == 0`.
   - Selects primary 3D scene pass (e.g., `1382x778` highest `depthWriteDraws`) and infers `DepthConvention::Reversed` (`clearDepth <= 0.05f` or `GREATER`/`GREATER_OR_EQUAL`) vs `DepthConvention::Standard` (`clearDepth >= 0.95f` or `LESS`/`LESS_OR_EQUAL`).
   - Verifies `VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT` stripping when adding `SAMPLED | TRANSFER_SRC` and `VK_MEMORY_PROPERTY_LAZILY_ALLOCATED_BIT` masking.
   - Verifies stale (`age > 150 ms`) or missing depth emits 0 V4 bundles (2D UI honest skip).
2. **Engine Build & Binary Inspection**:
   - Bazel release build of `@gfxstream//host:gfxstream_backend`, `@qemu//:qemu-system-x86_64`, `@goldfish//emulator/launcher:emulator` succeeds with `/EHs-c-` compliance.
   - `emulator.exe` contains `.mdpr` `"MAVDPR1\x00"` section.

### M3: Fishtank V4 Consumer, Host GPU Optical Flow & Streamline DLSS
1. **Streamline Projection Math Tests (`v4_math_test.cpp`)**:
   - `Standard` and `Reversed` projection `sl::float4x4` builders verified with `sl::matrixFullInvert` and `sl::matrixMul`: `||M * inv(M) - I||_inf < 1e-4` across typical aspect ratios (`16:9`, `21:9`, `9:16` portrait).
   - `mvecScale == {1.0f / W, 1.0f / H}`, `depthInverted` matches convention, `cameraMotionIncluded == eTrue`, `motionVectors3D == eFalse`.
2. **RTX 5060 GPU Optical Flow & HLSL Shader Tests (`v4_gpu_test.cpp`)**:
   - Compiles `upsample_mvec.hlsl` and `of_fallback.hlsl` with `dxc.exe` (`cs_6_0`) with 0 errors/warnings.
   - Runs `HostOpticalFlowEngine` on two synthetic `640x360` textured frames shifted by `(+12 px right, +4 px down)` with matching synthetic `R32_FLOAT` depth:
     - Path A (`VK_NV_optical_flow` + depth-guided HLSL upsample): interior `CurrentToPreviousPixels` MAE vs `(-12.0f, -4.0f)` `<= 1.0 px`.
     - Path B (pure D3D12 HLSL hierarchical block-matching fallback): interior `CurrentToPreviousPixels` MAE vs `(-12.0f, -4.0f)` `<= 1.5 px`.
   - Discontinuous frame pair triggers `sceneCut == true` -> `sl::Constants::reset == sl::eTrue`.
   - Stress loop (e.g. 500 frames) verifies zero leaked NT handles (`GetProcessHandleCount` stays bounded) and clean COM cache eviction on generation change.
3. **Fishtank Build**:
   - Ninja builds `fishtank.exe` with `.mdpr` `"MAVDPR1\x00"` intact and zero V3/explicit-present leftovers.

### M4: Integration, Repo Sync, Backup/Deploy & Live Launch Smoke
1. `scripts/checks.py metadata` and `scripts/privacy.py` pass on final `ModAVD` repo state; `host-present-build-lock.json` SHA-256 digests match all patches.
2. Back up `D:\ModAVD` originals, deploy all 6 binaries (`ModAVD.exe`, `tools\modavd.exe`, `emulator.exe`, `qemu-system-x86_64.exe`, `gfxstream_backend.dll`, `fishtank.exe`), and launch `D:\ModAVD` (`mas_8` / Endfield):
   - Process tree spawns with `MAVDPR1` pipe connected (`EngineHandshake` + `ReceiverHandshake` complete).
   - 2D Android launcher presents cleanly via Qt RGB fallback (no fake DLSS inputs, no crash).
