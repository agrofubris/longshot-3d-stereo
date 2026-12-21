// (stereo) The Leia SR output's thread and its bridge to longshot_leia_sr.dll (vk_leia.h): the module loaded and made, the
// shared pair, woven image and fence imported from its Direct3D 12 side, and a thread that hands it each new pair and takes
// back each weave. Command buffers of its own, outside vk_work.h's recorder, submitted under the queue's lock as the
// headset's are (headset::queue_hold). Ported from SpaceAnimalsRecomp 3D's vk_render.cpp (LeiaPont), same author.
#include "vk_leia.h"

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>

#include "vk_headset_picture.h"   // (queue_hold, layout_change)
#include "vk_leia_state.h"
#include "vk_paths.h"
#include "vk_stereo_eyes.h"
#include "../leia/leia_sr_abi.h"

namespace mkwvk {
#ifdef _WIN32
HWND app_window();   // (vk_main.cpp: the game's window; null headless)
#endif

namespace leia {
namespace detail {

State& st() {
    static State& s = *new State;   // (never destroyed: the threads may still ask at exit)
    return s;
}

bool fit(Slot& sl, uint32_t w, uint32_t h, VkImageUsageFlags usage) {
    if (sl.image && sl.w == w && sl.h == h) return true;
    if (sl.image) destroy_image(sl.image, sl.memory);
    sl = {};
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D, ci.format = VK_FORMAT_B8G8R8A8_UNORM, ci.extent = {w, h, 1};
    ci.mipLevels = ci.arrayLayers = 1, ci.samples = VK_SAMPLE_COUNT_1_BIT, ci.tiling = VK_IMAGE_TILING_OPTIMAL;
    ci.usage = usage;
    if (!create_image(ci, sl.image, sl.memory)) return sl = {}, false;
    sl.w = w, sl.h = h;
    return true;
}

}  // namespace detail

using namespace detail;

bool wanted() { return stereo_eyes_mode() == 7; }

#ifndef _WIN32
void device_extensions(std::vector<const char*>&, const std::vector<VkExtensionProperties>&) {}
bool fills_window(VkImage) { return false; }
void close() {}
namespace detail {
bool start(uint32_t, uint32_t) {
    static bool told;
    if (!told) told = true, logf("vk: stereo: Leia SR is Windows only: the pair is shown side by side");
    return false;
}
}  // namespace detail
#else

namespace {

struct Bridge {
    bool ext = false;     // (the Win32 sharing extensions enabled at the device's creation)
    bool tried = false, failed = false;
    HMODULE dll = nullptr;
    const leia_sr_api_v2* api = nullptr;
    void* h = nullptr;
    VkSemaphore sem = VK_NULL_HANDLE;   // (the shared D3D12 fence, a timeline semaphore here)
    uint64_t val = 0;                   // (the last value signalled: a pair's n, the weave's n + 1)
    VkImage pair = VK_NULL_HANDLE, woven = VK_NULL_HANDLE;
    VkDeviceMemory pair_mem = VK_NULL_HANDLE, woven_mem = VK_NULL_HANDLE;
    bool woven_new = false;             // (the woven image not yet handed to D3D12 since made)
    uint32_t vw = 0, vh = 0, ww = 0, wh = 0;
    VkCommandPool pool = VK_NULL_HANDLE;
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    VkFence fence = VK_NULL_HANDLE;
    PFN_vkGetMemoryWin32HandlePropertiesKHR memprops = nullptr;
    PFN_vkImportSemaphoreWin32HandleKHR importsem = nullptr;
    std::thread thread;
};
Bridge& br() {
    static Bridge& b = *new Bridge;
    return b;
}

void module_log(const char* line) { logf("vk: stereo: %s", line); }

bool give_up(const char* why) {
    Bridge& b = br();
    if (!b.failed) logf_at(log_warn, "vk: stereo: Leia SR not available (%s): the pair is shown side by side", why);
    b.failed = true;
    st().up.store(false, std::memory_order_release);
    return false;
}

bool has(const std::vector<VkExtensionProperties>& all, const char* name) {
    for (const auto& e : all)
        if (!strcmp(e.extensionName, name)) return true;
    return false;
}

uint32_t memory_type(uint32_t bits) {
    for (uint32_t i = 0; i < dev.memory.memoryTypeCount; i++)
        if ((bits & (1u << i)) && (dev.memory.memoryTypes[i].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) return i;
    for (uint32_t i = 0; i < dev.memory.memoryTypeCount; i++)
        if (bits & (1u << i)) return i;
    return 0;
}

/// A Vulkan image over a shared D3D12 resource (an NT handle; a dedicated allocation is required)
bool import(HANDLE hnd, uint32_t w, uint32_t h, VkImage* img, VkDeviceMemory* mem) {
    Bridge& b = br();
    VkExternalMemoryImageCreateInfo ei{VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO};
    ei.handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D12_RESOURCE_BIT;
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.pNext = &ei;
    ci.imageType = VK_IMAGE_TYPE_2D, ci.format = VK_FORMAT_B8G8R8A8_UNORM, ci.extent = {w, h, 1};
    ci.mipLevels = ci.arrayLayers = 1, ci.samples = VK_SAMPLE_COUNT_1_BIT, ci.tiling = VK_IMAGE_TILING_OPTIMAL;
    ci.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (vkCreateImage(dev.device, &ci, nullptr, img) != VK_SUCCESS) return *img = VK_NULL_HANDLE, false;
    VkMemoryRequirements mr;
    vkGetImageMemoryRequirements(dev.device, *img, &mr);
    VkMemoryWin32HandlePropertiesKHR hp{VK_STRUCTURE_TYPE_MEMORY_WIN32_HANDLE_PROPERTIES_KHR};
    if (b.memprops(dev.device, VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D12_RESOURCE_BIT, hnd, &hp) != VK_SUCCESS) return false;
    const uint32_t bits = hp.memoryTypeBits ? (mr.memoryTypeBits & hp.memoryTypeBits) : mr.memoryTypeBits;
    VkMemoryDedicatedAllocateInfo dai{VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO};
    dai.image = *img;
    VkImportMemoryWin32HandleInfoKHR imi{VK_STRUCTURE_TYPE_IMPORT_MEMORY_WIN32_HANDLE_INFO_KHR};
    imi.pNext = &dai;
    imi.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D12_RESOURCE_BIT;
    imi.handle = hnd;
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    ai.pNext = &imi;
    ai.allocationSize = mr.size;
    ai.memoryTypeIndex = memory_type(bits);
    return vkAllocateMemory(dev.device, &ai, nullptr, mem) == VK_SUCCESS && vkBindImageMemory(dev.device, *img, *mem, 0) == VK_SUCCESS;
}

void drop_shared() {
    Bridge& b = br();
    for (VkImage* i : {&b.pair, &b.woven})
        if (*i) vkDestroyImage(dev.device, *i, nullptr), *i = VK_NULL_HANDLE;
    for (VkDeviceMemory* m : {&b.pair_mem, &b.woven_mem})
        if (*m) vkFreeMemory(dev.device, *m, nullptr), *m = VK_NULL_HANDLE;
}

/// A view's size for a window W x H: the window's own by default, so each eye's detail reaches the weave whole and
/// the display keeps what its lenses show. The size the SR SDK recommends (1920x1080 on a 4K panel) softened every
/// window above it: masterotaku's test on a 4K SR display (2026-12-13), sharp at 1440p and 4K with the window's size,
/// even at 50 % render resolution and no Sharpness. HOS_LEIA_VIEW=WxH: that size; HOS_LEIA_VIEW=sdk: the SDK's
/// recommended size, else half the window each way (the SDK's documented default); full (or unset): the window's
void view_size(uint32_t W, uint32_t H, uint32_t* vw, uint32_t* vh, const char** source) {
    Bridge& b = br();
    const char* e = getenv("HOS_LEIA_VIEW");
    if (e) {
        unsigned x = 0, y = 0;
        if (sscanf(e, "%ux%u", &x, &y) == 2 && x && y) return void((*vw = x, *vh = y, *source = "HOS_LEIA_VIEW"));
    }
    if (!e || _stricmp(e, "sdk") != 0) return void((*vw = W, *vh = H, *source = "the window's size"));
    uint32_t x = 0, y = 0;
    if (b.api->view_size(b.h, &x, &y) && x && y) return void((*vw = x, *vh = y, *source = "recommended by the SR SDK"));
    *vw = std::max(1u, W / 2), *vh = std::max(1u, H / 2), *source = "half the window (the SR SDK gave no size)";
}

/// The shared pair and woven image (made again for a new window size), the GPU idle on both sides (the queue held and
/// waited for; the module waits for its own)
bool shared_images(uint32_t W, uint32_t H) {
    Bridge& b = br();
    if (b.pair && b.ww == W && b.wh == H) return true;
    {
        const auto queue = headset::queue_hold();
        vkQueueWaitIdle(dev.queue);
    }
    drop_shared();
    uint32_t vw = 0, vh = 0;
    const char* source = "";
    view_size(W, H, &vw, &vh, &source);
    void* hp = nullptr;
    void* ht = nullptr;
    if (!b.api->resize(b.h, vw, vh, W, H, &hp, &ht)) return give_up("the shared images could not be made");
    const bool ok = import((HANDLE)hp, 2 * vw, vh, &b.pair, &b.pair_mem) && import((HANDLE)ht, W, H, &b.woven, &b.woven_mem);
    CloseHandle((HANDLE)hp), CloseHandle((HANDLE)ht);
    if (!ok) return drop_shared(), give_up("the shared images could not be imported into Vulkan");
    b.vw = vw, b.vh = vh, b.ww = W, b.wh = H, b.woven_new = true;
    State& s = st();
    s.view.store((uint64_t)vw << 32 | vh, std::memory_order_release);
    logf("vk: stereo: Leia SR: pair %ux%u (view %ux%u, %s), woven image %ux%u", 2 * vw, vh, vw, vh, source, W, H);
    return true;
}

/// A barrier on an image: its layout, and/or its hand-over between Vulkan's queue and the outside (D3D12): pass 0 none,
/// 1 taken from the outside, -1 given to it
void barrier(VkCommandBuffer cmd, VkImage img, VkImageLayout from, VkImageLayout to, int pass) {
    VkImageMemoryBarrier2 bb{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    bb.srcStageMask = bb.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    bb.srcAccessMask = pass == 1 ? 0 : VK_ACCESS_2_MEMORY_WRITE_BIT;
    bb.dstAccessMask = pass == -1 ? 0 : VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    bb.oldLayout = from, bb.newLayout = to;
    bb.srcQueueFamilyIndex = pass == 1 ? VK_QUEUE_FAMILY_EXTERNAL : pass == -1 ? dev.queue_family : VK_QUEUE_FAMILY_IGNORED;
    bb.dstQueueFamilyIndex = pass == 1 ? dev.queue_family : pass == -1 ? VK_QUEUE_FAMILY_EXTERNAL : VK_QUEUE_FAMILY_IGNORED;
    bb.image = img;
    bb.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.imageMemoryBarrierCount = 1, d.pImageMemoryBarriers = &bb;
    vkCmdPipelineBarrier2(cmd, &d);
}

void copy(VkCommandBuffer cmd, VkImage src, VkImageLayout ls, VkImage dst, VkImageLayout ld, uint32_t w, uint32_t h) {
    VkImageCopy r{};
    r.srcSubresource = r.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    r.extent = {w, h, 1};
    vkCmdCopyImage(cmd, src, ls, dst, ld, 1, &r);
}

bool begin() {
    Bridge& b = br();
    if (vkResetCommandPool(dev.device, b.pool, 0) != VK_SUCCESS) return false;
    VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    return vkBeginCommandBuffer(b.cmd, &bi) == VK_SUCCESS;
}

/// The command buffer submitted under the queue's lock, waiting for the shared fence at wait (0 none) and signalling it at
/// signal (0 none), and done (its fence waited for, at most 2 s)
bool submit(uint64_t wait, uint64_t signal) {
    Bridge& b = br();
    if (vkEndCommandBuffer(b.cmd) != VK_SUCCESS) return false;
    VkCommandBufferSubmitInfo cb{VK_STRUCTURE_TYPE_COMMAND_BUFFER_SUBMIT_INFO};
    cb.commandBuffer = b.cmd;
    VkSemaphoreSubmitInfo w{VK_STRUCTURE_TYPE_SEMAPHORE_SUBMIT_INFO}, sg{VK_STRUCTURE_TYPE_SEMAPHORE_SUBMIT_INFO};
    w.semaphore = sg.semaphore = b.sem;
    w.value = wait, sg.value = signal;
    w.stageMask = sg.stageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    VkSubmitInfo2 si{VK_STRUCTURE_TYPE_SUBMIT_INFO_2};
    si.commandBufferInfoCount = 1, si.pCommandBufferInfos = &cb;
    if (wait) si.waitSemaphoreInfoCount = 1, si.pWaitSemaphoreInfos = &w;
    if (signal) si.signalSemaphoreInfoCount = 1, si.pSignalSemaphoreInfos = &sg;
    VkResult r = vkResetFences(dev.device, 1, &b.fence);
    if (r == VK_SUCCESS) {
        const auto queue = headset::queue_hold();
        r = vkQueueSubmit2(dev.queue, 1, &si, b.fence);
    }
    if (r != VK_SUCCESS) return false;
    return vkWaitForFences(dev.device, 1, &b.fence, VK_TRUE, 2000000000ull) == VK_SUCCESS;
}

/// One pair woven: the pair taken (frame f's) copied into the shared pair (signal n), the module's weave (waits for n,
/// signals n + 1), its end waited for on the CPU, then the woven image copied into a free woven slot (published, with its
/// frame). False: the weave failed (the Leia output given up)
bool weave_one(int k, uint64_t f) {
    Bridge& b = br();
    State& s = st();
    const Slot& p = s.pairs[k];
    if (p.w != 2 * b.vw || p.h != b.vh) {   // (a pair of an older size: left out, slot released)
        std::lock_guard lk(s.mu);
        s.pair_reading = -1;
        return true;
    }
    const uint64_t n = b.val + 1;
    if (!begin()) return give_up("a command buffer could not be begun");
    if (b.woven_new) {   // (the woven image's first hand-over to D3D12: GENERAL, then given)
        barrier(b.cmd, b.woven, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL, 0);
        barrier(b.cmd, b.woven, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL, -1);
        b.woven_new = false;
    }
    barrier(b.cmd, b.pair, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL, 1);   // (written whole)
    copy(b.cmd, p.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, b.pair, VK_IMAGE_LAYOUT_GENERAL, 2 * b.vw, b.vh);
    barrier(b.cmd, b.pair, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL, -1);
    if (!submit(b.val, n)) return give_up("the pair's copy could not be submitted");
    {
        std::lock_guard lk(s.mu);
        s.pair_reading = -1;   // (copied: the slot is the presenting thread's again)
    }
    const bool ok = b.api->weave(b.h, n, n + 1);
    b.val = n + 1;
    if (!ok) return give_up("the weave failed; see the [LeiaSR] lines");
    // (the weave's end on the CPU, so the copy back does not hold the queue up behind D3D12's work)
    VkSemaphoreWaitInfo wi{VK_STRUCTURE_TYPE_SEMAPHORE_WAIT_INFO};
    wi.semaphoreCount = 1, wi.pSemaphores = &b.sem, wi.pValues = &b.val;
    if (vkWaitSemaphores(dev.device, &wi, 2000000000ull) != VK_SUCCESS) return give_up("the weave did not end within 2 s");
    int j = -1;
    {
        std::lock_guard lk(s.mu);
        const uint64_t done = vk_timeline_completed();
        int newest = -1;
        for (int i = 0; i < kWoven; i++)
            if (s.woven_seq[i] && (newest < 0 || s.woven_seq[i] > s.woven_seq[newest])) newest = i;
        // (free: done on the GPU, and not the newest; with HOS_LEIA_STEADY, empty or older than the one last shown, so a
        // woven picture the present has yet to show, or may show again, is kept)
        const int slots = s.steady ? kWoven : kWovenAsWoven;
        for (int i = 0; i < slots && j < 0; i++) {
            if (s.woven_busy[i] > done) continue;
            if (s.steady ? !s.woven_seq[i] || s.woven_frame[i] < s.shown_frame : i != newest) j = i;
        }
        if (j >= 0) s.woven_seq[j] = 0;   // (being written)
    }
    if (j < 0) {   // (none free: this weave is left out)
        s.weaves_left_out.fetch_add(1, std::memory_order_relaxed);
        return true;
    }
    Slot& o = s.woven[j];
    if (!fit(o, b.ww, b.wh, VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT))
        return give_up("no memory for a woven picture");
    if (!begin()) return give_up("a command buffer could not be begun");
    barrier(b.cmd, b.woven, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL, 1);
    barrier(b.cmd, o.image, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 0);
    copy(b.cmd, b.woven, VK_IMAGE_LAYOUT_GENERAL, o.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, b.ww, b.wh);
    barrier(b.cmd, o.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, 0);
    barrier(b.cmd, b.woven, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL, -1);
    if (!submit(0, 0)) return give_up("the woven image's copy could not be submitted");
    std::lock_guard lk(s.mu);
    s.woven_frame[j] = f;
    s.woven_seq[j] = ++s.seq;
    return true;
}

void run() {
    State& s = st();
    Bridge& b = br();
    static bool told;
    for (;;) {
        int k = -1;
        uint64_t f = 0;
        {
            std::unique_lock lk(s.mu);
            // (a pair the GPU has done, newer than the last taken; waited for in steps: the replay's timeline has no wake-up
            // of its own here (vk_timeline_wait flushes the queues: the replay's threads' own). The newest, the others passed
            // over; with HOS_LEIA_STEADY the oldest, so none is passed over, the thread woken by a pair stored and by one
            // already done, and the steps 1 ms)
            const auto waiting = [&] {
                const uint64_t done = vk_timeline_completed();
                for (int i = 0; i < kPairs; i++)
                    if (s.pair_values[i] && s.pair_values[i] <= done && s.pair_values[i] > s.pair_taken) return true;
                return false;
            };
            if (s.steady) {
                s.cv.wait_for(lk, std::chrono::milliseconds(1), [&] { return s.closing || s.posted || waiting(); });
                s.posted = false;
            } else {
                s.cv.wait_for(lk, std::chrono::milliseconds(2), [&] { return s.closing; });
            }
            if (s.closing) return;
            const uint64_t done = vk_timeline_completed();
            int n = 0;
            for (int i = 0; i < kPairs; i++) {
                if (!s.pair_values[i] || s.pair_values[i] > done || s.pair_values[i] <= s.pair_taken) continue;
                n++;
                if (k < 0 || (s.steady ? s.pair_values[i] < s.pair_values[k] : s.pair_values[i] > s.pair_values[k])) k = i;
            }
            if (k < 0) continue;
            if (!s.steady && n > 1) s.pairs_passed.fetch_add((uint32_t)(n - 1), std::memory_order_relaxed);
            s.pair_taken = s.pair_values[k];
            s.pair_reading = k;
            f = s.pair_frame[k];
        }
        const uint64_t wnd = s.window.load(std::memory_order_acquire);
        if (wnd && !shared_images((uint32_t)(wnd >> 32), (uint32_t)wnd)) {
            std::lock_guard lk(s.mu);
            s.pair_reading = -1;
            return;
        }
        if (!weave_one(k, f)) {
            std::lock_guard lk(s.mu);
            s.pair_reading = -1;
            return;
        }
        if (!told) told = true, logf("vk: stereo: Leia SR: the first pair woven and back (%ux%u)", b.ww, b.wh);
    }
}

}  // namespace

void device_extensions(std::vector<const char*>& want, const std::vector<VkExtensionProperties>& all) {
    if (!wanted()) return;
    Bridge& b = br();
    b.ext = has(all, VK_KHR_EXTERNAL_MEMORY_WIN32_EXTENSION_NAME) && has(all, VK_KHR_EXTERNAL_SEMAPHORE_WIN32_EXTENSION_NAME);
    if (b.ext) want.push_back(VK_KHR_EXTERNAL_MEMORY_WIN32_EXTENSION_NAME), want.push_back(VK_KHR_EXTERNAL_SEMAPHORE_WIN32_EXTENSION_NAME);
}

namespace detail {
bool start(uint32_t W, uint32_t H) {
    Bridge& b = br();
    if (b.tried) return !b.failed;
    b.tried = true;
    if (!b.ext) return give_up("the graphics driver has no Win32 external memory or semaphores");
    if (dev.hdr) return give_up("HDR output is on: the weave is SDR (turn HDR off)");
    HWND wnd = app_window();
    // (the module reads its switches itself, HOS_LEIA_SIMULATE, HOS_LEIA_SIMULATE_VIEW and HOS_LEIA_DEBUG: said here as well)
    const bool simulate = env_on("HOS_LEIA_SIMULATE");
    if (const char* v = getenv("HOS_LEIA_SIMULATE_VIEW"); simulate && v && *v)
        logf("vk: stereo: Leia SR: the simulated SR SDK recommends a view of %s (HOS_LEIA_SIMULATE_VIEW)", v);
    if (env_on("HOS_LEIA_DEBUG")) logf("vk: stereo: Leia SR: the module's Direct3D 12 debug layer asked for (HOS_LEIA_DEBUG)");
    if (!wnd) wnd = GetDesktopWindow();   // (headless, for tests: no game window; the simulated weave reads none, a real one fails)
    if (!wnd) return give_up("no window");
    // (the game folder, then the executable's: the builder puts it beside the game)
    HMODULE m = nullptr;
    for (const std::string& dir : {game_folder_path(), exe_module_string()}) {
        std::string path = dir;
        if (!path.empty() && path.back() != '\\' && path.back() != '/') {
            const size_t cut = path.find_last_of("\\/");
            path = cut == std::string::npos ? std::string() : path.substr(0, cut + 1);
        }
        path += "longshot_leia_sr.dll";
        if (GetFileAttributesA(path.c_str()) == INVALID_FILE_ATTRIBUTES) continue;
        if ((m = LoadLibraryExA(path.c_str(), nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS))) {
            logf("vk: stereo: Leia SR: module %s", path.c_str());
            break;
        }
    }
    if (!m) return give_up("longshot_leia_sr.dll missing beside the game, or the Visual C++ runtime is missing");
    const auto get = (leia_sr_get_api_fn)(void*)GetProcAddress(m, LEIA_SR_GET_API);
    const auto* api = get ? (const leia_sr_api_v2*)get(LEIA_SR_ABI_VERSION) : nullptr;
    if (!api) {
        FreeLibrary(m);
        return give_up("longshot_leia_sr.dll is of another version");
    }
    if (api->set_log) api->set_log(&module_log);
    VkPhysicalDeviceIDProperties idp{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES};
    VkPhysicalDeviceProperties2 p2{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
    p2.pNext = &idp;
    vkGetPhysicalDeviceProperties2(dev.physical, &p2);
    if (!idp.deviceLUIDValid) return give_up("the graphics card has no adapter LUID");
    b.memprops = (PFN_vkGetMemoryWin32HandlePropertiesKHR)vkGetDeviceProcAddr(dev.device, "vkGetMemoryWin32HandlePropertiesKHR");
    b.importsem = (PFN_vkImportSemaphoreWin32HandleKHR)vkGetDeviceProcAddr(dev.device, "vkImportSemaphoreWin32HandleKHR");
    if (!b.memprops || !b.importsem) return give_up("the Win32 import functions are missing");
    void* h = nullptr;
    void* fh = nullptr;
    if (!api->create(idp.deviceLUID, wnd, &h, &fh) || !h)
        return give_up("no SR runtime, service or SR display here; see the [LeiaSR] lines");
    b.api = api, b.h = h, b.dll = m;
    VkSemaphoreTypeCreateInfo tc{VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO};
    tc.semaphoreType = VK_SEMAPHORE_TYPE_TIMELINE;
    VkSemaphoreCreateInfo sci{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    sci.pNext = &tc;
    bool ok = vkCreateSemaphore(dev.device, &sci, nullptr, &b.sem) == VK_SUCCESS;
    if (ok) {
        VkImportSemaphoreWin32HandleInfoKHR ii{VK_STRUCTURE_TYPE_IMPORT_SEMAPHORE_WIN32_HANDLE_INFO_KHR};
        ii.semaphore = b.sem;
        ii.handleType = VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_D3D12_FENCE_BIT;
        ii.handle = (HANDLE)fh;
        ok = b.importsem(dev.device, &ii) == VK_SUCCESS;
    }
    CloseHandle((HANDLE)fh);   // (an NT handle's import does not take it over)
    if (!ok) return give_up("the shared Direct3D 12 fence could not be imported");
    VkCommandPoolCreateInfo pc{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    pc.queueFamilyIndex = dev.queue_family;
    VkCommandBufferAllocateInfo ca{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    ca.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, ca.commandBufferCount = 1;
    const VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    if (vkCreateCommandPool(dev.device, &pc, nullptr, &b.pool) != VK_SUCCESS) return give_up("no command pool");
    ca.commandPool = b.pool;
    if (vkAllocateCommandBuffers(dev.device, &ca, &b.cmd) != VK_SUCCESS || vkCreateFence(dev.device, &fi, nullptr, &b.fence) != VK_SUCCESS)
        return give_up("no command buffer");
    if (!shared_images(W, H)) return false;
    // (HOS_LEIA_STEADY=N, 0 off or 1..kSteadyMax (default kSteadyDefault = 2): the woven picture N frames back shown each frame;
    // read before the thread begins)
    st().steady = kSteadyDefault;
    if (const char* v = getenv("HOS_LEIA_STEADY"); v && *v) {
        const int n = atoi(v);
        st().steady = n <= 0 ? 0 : n > kSteadyMax ? kSteadyMax : n;
    }
    logf("vk: stereo: Leia SR: pacing %s", st().steady ? "steady (HOS_LEIA_STEADY)" : "as woven (the newest woven picture each frame)");
    if (st().steady) logf("vk: stereo: Leia SR: the woven picture %d frames back shown each frame", st().steady);
    st().up.store(true, std::memory_order_release);
    logf("vk: stereo: Leia SR: weaver up (longshot_leia_sr.dll%s); the pair and the woven image shared with Direct3D 12",
         simulate ? ", HOS_LEIA_SIMULATE" : "");
    b.thread = std::thread(run);
    return true;
}
}  // namespace detail

bool fills_window(VkImage src) { return src && src == st().show_image.load(std::memory_order_acquire); }

void close() {
    Bridge& b = br();
    State& s = st();
    {
        std::lock_guard lk(s.mu);
        s.closing = true;
    }
    s.cv.notify_all();
    if (b.thread.joinable()) b.thread.join();
    s.up.store(false, std::memory_order_release);
    if (!b.h) return;
    {
        const auto queue = headset::queue_hold();
        vkQueueWaitIdle(dev.queue);
    }
    b.api->destroy(b.h);   // (the weaver let go: the SR display back in 2D)
    b.h = nullptr;
    logf("vk: stereo: Leia SR: weaver let go");
}

#endif  // _WIN32

}  // namespace leia
}  // namespace mkwvk
