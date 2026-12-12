# Windows x64 comparison on one host (first 3 of 4 rounds)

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

The experiments ran in isolated copies. The SHA-256 hashes distinguish the three local ZIPs that report the same version.

| Group | SHA-256 |
| --- | --- |
| stock | `f429af54a1a1377aff3fdf125590cade517ec2772c6c1464bb8e8f1013407af0` |
| setup | `396f8955b2f20747ab3ceb4b2b024f034c41153312167ab0aea948a811ce4e98` |
| tuned | `0ffcca4c73b56a2153d6c9cc06db4536b6a7430d7c1f448c441ffcdc6d7e19cf` |

## Medians across 3 runs per group

| RAM GiB | Group | Idle cores | Draw cores | Draw FPS | Draw private MiB | Draw working set MiB | Post-exit working set MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | release | 0.143 | 0.484 | 60.00 | 4411 | 2947 | 2887 |
| 3 | stock | 1.173 | 1.378 | 60.00 | 4399 | 3680 | 3580 |
| 3 | setup | 0.177 | 0.450 | 60.00 | 4394 | 3491 | 3421 |
| 3 | tuned | 0.264 | 0.470 | 60.00 | 3634 | 3401 | 3337 |
| 6 | release | 0.169 | 0.541 | 60.00 | 7464 | 3009 | 2958 |
| 6 | stock | 1.203 | 1.426 | 59.88 | 7470 | 4373 | 4281 |
| 6 | setup | 0.235 | 0.447 | 60.00 | 7422 | 3682 | 3606 |
| 6 | tuned | 0.284 | 0.491 | 60.00 | 6721 | 3564 | 3501 |

- At 3 GiB, tuned used about 765 MiB less private commit and 279 MiB less working set than stock while drawing.
  Compared with release it used about 778 MiB less private commit, but its working set was 453 MiB larger,
  and still 449 MiB larger after stopping the app.
- Reducing tuned from 6 GiB to 3 GiB saved about 3087 MiB of private commit and 163 MiB of working set.
  These measure commitment and residency. Do not add them. The 3 GiB guest setting leaves host overhead uncapped.
- At 6 GiB, the working set during drawing ranged from 4295.0 to 6098.5 MiB on stock and 3542.9 to 5755.1 MiB on tuned.
  All three API 37 configurations were already high at the home screen in round 3. Private commit did not rise with them. We include that round.
  The cause remains open. Each group combines several changes, so individual patch effects remain unknown.

## Method and limitations

Cold boots ran one at a time, rotating order within each RAM size, preserving data and leaving the Windows file cache intact.
We observed the home screen for 15 seconds and compared a four-color pattern across the app, adb and gRPC.
The same custom arm64-v8a GLES app then ran an animated fragment shader with a 4-second warmup and a 24-second measurement window.
After stopping the test app we observed another 30 seconds. All 24 runs passed the first color check. System services remained available.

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
