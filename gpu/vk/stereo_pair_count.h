#pragma once
// Measurement-only per-segment left/right draw pair classifier and phase timer (RX_VK_STEREO_PAIR_COUNT=1).
// Off by default; never alters draw order, descriptors, or rendered output.

#include <cstddef>
#include <cstdint>
#include <utility>
#include <vector>

namespace mkwvk::stereo_pair {

enum Group : uint8_t {
    kOnlyViewsAndCam = 0,       // same prog+pipe, same non-twin tex+storage, only twin views and/or camera UBOs differ
    kSameNonTwinTexStorage = 1, // same prog+pipe, same non-twin tex+storage, but non-camera UBOs or draw params differ
    kSameProgPipe = 2,          // same prog+pipe, but non-twin textures, twin slots, or storage buffers differ
    kNoMatch = 3,               // no matching left draw in segment, or different program/pipeline
    kGroupCount = 4,
};

struct UboBinding {
    uint32_t slot = 0;
    uint64_t buffer = 0;
    uint64_t offset = 0;
    uint64_t range = 0;
    bool cam_patched = false;
};

struct DrawRecord {
    const void* op = nullptr;
    uint64_t prog_key = 0;
    uint64_t pipe = 0;
    uint64_t non_twin_tex_hash = 0;
    uint32_t non_twin_tex_count = 0;
    uint64_t twin_tex_hash = 0;
    uint32_t twin_tex_count = 0;
    uint64_t storage_hash = 0;
    uint32_t storage_count = 0;
    uint64_t draw_sig_hash = 0;
    std::vector<UboBinding> ubos;
};

struct DrawTiming {
    int64_t desc_ns = 0;
    int64_t prog_ns = 0;
    int64_t pipe_ns = 0;
    int64_t cmds_ns = 0;
};

struct GroupStats {
    uint64_t draws = 0;
    int64_t desc_ns = 0;
    int64_t prog_ns = 0;
    int64_t pipe_ns = 0;
    int64_t cmds_ns = 0;

    int64_t sum_ns() const { return desc_ns + prog_ns + pipe_ns + cmds_ns; }
    void add(const DrawTiming& t) {
        draws++;
        desc_ns += t.desc_ns;
        prog_ns += t.prog_ns;
        pipe_ns += t.pipe_ns;
        cmds_ns += t.cmds_ns;
    }
    void add(const GroupStats& o) {
        draws += o.draws;
        desc_ns += o.desc_ns;
        prog_ns += o.prog_ns;
        pipe_ns += o.pipe_ns;
        cmds_ns += o.cmds_ns;
    }
};

constexpr uint64_t kHashInit = 0xcbf29ce484222325ull;

inline uint64_t hash_mix(uint64_t h, uint64_t v) {
    h ^= v + 0x9e3779b97f4a7c15ull + (h << 6) + (h >> 2);
    h *= 0x100000001b3ull;
    return h;
}

inline Group classify_pair(const DrawRecord& left, const DrawRecord& right) {
    if (left.prog_key != right.prog_key || left.pipe != right.pipe) return kNoMatch;
    if (left.non_twin_tex_hash != right.non_twin_tex_hash || left.non_twin_tex_count != right.non_twin_tex_count ||
        left.twin_tex_hash != right.twin_tex_hash || left.twin_tex_count != right.twin_tex_count ||
        left.storage_hash != right.storage_hash || left.storage_count != right.storage_count) {
        return kSameProgPipe;
    }
    if (left.draw_sig_hash != right.draw_sig_hash || left.ubos.size() != right.ubos.size()) {
        return kSameNonTwinTexStorage;
    }
    for (size_t i = 0; i < left.ubos.size(); i++) {
        const UboBinding& l = left.ubos[i];
        const UboBinding& r = right.ubos[i];
        if (l.slot != r.slot) return kSameNonTwinTexStorage;
        if (l.buffer == r.buffer && l.offset == r.offset && l.range == r.range) continue;
        if (r.cam_patched || l.cam_patched) continue;
        return kSameNonTwinTexStorage;
    }
    return kOnlyViewsAndCam;
}

struct Tracker {
    bool seg_open = false;
    std::vector<DrawRecord> left_draws;
    size_t right_cursor = 0;
    bool has_last_left = false;
    DrawRecord last_left;
    uint64_t frames = 0;
    GroupStats groups[kGroupCount]{};

    void on_left_draw(DrawRecord rec) {
        if (seg_open) {
            left_draws.push_back(std::move(rec));
        } else {
            last_left = std::move(rec);
            has_last_left = true;
        }
    }

    void on_segment_open(const void* start_op, bool late_open) {
        left_draws.clear();
        right_cursor = 0;
        seg_open = true;
        if (late_open && has_last_left && last_left.op == start_op) {
            left_draws.push_back(std::move(last_left));
        }
        has_last_left = false;
    }

    void on_segment_right_begin() { right_cursor = 0; }

    Group on_right_draw(const DrawRecord& right, const DrawTiming& t) {
        Group g = kNoMatch;
        for (size_t i = right_cursor; i < left_draws.size(); i++) {
            if (left_draws[i].op == right.op) {
                g = classify_pair(left_draws[i], right);
                right_cursor = i + 1;
                break;
            }
        }
        groups[g].add(t);
        return g;
    }

    void on_segment_close() {
        seg_open = false;
        left_draws.clear();
        right_cursor = 0;
        has_last_left = false;
    }

    void reset_period() {
        frames = 0;
        for (GroupStats& gs : groups) gs = {};
    }
};

} // namespace mkwvk::stereo_pair
