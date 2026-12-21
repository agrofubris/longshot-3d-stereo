#pragma once

#include "vk_texture.h"

namespace mkwvk {

// Diagnostic for one already-resolved native mesh draw, under the replay lock.
struct StereoCheckAttachment {
    const Texture* tex = nullptr;
    VkFormat format = VK_FORMAT_UNDEFINED;
    uint32_t level = 0, layer = 0;
};
bool stereo_replay_check_on();
void stereo_replay_check_copy(uint64_t frame, const Texture& src, const Texture& dst, const VkImageCopy& copy);
bool stereo_replay_check_prepare(VkCommandBuffer cmd, uint64_t key, uint64_t frame, uint64_t indirect, VkExtent2D extent,
                                 const StereoCheckAttachment* colors, uint32_t n, StereoCheckAttachment depth);
void stereo_replay_check_seed(VkCommandBuffer cmd);
void stereo_replay_check_left(VkCommandBuffer cmd);
void stereo_replay_check_begin_right(VkCommandBuffer cmd);
void stereo_replay_check_end_right(VkCommandBuffer cmd);
bool stereo_replay_check_recorded(VkCommandBuffer cmd);
void stereo_replay_check_submitted(VkCommandBuffer cmd, VkSemaphore recordings, uint64_t sequence, VkFence fence);
void stereo_replay_check_frame_end(uint64_t frame);

// Trace mode (the trigger file holds "trace"; "check" or nothing: the comparison; both words: both). The frame after the
// one the audited producer draw armed, first op to last: one line for each op that matters to a right-eye pass: draws,
// copies, clears, dispatches, barriers, counters, conditions, uniform updates and command-buffer boundaries.
extern bool stereo_trace_live;
inline bool stereo_replay_tracing() { return stereo_trace_live; }
void stereo_replay_trace_op(uint32_t op, const uint8_t* a, uint32_t avail, bool render_enabled, bool raster_discard);
void stereo_replay_trace_call(const void* p);
void stereo_replay_trace_draw(uint64_t key, bool mesh, bool writes, uint64_t indirect, uint64_t count_addr,
                              const Texture* depth, uint32_t depth_level, uint32_t depth_layer, bool dt, bool dw,
                              unsigned df, const Texture* const* colors, const VkFormat* formats, int n, uint32_t width,
                              uint32_t height, const uint32_t camera_size[8]);
void stereo_replay_trace_dispatch(uint64_t key, bool writes, bool indirect, uint32_t x, uint32_t y, uint32_t z);
void stereo_replay_trace_copy(const Texture& src, uint32_t src_level, uint32_t src_layer, const Texture& dst,
                              uint32_t dst_level, uint32_t dst_layer, uint32_t w, uint32_t h);

} // namespace mkwvk
