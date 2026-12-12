// C++17, Vulkan 1.1. Run with the output directory of check_shaders.py.
#include <vulkan/vulkan.h>

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <random>
#include <string>
#include <vector>

namespace {
constexpr uint32_t kBlocks = 128;
constexpr uint32_t kPixels = 4 * kBlocks;
constexpr uint32_t kLayers = 2;
constexpr size_t kLayerBytes = kPixels * kPixels * 4;
constexpr size_t kOutputBytes = kLayers * kLayerBytes;
constexpr uint32_t kRounds = 16;
constexpr VkImageSubresourceRange kRange{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, kLayers};

void check(VkResult status, int line) {
    if (status != VK_SUCCESS) {
        std::fprintf(stderr, "VkResult %d at line %d\n", int(status), line);
        std::exit(1);
    }
}
#define VK_CHECK(call) check((call), __LINE__)

void require(bool ok, const char* reason) {
    if (!ok) {
        std::fprintf(stderr, "%s\n", reason);
        std::exit(1);
    }
}

VkInstance instance;
VkDevice device;
VkQueue queue;
VkPhysicalDeviceMemoryProperties memory;
VkDescriptorSetLayout setLayout;
VkPipelineLayout layout;
VkCommandPool commandPool;
VkCommandBuffer cmd;

void setup() {
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_1;
    VkInstanceCreateInfo instanceInfo{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    instanceInfo.pApplicationInfo = &app;
    VK_CHECK(vkCreateInstance(&instanceInfo, nullptr, &instance));

    uint32_t count = 0;
    VK_CHECK(vkEnumeratePhysicalDevices(instance, &count, nullptr));
    std::vector<VkPhysicalDevice> devices(count);
    VK_CHECK(vkEnumeratePhysicalDevices(instance, &count, devices.data()));
    uint32_t family = 0;
    for (auto gpu : devices) {
        VkPhysicalDeviceProperties props;
        vkGetPhysicalDeviceProperties(gpu, &props);
        if (props.apiVersion < VK_API_VERSION_1_1) continue;
        vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, nullptr);
        std::vector<VkQueueFamilyProperties> queues(count);
        vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, queues.data());
        for (family = 0; family < count; ++family) {
            if (queues[family].queueFlags & VK_QUEUE_COMPUTE_BIT) break;
        }
        if (family == count) continue;

        std::printf("Testing %s\n", props.deviceName);
        vkGetPhysicalDeviceMemoryProperties(gpu, &memory);
        VkDeviceQueueCreateInfo queueInfo{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        float priority = 1;
        queueInfo.queueFamilyIndex = family;
        queueInfo.queueCount = 1;
        queueInfo.pQueuePriorities = &priority;
        VkDeviceCreateInfo info{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
        info.queueCreateInfoCount = 1;
        info.pQueueCreateInfos = &queueInfo;
        VK_CHECK(vkCreateDevice(gpu, &info, nullptr, &device));
        vkGetDeviceQueue(device, family, 0, &queue);
        break;
    }
    require(device != VK_NULL_HANDLE, "No Vulkan 1.1 compute device");

    VkDescriptorSetLayoutBinding bindings[2] = {
        {0, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr},
        {1, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr},
    };
    VkDescriptorSetLayoutCreateInfo set{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    set.bindingCount = 2;
    set.pBindings = bindings;
    VK_CHECK(vkCreateDescriptorSetLayout(device, &set, nullptr, &setLayout));
    VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT, 0, 8};
    VkPipelineLayoutCreateInfo pipeline{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pipeline.setLayoutCount = 1;
    pipeline.pSetLayouts = &setLayout;
    pipeline.pushConstantRangeCount = 1;
    pipeline.pPushConstantRanges = &range;
    VK_CHECK(vkCreatePipelineLayout(device, &pipeline, nullptr, &layout));

    VkCommandPoolCreateInfo pool{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    pool.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    pool.queueFamilyIndex = family;
    VK_CHECK(vkCreateCommandPool(device, &pool, nullptr, &commandPool));
    VkCommandBufferAllocateInfo alloc{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    alloc.commandPool = commandPool;
    alloc.commandBufferCount = 1;
    VK_CHECK(vkAllocateCommandBuffers(device, &alloc, &cmd));
}

VkPipeline makePipeline(const std::string& path) {
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    const std::streamoff len = file.tellg();
    require(len >= 20 && len % 4 == 0, path.c_str());
    std::vector<uint32_t> words(static_cast<size_t>(len) / 4);
    file.seekg(0);
    file.read(reinterpret_cast<char*>(words.data()), len);
    require(file.good(), path.c_str());
    VkShaderModuleCreateInfo shader{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    shader.pCode = words.data();
    shader.codeSize = static_cast<size_t>(len);
    VkComputePipelineCreateInfo pipeline{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    pipeline.layout = layout;
    pipeline.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    pipeline.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
    pipeline.stage.pName = "main";
    VK_CHECK(vkCreateShaderModule(device, &shader, nullptr, &pipeline.stage.module));
    VkPipeline result;
    VK_CHECK(vkCreateComputePipelines(device, VK_NULL_HANDLE, 1, &pipeline, nullptr, &result));
    vkDestroyShaderModule(device, pipeline.stage.module, nullptr);
    return result;
}

VkDeviceMemory allocate(VkMemoryRequirements req, VkMemoryPropertyFlags flags) {
    uint32_t type = 0;
    for (; type < memory.memoryTypeCount; ++type) {
        if ((req.memoryTypeBits & (1u << type)) &&
            (memory.memoryTypes[type].propertyFlags & flags) == flags)
            break;
    }
    require(type < memory.memoryTypeCount, "No suitable memory type");
    VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    alloc.allocationSize = req.size;
    alloc.memoryTypeIndex = type;
    VkDeviceMemory result;
    VK_CHECK(vkAllocateMemory(device, &alloc, nullptr, &result));
    return result;
}

struct Image {
    VkImage image;
    VkImageView view;
    VkDeviceMemory mem;
    VkBufferImageCopy region{};

    Image(uint32_t size, VkFormat format, VkDeviceSize offset = 0) {
        VkImageCreateInfo info{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        info.imageType = VK_IMAGE_TYPE_2D;
        info.format = format;
        info.extent = {size, size, 1};
        info.mipLevels = 1;
        info.arrayLayers = kLayers;
        info.samples = VK_SAMPLE_COUNT_1_BIT;
        info.usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
        if (offset) info.usage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
        VK_CHECK(vkCreateImage(device, &info, nullptr, &image));
        VkMemoryRequirements req;
        vkGetImageMemoryRequirements(device, image, &req);
        mem = allocate(req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        VK_CHECK(vkBindImageMemory(device, image, mem, 0));
        VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
        vi.image = image;
        vi.viewType = VK_IMAGE_VIEW_TYPE_2D_ARRAY;
        vi.format = format;
        vi.subresourceRange = kRange;
        VK_CHECK(vkCreateImageView(device, &vi, nullptr, &view));
        region.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, kLayers};
        region.imageExtent = info.extent;
        region.bufferOffset = offset;
    }

    void prepare() {
        VkImageMemoryBarrier barrier{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        barrier.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        barrier.newLayout = VK_IMAGE_LAYOUT_GENERAL;
        barrier.srcQueueFamilyIndex = barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        barrier.image = image;
        barrier.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        barrier.subresourceRange = kRange;
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             0, 0, nullptr, 0, nullptr, 1, &barrier);
    }

    ~Image() {
        vkDestroyImageView(device, view, nullptr);
        vkDestroyImage(device, image, nullptr);
        vkFreeMemory(device, mem, nullptr);
    }
};

void sync(VkPipelineStageFlags srcStage, VkAccessFlags src, VkPipelineStageFlags dstStage,
          VkAccessFlags dst) {
    VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    barrier.srcAccessMask = src;
    barrier.dstAccessMask = dst;
    vkCmdPipelineBarrier(cmd, srcStage, dstStage, 0, 1, &barrier, 0, nullptr, 0, nullptr);
}

void dispatch(VkPipeline pipeline, VkDescriptorSet set, VkBuffer buffer, Image& input,
              Image& output, VkFormat format, uint32_t first) {
    VK_CHECK(vkResetCommandBuffer(cmd, 0));
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    VK_CHECK(vkBeginCommandBuffer(cmd, &begin));
    input.prepare();
    output.prepare();
    vkCmdCopyBufferToImage(cmd, buffer, input.image, VK_IMAGE_LAYOUT_GENERAL, 1, &input.region);
    const VkClearColorValue zero{};
    vkCmdClearColorImage(cmd, output.image, VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &kRange);
    sync(VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT,
         VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
         VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT);

    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
    vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &set, 0, nullptr);
    const uint32_t constants[] = {uint32_t(format), first};
    vkCmdPushConstants(cmd, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(constants), constants);
    vkCmdDispatch(cmd, kBlocks / 8, kBlocks / 8, kLayers - first);

    sync(VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_TRANSFER_BIT,
         VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_TRANSFER_WRITE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
         VK_ACCESS_TRANSFER_READ_BIT);
    vkCmdCopyImageToBuffer(cmd, output.image, VK_IMAGE_LAYOUT_GENERAL, buffer, 1, &output.region);
    sync(VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT, VK_PIPELINE_STAGE_HOST_BIT,
         VK_ACCESS_HOST_READ_BIT);
    VK_CHECK(vkEndCommandBuffer(cmd));
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &cmd;
    VK_CHECK(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
    VK_CHECK(vkQueueWaitIdle(queue));
}

void fillBlocks(uint8_t* data, size_t blockBytes, std::mt19937& rng) {
    const size_t layerSize = kBlocks * kBlocks * blockBytes;
    for (size_t i = 0; i < kLayers * layerSize; ++i) data[i] = uint8_t(rng());
    // The overflow in R, G or B selects T, H or planar mode. Include both layers even
    // when only the second one will be dispatched. RGBA8 puts the alpha block first.
    constexpr uint8_t headers[][4] = {
        {0x80, 0x80, 0x80, 0x00},  // Individual, or non-opaque RGB8A1.
        {0x80, 0x80, 0x80, 0xfe},  // Differential, modifier table 7.
        {0x04, 0x80, 0x80, 0x02},  // T
        {0x80, 0x04, 0x80, 0x02},  // H
        {0x80, 0x80, 0x04, 0x02},  // Planar
    };
    for (uint32_t layer = 0; layer < kLayers; ++layer) {
        auto* start = data + layer * layerSize;
        std::memset(start, 0, blockBytes);
        std::memset(start + blockBytes, 0xff, blockBytes);
        auto* rgb = start + 3 * blockBytes - 8;
        for (auto& header : headers) {
            std::memcpy(rgb, header, 4);
            rgb += blockBytes;
        }
    }
}

void compare(const std::string& directory, bool rgba) {
    const auto name = directory + (rgba ? "/Etc2RGBA8_2D" : "/Etc2RGB8_2D");
    const auto ref = makePipeline(name + ".ref.spv");
    const auto candidate = makePipeline(name + ".spv");
    const size_t blockBytes = rgba ? 16 : 8;
    const size_t raw = kBlocks * kBlocks * kLayers * blockBytes;
    Image input(kBlocks, rgba ? VK_FORMAT_R32G32B32A32_UINT : VK_FORMAT_R16G16B16A16_UINT);
    Image output(kPixels, VK_FORMAT_R8G8B8A8_UINT, raw);

    VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    info.size = raw + kOutputBytes;
    info.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    VkBuffer buffer;
    VK_CHECK(vkCreateBuffer(device, &info, nullptr, &buffer));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(device, buffer, &req);
    auto mem =
        allocate(req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    VK_CHECK(vkBindBufferMemory(device, buffer, mem, 0));
    void* mapped;
    VK_CHECK(vkMapMemory(device, mem, 0, VK_WHOLE_SIZE, 0, &mapped));
    auto* data = static_cast<uint8_t*>(mapped);
    auto* pixels = data + raw;

    VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 2};
    VkDescriptorPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    poolInfo.maxSets = 1;
    poolInfo.poolSizeCount = 1;
    poolInfo.pPoolSizes = &size;
    VkDescriptorPool pool;
    VK_CHECK(vkCreateDescriptorPool(device, &poolInfo, nullptr, &pool));
    VkDescriptorSetAllocateInfo alloc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    alloc.descriptorPool = pool;
    alloc.descriptorSetCount = 1;
    alloc.pSetLayouts = &setLayout;
    VkDescriptorSet set;
    VK_CHECK(vkAllocateDescriptorSets(device, &alloc, &set));
    VkDescriptorImageInfo images[] = {
        {VK_NULL_HANDLE, input.view, VK_IMAGE_LAYOUT_GENERAL},
        {VK_NULL_HANDLE, output.view, VK_IMAGE_LAYOUT_GENERAL},
    };
    for (uint32_t i = 0; i < 2; ++i) {
        VkWriteDescriptorSet write{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        write.dstSet = set;
        write.dstBinding = i;
        write.descriptorCount = 1;
        write.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        write.pImageInfo = images + i;
        vkUpdateDescriptorSets(device, 1, &write, 0, nullptr);
    }

    std::mt19937 rng(997);
    std::vector<uint8_t> expected(kOutputBytes);
    const VkFormat formats[] = {
        VK_FORMAT_ETC2_R8G8B8_UNORM_BLOCK,   VK_FORMAT_ETC2_R8G8B8_SRGB_BLOCK,
        VK_FORMAT_ETC2_R8G8B8A1_UNORM_BLOCK, VK_FORMAT_ETC2_R8G8B8A1_SRGB_BLOCK,
        VK_FORMAT_ETC2_R8G8B8A8_UNORM_BLOCK, VK_FORMAT_ETC2_R8G8B8A8_SRGB_BLOCK,
    };
    for (size_t i = rgba ? 4 : 0; i < (rgba ? 6 : 4); ++i) {
        for (uint32_t round = 0; round < kRounds; ++round) {
            fillBlocks(data, blockBytes, rng);
            const uint32_t first = round % 4 == 3 ? 1 : 0;
            dispatch(ref, set, buffer, input, output, formats[i], first);
            require(
                std::all_of(pixels, pixels + first * kLayerBytes, [](uint8_t c) { return c == 0; }),
                "Unexpected write before base layer");
            for (uint32_t layer = first; layer < kLayers; ++layer) {
                require(std::count(pixels + layer * kLayerBytes, pixels + (layer + 1) * kLayerBytes,
                                   uint8_t(255)) > 0,
                        "Missing output layer");
            }
            std::memcpy(expected.data(), pixels, kOutputBytes);
            dispatch(candidate, set, buffer, input, output, formats[i], first);
            auto pos = std::mismatch(expected.begin(), expected.end(), pixels).first;
            if (pos != expected.end()) {
                std::fprintf(stderr, "Format %d round %u base layer %u mismatch at byte %zu\n",
                             int(formats[i]), round, first, size_t(pos - expected.begin()));
                std::exit(1);
            }
        }
        std::printf("Format %d matched %zu bytes\n", int(formats[i]), kOutputBytes * kRounds);
    }
    vkDestroyDescriptorPool(device, pool, nullptr);
    vkUnmapMemory(device, mem);
    vkDestroyBuffer(device, buffer, nullptr);
    vkFreeMemory(device, mem, nullptr);
    vkDestroyPipeline(device, candidate, nullptr);
    vkDestroyPipeline(device, ref, nullptr);
}
}  // namespace

int main(int argc, char** argv) {
    require(argc == 2, "Usage: etc2_compare <check_shaders.py output directory>");
    setup();
    compare(argv[1], false);
    compare(argv[1], true);
    vkDestroyCommandPool(device, commandPool, nullptr);
    vkDestroyPipelineLayout(device, layout, nullptr);
    vkDestroyDescriptorSetLayout(device, setLayout, nullptr);
    vkDestroyDevice(device, nullptr);
    vkDestroyInstance(instance, nullptr);
}
