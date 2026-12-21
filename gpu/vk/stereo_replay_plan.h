#ifndef LONGSHOT_GPU_VK_STEREO_REPLAY_PLAN_H
#define LONGSHOT_GPU_VK_STEREO_REPLAY_PLAN_H
// Stage 1 of Step 2 (RX_VK_STEREO_REPLAY_PLAN, default 1):
// Owned Vulkan-packet capture & right-eye replay for clean graphics segments and clean sub-spans
// of mixed storage segments. Pure C++20 header (standard library only) so game-free unit tests
// compile and verify all state transitions without Vulkan.

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <vector>

namespace mkwvk::stereo_replay_plan {

inline bool is_ascii_space(char c) noexcept {
    return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\v' || c == '\f';
}

inline char ascii_lower(char c) noexcept {
    return (c >= 'A' && c <= 'Z') ? static_cast<char>(c + ('a' - 'A')) : c;
}

inline bool ascii_eq_icase(const char* s, size_t len, const char* lit) noexcept {
    const size_t lit_len = std::strlen(lit);
    if (len != lit_len) return false;
    for (size_t i = 0; i < len; ++i) {
        if (ascii_lower(s[i]) != lit[i]) return false;
    }
    return true;
}

/// Parses RX_VK_STEREO_REPLAY_PLAN:
///   unset, empty, "1", "on", "true", "yes"  -> 1 (default on, replay from captured plan)
///   "0", "off", "false", "no"               -> 0 (off, serial eye_close)
///   "2", "check"                            -> 2 (check mode: draw serial, compare plan)
inline int parse_mode(const char* s) noexcept {
    if (!s) return 1;
    size_t len = std::strlen(s);
    size_t lo = 0;
    while (lo < len && is_ascii_space(s[lo])) ++lo;
    while (len > lo && is_ascii_space(s[len - 1])) --len;
    const char* p = s + lo;
    const size_t n = len - lo;
    if (n == 0) return 1;
    if (ascii_eq_icase(p, n, "0") || ascii_eq_icase(p, n, "off") ||
        ascii_eq_icase(p, n, "false") || ascii_eq_icase(p, n, "no"))
        return 0;
    if (ascii_eq_icase(p, n, "1") || ascii_eq_icase(p, n, "on") ||
        ascii_eq_icase(p, n, "true") || ascii_eq_icase(p, n, "yes"))
        return 1;
    if (ascii_eq_icase(p, n, "2") || ascii_eq_icase(p, n, "check"))
        return 2;
    return 1;
}

inline int normalize_mode(int v) noexcept {
    if (v <= 0) return 0;
    return v >= 2 ? 2 : 1;
}

enum class ItemKind : uint8_t {
    kDraw = 0,
    kFallbackOp = 1,
    kOccReset = 2,
    kOccReport = 3,
};

enum class DrawKind : uint8_t {
    kDraw = 0,
    kDrawIndexed = 1,
    kDrawIndirect = 2,
    kDrawIndexedIndirect = 3,
    kDrawIndirectCount = 4,
    kDrawIndexedIndirectCount = 5,
    kMeshTasks = 6,
    kMeshTasksIndirect = 7,
    kMeshTasksIndirectCount = 8,
};

enum class DescMode : uint8_t {
    kSame = 0,      // identical to previous draw's descriptors
    kFull = 1,      // full descriptor write set captured
    kUboDelta = 2,  // only dirty_writes updated from previous draw
};

struct TwinImgPatch {
    uint32_t img_idx = 0;    // index within the draw's captured imgs slice (or full imgs for kFull)
    uint32_t handle = 0;     // NVN texture+sampler handle
    int32_t view_type = 0;   // VkImageViewType
    bool is_depth = false;
};

struct CamUboPatch {
    uint32_t buf_idx = 0;    // index within the draw's captured bufs slice
    uint64_t addr = 0;
    uint64_t size = 0;
    uint64_t n = 0;
    uint64_t nc = 0;
    uint64_t prog_key = 0;
    uint64_t ub_index = 0;   // ub_updates.size() at left capture time
    uint64_t ub_pruned = 0;  // ub_pruned_total at left capture time
    int8_t slot = 0;
    uint8_t nvn_stage = 0;
    uint8_t index = 0;
    bool cull_block = false;
};

struct InlineUboPatch {
    uint32_t buf_idx = 0;    // index within the draw's captured bufs slice
    const void* c1_stage = nullptr;  // non-null => Stage* for c1 upload (host RAM, zero WC-VRAM reads)
    uint64_t ubo_addr = 0;   // non-zero => guest UBO address for ub_overlay (zero WC-VRAM reads)
    uint64_t ubo_n = 0;      // UBO range in bytes
    uint64_t ub_index = 0;
    uint64_t ub_pruned = 0;
    uint32_t bank_off = 0;   // offset into StereoPlanEngine::inline_bytes (driver bank c0/c2, host RAM)
    uint32_t bank_len = 0;
};

struct Item {
    ItemKind kind = ItemKind::kDraw;
    uint32_t idx = 0;        // index into draws[] or fallbacks[]
};

struct PlanStats {
    uint64_t segs_plan = 0;
    uint64_t segs_fallback = 0;
    uint64_t draws_plan = 0;
    uint64_t draws_fallback_op = 0;
    uint64_t check_draws = 0;
    uint64_t check_mismatches = 0;
    uint64_t check_pipe_mm = 0;
    uint64_t check_desc_mm = 0;
    uint64_t check_ubo_mm = 0;
    uint64_t check_draw_mm = 0;
    uint64_t check_pass_mm = 0;
    uint64_t rej_writes_mem = 0;
    uint64_t rej_depth_fb = 0;
    uint64_t rej_big_stream = 0;
    uint64_t rej_occ = 0;
    uint64_t rej_other = 0;
    uint64_t rej_max_fb = 0;
    uint64_t rej_late_open = 0;
};

/// Pure state machine for tracking whether a segment's plan is eligible and managing
/// sub-span resets after fallback ops or recording splits.
struct CaptureControl {
    bool active = false;
    bool aborted = false;
    bool need_full_state = true;   // true at span start, after FallbackOp, or after split_part
    uint32_t clean_draws = 0;
    uint32_t fallback_ops = 0;
    static constexpr uint32_t kMaxFallbackOpsPerSeg = 1024;

    void open(int mode, bool late_open) noexcept {
        active = (mode > 0) && !late_open;
        aborted = !active;
        need_full_state = true;
        clean_draws = 0;
        fallback_ops = 0;
    }

    void abort() noexcept {
        active = false;
        aborted = true;
    }

    bool can_capture() const noexcept {
        return active && !aborted;
    }

    void on_clean_draw() noexcept {
        clean_draws++;
        need_full_state = false;
    }

    bool on_fallback_op() noexcept {
        if (!can_capture()) return false;
        if (++fallback_ops > kMaxFallbackOpsPerSeg) {
            abort();
            return false;
        }
        need_full_state = true;
        return true;
    }

    void on_split() noexcept {
        need_full_state = true;
    }

    /// Worth replaying from plan only when not aborted and at least 1 clean draw was captured.
    bool usable() const noexcept {
        return active && !aborted && clean_draws > 0;
    }
};

/// The writes a uniform-only (kUboDelta) push of the right-eye replay sends, by index into the draw's full write list.
/// Normally the dirty ones, in their order. With Intel's uniform rule on (every_ubo: the uniform snapshot with
/// RX_VK_UB_SNAP_DEDUP=1, as bind_descriptors_ubo_delta and bind_descriptors have it), every uniform-buffer write of the
/// draw goes too, in write order, with any dirty write that is not one: an Arc B580 drew objects with other objects'
/// matrices from a push that carried some of a draw's uniform-buffer writes and left the others out (Longshot 7d803be64).
/// is_ubo(i): whether write i is a uniform-buffer write. Indices past n_writes are dropped.
template <class IsUbo>
inline void delta_push_writes(const std::vector<uint32_t>& dirty, size_t n_writes, bool every_ubo, IsUbo is_ubo,
                              std::vector<uint32_t>& out) {
    out.clear();
    if (dirty.empty()) return;
    if (!every_ubo) {
        for (const uint32_t wi : dirty)
            if (wi < n_writes) out.push_back(wi);
        return;
    }
    for (size_t i = 0; i < n_writes; ++i) {
        bool take = is_ubo(i);
        if (!take) take = std::find(dirty.begin(), dirty.end(), static_cast<uint32_t>(i)) != dirty.end();
        if (take) out.push_back(static_cast<uint32_t>(i));
    }
}

}  // namespace mkwvk::stereo_replay_plan

#endif
