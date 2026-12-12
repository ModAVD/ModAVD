// Android x86_64 command-line workload. No WSI, layers, extensions or game assets.
#include <vulkan/vulkan.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define REQUIRE(x) do { if (!(x)) { fprintf(stderr, "FAIL line=%d %s\n", __LINE__, #x); exit(2); } } while (0)
#define VK(x) do { VkResult rc_ = (x); if (rc_ != VK_SUCCESS) { fprintf(stderr, "FAIL line=%d VkResult=%d %s\n", __LINE__, rc_, #x); exit(3); } } while (0)

enum { N = 3, WIDTH = 4096, SAMPLE_BYTES = 16 * 16 * 4, UPLOAD = 16 << 20 };
static VkInstance instance;
static VkPhysicalDevice pd;
static VkDevice dev;
static VkPhysicalDeviceMemoryProperties memory;
static VkQueue queue;
static VkCommandPool pool;
static VkCommandBuffer cmd;
static VkDescriptorPool descriptors;
static VkDescriptorSetLayout layout;
static VkDescriptorSet sets[N];
static VkPipelineLayout pipelineLayout;
static VkPipeline pipeline;
static VkSampler sampler;
static unsigned hold;
static int check;
typedef struct { VkBuffer buffer; VkDeviceMemory mem; uint8_t *data; } HostBuffer;
static HostBuffer src, out;
static const VkFormat formats[] = {VK_FORMAT_ETC2_R8G8B8_SRGB_BLOCK, VK_FORMAT_ETC2_R8G8B8A8_SRGB_BLOCK};
static const char *names[] = {"rgb", "rgba"};

static int64_t usec(void) {
    struct timespec ts;
    REQUIRE(clock_gettime(CLOCK_BOOTTIME, &ts) == 0);
    return (int64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

static void stage(const char *prefix, const char *suffix, unsigned seconds) {
    printf("STAGE %s%s %.6f\n", prefix, suffix, usec() / 1e6);
    fflush(stdout);
    while (seconds) seconds = sleep(seconds);
}

static VkDeviceMemory allocate(VkMemoryRequirements req, VkMemoryPropertyFlags flags) {
    uint32_t k;
    for (k = 0; k < memory.memoryTypeCount; ++k)
        if ((req.memoryTypeBits & (1u << k)) &&
            (memory.memoryTypes[k].propertyFlags & flags) == flags) break;
    REQUIRE(k < memory.memoryTypeCount);
    VkMemoryAllocateInfo info = {.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize=req.size, .memoryTypeIndex=k};
    VkDeviceMemory m;
    VK(vkAllocateMemory(dev, &info, NULL, &m));
    printf("ALLOC type=%u flags=0x%x bytes=%" PRIu64 "\n",
           k, memory.memoryTypes[k].propertyFlags, (uint64_t)req.size);
    return m;
}

static HostBuffer host_buffer(VkDeviceSize size, VkBufferUsageFlags usage) {
    HostBuffer b;
    VkBufferCreateInfo info = {.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size=size, .usage=usage};
    VK(vkCreateBuffer(dev, &info, NULL, &b.buffer));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(dev, b.buffer, &req);
    b.mem = allocate(req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    VK(vkBindBufferMemory(dev, b.buffer, b.mem, 0));
    void *ptr;
    VK(vkMapMemory(dev, b.mem, 0, size, 0, &ptr));
    b.data = ptr;
    memset(ptr, 0, (size_t)size);
    return b;
}

static void free_buffer(HostBuffer b) {
    vkUnmapMemory(dev, b.mem);
    vkDestroyBuffer(dev, b.buffer, NULL);
    vkFreeMemory(dev, b.mem, NULL);
}

static void init(void) {
    VkApplicationInfo app = {.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName="ETC2Check", .apiVersion=VK_API_VERSION_1_1};
    VkInstanceCreateInfo ii = {.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo=&app};
    VK(vkCreateInstance(&ii, NULL, &instance));
    uint32_t count = 1;
    VkResult result = vkEnumeratePhysicalDevices(instance, &count, &pd);
    REQUIRE((result == VK_SUCCESS || result == VK_INCOMPLETE) && count);
    VkPhysicalDeviceProperties props;
    VkPhysicalDeviceFeatures features;
    vkGetPhysicalDeviceProperties(pd, &props);
    vkGetPhysicalDeviceFeatures(pd, &features);
    vkGetPhysicalDeviceMemoryProperties(pd, &memory);
    printf("GPU %s vendor=%04x device=%04x ETC2=%u\n", props.deviceName, props.vendorID,
           props.deviceID, features.textureCompressionETC2);
    REQUIRE(features.textureCompressionETC2);
    REQUIRE(!check || SAMPLE_BYTES % props.limits.minStorageBufferOffsetAlignment == 0);
    for (int i = 0; i < 2; ++i) {
        VkImageFormatProperties ip;
        VK(vkGetPhysicalDeviceImageFormatProperties(pd, formats[i], VK_IMAGE_TYPE_2D,
            VK_IMAGE_TILING_OPTIMAL, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT, 0, &ip));
        REQUIRE(ip.maxExtent.width >= WIDTH && ip.maxExtent.height >= WIDTH);
    }
    VkQueueFamilyProperties families[32];
    count = 32;
    vkGetPhysicalDeviceQueueFamilyProperties(pd, &count, families);
    const VkQueueFlags flags = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;
    uint32_t k = 0;
    while (k < count && (families[k].queueFlags & flags) != flags) ++k;
    REQUIRE(k < count);
    float priority = 1.0f;
    VkDeviceQueueCreateInfo qi = {.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex=k, .queueCount=1, .pQueuePriorities=&priority};
    VkPhysicalDeviceFeatures enabled = {.textureCompressionETC2=VK_TRUE};
    VkDeviceCreateInfo di = {.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount=1, .pQueueCreateInfos=&qi, .pEnabledFeatures=&enabled};
    VK(vkCreateDevice(pd, &di, NULL, &dev));
    vkGetDeviceQueue(dev, k, 0, &queue);
    VkCommandPoolCreateInfo pi = {.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .queueFamilyIndex=k, .flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT};
    VK(vkCreateCommandPool(dev, &pi, NULL, &pool));
    VkCommandBufferAllocateInfo ci = {.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool=pool, .level=VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount=1};
    VK(vkAllocateCommandBuffers(dev, &ci, &cmd));
    src = host_buffer(UPLOAD, VK_BUFFER_USAGE_TRANSFER_SRC_BIT);
}

static void init_check(const char *path) {
    out = host_buffer(SAMPLE_BYTES * N, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
    VkSamplerCreateInfo si = {.sType=VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,
        .magFilter=VK_FILTER_NEAREST, .minFilter=VK_FILTER_NEAREST,
        .mipmapMode=VK_SAMPLER_MIPMAP_MODE_NEAREST};
    VK(vkCreateSampler(dev, &si, NULL, &sampler));
    VkDescriptorSetLayoutBinding bindings[] = {
        {0, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1, VK_SHADER_STAGE_COMPUTE_BIT, NULL},
        {1, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, NULL}
    };
    VkDescriptorSetLayoutCreateInfo li = {.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .bindingCount=2, .pBindings=bindings};
    VK(vkCreateDescriptorSetLayout(dev, &li, NULL, &layout));
    VkDescriptorPoolSize sizes[] = {{bindings[0].descriptorType, N}, {bindings[1].descriptorType, N}};
    VkDescriptorPoolCreateInfo dpi = {.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
        .maxSets=N, .poolSizeCount=2, .pPoolSizes=sizes};
    VK(vkCreateDescriptorPool(dev, &dpi, NULL, &descriptors));
    VkDescriptorSetLayout layouts[N] = {layout, layout, layout};
    VkDescriptorSetAllocateInfo ai = {.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
        .descriptorPool=descriptors, .descriptorSetCount=N, .pSetLayouts=layouts};
    VK(vkAllocateDescriptorSets(dev, &ai, sets));
    VkPipelineLayoutCreateInfo pli = {.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
        .setLayoutCount=1, .pSetLayouts=&layout};
    VK(vkCreatePipelineLayout(dev, &pli, NULL, &pipelineLayout));
    FILE *f = fopen(path, "rb");
    REQUIRE(f && !fseek(f, 0, SEEK_END));
    long size = ftell(f);
    REQUIRE(size >= 20 && size <= 65536 && size % 4 == 0);
    rewind(f);
    uint32_t *code = malloc((size_t)size);
    REQUIRE(code && fread(code, (size_t)size, 1, f) == 1 && code[0] == 0x07230203);
    fclose(f);
    VkShaderModuleCreateInfo smi = {.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
        .codeSize=(size_t)size, .pCode=code};
    VkShaderModule module;
    VK(vkCreateShaderModule(dev, &smi, NULL, &module));
    free(code);
    VkComputePipelineCreateInfo cpi = {.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
        .layout=pipelineLayout, .stage={.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
        .module=module, .stage=VK_SHADER_STAGE_COMPUTE_BIT, .pName="main"}};
    VK(vkCreateComputePipelines(dev, VK_NULL_HANDLE, 1, &cpi, NULL, &pipeline));
    vkDestroyShaderModule(dev, module, NULL);
}

// Four patterns with different split directions and base colors. Row selectors
// 0..3 give +2, +8, -2, -8. EAC indices 0..7 repeat in column-major order.
static void fill(int alpha) {
    uint8_t blocks[4][16] = {{0}};
    for (int p = 0; p < 4; ++p) {
        uint8_t *b = blocks[p];
        if (alpha) {
            uint8_t eac[] = {(uint8_t)(64 + p*32), 0x10, 0x05, 0x39, 0x77, 0x05, 0x39, 0x77};
            memcpy(b, eac, 8);
            b += 8;
        }
        uint8_t rgb[] = {0xf0, 0x0f, (uint8_t)((p&2) ? 0xff : 0x00), (uint8_t)(p&1),
                         0xcc, 0xcc, 0xaa, 0xaa};
        memcpy(b, rgb, 8);
    }
    const int stride = alpha ? 16 : 8;
    uint8_t *dst = src.data;
    for (int y = 0; y < WIDTH/4; ++y) {
        for (int x = 0; x < WIDTH/4; ++x) {
            memcpy(dst, blocks[(x+2*y)&3], stride);
            dst += stride;
        }
    }
}

static VkImageView bind_check(int i, VkImage image, VkFormat format) {
    VkImageViewCreateInfo vi = {.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
        .image=image, .viewType=VK_IMAGE_VIEW_TYPE_2D, .format=format,
        .subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
    VkImageView view;
    VK(vkCreateImageView(dev, &vi, NULL, &view));
    VkDescriptorImageInfo imageInfo = {sampler, view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
    VkDescriptorBufferInfo bufferInfo = {out.buffer, (VkDeviceSize)i * SAMPLE_BYTES, SAMPLE_BYTES};
    VkWriteDescriptorSet writes[] = {
        {.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet=sets[i], .dstBinding=0,
         .descriptorCount=1, .descriptorType=VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, .pImageInfo=&imageInfo},
        {.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet=sets[i], .dstBinding=1,
         .descriptorCount=1, .descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .pBufferInfo=&bufferInfo}
    };
    vkUpdateDescriptorSets(dev, 2, writes, 0, NULL);
    return view;
}

static void verify(int alpha) {
    // Linear samples rounded to UNORM8 after sRGB conversion. Alpha is linear.
    const int bright[] = {255, 255, 250, 237}, dark[] = {0, 1, 0, 0};
    const int delta[] = {-3, -6, -9, -15, 2, 5, 8, 14};
    const int blocks[] = {0, 257, 514, 1023};
    int errors = 0;
    uint32_t hash = 2166136261u;
    for (int i = 0; i < N; ++i) {
        for (int y = 0; y < 16; ++y) {
            for (int x = 0; x < 16; ++x) {
                int p = (blocks[x/4] + 2*blocks[y/4]) & 3;
                int second = ((p&1) ? y : x) % 4 >= 2;
                int a = bright[y%4], b = dark[y%4];
                int expected[] = {second ? b : a, second ? a : b, (p&2) ? a : b,
                    alpha ? 64 + 32*p + delta[(4*x + y%4)&7] : 255};
                uint8_t *v = out.data + i*SAMPLE_BYTES + (y*16 + x)*4;
                for (int c = 0; c < 4; ++c) {
                    hash = (hash ^ v[c]) * 16777619u;
                    if (abs((int)v[c] - expected[c]) > (c == 3 ? 0 : 1)) {
                        if (!errors) fprintf(stderr,
                            "MISMATCH format=%s index=%d sample=%d,%d channel=%d expected=%d got=%u\n",
                            names[alpha], i, x, y, c, expected[c], (unsigned)v[c]);
                        ++errors;
                    }
                }
            }
        }
    }
    printf("READBACK format=%s pixels=%d errors=%d fnv1a=%08" PRIx32 "\n",
           names[alpha], N*256, errors, hash);
    REQUIRE(!errors);
}

static void begin_commands(void) {
    VkCommandBufferBeginInfo bi = {.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
        .flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    VK(vkBeginCommandBuffer(cmd, &bi));
}

static void submit_commands(void) {
    VK(vkEndCommandBuffer(cmd));
    VkSubmitInfo submit = {.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount=1, .pCommandBuffers=&cmd};
    VK(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
    VK(vkQueueWaitIdle(queue));
    VK(vkResetCommandBuffer(cmd, 0));
}

static void run(int alpha) {
    const char *name = names[alpha];
    VkImage images[N];
    VkDeviceMemory mem[N];
    VkImageView views[N];
    VkImageCreateInfo ii = {.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType=VK_IMAGE_TYPE_2D,
        .format=formats[alpha], .extent={WIDTH, WIDTH, 1}, .mipLevels=1, .arrayLayers=1,
        .samples=VK_SAMPLE_COUNT_1_BIT, .tiling=VK_IMAGE_TILING_OPTIMAL,
        .usage=VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT};
    stage("begin-", name, 0);
    fill(alpha);
    if (check) memset(out.data, 0xcd, N*SAMPLE_BYTES);
    int64_t t0 = usec();
    for (int i = 0; i < N; ++i) {
        VK(vkCreateImage(dev, &ii, NULL, &images[i]));
        VkMemoryRequirements req;
        vkGetImageMemoryRequirements(dev, images[i], &req);
        mem[i] = allocate(req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        VK(vkBindImageMemory(dev, images[i], mem[i], 0));
        if (check) views[i] = bind_check(i, images[i], ii.format);
    }
    VK(vkDeviceWaitIdle(dev));
    int64_t bind_us = usec() - t0;
    stage("bound-", name, hold);
    stage("upload-", name, 0);
    t0 = usec();
    begin_commands();
    for (int i = 0; i < N; ++i) {
        VkImageMemoryBarrier b = {.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
            .oldLayout=VK_IMAGE_LAYOUT_UNDEFINED, .newLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
            .srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED, .dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,
            .image=images[i], .subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1},
            .dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT};
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
            0, 0, NULL, 0, NULL, 1, &b);
        VkBufferImageCopy cp = {.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, .imageExtent=ii.extent};
        vkCmdCopyBufferToImage(cmd, src.buffer, images[i], b.newLayout, 1, &cp);
        b.oldLayout = b.newLayout;
        b.newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        b.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        b.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT,
            VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
            0, 0, NULL, 0, NULL, 1, &b);
    }
    int64_t t1 = usec();
    submit_commands();
    int64_t t2 = usec();
    // Measure residency before the optional guest sampling dispatch.
    printf("TIME format=%s bind_us=%" PRId64 " record_us=%" PRId64 " submit_wait_reset_us=%" PRId64
           " upload_total_us=%" PRId64 "\n", name, bind_us, t1-t0, t2-t1, t2-t0);
    stage("etc-", name, hold);
    if (check) {
        stage("check-", name, 0);
        begin_commands();
        vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
        for (int i = 0; i < N; ++i) {
            vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipelineLayout, 0, 1, &sets[i], 0, NULL);
            vkCmdDispatch(cmd, 2, 2, 1);
        }
        VkMemoryBarrier host = {.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,
            .srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT, .dstAccessMask=VK_ACCESS_HOST_READ_BIT};
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
            0, 1, &host, 0, NULL, 0, NULL);
        submit_commands();
        verify(alpha);
    }
    for (int i = 0; i < N; ++i) {
        if (check) vkDestroyImageView(dev, views[i], NULL);
        vkDestroyImage(dev, images[i], NULL);
        vkFreeMemory(dev, mem[i], NULL);
    }
    VK(vkDeviceWaitIdle(dev));
    stage("free-", name, hold);
}

int main(int argc, char **argv) {
    if (argc != 4 || (strcmp(argv[1], "rgb-first") && strcmp(argv[1], "rgba-first"))) {
        fprintf(stderr, "Usage: %s rgb-first|rgba-first HOLD_SECONDS CHECK_SPV_OR_DASH\n", argv[0]);
        return 1;
    }
    char *end;
    errno = 0;
    unsigned long seconds = strtoul(argv[2], &end, 10);
    REQUIRE(!errno && *argv[2] && !*end && seconds <= 600);
    hold = (unsigned)seconds;
    check = strcmp(argv[3], "-") != 0;
    int first = !strcmp(argv[1], "rgba-first");
    setvbuf(stdout, NULL, _IOLBF, 0);
    printf("CONFIG order=%s hold=%u check=%d images=%d width=%d\n", argv[1], hold, check, N, WIDTH);
    stage("start", "", 0);
    init();
    if (check) init_check(argv[3]);
    stage("vk-baseline", "", hold);
    run(first);
    run(1-first);
    vkDestroyCommandPool(dev, pool, NULL);
    if (check) {
        vkDestroyDescriptorPool(dev, descriptors, NULL);
        vkDestroyPipeline(dev, pipeline, NULL);
        vkDestroyPipelineLayout(dev, pipelineLayout, NULL);
        vkDestroyDescriptorSetLayout(dev, layout, NULL);
        vkDestroySampler(dev, sampler, NULL);
        free_buffer(out);
    }
    free_buffer(src);
    vkDestroyDevice(dev, NULL);
    vkDestroyInstance(instance, NULL);
    stage("finished", "", 0);
    return 0;
}
