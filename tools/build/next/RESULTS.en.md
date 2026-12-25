# Windows x64 comparison on one host (4 rounds complete)

[简体中文](RESULTS.md) | **English**

[Build steps](README.en.md) · [Per-run summaries](windows-samples.csv) · [Test notes on #299](https://github.com/ModAVD/ModAVD/issues/299#issuecomment-7657445596)

December 12–13, 2026. Windows 11 x64, WHPX, Ryzen AI MAX+ 395, 32 logical processors.
All four groups used the Radeon 8060S hardware renderer (driver 32.0.32029.2010).
Each instance had 4 vCPUs and a 1280×720 display at 240 dpi and 60 Hz. All ran headless with snapshots off.

## Configurations

| CSV group | Configuration tested |
| --- | --- |
| `release` | ModAVD 0.49.0 release, API 34 r14, manager setup, default execution bridge and the light launcher shipped with this version |
| `stock` | New engine built from public sources, 37.1.11-internal-developer, original Google APIs x86_64 37.0 r08 image with guest Bluetooth on |
| `setup` | stock plus key first-boot and launch settings, free-page reclamation on Windows, write-through for userdata and local diagnostics policy |
| `tuned` | setup plus ports of WHPX clock changes, Windows coroutine stack and file I/O optimizations, graphics buffer pools, short polling and selective texture transcoding. The headless test also omitted the virtual sound card |

The last three groups all use the new engine and API 37. The 3 GiB configuration passes `-memory 3072 -lowram` together.
Every group and memory size had its own data disk. We checked the guest SDK level, `MemTotal`, GPU and app ABI on each boot.
The classic engine with API 37 remains a diagnostic configuration outside the release plan.

Both setup and tuned follow the [manager's first-boot logic](https://github.com/ModAVD/ModAVDManager/blob/3e78b687ed7486ff0fbe3e1f21d77b92e1acf162/internal/emu/firstboot.go#L52-L90)
to turn off guest Bluetooth, disable 21 preinstalled apps and configure the same light launcher. Both use WHPX,
batched Vulkan descriptor updates, `acpi_idle`, `tsc` and free-page reporting. We confirmed write-through on the
backing device of `/data`. Neither includes the old image's binary patches or execution bridge.

Of the [0.49.0 patch series](https://github.com/ModAVD/ModAVD/blob/63ddda722d3afd460bef90eed1f1f3bcdaf1bd92/patches/BASE.md),
gfxstream patches 1, 2, 14, 15, 17, 23, 24, 52, 54, 87, 91 and 92 applied in order to the experimental sources.
Some paths are inactive in this build. For example, the Windows Bazel target uses the no-op CPU texture decoder.
We adapted the clock, free-page, large buffer and per-texture BC3 changes to the new interfaces.
The Endfield compatibility fix in gfxstream patch 19 still needs separate work.

The experiments ran in isolated copies. The SHA-256 hashes distinguish the three local ZIPs that report the same version.

| Group | SHA-256 |
| --- | --- |
| stock | `f429af54a1a1377aff3fdf125590cade517ec2772c6c1464bb8e8f1013407af0` |
| setup | `396f8955b2f20747ab3ceb4b2b024f034c41153312167ab0aea948a811ce4e98` |
| tuned | `0ffcca4c73b56a2153d6c9cc06db4536b6a7430d7c1f448c441ffcdc6d7e19cf` |

## Medians across 4 runs per group

| RAM GiB | Group | Idle cores | Draw cores | Draw FPS | Draw private MiB | Draw working set MiB | Post-exit working set MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | release | 0.146 | 0.493 | 60.00 | 4403 | 2949 | 2894 |
| 3 | stock | 1.183 | 1.407 | 60.00 | 4401 | 3679 | 3581 |
| 3 | setup | 0.189 | 0.455 | 60.00 | 4381 | 3479 | 3407 |
| 3 | tuned | 0.259 | 0.484 | 60.00 | 3639 | 3378 | 3312 |
| 6 | release | 0.160 | 0.548 | 60.00 | 7471 | 3007 | 2957 |
| 6 | stock | 1.215 | 1.443 | 59.90 | 7467 | 4337 | 4253 |
| 6 | setup | 0.246 | 0.447 | 60.00 | 7421 | 3664 | 3587 |
| 6 | tuned | 0.335 | 0.497 | 60.00 | 6715 | 3553 | 3482 |

- At 3 GiB, tuned used about 762 MiB less private commit and 302 MiB less working set than stock while drawing.
  Compared with release it used about 764 MiB less private commit, but its working set was 428 MiB larger,
  and still 418 MiB larger after stopping the app.
- Reducing tuned from 6 GiB to 3 GiB saved about 3076 MiB of private commit and 176 MiB of working set.
  These measure commitment and residency. Do not add them. The 3 GiB guest setting leaves host overhead uncapped.
- At 6 GiB, the working set during drawing ranged from 4295.0 to 6098.5 MiB on stock and 3475.4 to 5755.1 MiB on tuned.
  All three API 37 configurations were already high at the home screen in round 3. Private commit did not rise with them. We include that round.
  The cause remains open. Each group combines several changes, so individual patch effects remain unknown.

## Method and limitations

Cold boots ran one at a time, rotating order within each RAM size, preserving data and leaving the Windows file cache intact.
We observed the home screen for 15 seconds and compared a four-color pattern across the app, adb and gRPC.
The same custom arm64-v8a GLES app then ran an animated fragment shader with a 4-second warmup and a 24-second measurement window.
After stopping the test app we observed another 30 seconds. All 32 runs passed the first color check. System services remained available.

- QEMU cores are the process CPU time delta divided by elapsed time. One means one fully occupied logical processor.
  The CSV's `host_cpu_pct` is total host CPU usage during drawing. We sampled QEMU memory once per second and took
  the median for each phase, using seconds 26–30 after app exit. The figures exclude separate manager and launcher processes
  and do not add GPU memory. Group medians use per-run results. Differences use unrounded medians.
- The app logged a monotonic timestamp every 30 frames. Recompute `draw_fps` as `frames × 1,000,000,000 / elapsed_ns`.
  This simple scene runs near the refresh cap and cannot predict game performance or hang rates.
- A separate synthetic ASTC test covered both ABIs and RAM sizes on stock and tuned. All 26,358,744 samples across
  104 cases matched. Selective BC3 transcoding saved 3 MiB of Vulkan image memory for one 1024×1024 ASTC 4×4
  sRGB texture. The same-size UNORM texture was unchanged. Solid color blocks do not establish lossy compression
  quality for real artwork.
- Real games, the manager's new instance flow, actual MAA, windowed mode and power loss remain untested.
  We omit boot time comparisons because the manager performs setup beyond the guest's boot completion flag.

## 3 GiB residency and short polling

In the [additional runs](windows-memory.csv), the nine cold boots labeled `series=spin` are separate from the 32 above.
The release serves as the reference. On one initialized API 37 instance, we varied the graphics queue's idle spin
between 0 and 200 microseconds with the same diagnostic launcher. Only the launcher changed to forward the switches.
The QEMU and gfxstream hashes match tuned. Logs confirmed each setting. Each group ran three times in rotating order.
The release's spin setting was not measured separately, so its CSV field is blank.

| Group | Idle cores | Draw cores | Draw FPS | Draw working set | RAM-sized region | Other resident | Post-exit working set |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| release | 0.151 | 0.473 | 60.00 | 2929 | 2307 | 607 | 2878 |
| spin0 | 0.195 | 0.491 | 60.00 | 3273 | 2887 | 377 | 3216 |
| spin200 | 0.235 | 0.506 | 60.00 | 3311 | 2914 | 397 | 3252 |

All memory values are in MiB. At the end of the drawing window, while the app was still running, we also checked
allocation sizes and page residency in the test QEMU process using
[VirtualQueryEx](https://learn.microsoft.com/windows/win32/api/memoryapi/nf-memoryapi-virtualqueryex) and
[QueryWorkingSetEx](https://learn.microsoft.com/windows/win32/api/psapi/nf-psapi-queryworkingsetex).
Each run had exactly one 3072 MiB private allocation. We use its resident pages as an estimate for guest RAM.
Other resident memory is the rest of the working set at that instant. Both are point samples. Their independent
medians need not sum to the drawing-window median.

Compared with release, spin200 had about 607 MiB more resident in the RAM-sized region and about 210 MiB
less elsewhere. Turning polling off reduced median home-screen CPU by 0.04 cores, with overlapping ranges.
Short polling cannot explain most of the working-set difference.

After stopping the app we totaled free blocks by order from `/proc/buddyinfo`. With 4 KiB pages,
`page_reporting_order=9` sets the minimum reported block size to 2 MiB. Median free space in blocks of
at least 2 MiB was 760 MiB on release and 154 MiB on spin200. This suggests testing smaller reporting units.
The first spin0 run did not capture free blocks by order, so those fields are blank.

## Minimum block size for free-page reporting

The [per-run summaries](windows-memory.csv) include nine more cold boots under `series=page`.
We kept short polling at 200 microseconds on the same 3 GiB API 37 instance and rotated three runs per setting.
Only the guest's [page_reporting_order](https://github.com/torvalds/linux/blob/v6.12/mm/page_reporting.c#L259) changed.
We checked the actual page size, read the setting back and checked the Windows discard logs.
The minimum reported blocks for order9, order4 and order2 were 2 MiB, 64 KiB and 16 KiB respectively.
Memory values are in MiB, using the same measurement method as above.

| Group | Idle cores | Draw cores | Draw FPS | Draw working set | RAM-sized region | Other resident | Post-exit working set |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| order9 | 0.205 | 0.480 | 59.96 | 3302 | 2903 | 399 | 3251 |
| order4 | 0.531 | 0.536 | 50.35 | 3010 | 2608 | 401 | 2924 |
| order2 | 0.971 | 1.072 | 14.18 | 2926 | 2459 | 399 | 2714 |

Using 64 KiB saved about 292 MiB of working set during drawing compared with 2 MiB, but every run stayed below 53 FPS.
At 16 KiB the working set fell by a further 83 MiB and all three runs fell below 16 FPS. The range of median private
commit was only about 6 MiB. The app timestamps every 30 frames. Stalls can make the interval between the two sample
endpoints longer than the 24-second host measurement. We would keep both smaller block sizes off by default in this setup.

## Changing when reclamation runs

The [per-run summaries](windows-memory.csv) include 12 more cold boots under `series=policy`, three per group.
All ran on the same 3 GiB API 37 instance with the same binaries and 200 microseconds of polling.
The CSV's `report_order` and `min_block_kib` describe the home-screen settings. After the home-screen window,
we applied the following actions, then waited 2.5 seconds before opening the test app. This time is outside the
reported drawing FPS. All memory figures are in MiB.

- base9 kept the 2 MiB minimum and steady6 kept 256 KiB.
- start4 used 64 KiB on the home screen and switched back to 2 MiB before opening the app.
- compact9 kept 2 MiB and requested [memory compaction](https://docs.kernel.org/6.12/admin-guide/sysctl/vm.html#compact-memory)
  once inside the guest before opening the app. No page cache was dropped or Windows setting changed.

| Group | Idle cores | Draw cores | Draw FPS | Draw working set | RAM-sized region | Other resident | Post-exit working set |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| base9 | 0.184 | 0.456 | 60.00 | 3335 | 2956 | 389 | 3281 |
| steady6 | 0.283 | 0.462 | 59.24 | 3196 | 2814 | 387 | 3132 |
| start4 | 0.576 | 0.439 | 60.00 | 3111 | 2730 | 381 | 3058 |
| compact9 | 0.215 | 0.462 | 60.00 | 2711 | 2325 | 386 | 2652 |

Compared with base9, compact9 used about 624 MiB less working set during drawing. Both ran at about 60 FPS,
with similar residency outside the RAM-sized region. Compaction took 2.12, 1.27 and 1.26 seconds
(`action_ms` includes the adb round trip). Median free space in blocks of at least 2 MiB went from
190 MiB before compaction to 744 MiB after the app stopped. The operation requires guest privileges and
adds startup latency. We did not run it during a game or make it a default.
The `draw_report_order` column records the setting after the action.

## Foreground ARM64 allocation with 3 GiB of guest RAM

[Six separate memory trials](windows-pressure.csv) used the same API 37 test disk as tuned, keeping the 2 MiB minimum.
We cold-booted each configuration three times in pairs, reversing the order in the middle pair.
We applied the action before app launch, waited seven seconds and measured the working set. A custom arm64-v8a app kept drawing
while a native thread filled memory in 64 MiB increments, up to 1 GiB. It can stop early if the guest runs low on available memory.

All six runs filled 1 GiB, held it for about 24 seconds and verified every 64-bit word with zero mismatches.
Each run checked 60 streamed screenshots during the hold. System services stayed up. Values are medians of three trials,
with memory in MiB. Pre-launch and hold measurements are point samples. The roughly ten-second FPS window excludes writing
and verification. After freeing memory, stopping and uninstalling the test app, we measured working set over seconds 26–30.

| Setting | Pre-launch working set | Holding | After exit | Private commit while holding | Hold FPS |
| --- | ---: | ---: | ---: | ---: | ---: |
| No compaction | 3269 | 3504 | 3239 | 3628 | 60.00 |
| One pass | 2887 | 3527 | 2876 | 3649 | 60.01 |

A single pass reduced the pre-launch working set by about 382 MiB. It was still about 364 MiB smaller
after exit. Both groups held about 3500 MiB of working set while the app used the 1 GiB, with no saving
in the compaction group. The median compaction time was 1.23 seconds. Median time to fill 1 GiB
also increased from 1.13 to 2.26 seconds. This cost matters for initial loading, so home-screen memory
alone is insufficient to choose a default. The probe did not use real game assets.

## Functional checks on the tuned build

- **Rendering and exit**. Custom x86_64 and arm64-v8a apps created Vulkan swapchains on both 3 and 6 GiB instances.
  Each combination presented 600 frames and passed pattern checks. We also stopped the test app during presentation
  12 times. The Activity service stayed available and the system_server process did not change.
- **Pause and resume**. On a 3 GiB instance we requested pauses of 1, 2 and 3 seconds. Elapsed host time minus
  guest uptime growth was about 1.06, 2.06 and 3.05 seconds. The clock source stayed on tsc. Four-color and streaming
  checks passed after resume. Snapshots remain untested.
- **Capture**. A separate adapter read gRPC MMAP frames, swapped color channels and wrote a test shared memory mapping.
  Across three sets of 240 published frames, ModAVDExtras and the MuMu compatibility API returned 1435 and 1408
  samples respectively, with zero full-frame mismatches. Repeated reads are possible and the compatibility API has
  no frame number. This leaves ordering and actual MAA integration unverified.
- **Storage**. The backing device of `/data` was vdc in write-through mode on the 3 GiB instance.
  A mix of 4709 buffered and direct writes ranging from 4 KiB to 1 MiB produced a 1 GiB file.
  After sync and again after a clean shutdown and cold boot, its SHA-256 was
  `d09f955ea6448e89a6537e25bdc68932f07aef49e574c6bc17fc96298d5aa77e`, matching the independent host calculation.
- **Guest modules**. Both stock and tuned logged a kernel block on `test_meminit` and loader blocklist entries
  for `snd_aloop` and `vkms`. The guest's `dlkm_loader` then reported incomplete loading. Both guests booted
  with the Activity service available. The [launcher](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/launcher/launch_qemu/kernel_device.cc#40)
  explicitly sets `module_blacklist=test_meminit` for API 34–37. We left this policy intact. The impact in other scenarios remains open.

## Verify 3 GiB on the new engine with API 37

The migration targets the new engine and API 37 together. The classic engine with API 37 serves only as a control.
Create a separate test AVD with its own data disk. Keep existing user instances on their original engine.
Follow the [repository rules](../../../AGENTS.en.md) for private adb ports and sync before shutdown.

On Windows, the two engines can still share a discovery directory even with separate disks and ports.
When the new engine exited in our test, the classic headless instance lost its `pid_*.ini` file.
The process stayed alive and adb still worked. For a transfer, export, sync and shut down the old test
instance cleanly before starting the new one. If both must run at once, give only the new engine process
its own `LOCALAPPDATA` and confirm the two discovery directories differ. Leave the system and user
environment settings unchanged.

With the official `emulators;16969890` preview and the Google APIs x86_64 `37.0_r08` image,
`-memory 3072` alone was raised to 4096 MiB. Setting `hw.ramSize=3072` and passing only `-lowram` also resulted
in 4096 MiB. Passing `-memory 3072 -lowram` together gave QEMU `-m 3072`, and the guest's
`MemTotal` in `/proc/meminfo` fell from about 4,006,000 KiB to 3,040,000 KiB. Yet `hardware-qemu.ini`
still showed 4096. [Writing the hardware configuration](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/libs/hardware_config/memory_config.cc#244)
and [building the QEMU arguments](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/launcher/launch_qemu/memory_device.cc#46)
are separate steps. When changing builds, check both the process arguments and guest memory, then repeat after
a clean shutdown and cold boot. The 3 GiB setting describes guest RAM. Measure host private commit and working set separately.

The local `37.1.11-internal-developer` build also booted with 3 GiB using the same two arguments.
The launcher checks ownership of its temporary directory. If it reports an untrusted ancestor, set
`ANDROID_TMP` for that process to a new, dedicated path under a user-owned directory in the workspace.
Let the launcher create it and keep permissions on shared directories intact.

## Before comparing builds on the same host

Keep the test adb path and each instance's private ports fixed. Record the engine build, image revision,
actual Vulkan device and guest setup. We used 4 vCPUs, 720p, 60 Hz, headless mode and no snapshots.
Keep the data disks separate and rotate the cold boot order. The manager returns after boot configuration.
Direct launch timing stops at `sys.boot_completed=1`. The two timings have different endpoints.

Check the guest's Bluetooth state before comparing CPU usage with the release build.
[The manager's first-boot setup](https://github.com/ModAVD/ModAVDManager/blob/3e78b687ed7486ff0fbe3e1f21d77b92e1acf162/internal/emu/firstboot.go#L81-L90)
turns off guest Bluetooth. In this build with `-no-netsim`, the stock image started with Bluetooth on.
Its Bluetooth service used about one logical core even on the home screen. After applying that setting to
an isolated test instance, sync, shut down cleanly and measure after a cold boot. CPU usage can stay high
immediately after turning Bluetooth off.

- **Audio**. In this [launcher revision](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/launcher/launch_qemu/audio_device.cc#48),
  mixing stays on with `-audio none`. Passing `-no-audio` disables mixing but still creates a virtual sound card.
- **Display**. Wake the guest and compare a known pattern across app, adb and gRPC readbacks.
  [getScreenshot](https://android.googlesource.com/platform/hardware/generic/goldfish/+/e5796de409e8e612fa969f313ceabb4a9ea61d93/emulator/plugin/grpc/services/emulator_controller_methods/display_service.cc#638)
  may return `UNAVAILABLE` before the first frame. Record this separately from a black frame or a pixel mismatch.
  Valid dimensions and frame numbers can still accompany a black screen.
- **Memory**. Sample QEMU working set and private commit on the home screen, under fixed load and after the
  test app stops. Take the median for each phase. Do not add these metrics. Check the effect of guest setup
  on the same image before evaluating host optimizations.
  To test free page reporting on Windows, use the manager and rebuilt QEMU 11 from the same candidate package.
  On the same host, compare runs with reporting disabled and enabled. Confirm that QEMU receives guest reports in the enabled run.
  Record QEMU's `Working Set - Private` and `Private Bytes` separately for each phase.
