// (stereo) The Leia SR output's side on the thread that presents (vk_leia.h): the packed pair scaled into a pair slot at the
// view size (the window's, or the SR SDK's with HOS_LEIA_VIEW=sdk: vk_leia.cpp view_size), and the newest woven picture
// copied into the picture the window shows. Recorded into the frame's own recording through vk_work.h's recorder, as
// the rest of it; the Leia thread (vk_leia.cpp) takes a pair once the GPU has done its frame, and hands back a woven
// picture it has already waited for. Neither waits for the other: with no slot free that frame's pair is left out.
#include "vk_leia.h"

#include <algorithm>
#include <chrono>
#include <vector>

#include "headset_rules.h"
#include "vk_leia_state.h"
#include "vk_draw.h"      // (end_pass: transfers stay outside a pass)
#include "vk_present_rect.h"
#include "vk_gprof.h"     // (RX_VK_PASS_TIMING: the weave's copies named)
#include "vk_texture.h"   // (full_barrier)

#include "vk_work.h"   // (after the others: the copies go through the recorder with the frame's other commands)

namespace mkwvk::leia {
using namespace detail;

namespace {

void barrier(VkCommandBuffer cmd, VkImage image, VkImageLayout from, VkImageLayout to) {
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.srcStageMask = b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.srcAccessMask = VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = from, b.newLayout = to;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = image;
    b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.imageMemoryBarrierCount = 1, d.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &d);
}

/// The pacing's counts over a stretch of play, the present's own (its thread alone), logged every 10 s: the frames, the
/// ones a woven picture was shown in, the woven pictures shown again (repeats: no newer one ready), the frames never shown
/// (skipped: a newer one shown past them), how many frames back the one shown was (lag), the pairs with no slot to go
/// into; the Leia thread's passed-over pairs and left-out weaves beside them. Repeats and skips at a steady frame rate
/// are what is seen as a stutter: the game's frames are even, the woven ones shown are not
struct Pacing {
    std::chrono::steady_clock::time_point since{};
    uint32_t frames = 0, shown = 0, repeats = 0, skipped = 0, no_pair = 0, lag_min = UINT32_MAX, lag_max = 0;
    uint64_t lag_sum = 0;

    void tick(State& s) {
        const auto now = std::chrono::steady_clock::now();
        if (since == std::chrono::steady_clock::time_point{}) since = now;
        const double secs = std::chrono::duration<double>(now - since).count();
        if (secs < 10.0) return;
        const uint32_t passed = s.pairs_passed.exchange(0, std::memory_order_relaxed);
        const uint32_t left = s.weaves_left_out.exchange(0, std::memory_order_relaxed);
        char steady[32];
        snprintf(steady, sizeof steady, s.steady ? "steady %d" : "as woven", s.steady);
        logf("vk: stereo: Leia SR pacing (%.1f s, %s): %u frames, %u shown, %u repeated, %u skipped, lag %u-%u frames "
             "(avg %.2f), %u pairs not stored, %u pairs passed over, %u weaves left out",
             secs, steady, frames, shown, repeats, skipped, shown ? lag_min : 0, lag_max, shown ? (double)lag_sum / shown : 0.0,
             no_pair, passed, left);
        *this = Pacing{};
        since = now;
    }
};
Pacing pacing;

// (retired s.show images on window resize: destroyed only once the GPU and swapchain blit are safely past them)
struct RetiredShow {
    VkImage image = VK_NULL_HANDLE;
    VmaAllocation memory = nullptr;
    uint64_t value = 0;
    uint64_t frame = 0;
};
std::vector<RetiredShow> show_retired;
uint64_t show_value = 0, show_frame = 0;

void reap_show(uint64_t now_frame, uint64_t done) {
    for (size_t i = 0; i < show_retired.size();) {
        const RetiredShow& d = show_retired[i];
        if (now_frame >= d.frame + 4 && done >= d.value) {
            destroy_image(d.image, d.memory);
            show_retired[i] = show_retired.back();
            show_retired.pop_back();
        } else {
            i++;
        }
    }
}

}  // namespace

VkImage present(VkCommandBuffer cmd, VkImage pair, uint32_t pw, uint32_t ph, uint64_t value, uint32_t* w, uint32_t* h) {
    State& s = st();
    const uint32_t W = dev.swap_extent.width, H = dev.swap_extent.height;
    if (!pair || pw < 2 || !ph || !W || !H || !start(W, H)) return VK_NULL_HANDLE;
    s.window.store((uint64_t)W << 32 | H, std::memory_order_release);   // (a new size: the Leia thread makes the shared images again)
    if (!s.up.load(std::memory_order_acquire)) return VK_NULL_HANDLE;
    const uint64_t view = s.view.load(std::memory_order_acquire);
    const uint32_t vw = (uint32_t)(view >> 32), vh = (uint32_t)view;
    const uint64_t done = vk_timeline_completed();
    if (vw && vh) {   // (1: the pair, each eye placed in its view as the window places the game's picture: its aspect kept)
        int k = -1;
        uint64_t fr;
        {
            std::lock_guard lk(s.mu);
            fr = ++s.frame;
            if (!s.steady) {
                k = headset_rules::free_slot(s.pair_values, kPairs, done, s.pair_reading);
            } else {   // (steady: empty, or done and taken already: a done pair the Leia thread has yet to take is kept)
                for (int i = 0; i < kPairs && k < 0; i++)
                    if (i != s.pair_reading && (!s.pair_values[i] || (s.pair_values[i] <= done && s.pair_values[i] <= s.pair_taken)))
                        k = i;
            }
            if (k >= 0) s.pair_values[k] = 0;
        }
        pacing.frames++;
        if (k < 0) pacing.no_pair++;
        Slot& sl = s.pairs[k >= 0 ? k : 0];
        if (k >= 0 && fit(sl, 2 * vw, vh, VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT)) {
            const uint32_t ew = pw / 2;
            const PresentAspect aspect{host && host->aspect_ratio ? host->aspect_ratio() : 0.0f};
            const PresentRect r = present_rect(ew, ph, nullptr, vw, vh, aspect);
            end_pass(cmd);
            GprofSpan span(cmd, "stereo Leia pair");
            full_barrier(cmd, "barrier (the Leia SR pair from the packed eyes)");
            barrier(cmd, sl.image, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
            if (r.w != vw || r.h != vh) {   // (bars around the picture: black)
                const VkClearColorValue black{{0.0f, 0.0f, 0.0f, 1.0f}};
                const VkImageSubresourceRange all{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
                vkCmdClearColorImage(cmd, sl.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, &black, 1, &all);
                barrier(cmd, sl.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
            }
            for (int e = 0; e < 2; e++) {
                VkImageBlit b{};
                b.srcSubresource = b.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
                b.srcOffsets[0] = {(int32_t)(e * ew), 0, 0}, b.srcOffsets[1] = {(int32_t)((e + 1) * ew), (int32_t)ph, 1};
                b.dstOffsets[0] = {(int32_t)(e * vw + r.x), (int32_t)r.y, 0};
                b.dstOffsets[1] = {(int32_t)(e * vw + r.x + r.w), (int32_t)(r.y + r.h), 1};
                vkCmdBlitImage(cmd, pair, VK_IMAGE_LAYOUT_GENERAL, sl.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &b,
                               VK_FILTER_LINEAR);
            }
            barrier(cmd, sl.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
            {
                std::lock_guard lk(s.mu);
                s.pair_values[k] = value;
                s.pair_frame[k] = fr;
                s.posted = true;
            }
            s.cv.notify_one();
            static bool told;
            if (!told) told = true, logf("vk: stereo: Leia SR: the eyes %ux%u placed at %ux%u in each %ux%u view", ew, ph, r.w, r.h, vw, vh);
        }
    }
    // (2: the newest woven picture, done on the GPU before the Leia thread handed it over, copied into the window's picture;
    // its slot kept until this frame is done. With HOS_LEIA_STEADY, the newest of the frame that many back or older, so the
    // one shown is a set number of frames behind each frame (and repeated when the weave is later than that))
    int j = -1;
    uint64_t cur_frame = 0;
    {
        std::lock_guard lk(s.mu);
        cur_frame = s.frame;
        if (s.steady) {
            const uint64_t target = s.frame > (uint64_t)s.steady ? s.frame - (uint64_t)s.steady : 0;
            if (target)
                for (int i = 0; i < kWoven; i++)
                    if (s.woven_seq[i] && s.woven_frame[i] <= target && s.woven_frame[i] >= s.shown_frame &&
                        (j < 0 || s.woven_frame[i] > s.woven_frame[j]))
                        j = i;
            // (startup or after a gap: never jump ahead of target and never step backwards; keep the last shown picture if any)
            if (j < 0 && s.shown_frame)
                for (int i = 0; i < kWoven; i++)
                    if (s.woven_seq[i] && s.woven_frame[i] == s.shown_frame) {
                        j = i;
                        break;
                    }
        } else {
            for (int i = 0; i < kWoven; i++)
                if (s.woven_seq[i] && (j < 0 || s.woven_seq[i] > s.woven_seq[j])) j = i;
        }
        if (j >= 0) {
            s.woven_busy[j] = value;
            const uint64_t wf = s.woven_frame[j];
            pacing.shown++;
            if (wf && wf == s.shown_frame) pacing.repeats++;
            if (wf > s.shown_frame) {
                if (s.shown_frame && wf > s.shown_frame + 1) pacing.skipped += (uint32_t)(wf - s.shown_frame - 1);
                s.shown_frame = wf;
            }
            const uint32_t lag = wf && s.frame >= wf ? (uint32_t)(s.frame - wf) : 0;
            pacing.lag_sum += lag, pacing.lag_min = std::min(pacing.lag_min, lag), pacing.lag_max = std::max(pacing.lag_max, lag);
        }
    }
    reap_show(cur_frame, done);
    pacing.tick(s);
    if (j < 0) return VK_NULL_HANDLE;
    const Slot& o = s.woven[j];
    if (s.show.image && (s.show.w != o.w || s.show.h != o.h)) {
        show_retired.push_back({s.show.image, s.show.memory, show_value, show_frame});
        s.show = {};
    }
    if (!fit(s.show, o.w, o.h, VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT))
        return VK_NULL_HANDLE;
    end_pass(cmd);
    GprofSpan span(cmd, "stereo Leia woven picture");
    barrier(cmd, o.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
    barrier(cmd, s.show.image, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    VkImageCopy c{};
    c.srcSubresource = c.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    c.extent = {o.w, o.h, 1};
    vkCmdCopyImage(cmd, o.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, s.show.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &c);
    barrier(cmd, s.show.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_GENERAL);
    show_value = value, show_frame = cur_frame;
    s.show_image.store(s.show.image, std::memory_order_release);
    *w = o.w, *h = o.h;
    return s.show.image;
}

}  // namespace mkwvk::leia
