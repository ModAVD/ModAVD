# 缩小录屏测试

在已应用本补丁的 Goldfish 临时源码里，将 `recording_downscale.inc` 的内容追加到 `emulator/plugin/grpc/services/screen_recording_impl_test.cc` 的末尾，放在原有命名空间结束之后。

在同目录的 `BUILD.bazel` 中，给 `screen_recording_impl_test` 的 `deps` 增加以下四项。

```starlark
"//emulator/libs/display_pipeline:core",
"//emulator/libs/display_pipeline:cpu_pipeline",
"@abseil-cpp//absl/types:span",
"@pixman//:pixman-1",
```

在模拟器构建环境中运行 `bazel test --config=release @goldfish//emulator/plugin/grpc/services:screen_recording_impl_test`。

- `CpuDownscaleMatchesStagedRgbAndReleasesScratch` 核对缩小、等尺寸、补黑边、变更尺寸和重复帧。用两种像素排列逐字节比较原先的中转结果，同时检查目标两侧的哨兵和保留的缓冲容量。
- `FailedPartialDownscalePreservesEveryPreviousPixel` 让未声明失败保护的槽写到一半就报错，检查已录制的上一帧是否完整，以及首次读取失败时是否输出黑帧。
