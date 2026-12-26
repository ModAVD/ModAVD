// Include in host/frame_buffer_unittest.cpp after FrameBufferGuestVulkanOnlyTest.
// Requires virtio_gpu_format_utils.h and virtio_gpu_resource.h.
TEST_F(FrameBufferGuestVulkanOnlyTest, LargeScanoutTransfers) {
    ASSERT_TRUE(initFrameBuffer(16, 16));
    constexpr uint32_t width = 512, height = 513;
    constexpr size_t stride = width * 4, size = stride * height;
    static_assert(size - 1 >= (1u << 20));  // The short backing must still exercise deferral.
    constexpr size_t offset = 2 * stride;
    uint32_t handle = 9400;
    for (bool readFirst : {false, true}) {
        stream_renderer_resource_create_args args = {
            .handle = ++handle,
            .target = 2,
            .format = VIRGL_FORMAT_R8G8B8A8_UNORM,
            .bind = VIRGL_BIND_RENDER_TARGET | VIRGL_BIND_SAMPLER_VIEW |
                    VIRGL_BIND_SCANOUT | VIRGL_BIND_SHARED,
            .width = width,
            .height = height,
            .depth = 1,
            .array_size = 1,
        };
        // Put the boundary between the two IOVs inside the row to be written.
        std::vector<uint8_t> guest(size, 0x7a);
        struct iovec backing[] = {{guest.data(), offset + 3},
                                  {guest.data() + offset + 3, size - offset - 3}};
        auto resource = VirtioGpuResource::Create(&args, backing, 2);
        ASSERT_TRUE(resource.has_value());
        stream_renderer_box full = {.w = width, .h = height, .d = 1};
        std::vector<uint8_t> result(size + 2, 0x5a);
        std::vector<struct iovec> one{{result.data() + 1, size}};
        std::vector<uint8_t> expected(size, 0);
        if (readFirst) {
            for (size_t i = 0; i < size; ++i) expected[i] = static_cast<uint8_t>(7 * i + 1);
            ASSERT_TRUE(mFb->updateColorBuffer(handle, 0, 0, width, height,
                                              *ToGfxstreamFormat(args.format), expected.data()));
            ASSERT_EQ(resource->TransferRead(0, &full, one), 0);
            EXPECT_TRUE(std::equal(expected.begin(), expected.end(), result.begin() + 1));
        }

        // A first partial upload leaves zeroes elsewhere. A preceding whole read must survive.
        stream_renderer_box row = {.y = 2, .w = width, .h = 1, .d = 1};
        std::fill_n(guest.begin() + offset, stride, 0xc3);
        std::fill_n(expected.begin() + offset, stride, 0xc3);
        ASSERT_EQ(resource->TransferWrite(0, &row), 0);
        std::vector<struct iovec> two{{result.data() + 1, size - 7},
                                      {result.data() + 1 + size - 7, 7}};
        ASSERT_EQ(resource->TransferRead(0, &full, two), 0);
        EXPECT_TRUE(std::equal(expected.begin(), expected.end(), result.begin() + 1));
        EXPECT_EQ(result.front(), 0x5a);
        EXPECT_EQ(result.back(), 0x5a);

        // Reusing a larger allocation must not make a short backing valid.
        resource->DetachIov();
        EXPECT_EQ(resource->TransferRead(0, &full), -EINVAL);
        struct iovec shorter = {guest.data(), size - 1};
        resource->AttachIov(&shorter, 1);
        EXPECT_EQ(resource->TransferRead(0, &full), -EINVAL);
        EXPECT_EQ(resource->TransferWrite(0, &full, one), -EINVAL);
        EXPECT_EQ(resource->Destroy(), 0);

        // An explicit full-sized IOV cannot enlarge an initially short backing either.
        args.handle = ++handle;
        auto fresh = VirtioGpuResource::Create(&args, &shorter, 1);
        ASSERT_TRUE(fresh.has_value());
        const int status = readFirst ? fresh->TransferRead(0, &full)
                                     : fresh->TransferWrite(0, &full, one);
        EXPECT_EQ(status, -EINVAL);
        EXPECT_EQ(fresh->Destroy(), 0);
    }
}
