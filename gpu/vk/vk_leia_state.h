// (stereo) What the Leia SR output's two sides share (vk_leia.h): the thread that presents (vk_leia_picture.cpp) and the Leia
// thread (vk_leia.cpp). Not for other files.
#pragma once

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <mutex>

#include "vk_internal.h"

namespace mkwvk::leia::detail {

// (pairs: one being read, the newest done, two the GPU has yet to do; woven: one being copied for the present, the newest,
// and two for the Leia thread to write; with HOS_LEIA_STEADY, more: the woven pictures not shown yet are kept, its lag's
// worth of them, and the slots are made only when one is used)
constexpr int kPairs = 4, kWoven = 6, kWovenAsWoven = 4;
constexpr int kSteadyDefault = 2, kSteadyMax = 2;

struct Slot {
    VkImage image = VK_NULL_HANDLE;
    VmaAllocation memory = nullptr;
    uint32_t w = 0, h = 0;
};

struct State {
    std::mutex mu;   // (a leaf: the slots' values, closing)
    std::condition_variable cv;
    // the pairs (2 x view, B8G8R8A8_UNORM, TRANSFER_SRC_OPTIMAL once written): the thread that presents writes one into its
    // frame's recording and tags it with the frame's timeline value (0: none); the Leia thread reads the newest the GPU has done
    Slot pairs[kPairs];
    uint64_t pair_values[kPairs]{};
    int pair_reading = -1;
    uint64_t pair_taken = 0;   // (the newest pair value the Leia thread took)
    // (the pacing's frame numbers: the present's count of its calls, each pair's, each woven picture's (the pair it was woven
    // from), and the last one shown. They say which frame a woven picture shows, so the present can count the ones it shows
    // twice and the frames it never shows, and with HOS_LEIA_STEADY show the one a set number of frames back)
    uint64_t frame = 0;
    uint64_t pair_frame[kPairs]{};
    uint64_t woven_frame[kWoven]{};
    uint64_t shown_frame = 0;
    bool posted = false;   // (a pair stored since the Leia thread last looked: wakes it, with HOS_LEIA_STEADY)
    // (the Leia thread's side of the pacing's counts, taken by the present's log line: done pairs passed over for a newer
    // one, weaves with no woven slot to go into)
    std::atomic<uint32_t> pairs_passed{0}, weaves_left_out{0};
    // the woven pictures (the window's size, B8G8R8A8_UNORM, TRANSFER_SRC_OPTIMAL once written): the Leia thread writes one
    // (woven_seq: its order, 0 none); the thread that presents copies the newest into its frame (woven_busy: that frame's
    // value, the slot not written again until the GPU is past it)
    Slot woven[kWoven];
    uint64_t woven_seq[kWoven]{};
    uint64_t woven_busy[kWoven]{};
    uint64_t seq = 0;
    bool closing = false;
    // the view size the weaver works at, packed (vw << 32 | vh) so the presenting thread never reads a torn pair across a resize
    std::atomic<uint64_t> view{0};
    // the window's size as the thread that presents last saw it (the Leia thread makes the shared images again for a new one)
    std::atomic<uint64_t> window{0};
    std::atomic<bool> up{false};   // (the weaver runs: pairs are wanted)
    // HOS_LEIA_STEADY: 0 off (the newest woven picture shown, as the weave has it); 1 or 2 (default 2) the woven picture N
    // frames back shown each frame, the pairs woven in order (read once, at the weaver's start; capped at kSteadyMax so kWoven
    // always holds N future/shown frames plus in-flight GPU presents and the slot being written)
    int steady = kSteadyDefault;
    // the window's picture (the woven one copied into the frame), the thread that presents' own
    Slot show;
    std::atomic<VkImage> show_image{VK_NULL_HANDLE};
};
State& st();

/// The weaver made at the first present (the module loaded, the D3D12 side made, the fence imported, the thread begun), on the
/// thread that presents; false once and for all when it cannot (and the reason logged)
bool start(uint32_t window_w, uint32_t window_h);
/// A slot's image at this size (B8G8R8A8_UNORM; nothing recorded or submitted uses the one it has)
bool fit(Slot& s, uint32_t w, uint32_t h, VkImageUsageFlags usage);

}  // namespace mkwvk::leia::detail
