#include "vk_stereo_replay_check.h"
#include "vk_stereo_eyes.h"

#include "stereo_replay_compare.h"
#include "shaders/stereo_depth_merge_comp_spv.h"
#include "vk_builtin_spv.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <filesystem>
#include <fstream>
#include <utility>
#include <vector>

#include "vk_work.h"   // record the transfers and render scopes in the same order as the original draw

namespace mkwvk {
namespace {

const char* trigger_path() {
    static const char* path = std::getenv("RX_VK_STEREO_REPLAY_CHECK");
    return path && *path ? path : nullptr;
}

struct Target {
    VkImage left = VK_NULL_HANDLE, right = VK_NULL_HANDLE;
    VmaAllocation allocation = nullptr;
    VkImageView view = VK_NULL_HANDLE;
    VkImageAspectFlags aspects = 0;
    uint32_t level = 0, layer = 0;
    VkFormat format = VK_FORMAT_UNDEFINED;
};
struct Plane {
    unsigned slot;
    VkImageAspectFlagBits aspect;
    unsigned stride, significant;
    VkDeviceSize bytes, offset[3];   // seed, actual left, diagnostic right
    VkDeviceSize right_in = 0;       // only the carried depth/stencil planes have a separate seed
};
struct Producer {
    VkBuffer buffer = VK_NULL_HANDLE;
    VmaAllocation allocation = nullptr;
    std::array<VkDeviceSize, 3> snapshots{};
    size_t changed = 0;
};
struct Check {
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    VkExtent2D extent{};
    uint64_t key = 0, frame = 0;
    uint32_t n = 0;
    bool linked = false;
    stereo_replay::DepthLink depth_key{};
    std::array<Target, 9> targets{};   // color slots and depth/stencil at 8
    std::vector<Plane> planes;
    VkBuffer buffer = VK_NULL_HANDLE;
    VmaAllocation allocation = nullptr;
    void* map = nullptr;
    VkDeviceSize bytes = 0;
    Producer producer;
    std::array<VkDeviceSize, 3> producer_at{};
    VkDescriptorSetLayout merge_set = VK_NULL_HANDLE;
    VkPipelineLayout merge_layout = VK_NULL_HANDLE;
    VkPipeline merge_pipeline = VK_NULL_HANDLE;
};
Check check;
struct Carry {
    Target depth;
    stereo_replay::DepthLink key;
    Producer producer;
};
Carry carry;
struct CopyDestination {
    stereo_replay::DepthLink key;
    VkImage image = VK_NULL_HANDLE;
};
CopyDestination copied;
uint64_t armed_frame = 0, polled_frame = UINT64_MAX, pending_seq = 0;
unsigned remaining = 0, rejected = 0;

// Trace mode: what the trigger file asked for, and the trace's own counters.
bool want_check = true, want_trace = false, want_eyes = false, want_globals = false, want_shift = false;
uint64_t trace_frame = 0, trace_next = 0;
unsigned trace_lines = 0, trace_state_ops = 0, trace_draw_n = 0;
bool trace_render = true;
constexpr unsigned kTraceLines = 12000;

const char* op_name(uint32_t op) {
    static const char* const names[] = {
        "END", "JUMP", "BEGIN", "CALL", "SIGNAL_EVENT", "REPORT_COUNTER", "COPY_B2B", "UPDATE_UB", "SET_RT",
        "CLEAR_COLOR", "CLEAR_DS", "VIEWPORTS", "SCISSOR", "DEPTH_RANGE", "BIND_PROGRAM", "BIND_STATE", "BIND_VATTR",
        "BIND_VSTREAM", "BIND_VBUF", "BIND_UBO", "BIND_SSBO", "BIND_TEX", "BIND_SAMP", "STENCIL", "POLY_OFFSET", "DRAW",
        "DRAW_IDX", "DISPATCH", "BARRIER", "SET_TEX_POOL", "SET_SAMP_POOL", "COPY_B2T", "COPY_STRIDE", "BLEND_COLOR",
        "COPY_T2B", "BIND_IMG", "COPY_T2T", "RESET_COUNTER", "CLEAR_TEX", "DEPTH_CLAMP", "RENDER_ENABLE",
        "RASTER_DISCARD", "RENDER_COND", "PRIMITIVE_RESTART", "BIND_BUFS", "DRAW_INDIRECT", "DISPATCH_INDIRECT",
        "DRAW_MESH", "WAIT_EVENT", "PUSH_CONST", "CLEAR_BUF", "DISCARD"};   // (Longshot's ops: rx_nvn.h)
    static_assert(sizeof names / sizeof *names == NOP_COUNT_);
    return op < NOP_COUNT_ ? names[op] : "?";
}

void trace_out(const char* fmt, ...) {
    if (trace_lines >= kTraceLines) {
        if (trace_lines++ == kTraceLines) logf("vk: stereo trace: %u lines, the rest left out", kTraceLines);
        return;
    }
    trace_lines++;
    char line[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    logf("vk: stereo trace: %s", line);
}

void trace_start(uint64_t frame) {
    stereo_trace_live = true;
    trace_frame = frame, trace_lines = trace_state_ops = trace_draw_n = 0;
    trace_render = true;
    logf("vk: stereo trace: frame %llu from its first op", (unsigned long long)frame);
}

void trace_stop(const char* why) {
    if (!stereo_trace_live) return;
    stereo_trace_live = false;
    logf("vk: stereo trace: frame %llu ends (%s): %u draws, %u state ops not listed, %u lines",
         (unsigned long long)trace_frame, why, trace_draw_n, trace_state_ops, trace_lines);
}

void read_modes(const std::filesystem::path& path) {
    std::string words(64, '\0');
    std::ifstream f(path, std::ios::binary);
    f.read(words.data(), (std::streamsize)words.size());
    words.resize(f ? words.size() : (size_t)f.gcount());
    // (whole words: "noglobals" is not "globals")
    std::vector<std::string> list;
    for (size_t i = 0; i < words.size();) {
        while (i < words.size() && !isalpha((unsigned char)words[i])) i++;
        size_t j = i;
        while (j < words.size() && isalpha((unsigned char)words[j])) j++;
        if (j > i) list.push_back(words.substr(i, j - i));
        i = j;
    }
    const auto has = [&](const char* w) { return std::find(list.begin(), list.end(), w) != list.end(); };
    const bool trace = has("trace"), check = has("check"), eyes = has("eyes");
    want_trace = trace, want_eyes = eyes, want_globals = has("globals"), want_shift = has("shift"), want_check = check || (!trace && !eyes);
}

unsigned color_bytes(VkFormat f) {
    switch (f) {
    case VK_FORMAT_R8_UNORM: case VK_FORMAT_R8_UINT: return 1;
    case VK_FORMAT_R8G8_UNORM: case VK_FORMAT_R16_SFLOAT: case VK_FORMAT_R16_UNORM: case VK_FORMAT_R16_UINT: return 2;
    case VK_FORMAT_R8G8B8A8_UNORM: case VK_FORMAT_R8G8B8A8_SRGB: case VK_FORMAT_R8G8B8A8_UINT:
    case VK_FORMAT_R8G8B8A8_SNORM: case VK_FORMAT_B8G8R8A8_UNORM: case VK_FORMAT_B8G8R8A8_SRGB:
    case VK_FORMAT_R16G16_SFLOAT: case VK_FORMAT_R16G16_UNORM: case VK_FORMAT_R16G16_UINT:
    case VK_FORMAT_R32_SFLOAT: case VK_FORMAT_R32_UINT:
    case VK_FORMAT_A2B10G10R10_UNORM_PACK32: case VK_FORMAT_A2R10G10B10_UNORM_PACK32:
    case VK_FORMAT_B10G11R11_UFLOAT_PACK32: case VK_FORMAT_E5B9G9R9_UFLOAT_PACK32: return 4;
    case VK_FORMAT_R16G16B16A16_SFLOAT: case VK_FORMAT_R16G16B16A16_UNORM: case VK_FORMAT_R16G16B16A16_UINT:
    case VK_FORMAT_R32G32_SFLOAT: case VK_FORMAT_R32G32_UINT: return 8;
    case VK_FORMAT_R32G32B32A32_SFLOAT: case VK_FORMAT_R32G32B32A32_UINT: return 16;
    default: return 0;
    }
}

void release_target(const Target& t) {
    if (t.view) vkDestroyImageView(dev.device, t.view, nullptr);
    if (t.right) destroy_image(t.right, t.allocation);
}

void release_carry() {
    release_target(carry.depth);
    if (carry.producer.buffer) destroy_buffer(carry.producer.buffer, carry.producer.allocation);
    carry = {};
}

void release() {
    for (const Target& t : check.targets) release_target(t);
    if (check.buffer) destroy_buffer(check.buffer, check.allocation);
    if (check.producer.buffer) destroy_buffer(check.producer.buffer, check.producer.allocation);
    if (check.merge_pipeline) vkDestroyPipeline(dev.device, check.merge_pipeline, nullptr);
    if (check.merge_layout) vkDestroyPipelineLayout(dev.device, check.merge_layout, nullptr);
    if (check.merge_set) vkDestroyDescriptorSetLayout(dev.device, check.merge_set, nullptr);
    check = {};
    pending_seq = 0;
}

bool make_merge() {
    if (!dev.push_descriptor || !vkCmdPushDescriptorSetKHR) return false;
    const VkDescriptorSetLayoutBinding binding{0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo ds{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    ds.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    ds.bindingCount = 1, ds.pBindings = &binding;
    if (vkCreateDescriptorSetLayout(dev.device, &ds, nullptr, &check.merge_set) != VK_SUCCESS) return false;
    const VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT, 0, 6 * sizeof(uint32_t)};
    VkPipelineLayoutCreateInfo pl{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pl.setLayoutCount = 1, pl.pSetLayouts = &check.merge_set;
    pl.pushConstantRangeCount = 1, pl.pPushConstantRanges = &range;
    if (vkCreatePipelineLayout(dev.device, &pl, nullptr, &check.merge_layout) != VK_SUCCESS) return false;
    VkShaderModuleCreateInfo sm{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    const auto spv = BUILTIN_SPV(STEREO_DEPTH_MERGE_COMP_SPV);
    sm.codeSize = spv.size, sm.pCode = spv.code;
    VkShaderModule module = VK_NULL_HANDLE;
    if (vkCreateShaderModule(dev.device, &sm, nullptr, &module) != VK_SUCCESS) return false;
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.layout = check.merge_layout;
    ci.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    ci.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT, ci.stage.module = module, ci.stage.pName = "main";
    const VkResult result = vkCreateComputePipelines(dev.device, VK_NULL_HANDLE, 1, &ci, nullptr, &check.merge_pipeline);
    vkDestroyShaderModule(dev.device, module, nullptr);
    return result == VK_SUCCESS;
}

VkDeviceSize readback_slot(VkDeviceSize bytes) {
    const VkDeviceSize offset = (check.bytes + 15) & ~VkDeviceSize{15};
    check.bytes = offset + bytes;
    return offset;
}

void add_plane(unsigned slot, VkImageAspectFlagBits aspect, unsigned stride, unsigned significant) {
    Plane p{slot, aspect, stride, significant, uint64_t{check.extent.width} * check.extent.height * stride, {}};
    for (VkDeviceSize& offset : p.offset) offset = readback_slot(p.bytes);
    if (slot == 8 && check.linked) p.right_in = readback_slot(p.bytes);
    check.planes.push_back(p);
}

bool make_target(unsigned slot, const StereoCheckAttachment& a) {
    if (!a.tex) return true;   // keep holes in the pipeline's attachment list
    const Texture& src = *a.tex;
    if (!src.image || src.type != VK_IMAGE_TYPE_2D || src.samples != VK_SAMPLE_COUNT_1_BIT ||
        src.bc || src.astc || src.sparse || !(src.usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT) ||
        a.level >= src.levels || a.layer >= src.layers)
        return false;
    const bool depth = slot == 8;
    if (depth) {
        if (src.format != a.format) return false;
        switch (a.format) {
        case VK_FORMAT_D16_UNORM: add_plane(slot, VK_IMAGE_ASPECT_DEPTH_BIT, 2, 2); break;
        case VK_FORMAT_D24_UNORM_S8_UINT: case VK_FORMAT_X8_D24_UNORM_PACK32:
            add_plane(slot, VK_IMAGE_ASPECT_DEPTH_BIT, 4, 3); break;
        case VK_FORMAT_D32_SFLOAT: case VK_FORMAT_D32_SFLOAT_S8_UINT:
            add_plane(slot, VK_IMAGE_ASPECT_DEPTH_BIT, 4, 4); break;
        default: return false;
        }
        if (src.aspect & VK_IMAGE_ASPECT_STENCIL_BIT) add_plane(slot, VK_IMAGE_ASPECT_STENCIL_BIT, 1, 1);
    } else {
        const unsigned bytes = color_bytes(a.format);
        if (!bytes || color_bytes(src.format) != bytes) return false;
        add_plane(slot, VK_IMAGE_ASPECT_COLOR_BIT, bytes, bytes);
    }
    if (depth && check.linked) return true;   // moved into the check only after all allocations succeed
    Target& t = check.targets[slot];
    t.left = src.image, t.aspects = src.aspect, t.level = a.level, t.layer = a.layer, t.format = a.format;
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D;
    ci.format = a.format;
    ci.extent = {check.extent.width, check.extent.height, 1};
    ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT |
               (depth ? VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT : VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT);
    if (!create_image(ci, t.right, t.allocation)) return false;
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vi.image = t.right;
    vi.viewType = VK_IMAGE_VIEW_TYPE_2D;
    vi.format = a.format;
    vi.subresourceRange = {t.aspects, 0, 1, 0, 1};
    return vkCreateImageView(dev.device, &vi, nullptr, &t.view) == VK_SUCCESS;
}

void copy_plane(VkCommandBuffer cmd, const Plane& p, unsigned sample) {
    const Target& t = check.targets[p.slot];
    const bool right = sample == 2;
    VkBufferImageCopy c{p.offset[sample], 0, 0, {p.aspect, right ? 0u : t.level, right ? 0u : t.layer, 1},
                        {}, {check.extent.width, check.extent.height, 1}};
    vkCmdCopyImageToBuffer(cmd, right ? t.right : t.left, VK_IMAGE_LAYOUT_GENERAL, check.buffer, 1, &c);
}

void merge_depth(VkCommandBuffer cmd, const Plane& p) {
    // The right producer's exact D32 values were captured before the game did any more work. The real
    // copy is a complete 1:1 overwrite; remap its destination to the existing private image for this slice.
    VkBufferCopy copy[3];
    for (unsigned i = 0; i < 3; i++) copy[i] = {check.producer.snapshots[i], check.producer_at[i], p.bytes};
    vkCmdCopyBuffer(cmd, check.producer.buffer, check.buffer, 3, copy);
    full_barrier(cmd, "barrier (before merging the diagnostic depth)");
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, check.merge_pipeline);
    const VkDescriptorBufferInfo buf{check.buffer, 0, check.bytes};
    VkWriteDescriptorSet write{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
    write.dstBinding = 0, write.descriptorCount = 1, write.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
    write.pBufferInfo = &buf;
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, check.merge_layout, 0, 1, &write);
    const uint32_t n = check.extent.width * check.extent.height;
    const uint32_t words[6] = {(uint32_t)(check.producer_at[0] / 4), (uint32_t)(check.producer_at[1] / 4),
                               (uint32_t)(p.offset[0] / 4), (uint32_t)(check.producer_at[2] / 4),
                               (uint32_t)(p.right_in / 4), n};
    vkCmdPushConstants(cmd, check.merge_layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof words, words);
    vkCmdDispatch(cmd, (n + 127) / 128, 1, 1);
    full_barrier(cmd, "barrier (merged diagnostic depth)");
    const VkBufferImageCopy c{p.right_in, 0, 0, {p.aspect, 0, 0, 1}, {}, {check.extent.width, check.extent.height, 1}};
    vkCmdCopyBufferToImage(cmd, check.buffer, check.targets[8].right, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
}

void report() {
    if (!invalidate_mapped_checked(check.allocation, check.bytes)) {
        logf("vk: stereo replay check: readback invalidation failed");
        return;
    }
    const auto* map = static_cast<const uint8_t*>(check.map);
    size_t different = 0, changed = 0, depth_changed = 0, color_changed = 0, inlet = 0;
    const Plane* depth = nullptr;
    for (const Plane& p : check.planes) {
        const uint8_t* seed = map + p.offset[0];
        const uint8_t* right_in = p.right_in ? map + p.right_in : seed;
        const auto d = stereo_replay::compare(seed, map + p.offset[1], map + p.offset[2],
                                              p.bytes / p.stride, p.stride, p.significant, right_in);
        if (p.right_in)
            inlet += stereo_replay::compare(seed, seed, right_in, p.bytes / p.stride, p.stride, p.significant).different;
        different += d.different;
        changed += d.changed_left;
        if (p.aspect == VK_IMAGE_ASPECT_DEPTH_BIT) depth = &p, depth_changed += d.changed_left;
        if (p.aspect == VK_IMAGE_ASPECT_COLOR_BIT) color_changed += d.changed_left;
        logf("vk: stereo replay check: frame %llu prog %016llx slot %u aspect %#x: left changed %zu, right changed %zu, different %zu",
             (unsigned long long)check.frame, (unsigned long long)check.key, p.slot, (unsigned)p.aspect,
             d.changed_left, d.changed_right, d.different);
    }
    if (check.linked) {
        size_t preserved = 0, colored_preserved = 0, other_writes = 0;
        const auto count = check.extent.width * check.extent.height;
        const auto words = [&](VkDeviceSize offset) { return reinterpret_cast<const uint32_t*>(map + offset); };
        const auto* a = words(check.producer_at[0]);
        const auto* b = words(check.producer_at[1]);
        const auto* c = words(depth->offset[0]);
        for (uint32_t i = 0; i < count; i++) {
            other_writes += b[i] != c[i];
            if (!stereo_replay::keeps_replayed_depth(a[i], b[i], c[i])) continue;
            preserved++;
            for (const Plane& p : check.planes) {
                if (p.aspect != VK_IMAGE_ASPECT_COLOR_BIT) continue;
                const size_t at = (size_t)i * p.stride;
                if (std::memcmp(map + p.offset[0] + at, map + p.offset[2] + at, p.significant) != 0) {
                    colored_preserved++;
                    break;
                }
            }
        }
        logf("vk: stereo replay check: frame %llu depth link %s (producer changed %zu, depth kept %zu, other writes %zu, "
             "inlet different %zu, color on kept depth %zu, color changed %zu, output different %zu)",
             (unsigned long long)check.frame, inlet ? "DEPTH GAP" : different ? "MISMATCH" : colored_preserved ? "MATCH" : "NO COVERAGE",
             check.producer.changed, preserved, other_writes, inlet, colored_preserved, color_changed, different);
    } else if (!different && depth && depth_changed && remaining && check.frame == armed_frame) {
        carry = {std::exchange(check.targets[8], {}), check.depth_key,
                 {std::exchange(check.buffer, VK_NULL_HANDLE), check.allocation,
                  {depth->offset[0], depth->offset[1], depth->offset[2]}, depth_changed}};
    }
    logf("vk: stereo replay check: frame %llu prog %016llx %s (%zu changed, %zu different)",
         (unsigned long long)check.frame, (unsigned long long)check.key,
         different ? "MISMATCH" : changed ? "MATCH" : "NO COVERAGE", changed, different);
}

} // namespace

bool stereo_replay_check_on() { return trigger_path() != nullptr; }

bool stereo_trace_live = false;

void stereo_replay_trace_call(const void* p) { trace_out("replay call %p", p); }

void stereo_replay_trace_op(uint32_t op, const uint8_t* a, uint32_t avail, bool render_enabled, bool raster_discard) {
    if (render_enabled != trace_render) {
        trace_render = render_enabled;
        trace_out("render %s", render_enabled ? "on" : "off");
    }
    const auto get = [&](auto& v) {
        std::memset(&v, 0, sizeof v);
        std::memcpy(&v, a, std::min<size_t>(sizeof v, avail));
        return v;
    };
    switch (op) {
    case NOP_END: case NOP_BEGIN: case NOP_JUMP: case NOP_CALL:
    case NOP_CLEAR_COLOR: case NOP_CLEAR_DS: case NOP_RENDER_ENABLE: case NOP_RASTER_DISCARD:
        trace_out("%s", op_name(op));
        break;
    case NOP_SET_RT: {
        nvn_p_set_rt rt;
        get(rt);
        trace_out("SET_RT %d colour, depth %s", rt.n, rt.depth ? "yes" : "no");
        break;
    }
    case NOP_BARRIER: {
        int32_t bits = 0;
        get(bits);
        trace_out("BARRIER %#x", (unsigned)bits);
        break;
    }
    case NOP_SIGNAL_EVENT: case NOP_WAIT_EVENT: {
        nvn_p_signal e;
        get(e);
        trace_out("%s %#llx mode %u value %u", op_name(op), (unsigned long long)e.gpu, e.mode, e.value);
        break;
    }
    case NOP_REPORT_COUNTER: case NOP_RESET_COUNTER: {
        nvn_p_counter c;
        get(c);
        trace_out("%s type %#llx addr %#llx", op_name(op), (unsigned long long)c.type, (unsigned long long)c.addr);
        break;
    }
    case NOP_RENDER_COND: {
        nvn_p_render_cond c;
        get(c);
        trace_out("RENDER_COND mode %d addr %#llx", c.mode, (unsigned long long)c.addr);
        break;
    }
    case NOP_COPY_B2B: {
        nvn_p_copy_bb c;
        get(c);
        trace_out("COPY_B2B %#llx -> %#llx, %llu bytes", (unsigned long long)c.src, (unsigned long long)c.dst,
                  (unsigned long long)c.size);
        break;
    }
    case NOP_CLEAR_BUF: {
        nvn_p_clear_buf c;
        get(c);
        trace_out("CLEAR_BUF %#llx, %llu bytes, value %#x", (unsigned long long)c.dst, (unsigned long long)c.size, c.value);
        break;
    }
    case NOP_UPDATE_UB: {
        nvn_p_update_ub u;
        get(u);
        trace_out("UPDATE_UB %#llx +%#llx", (unsigned long long)u.dst, (unsigned long long)u.size);
        break;
    }
    case NOP_COPY_B2T: case NOP_COPY_T2B: {
        nvn_p_copy_bt c;
        get(c);
        trace_out("%s buffer %#llx", op_name(op), (unsigned long long)c.buf);
        break;
    }
    case NOP_COPY_T2T: case NOP_CLEAR_TEX:
        trace_out("%s", op_name(op));   // (copy_t2t says which images, after resolving them)
        break;
    case NOP_DRAW: case NOP_DRAW_IDX: case NOP_DRAW_INDIRECT: case NOP_DRAW_MESH:
        if (!render_enabled || raster_discard)
            trace_out("%s not drawn (%s)", op_name(op), render_enabled ? "raster discard" : "render off");
        break;
    case NOP_DISPATCH: case NOP_DISPATCH_INDIRECT:
        if (!render_enabled) trace_out("%s not run (render off)", op_name(op));
        break;
    default:
        trace_state_ops++;
        break;
    }
}

void stereo_replay_trace_draw(uint64_t key, bool mesh, bool writes, uint64_t indirect, uint64_t count_addr,
                              const Texture* depth, uint32_t depth_level, uint32_t depth_layer, bool dt, bool dw,
                              unsigned df, const Texture* const* colors, const VkFormat* formats, int n, uint32_t width,
                              uint32_t height, const uint32_t camera_size[8]) {
    trace_draw_n++;
    char targets[200] = "";
    int k = 0;
    for (int i = 0; i < n && k < 180; i++)
        k += colors[i] ? snprintf(targets + k, sizeof targets - k, " c%d #%u f%d", i, colors[i]->id, (int)formats[i])
                       : snprintf(targets + k, sizeof targets - k, " c%d -", i);
    char depth_text[96] = "none";
    if (depth)
        snprintf(depth_text, sizeof depth_text, "#%u %ux%u f%d L%u/%u test %d write %d func %u", depth->id, depth->width,
                 depth->height, (int)depth->format, depth_level, depth_layer, dt, dw, df);
    char cams[64] = "";
    k = 0;
    for (int st = 0; st < 8 && k < 56; st++)
        if (camera_size[st]) k += snprintf(cams + k, sizeof cams - k, " s%d:%#x", st, camera_size[st]);
    trace_out("draw %u %s prog %016llx%s %ux%u depth %s;%s%s%s%s", trace_draw_n, mesh ? "mesh" : "vertex",
              (unsigned long long)key, writes ? " WRITES" : "", width, height, depth_text, targets[0] ? targets : " no colour",
              indirect ? " indirect" : "", count_addr ? " counted" : "", cams[0] ? cams : "");
}

void stereo_replay_trace_dispatch(uint64_t key, bool writes, bool indirect, uint32_t x, uint32_t y, uint32_t z) {
    trace_out("dispatch prog %016llx%s%s grid %ux%ux%u", (unsigned long long)key, writes ? " WRITES" : "",
              indirect ? " indirect" : "", x, y, z);
}

void stereo_replay_trace_copy(const Texture& src, uint32_t src_level, uint32_t src_layer, const Texture& dst,
                              uint32_t dst_level, uint32_t dst_layer, uint32_t w, uint32_t h) {
    trace_out("copy #%u %ux%u f%d L%u/%u -> #%u %ux%u f%d L%u/%u, %ux%u", src.id, src.width, src.height, (int)src.format,
              src_level, src_layer, dst.id, dst.width, dst.height, (int)dst.format, dst_level, dst_layer, w, h);
}

void stereo_replay_check_copy(uint64_t frame, const Texture& src, const Texture& dst, const VkImageCopy& copy) {
    if (remaining != 2 || frame != armed_frame || copied.image || src.format != VK_FORMAT_D32_SFLOAT ||
        dst.format != VK_FORMAT_D32_SFLOAT || copy.srcSubresource.aspectMask != VK_IMAGE_ASPECT_DEPTH_BIT ||
        copy.dstSubresource.aspectMask != VK_IMAGE_ASPECT_DEPTH_BIT ||
        copy.srcSubresource.layerCount != 1 || copy.dstSubresource.layerCount != 1 ||
        copy.srcOffset.x || copy.srcOffset.y || copy.srcOffset.z || copy.dstOffset.x || copy.dstOffset.y || copy.dstOffset.z ||
        copy.extent.width != 1920 || copy.extent.height != 1080 || copy.extent.depth != 1)
        return;
    const auto source = carry.depth.right ? carry.key : check.depth_key;
    const auto image = carry.depth.right ? carry.depth.left : check.targets[8].left;
    if (source.frame != frame || source.id != src.id || source.level != copy.srcSubresource.mipLevel ||
        source.layer != copy.srcSubresource.baseArrayLayer || image != src.image ||
        (dst.width >> copy.dstSubresource.mipLevel) != copy.extent.width ||
        (dst.height >> copy.dstSubresource.mipLevel) != copy.extent.height)
        return;
    copied = {{frame, source.indirect, dst.id, copy.dstSubresource.mipLevel, copy.dstSubresource.baseArrayLayer}, dst.image};
    logf("vk: stereo replay check: frame %llu depth copy #%u -> #%u", (unsigned long long)frame, src.id, dst.id);
}

bool stereo_replay_check_prepare(VkCommandBuffer cmd, uint64_t key, uint64_t frame, uint64_t indirect, VkExtent2D extent,
                                 const StereoCheckAttachment* colors, uint32_t n, StereoCheckAttachment depth) {
    const unsigned bit = stereo_replay::draw_bit(key);
    if (!bit || !trigger_path() || check.cmd || !indirect || n > 8 || extent.width != 1920 || extent.height != 1080 ||
        !depth.tex || depth.format != VK_FORMAT_D32_SFLOAT)
        return false;
    if (bit == 1 && polled_frame != frame) {
        polled_frame = frame;
        std::error_code ec;
        const auto path = std::filesystem::u8path(trigger_path());
        if (std::filesystem::is_regular_file(path, ec)) read_modes(path);
        if (std::filesystem::is_regular_file(path, ec) && std::filesystem::remove(path, ec)) {
            armed_frame = frame, remaining = want_check ? 3 : 0, rejected = 0;
            copied = {};
            logf("vk: stereo replay check: armed at frame %llu (%s%s)", (unsigned long long)frame,
                 want_check ? "check" : "", want_trace ? (want_check ? " and trace" : "trace") : "");
            if (want_trace) trace_next = frame + 1;   // (the whole next frame, from its first op: frame_end starts it)
            if (want_eyes) stereo_eyes_arm(frame + 1, depth.tex, want_globals, want_shift);   // (the right eye in the next frame: vk_stereo_eyes.h)
        }
    }
    if (frame != armed_frame || !(remaining & bit)) return false;
    const stereo_replay::DepthLink depth_key{frame, indirect, depth.tex->id, depth.level, depth.layer};
    if (bit == 2 && (!carry.depth.right || !stereo_replay::can_link(copied.key, depth_key) || copied.image != depth.tex->image))
        return false;
    check.key = key, check.frame = frame, check.extent = extent, check.n = n;
    check.depth_key = depth_key, check.linked = bit == 2;
    bool ok = make_target(8, depth);
    for (unsigned i = 0; i < n && ok; i++) ok = make_target(i, colors[i]);
    if (check.linked && ok) {
        const VkDeviceSize depth_bytes = check.planes.front().bytes;
        for (VkDeviceSize& offset : check.producer_at) offset = readback_slot(depth_bytes);
        ok = make_merge();
    }
    if (!ok || check.bytes > (256u << 20) ||
        !create_buffer(check.bytes, VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT | VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
                       true, check.buffer, check.allocation, &check.map) || !check.map) {
        if (!(rejected & bit)) {
            logf("vk: stereo replay check: unsupported targets or allocation failure for %016llx (depth %d, color0 %d, colors %u)",
                 (unsigned long long)key, (int)depth.format, n ? (int)colors[0].format : 0, n);
            rejected |= bit;
        }
        release();
        return false;
    }
    if (check.linked) {
        Target& t = check.targets[8];
        t = std::exchange(carry.depth, {});
        t.left = depth.tex->image, t.level = depth.level, t.layer = depth.layer;
        check.producer = std::exchange(carry.producer, {});
        carry = {};
    }
    remaining &= ~bit;
    check.cmd = cmd;
    return true;
}

void stereo_replay_check_seed(VkCommandBuffer cmd) {
    full_barrier(cmd, "barrier (stereo comparison seed)");
    std::array<VkImageMemoryBarrier2, 9> barriers{};
    uint32_t n = 0;
    for (unsigned slot = 0; slot < check.targets.size(); slot++) {
        const Target& t = check.targets[slot];
        if (slot == 8 && check.linked) continue;   // already in GENERAL, with the producer's contents
        if (!t.right) continue;
        auto& b = barriers[n++];
        b.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2;
        b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT;
        b.dstAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
        b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
        b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        b.image = t.right;
        b.subresourceRange = {t.aspects, 0, 1, 0, 1};
    }
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.imageMemoryBarrierCount = n, d.pImageMemoryBarriers = barriers.data();
    vkCmdPipelineBarrier2(cmd, &d);
    for (const Plane& p : check.planes) {
        const Target& t = check.targets[p.slot];
        copy_plane(cmd, p, 0);
        if (p.right_in) {
            merge_depth(cmd, p);
            continue;
        }
        VkImageCopy c{{p.aspect, t.level, t.layer, 1}, {}, {p.aspect, 0, 0, 1}, {},
                       {check.extent.width, check.extent.height, 1}};
        vkCmdCopyImage(cmd, t.left, VK_IMAGE_LAYOUT_GENERAL, t.right, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
    }
    full_barrier(cmd, "barrier (after stereo comparison seed)");
}

void stereo_replay_check_left(VkCommandBuffer cmd) {
    full_barrier(cmd, "barrier (stereo left readback)");
    for (const Plane& p : check.planes) copy_plane(cmd, p, 1);
}

void stereo_replay_check_begin_right(VkCommandBuffer cmd) {
    auto attachment = [](const Target& t) {
        VkRenderingAttachmentInfo a{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
        a.imageView = t.view, a.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
        a.loadOp = VK_ATTACHMENT_LOAD_OP_LOAD, a.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        return a;
    };
    VkRenderingAttachmentInfo colors[8]{};
    for (unsigned i = 0; i < check.n; i++) colors[i] = attachment(check.targets[i]);
    const auto depth = attachment(check.targets[8]);
    VkRenderingInfo ri{VK_STRUCTURE_TYPE_RENDERING_INFO};
    ri.renderArea = {{0, 0}, check.extent};
    ri.layerCount = 1;
    ri.colorAttachmentCount = check.n, ri.pColorAttachments = colors;
    ri.pDepthAttachment = &depth;
    if (check.targets[8].aspects & VK_IMAGE_ASPECT_STENCIL_BIT) ri.pStencilAttachment = &depth;
    vkCmdBeginRendering(cmd, &ri);
}

void stereo_replay_check_end_right(VkCommandBuffer cmd) {
    vkCmdEndRendering(cmd);
    full_barrier(cmd, "barrier (stereo right readback)");
    for (const Plane& p : check.planes) copy_plane(cmd, p, 2);
    full_barrier(cmd, "barrier (after stereo comparison)");
    // submit_recording publishes the transfer writes to the host before signalling its completion.
}

bool stereo_replay_check_recorded(VkCommandBuffer cmd) { return check.cmd == cmd && !pending_seq; }

void stereo_replay_check_submitted(VkCommandBuffer cmd, VkSemaphore recordings, uint64_t sequence, VkFence fence) {
    if (pending_seq) {
        uint64_t done = 0;
        if (vkGetSemaphoreCounterValue(dev.device, recordings, &done) == VK_SUCCESS && done >= pending_seq) {
            report();
            release();
        }
        return;
    }
    if (!stereo_replay_check_recorded(cmd)) return;
    constexpr uint64_t timeout_ns = 5000000000ull;
    VkResult result = VK_NOT_READY;
    if (recordings && sequence) {
        VkSemaphoreWaitInfo info{VK_STRUCTURE_TYPE_SEMAPHORE_WAIT_INFO};
        info.semaphoreCount = 1, info.pSemaphores = &recordings, info.pValues = &sequence;
        result = vkWaitSemaphores(dev.device, &info, timeout_ns);
        if (result == VK_TIMEOUT) pending_seq = sequence;
    } else if (fence) {
        result = vkWaitForFences(dev.device, 1, &fence, VK_TRUE, timeout_ns);
    }
    if (result != VK_SUCCESS) {
        logf("vk: stereo replay check: completion wait returned %d", (int)result);
        return;   // keep the allocations if completion could not be observed
    }
    report();
    release();
}

void stereo_replay_check_frame_end(uint64_t frame) {
    if (stereo_trace_live && trace_frame <= frame) trace_stop("present");
    if (trace_next && trace_next == frame + 1) {
        trace_next = 0;
        trace_start(frame + 1);
    }
    if (remaining && armed_frame == frame) {
        logf("vk: stereo replay check: frame %llu depth link incomplete (remaining %#x)", (unsigned long long)frame, remaining);
        remaining = 0;
    }
    if (carry.depth.right && carry.key.frame <= frame) {
        release_carry();   // only completed producer recordings can leave a carry here
    }
}

} // namespace mkwvk
