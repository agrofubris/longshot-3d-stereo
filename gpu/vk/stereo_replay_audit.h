#ifndef LONGSHOT_GPU_VK_STEREO_REPLAY_AUDIT_H
#define LONGSHOT_GPU_VK_STEREO_REPLAY_AUDIT_H
// Stage 0 of stereo-right-eye-thread-design.md (RX_VK_STEREO_REPLAY_AUDIT, default 0): a read-only audit of the right eye's
// segments. For each eye_close it records how long the segment took on the render thread and whether it is clean (no
// dispatch, no storage writes or restores, no dual queries, no HUD draws), and counts the twin-view and camera-uniform
// substitutions its draws need. It changes no recording, state or decision. Pure C++20 with standard includes only, so a
// game-free test can compile it; every hook is a no-op until the switch turns the audit on. Render thread only.

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

namespace mkwvk::replay_audit {

enum Kind : int { K_CLEAN, K_DISPATCH, K_STORAGE, K_QUERY, K_HUD, K_UNCOVERED, K_KINDS };
inline constexpr const char* kKindNames[K_KINDS] = {"clean", "dispatch", "storage", "query", "hud", "uncovered"};

inline bool parse_on(const char* s) noexcept {
    return s && *s && std::atoi(s) != 0;
}

/// The totals of one class of segments
struct Bucket {
    uint64_t segs = 0, ops = 0, draws = 0, skipped = 0, passes = 0;
    int64_t close_ns = 0, replay_ns = 0;
    int64_t desc_ns = 0, program_ns = 0, pipe_ns = 0, cmds_ns = 0, uniform_ns = 0;
    uint64_t twin_target_views = 0, twin_samples = 0, cam_subst = 0;
    uint64_t draws_with_cam = 0;   // (draws that got at least one camera substitution)

    void add(const Bucket& o) {
        segs += o.segs, ops += o.ops, draws += o.draws, skipped += o.skipped, passes += o.passes;
        close_ns += o.close_ns, replay_ns += o.replay_ns;
        desc_ns += o.desc_ns, program_ns += o.program_ns, pipe_ns += o.pipe_ns, cmds_ns += o.cmds_ns, uniform_ns += o.uniform_ns;
        twin_target_views += o.twin_target_views, twin_samples += o.twin_samples, cam_subst += o.cam_subst;
        draws_with_cam += o.draws_with_cam;
    }
};

/// The class a segment falls in: the first reason it cannot be replayed from the left eye's packets
inline Kind classify(bool dispatch, bool storage, bool query, bool hud, bool uncovered) noexcept {
    return dispatch ? K_DISPATCH : storage ? K_STORAGE : query ? K_QUERY : hud ? K_HUD : uncovered ? K_UNCOVERED : K_CLEAN;
}

struct State {
    bool on = false;
    // the segment being replayed
    bool in_seg = false;
    bool dispatch = false, storage = false, query = false, hud = false, uncovered = false;
    Bucket seg;                // (its counters)
    bool draw_cam = false;     // (the current draw got a camera substitution)
    uint64_t seg_ops = 0;
    // the totals
    std::array<Bucket, K_KINDS> total{}, window{};
    uint64_t frames = 0, window_frames = 0;
    uint64_t log_every = 120;
    bool seg_this_frame = false;
};

inline State g_state;

inline bool enabled() noexcept { return g_state.on; }

inline void seg_begin(bool dispatch, bool query, uint64_t ops) noexcept {
    State& s = g_state;
    if (!s.on) return;
    s.in_seg = true;
    s.dispatch = dispatch, s.query = query, s.storage = s.hud = s.uncovered = false;
    s.seg = {};
    s.seg.ops = ops;
    s.draw_cam = false;
}

inline void note_draw() noexcept {
    State& s = g_state;
    if (!s.in_seg) return;
    if (s.draw_cam) s.seg.draws_with_cam++;
    s.draw_cam = false;
    s.seg.draws++;
}
inline void note_skipped() noexcept { if (g_state.in_seg) g_state.seg.skipped++; }
inline void note_storage() noexcept { if (g_state.in_seg) g_state.storage = true; }
inline void note_query() noexcept { if (g_state.in_seg) g_state.query = true; }
inline void note_hud() noexcept { if (g_state.in_seg) g_state.hud = true; }
inline void note_uncovered() noexcept { if (g_state.in_seg) g_state.uncovered = true; }
inline void note_twin_target_view() noexcept { if (g_state.in_seg) g_state.seg.twin_target_views++; }
inline void note_twin_sample() noexcept { if (g_state.in_seg) g_state.seg.twin_samples++; }
inline void note_cam() noexcept {
    State& s = g_state;
    if (!s.in_seg) return;
    s.seg.cam_subst++;
    s.draw_cam = true;
}
inline void note_pass() noexcept { if (g_state.in_seg) g_state.seg.passes++; }

/// The segment ends: its times (ns) are added to its class's totals
inline void seg_end(int64_t close_ns, int64_t replay_ns, int64_t desc_ns, int64_t program_ns, int64_t pipe_ns, int64_t cmds_ns,
                    int64_t uniform_ns) noexcept {
    State& s = g_state;
    if (!s.in_seg) return;
    s.in_seg = false;
    s.seg_this_frame = true;
    if (s.draw_cam) s.seg.draws_with_cam++;   // (a camera substitution made after the last counted draw: its own draw)
    s.seg.segs = 1;
    s.seg.close_ns = close_ns, s.seg.replay_ns = replay_ns;
    s.seg.desc_ns = desc_ns, s.seg.program_ns = program_ns, s.seg.pipe_ns = pipe_ns, s.seg.cmds_ns = cmds_ns;
    s.seg.uniform_ns = uniform_ns;
    const Kind k = classify(s.dispatch, s.storage, s.query, s.hud, s.uncovered);
    s.total[k].add(s.seg);
    s.window[k].add(s.seg);
}

inline std::string bucket_line(const char* name, const Bucket& b, double frames) {
    char line[640];
    const double d = b.draws ? (double)b.draws : 1.0;
    std::snprintf(line, sizeof line,
                  "%s segs %.1f ops %.0f draws %.1f skipped %.2f passes %.1f close_ms %.3f replay_ms %.3f "
                  "[desc %.3f program %.3f pipe %.3f cmds %.3f uniform %.3f] per_draw: twin_target_views %.2f twin_samples %.2f "
                  "cam %.2f draws_with_cam %.2f",
                  name, b.segs / frames, b.ops / frames, b.draws / frames, b.skipped / frames, b.passes / frames, b.close_ns / 1e6 / frames,
                  b.replay_ns / 1e6 / frames, b.desc_ns / 1e6 / frames, b.program_ns / 1e6 / frames, b.pipe_ns / 1e6 / frames,
                  b.cmds_ns / 1e6 / frames, b.uniform_ns / 1e6 / frames, b.twin_target_views / d, b.twin_samples / d,
                  b.cam_subst / d, b.draws_with_cam / d);
    return line;
}

/// The lines of a report over `frames` frames (a frame's mean: times in ms, counts a frame)
inline std::string report(const std::array<Bucket, K_KINDS>& t, uint64_t frames, const char* label) {
    if (!frames) return {};
    Bucket all;
    for (const Bucket& b : t) all.add(b);
    std::string out;
    char head[160];
    std::snprintf(head, sizeof head, "vk: stereo replay audit %s: %llu frames\n", label, (unsigned long long)frames);
    out += head;
    out += "vk: stereo replay audit " + bucket_line("all", all, (double)frames) + "\n";
    for (int k = 0; k < K_KINDS; k++) out += std::string("vk: stereo replay audit ") + bucket_line(kKindNames[k], t[k], (double)frames) + "\n";
    return out;
}

/// A frame ends. Returns the text to log when a window is complete (empty otherwise)
inline std::string frame_end() {
    State& s = g_state;
    if (!s.on) return {};
    if (s.seg_this_frame) s.frames++, s.window_frames++;
    s.seg_this_frame = false;
    if (s.window_frames < s.log_every) return {};
    std::string out = report(s.window, s.window_frames, "window") + report(s.total, s.frames, "cumulative");
    s.window = {};
    s.window_frames = 0;
    return out;
}

}   // namespace mkwvk::replay_audit

#endif
