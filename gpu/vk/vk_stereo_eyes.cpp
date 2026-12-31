// Milestone 4a, the serial same-camera right eye: twins, the right eye's copies, saved storage writes and the comparisons
// (vk_stereo_eyes.h).
#include "vk_stereo_eyes.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <mutex>
#include <numeric>
#include <set>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "stereo_conv.h"   // (automatic convergence, the HUD's shift, mirrored cameras: milestone 5)
#include "stereo_menu.h"   // (the pause menu's 3D models in the window its panes are in: HOS_STEREO_MENU_FIT)
#include "stereo_math.h"   // (stereo_block_patch: the right eye's camera)
#include "stereo_shape.h"  // (a picture that is not 16:9: whose camera is its own, where the 16:9 frame lies in it)
#include "stereo_matcap_progs.h"
#include "stereo_vrs.h"    // (the matched shading rate)
#include "vk_present_rect.h"   // (interlaced at the window's size: the picture's rectangle there)
#include "stereo_pack.h"       // (interlaced at the window's size: the rows' arithmetic)
#include "headset_rules.h"     // (the headset's screen: how far apart the eyes may be on it)
#include "vk_headset.h"
#include "dlss_math.h"   // (camera_cut)
#include <chrono>
#include "vk_draw.h"   // (end_pass: transfers stay outside a pass)
#include "vk_dump.h"   // (write_png: the exact packed frame behind a leaf trace)
#include "vk_internal.h"
#include "settings/options.h"   // (opts; the Stereo 3D rows: stereo_eyes_row)
#include "shaders/stereo_scale_comp_spv.h"         // (an eye's picture scaled into the packed one: pack_scale)
#include "shaders/stereo_scale_rgb10_comp_spv.h"
#include "vk_gprof.h"          // (RX_VK_PASS_TIMING: stereo's own copies named)
#include "stereo_replay_audit.h"   // (RX_VK_STEREO_REPLAY_AUDIT: counters only)
#include "shaders/stereo_movie_warp_comp_spv.h"   // (the sidecar's left and right eyes split into a movie target: movie_stereo_inject)
#include "vk_builtin_spv.h"   // (BUILTIN_SPV: RX_VK_SHADER_DIR reaches the shader above)
#ifndef HOOKSHOT_ENV_H   // (env_on: the switches' one rule)
#include "longshot_env.h"
#include "stereo_bubbles.h"   // (the speech bubbles' depth: their panes grouped, their anchor's depth)
#endif
#include "vk_work.h"   // (last: the commands below go through the recorder, in order with the replay's own)

namespace mkwvk {

void movie_stereo_release();
void pack_scale_release();
thread_local bool stereo_eye_right = false;
bool stereo_eyes_live = false;
uint64_t twins_gen = 1;   // (counted up at every change of which textures are eye images: stereo_eyes_twins_gen)

namespace {

/// (Longshot 4.0 keeps depth images in layouts it tracks, vk_texture.cpp texture_transition_layout) a left image a stereo copy
/// reads or writes, put in GENERAL first: its twin's copies name GENERAL for both. A colour image is always GENERAL there
static VkImage left_general(VkCommandBuffer cmd, const Texture* t) {
    texture_transition_layout(cmd, const_cast<Texture*>(t), VK_IMAGE_LAYOUT_GENERAL);
    return t->image;
}

struct Twin {
    uint32_t id = 0;   // (the left texture's creation number: a texture freed and made again at its address is not it)
    VkImage image = VK_NULL_HANDLE;
    VmaAllocation allocation = nullptr;
    VkFormat format = VK_FORMAT_UNDEFINED;
    VkImageAspectFlags aspect = 0;
    uint32_t width = 0, height = 0, depth = 1, levels = 1, layers = 1;
    VkImageType type = VK_IMAGE_TYPE_2D;
    bool storage = false;   // (the packed picture and the interlaced halves: made for the packing's filter to write, pack_scale)
    struct View {
        VkImageViewType type;
        VkFormat format;
        VkImageAspectFlags aspect;
        uint32_t level, levels, layer, layers;
        VkComponentMapping cm;
        VkImageUsageFlags usage;
        VkImageView view;
    };
    std::vector<View> views;
    uint64_t used = 0;   // (the frame it was last asked for: one no longer used goes, continuous mode)
    uint64_t right_frame = 0;   // (the frame the right eye last wrote it: a movie frame's presented twin must be one this frame)
    uint32_t upload_gen = 0;   // (the texture's upload it was seeded after)
    bool menu = false;   // (a copy the open menu took out of the picture, once: kept while it is open, used or not)
};
Twin pack_image;   // (the packed picture the window shows, continuous mode: never the game's own picture)
const Texture* packed_from = nullptr;
bool redirect_views = false;
std::unordered_map<const Texture*, Twin> twins;
uint64_t cur_frame = 0;
// (the frame's panes in order as the left eye drew them: the right eye replays a segment after the left eye drew it
// whole, so a bubble's frame is known before its first pane is placed; the anchors, asked once a frame; and each
// anchored group's depth a while, for the frames of a bubble's closing its screen no longer projects it)
struct BubbleFrame {
    std::mutex mu;
    uint64_t frame = UINT64_MAX;
    int n = 0;
    StereoBox boxes[192];
    StereoReticleCluster aim{};   // (the last frame's aiming crosshair, from all its panes: aim_pane)
    uint64_t anchors_frame = UINT64_MAX;
    int anchors_n = 0;
    float anchors[16][3];
    struct Held { StereoBox box; float z; uint64_t frame; } held[8];
};
BubbleFrame bubbles;
constexpr uint64_t kBubbleHoldFrames = 30;   // (half a second: a bubble's close, past its anchor's last projection)
std::unordered_set<const Texture*> refused;   // (no twin can be made: said once)

uint64_t frame_on = 0, armed = 0;
const Texture* armed_root = nullptr;
uint32_t armed_root_id = 0;

struct Range {
    VkBuffer buffer;
    VkDeviceSize offset, size;
};
std::vector<Range> noted;
struct Scratch {
    VkBuffer buffer = VK_NULL_HANDLE;
    VmaAllocation allocation = nullptr;
    VkDeviceSize size = 0;
    uint64_t pooled_at = 0;   // (the frame it went back to the pool)
};
std::vector<Scratch> scratches;   // (kept until the frame's work is done)
// (the game's own anti-aliasing: its edge pass lists the edges it finds in storage, with their count and the grid of the
// weights pass that reads the list. A dispatch's right-eye storage is put back to the left eye's results right after it, so
// the right eye's weights were made over the left eye's edges: half of its own had none. The right eye's list is kept, and
// put in place for the right eye's weights run alone)
constexpr uint64_t kAaEdgesProg = 0x26fe0c70ab9fc547ull, kAaWeightsProg = 0x685adb41edc19de7ull;
constexpr VkDeviceSize kAaEdgesMax = 16ull << 20;   // (more: the program's pointer table was bound whole, dispatch_copy_guard.h)
struct AaEdges {
    std::vector<Range> ranges;       // (the edge pass's storage, kept this frame; empty: none)
    VkBuffer right = VK_NULL_HANDLE, left = VK_NULL_HANDLE;   // (scratch: the right eye's, and the left's while the right's is in place)
    uint64_t frame = 0;
} aa_edges;
// (the fog's table of tile depths as the right eye's run wrote it, kept as the left eye's results go back over it, and put in
// place for the right eye's fog alone: stereo_math.h STEREO_FOG_TABLE_PROG)
struct FogTable {
    Range range{};                    // (the table in the guest's buffer)
    VkBuffer right = VK_NULL_HANDLE, left = VK_NULL_HANDLE;   // (scratch: the right eye's bytes, null: none; the left's while the right's are in place)
    uint64_t frame = 0;
} fog_table;
uint64_t left_dispatch = 0, right_dispatch = 0;   // (the dispatch whose right-eye run is next, and the one that really ran in it)
// (scratch whose frame's work is done, kept for the next ones: a save allocated its own, 150 MB at a time, about 17 times a
// frame in Hyrule Field. Up to kPoolMax, the largest freed first past it, and none kept 300 frames unused; a buffer is taken
// for a request no smaller than a quarter of it)
std::vector<Scratch> scratch_pool;
VkDeviceSize scratch_pooled = 0;
constexpr VkDeviceSize kPoolMax = 768ull << 20;
uint64_t st_period_allocs = 0;
void drop_pooled(size_t i) {
    scratch_pooled -= scratch_pool[i].size;
    destroy_buffer(scratch_pool[i].buffer, scratch_pool[i].allocation);
    scratch_pool.erase(scratch_pool.begin() + (std::ptrdiff_t)i);
}
void prune_pool() {   // (unused for 300 frames: gone; each frame's end and each return)
    for (size_t i = 0; i < scratch_pool.size();)
        if (scratch_pool[i].pooled_at + 300 < cur_frame) drop_pooled(i);
        else i++;
}
bool take_scratch(VkDeviceSize n, Scratch& out) {
    int best = -1;
    for (int i = 0; i < (int)scratch_pool.size(); i++)
        if (scratch_pool[i].size >= n && scratch_pool[i].size / 4 <= n + (1u << 20) &&
            (best < 0 || scratch_pool[i].size < scratch_pool[best].size))
            best = i;
    if (best >= 0) {
        out = scratch_pool[best];
        scratch_pool.erase(scratch_pool.begin() + best);
        scratch_pooled -= out.size;
    } else {
        const auto make = [&] {
            return create_buffer(n, VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT, false, out.buffer,
                                 out.allocation, nullptr);
        };
        bool made = make();
        if (!made && !scratch_pool.empty()) {   // (the idle ones freed, and again: else the op would be left out)
            while (!scratch_pool.empty()) drop_pooled(scratch_pool.size() - 1);
            made = make();
        }
        if (!made) return false;
        out.size = n;
        st_period_allocs++;
    }
    out.pooled_at = 0;
    scratches.push_back(out);
    return true;
}
void give_back(Scratch s) {   // (its frame's work done)
    prune_pool();
    // (past the cap, the largest of the pool and this one freed first, this one included)
    while (scratch_pooled + s.size > kPoolMax) {
        size_t big = SIZE_MAX;
        for (size_t i = 0; i < scratch_pool.size(); i++)
            if (scratch_pool[i].size > s.size && (big == SIZE_MAX || scratch_pool[i].size > scratch_pool[big].size)) big = i;
        if (big == SIZE_MAX) {
            destroy_buffer(s.buffer, s.allocation);
            return;
        }
        drop_pooled(big);
    }
    s.pooled_at = cur_frame;
    scratch_pool.push_back(s);
    scratch_pooled += s.size;
}
// (the right eye's segment: the storage its ops write, as it was before the first of them wrote it, put back at its end)
struct SavedRange {
    Range r;
    VkBuffer in;
    VkDeviceSize at;
    uint64_t key;   // (the op whose save it was: HOS_STEREO_SAVE_DIFF)
};
// (HOS_STEREO_SAVE_DIFF=n: one frame in n, each saved range of its segments before and after the right eye's run, read back
// once the frame's work is done and compared: how many bytes the right eye changed, and where)
struct DiffJob {
    Range r;
    uint64_t key, frame;
    VkBuffer before = VK_NULL_HANDLE, after = VK_NULL_HANDLE;
    VmaAllocation before_alloc = nullptr, after_alloc = nullptr;
    void* before_map = nullptr;
    void* after_map = nullptr;
};
std::vector<DiffJob> diff_jobs;
// (interlaced at the window's size: each eye scaled into a half-height image of the window's width, then into a buffer with
// a two-row pitch, the eyes' rows alternating, and from it into the packed picture: five transfers, as Star Fox 3D 1.1.2's,
// where one copy region a screen row cost 2.5 ms of GPU at 1080p)
Twin il_half[2];
Twin pack_mid[2];   // (each half's picture between the packing's filter's two steps, pack_scale)
Scratch il_buf;
uint32_t il_w = 0, il_h = 0;
VkFormat il_format = VK_FORMAT_UNDEFINED;
// (HOS_STEREO_PACK_CHECK=<frame>: from that frame on, once, both halves and the packed picture read back and every row
// compared with the row of the eye it should hold)
struct PackCheck {
    VkBuffer half[2]{}, packed = VK_NULL_HANDLE;
    VmaAllocation half_alloc[2]{}, packed_alloc = nullptr;
    void* half_map[2]{};
    void* packed_map = nullptr;
    uint32_t w = 0, h = 0, bpp = 0, right_parity = 0;
};
std::vector<PackCheck> pack_checks;
/// (the bytes of a texel of a picture format the packing interlaces through a buffer; 0: not one of them, rows copied one by
/// one as before)
uint32_t pack_texel_bytes(VkFormat f) {
    VkFormatProperties fp{};   // (the eyes are scaled into their halves by linear blits: the device must offer them)
    vkGetPhysicalDeviceFormatProperties(dev.physical, f, &fp);
    const VkFormatFeatureFlags need = VK_FORMAT_FEATURE_BLIT_SRC_BIT | VK_FORMAT_FEATURE_BLIT_DST_BIT |
                                      VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
    if ((fp.optimalTilingFeatures & need) != need) return 0;
    switch (f) {
    case VK_FORMAT_R8G8B8A8_UNORM: case VK_FORMAT_R8G8B8A8_SRGB: case VK_FORMAT_B8G8R8A8_UNORM: case VK_FORMAT_B8G8R8A8_SRGB:
    case VK_FORMAT_A2B10G10R10_UNORM_PACK32: case VK_FORMAT_A2R10G10B10_UNORM_PACK32: case VK_FORMAT_B10G11R11_UFLOAT_PACK32:
        return 4;
    case VK_FORMAT_R16G16B16A16_SFLOAT: case VK_FORMAT_R16G16B16A16_UNORM: return 8;
    case VK_FORMAT_R32G32B32A32_SFLOAT: return 16;
    default: return 0;
    }
}
std::vector<SavedRange> seg_saved;
// (the matched shading rate: the main view's size, from the largest depth target of the projection's shape the picture's
// camera drew into, the last frame's while this frame's is found; the coarse draws counted)
uint32_t main_w = 0, main_h = 0, frame_main_w = 0, frame_main_h = 0;
// (what the packing keeps of each eye, doubled, for stereo_vrs_draw: its columns or rows are the smaller of the picture's
// and of the size the picture is shown at in the window, which the present scales it to)
uint32_t packed_w = 0, packed_h = 0;
bool vrs_device = false;
uint64_t st_vrs_draws = 0, st_period_vrs = 0;
uint64_t save_key = 0;
bool save_dispatch = false, save_camera = false;
bool overlap(const Range& a, const Range& b) {
    return a.buffer == b.buffer && a.offset < b.offset + b.size && b.offset < a.offset + a.size;
}

bool consumer_seen = false, consumer_compared = false;
bool allow_globals = false;   // (the "globals" word: right-eye global stores run, unprotected)
bool shift = false;           // (the "shift" word: the right eye's camera moved, milestone 4c)
uint64_t st_cameras = 0;
uint64_t st_fx_cameras = 0, st_period_fx = 0;   // (the effects' view blocks patched: stereo_fx_block_patch)
uint64_t st_boxes = 0, st_period_boxes = 0;   // (the light and shadow boxes' blocks moved: stereo_box_patch)
float pic_p00 = 0.0f, pic_two_near = 0.0f;    // (the picture's P00 and 2n, from its camera block's last patch)
bool writes_open = false;    // (a draw or dispatch is collecting the storage it writes)
uint64_t st_segments = 0, st_ops = 0, st_skipped = 0, st_saves = 0;
std::unordered_set<std::string> told;

struct Entry {
    char where[24];
    uint32_t id, width, height, stride, significant;
    VkFormat format;
    VkDeviceSize left, right;
};

// Diagnostic footprint in the 1280x720 scene. Copy native texels with an odd row stride to sample the leaf's dither.
constexpr uint32_t kLeafW = 384, kLeafRows = 18, kLeafStep = 11;
constexpr uint32_t kLeafH = (kLeafRows - 1) * kLeafStep + 1;
constexpr VkDeviceSize kLeafBytes = 128u << 20, kLeafPresentBytes = 16u << 20;
uint32_t leaf_x = (1280 - kLeafW) / 2, leaf_y = 421;
constexpr int kLeafEyeW = 640, kLeafEyeH = 720;
constexpr auto kLeafManualWindow = std::chrono::seconds(25);
std::chrono::steady_clock::time_point leaf_manual_until;
struct LeafTrace {
    struct Work {
        StereoLeafOp op;
        uint32_t segment, eye;
        VkDeviceSize args_at = 0, count_at = 0;
        uint32_t args_bytes = 0;
    };
    struct Image {
        uint32_t work, id, layer, level, aspect, texel_bytes;
        VkFormat format;
        VkDeviceSize at;
    };
    uint64_t frame = 0;
    uint32_t x = 0, y = 0;
    uint32_t segment = 0, omitted = 0;
    VkDeviceSize present_at = 0;
    uint32_t present_w = 0, present_h = 0;
    uint32_t present_left = 0, present_right = 0, present_top = 0, present_bottom = 0;
    int right_parity = -1;   // (side by side: each eye is already in its own half)
    std::vector<Work> work;
    std::vector<Image> images;
};

struct Readback {
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    VkBuffer buffer = VK_NULL_HANDLE;
    VmaAllocation allocation = nullptr;
    void* map = nullptr;
    VkDeviceSize bytes = 0;
    std::vector<Entry> entries;
    uint64_t pending_seq = 0;
    bool last = false;   // (the present's: twins and scratch go once it is read)
    bool marker = false;   // (continuous mode: a frame's end; what it frees goes once that frame's work is done, never waited for)
    uint64_t blind_frame = 0;   // (no timeline nor fence to tell its end by: freed 8 frames later)
    std::vector<Twin> free_twins;
    std::vector<Scratch> free_bufs;
    std::vector<DiffJob> diffs;
    std::vector<PackCheck> packs;
    // (automatic convergence: the frame's depth grid, read once its work is done; p10, p11: its projection's depth terms)
    VkBuffer conv_buf = VK_NULL_HANDLE;
    VmaAllocation conv_alloc = nullptr;
    void* conv_map = nullptr;
    VkFormat conv_format = VK_FORMAT_UNDEFINED;
    float conv_p10 = 0.0f, conv_p11 = 0.0f;
    bool conv_minus_w = false;   // (NVN's -1..1 depth mode: stereo_depth_distance)
    uint64_t conv_frame = 0;     // (the frame it was taken in: one from before a cut is not the new shot's)
    // (HOS_STEREO_HOT: a right-eye segment's eye images as block means, RGBA16F, left at Entry::left, right at Entry::right)
    bool hot = false;
    uint64_t hot_frame = 0;
    uint32_t hot_seg = 0;
    uint64_t hot_progs[32] = {};
    int hot_nprogs = 0;
    bool hot_dump = false;   // (HOS_STEREO_HOT_DUMP: entries are raw texels, written to files in hot_dir)
    // (HOS_STEREO_HOT=3: one eye's scene target before draw hot_idx of a segment (or after its last, hot_pair_final), paired
    // with the other eye's at the same draw: hot_pair_report)
    bool hot_pair = false, hot_pair_final = false;
    int hot_eye = 0;
    uint32_t hot_idx = 0;
    std::string hot_dir;
    std::shared_ptr<LeafTrace> leaf;
};
std::vector<Readback> readbacks;
Readback leaf_pending;

// ---- milestone 5: automatic convergence, the HUD's depth, mirrored cameras (stereo_conv.h) ----
constexpr int kConvGX = 24, kConvGY = 16, kConvEdge = 16, kConvSub = 24, kConvAim = 9, kConvText = STEREO_TEXT_ROWS * STEREO_TEXT_COLS,
              kConvText0 = kConvGX * kConvGY + kConvEdge + kConvSub + kConvAim, kConvTotal = kConvText0 + kConvText;
StereoConv conv_state;
float near_cap_dx = 2.0f, near_cap_target = 2.0f;   // (right-eye near-wall clearance cap in world metres: keeps right eye inside walls/props; 2: nothing near)
bool near_cap_have = false;
StereoClearance clearance;   // (the clearance's readings: held while all are near; in a talk, opened only as far as 1.5 s of them allow; a cut forgets them)
uint64_t dialogue_seen_frame = 0;   // (the last frame a dialogue box was drawn: a talk while it is up, and a second after)
bool in_talk() { return dialogue_seen_frame && cur_frame - dialogue_seen_frame <= 60; }
/// (HOS_STEREO_CLEARANCE_EASE=0: as before) In play, the scene's depth gives way gently to something passing beside the camera, and goes with
/// a camera the game pushes in on Link (stereo_conv.h StereoClearanceEase, StereoPush)
bool clearance_ease_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_CLEARANCE_EASE");
        return !(e && *e && atoi(e) == 0);
    }();
    return on;
}
void near_held_forget() { clearance.forget(); }
float sub_hud_pct = 0.0f, sub_hud_target = 0.0f;      // (depth-aware HUD/subtitle auto-float in % of width, <= hud_percent())
bool sub_hud_cut_wait = false;                        // (waiting for the first post-cut depth readback before locking a dialogue panel)
float sub_z = 0.0f;                                   // (the band's depth at the last reading, metres; 0: nothing in front)
bool sub_have = false;                                // (read since the last cut)
int sub_moving = 0;                                   // (stereo_float_step's)
StereoTextDepth text_depth{};                         // (the scene behind the subtitles: stereo_bubbles.h)
bool text_ready = false;                              // (...read since the last cut, and conv_frame the new shot's too)
uint64_t text_cuts = 0;
float aim_depth_z = 0.0f;                             // (nearest valid world depth in metres under the aiming reticle's 3x3 tap; 0: sky)
bool aim_depth_have = false;
StereoAimHold aim_held{};                             // (its last readings: stereo_bubbles.h stereo_aim_hold)
const Texture* conv_depth = nullptr;   // (this frame's main depth: the largest one a draw with the picture's camera wrote)
uint32_t conv_depth_id = 0;
float conv_p10 = 0.0f, conv_p11 = 0.0f, conv_vp[16], last_vp[16];
bool conv_have_vp = false, last_have_vp = false;
// (the calm controller's subject, stereo_conv.h: Link's depth along this frame's main view, from his position (the host's
// turf_actor_position, his feet) raised to his middle; the period's count and sum for the log)
constexpr float kSubjectRise = 0.6f;
uint64_t st_subject_frames = 0, st_subject_nopos = 0, st_subject_near = 0, st_subject_off = 0;
double st_subject_sum = 0.0, st_conv_sum = 0.0;
// (the previous frame's right-eye offset as k conv, for the previous-frame matrices the camera blocks carry: stereo_math.h
// the _prev patches. 0 before the first frame: the right eye had no offset)
float kc_prev = 0.0f;
std::chrono::steady_clock::time_point last_frame_at{};
float last_frame_s = 1.0f / 60.0f;   // (the last frame's time, seconds: a subtitle's drift)
const Texture* hud_picture = nullptr;   // (this frame's picture once the gameplay upscale wrote it: what is drawn on it after is the HUD)
uint32_t hud_picture_id = 0;
// (the picture the last gameplay upscale wrote, kept across frames; and whether this frame's mark is a late one, a frame with
// no gameplay upscale: the pause menu, stereo_eyes_hud_late_mark)
uint32_t hud_last_mark_id = 0;
bool hud_late = false;
// (no 3D camera ran in the last frame; a pane of this frame's was put in the window the eyes share: stereo_pack.h)
bool last_flat = true, hud_windowed = false;
uint64_t st_hud = 0, st_mirrors = 0, st_period_hud = 0, st_period_mirrors = 0;
struct Mirror {   // (a mirror's picture, stereo_eyes_mirror_seen: its last cameras, as what looks it up may come a frame after them)
    const Texture* t = nullptr;
    uint32_t id = 0;
    float v[3][12] = {}, p00[3] = {};
    int last = 0;
    bool known = false;
    uint64_t frame = 0;
    float row0[3] = {}, dx = 0;   // (how the right eye's was moved, as its picture is now)
};
Mirror mirrors[4];
std::vector<uint64_t> mirror_readers;
Mirror* mirror_right = nullptr;   // (the right eye's draw is into this one)
uint64_t st_mirror_views = 0;
float matcap_margin = STEREO_MATCAP_MARGIN;   // (the last such block's: stereo_eyes_matcap_margin)
uint64_t st_matcaps = 0, st_period_matcaps = 0;   // (blocks turned for a painted reflection: stereo_eyes_matcap_turn)
int32_t st_period_shift = 0;   // (the last packing's move of the right eye's picture, pixels: pair_shift_pixels)
uint64_t st_period_flat = 0;   // (the period's draws after the mark that sample nothing, left at the screen: stereo_hud_moves)
int64_t st_time[STT_COUNT];      // (the period's, ns: stereo_eyes_time)
int64_t st_right_phase[16];      // (the period's PROF_* deltas in the right eye)
int st_right_phases = 0;
uint64_t st_desc_why[2][12];   // (the period's draws by eye and reason: stereo_eyes_desc_note; 11: 4.0's ubo_delta)
uint64_t st_forced_submits = 0, st_period_saves = 0, st_period_save_bytes = 0, st_period_save_ranges = 0;
float conv_frame = StereoConv::kDefault, gain_frame = 1.0f;   // (fixed for a frame: a change mid-frame gives passes different cameras)
float k_frame = -1.0f;   // (the separation, fixed for a frame as those: eye_k_base; -1 before the first frame's end)
int lens_frame = -1;     // (the Full view row, fixed for a frame too: lens_on; -1 before the first frame's end)

bool conv_auto() {
    static const char* const c_env = getenv("HOS_STEREO_CONV");
    if (c_env && *c_env) return !strcmp(c_env, "auto");
    return settings_now().stereo_conv <= 0;   // (the Convergence row: 0 is Auto)
}
// (Auto convergence trim, % of Auto's distance: 50 to 200, 100 none; HOS_STEREO_CONV_TRIM over it)
float conv_trim() {
    static const char* const t_env = getenv("HOS_STEREO_CONV_TRIM");
    const int pct = t_env && *t_env ? atoi(t_env) : settings_now().stereo_conv_trim;
    return pct > 0 ? std::clamp((float)pct, 50.0f, 200.0f) / 100.0f : 1.0f;
}
// (Stereo 3D in the VR Headset: the screen's width, metres, and how far apart the eyes' pictures of the infinitely far may be on it, of
// the width: headset_rules.h depth_limit)
float headset_width() {
    const LsSettings& now = settings_now();
    return headset_rules::screen_width(now.stereo_headset_size, headset_rules::screen_metres(now.stereo_headset_distance));
}
float headset_limit() { return headset_rules::depth_limit(headset::eyes_apart(), headset_width()); }
// (Wide cutscene shots, 0 to 100 %: how much of the way out a cutscene's wide shot takes the screen, StereoConv::shot_plane; 100
// all of it, as releases up to 99. HOS_STEREO_CONV_WIDE over it)
float conv_wide() {
    static const char* const w_env = getenv("HOS_STEREO_CONV_WIDE");
    const int pct = w_env && *w_env ? atoi(w_env) : settings_now().stereo_wide_shots;
    return std::clamp((float)pct, 0.0f, 100.0f) / 100.0f;
}
float hud_percent() {
    static const char* const h_env = getenv("HOS_STEREO_HUD");
    const float pct = h_env && *h_env ? (float)atof(h_env) : (float)settings_now().stereo_hud / 10.0f;
    return stereo_eyes_mode() == 9 ? std::min(pct, headset_limit() * 100.0f) : pct;   // (behind the screen: no farther than the world)
}
// (the Dialogue box float row: how far, % of the width, the dialogue box, title cards and bottom band may come in front of
// the HUD's depth when the scene in the band pops out (sub_hud_pct); 0 to 4.5, and 4.5, the row's most, no limit beyond the
// float's own -4.5 % stop. masterotaku, 2026-12-13: the dialogue boxes came out too near. HOS_STEREO_TEXT_FLOAT over it)
float text_float_floor() {
    static const char* const t_env = getenv("HOS_STEREO_TEXT_FLOAT");
    const float lim = t_env && *t_env ? (float)atof(t_env) : (float)settings_now().stereo_text_float / 10.0f;
    return stereo_text_floor(hud_percent(), lim);
}
// (a subtitle's own: 8.5 % of the width out of the screen, HOS_STEREO_TEXT_REACH over it; the row's limit too, below its most.
// The Deku Tree's leaves stand 8 % out with the lines on them: at 4.5 the text stays behind them; 2026-12-20)
float line_float_floor() {
    static const char* const r_env = getenv("HOS_STEREO_TEXT_REACH");
    static const char* const t_env = getenv("HOS_STEREO_TEXT_FLOAT");
    return stereo_line_floor(hud_percent(), t_env && *t_env ? (float)atof(t_env) : (float)settings_now().stereo_text_float / 10.0f,
                             r_env && *r_env ? (float)atof(r_env) : 8.5f);
}
// (a dialogue box's: as a subtitle's, but 15 % (HOS_STEREO_BOX_REACH over it). The scene holds still while a box is read, so the
// box clears what comes out under it: Link close to the camera at his house came out 8.7 to more than 13 %, in front of a box
// held at 8.5 (the user's capture, 2026-12-21: "the dialog box moving freely but smoothly"). It moves as a subtitle does: a
// glide, never back)
float panel_float_floor() {
    static const char* const r_env = getenv("HOS_STEREO_BOX_REACH");
    static const char* const t_env = getenv("HOS_STEREO_TEXT_FLOAT");
    return stereo_line_floor(hud_percent(), t_env && *t_env ? (float)atof(t_env) : (float)settings_now().stereo_text_float / 10.0f,
                             r_env && *r_env ? (float)atof(r_env) : 15.0f);
}
// (HOS_STEREO_CAMERA=projection: the first version's right eye, the pair's terms all in P and nothing moved at the packing;
// kept to compare. Unset: the eye moved in the view, the turn at the packing: stereo_math.h stereo_block_patch)
bool camera_in_projection() {
    static const bool p = [] {
        const char* e = getenv("HOS_STEREO_CAMERA");
        return e && !strcmp(e, "projection");
    }();
    return p;
}

// Each eye's half of the separation this frame, as the harness's: % of the picture's width at infinity, times the automatic
// convergence's gain (0 right after a cut: stereo_conv.h). The variable over the menu's row
float eye_k_setting() {   // (the Separation row's now, of the width at infinity, without a cut's gain)
    static const char* const s_env = getenv("HOS_STEREO_STRENGTH");
    const float pct = s_env && *s_env ? (float)atof(s_env) : (float)settings_now().stereo_strength / 10.0f;
    const float k = pct > 0.0f ? pct / 100.0f : 0.0f;
    if (stereo_eyes_mode() != 9) return k;
    // (on the headset's screen, metres wide: never more than the player's eyes are apart, or they would turn outwards)
    const float held = headset_rules::depth_held(k, headset_limit());
    static float told = -1.0f;
    if (std::fabs(held - told) > 1e-5f)
        told = held, logf("vk: stereo: the headset's screen %.2f m wide, the eyes %.1f mm apart: the separation %.2f %% of the row's %.2f %%",
                          headset_width(), headset::eyes_apart() * 1000.0f, held * 100.0f, k * 100.0f);
    return held;
}
// The separation this frame: the row's as the last frame ended (stereo_eyes_frame_end, after that frame's packing), as
// conv_frame and gain_frame. Read live, a change landing mid-frame (the settings are swapped in from the game's side, the
// stereo hotkeys' F3 and F4 a step at a time) gave that frame's right-eye passes two cameras: a depth pass with one, its
// EQUAL colour pass with the other, the HDR sky through the holes, a flash of the right eye at each step (2026-12-09)
float eye_k_base() { return k_frame >= 0.0f ? k_frame : eye_k_setting(); }
float eye_k() { return eye_k_base() * gain_frame; }

// The right eye's picture's move right at the packing, in pixels of a picture w wide (stereo_pair_shift: k of its width)
int pair_shift_pixels(uint32_t w) {
    if (!stereo_eyes_shifting() || camera_in_projection()) return 0;
    return (int)std::lround((double)stereo_pair_shift(eye_k()) / 2.0 * (double)w);
}

// The 16:9 frame's share of the picture (stereo_shape.h)
static StereoShape picture_shape() { return stereo_shape(stereo_eyes_wide()); }
// The Full view row: the game's main camera opened by what the crop cuts off (stereo_eyes_lens_ppm). HOS_STEREO_LENS over it
bool lens_setting() {
    static const char* const e = getenv("HOS_STEREO_LENS");
    return e && *e ? strcmp(e, "0") != 0 : settings_now().stereo_full_view != 0;
}
bool lens_on() { return lens_frame >= 0 ? lens_frame != 0 : lens_setting(); }
// The columns the packing's window leaves out of each eye's picture, w wide: the pair's move, and with the cameras opened the
// move without a cut's gain: the cameras are opened a frame or two ahead of the picture, so the window must not follow the
// gain down and up, or the view would jump at every cut
int window_shift_pixels(uint32_t w) {
    if (!lens_on() || !stereo_eyes_shifting() || camera_in_projection()) return pair_shift_pixels(w);
    return (int)std::lround((double)stereo_pair_shift(eye_k_base()) / 2.0 * (double)w);
}
// The right eye's window begins this many columns in: what the pair is not yet moved by (0 but in a cut's ramp)
int window_start_pixels(uint32_t w) { return std::max(0, window_shift_pixels(w) - pair_shift_pixels(w)); }

// (HOS_STEREO_RETICLE_AIM=0: the aiming crosshair in the middle of each eye's window, right of the point aimed at, as before)
static bool reticle_aim_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_RETICLE_AIM");
        return !(e && *e && !strcmp(e, "0"));
    }();
    return on;
}

// (HOS_STEREO_RETICLE_HOLD=0: the crosshair at each reading's own depth, an arrow's as it passes too, as before)
static bool reticle_hold_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_RETICLE_HOLD");
        return !(e && *e && !strcmp(e, "0"));
    }();
    return on;
}

// (HOS_STEREO_MENU_FIT=0: the pause menu's 3D models and the picture behind them as before: stereo_menu.h)
static bool menu_fit_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_MENU_FIT");
        return !(e && *e && !strcmp(e, "0"));
    }();
    return on;
}

static StereoMenuBackdrop menu_backdrop;   // (the picture behind an open menu: stereo_menu.h)
// A copy out of the picture that is a menu's: the one its blurred picture is made from, which opens it, or one taken while it is open
static bool menu_copy_of_picture(const Texture& src, const Texture& dst, const VkImageBlit& bl) {
    if (!menu_fit_on() || !hud_picture || src.id != hud_picture_id) return false;
    if (stereo_menu_capture((uint32_t)std::abs(bl.srcOffsets[1].x - bl.srcOffsets[0].x), (uint32_t)std::abs(bl.srcOffsets[1].y - bl.srcOffsets[0].y),
                            dst.width, dst.height, src.width, src.height))
        menu_backdrop.frame = cur_frame;
    return hud_late || stereo_menu_opened(menu_backdrop, cur_frame);
}

// (HOS_STEREO_TEXT_HOLD=0: a subtitle follows the bottom band's float every frame, as before)
static bool text_hold_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_TEXT_HOLD");
        return !(e && *e && !strcmp(e, "0"));
    }();
    return on;
}

uint64_t conv_cut_frame = 0;   // (the last cut's frame)
// What text floats at to clear a scene at z metres (0: nothing there), % of the width
static float text_clear_pct(float z) {
    const float base_hud = hud_percent();
    const float k = stereo_packed_k(eye_k_base(), !camera_in_projection());   // (as the packed picture shows it)
    if (!(z > 0.0f) || !(z < conv_frame) || !(k > 0.0f)) return base_hud;
    const float geom_pct = 100.0f * k * (1.0f - conv_frame / z);
    return std::clamp(geom_pct - 0.35f, std::min(text_float_floor(), base_hud), base_hud);
}
// What a subtitle in box b floats at to clear the scene it covers, in both eyes (stereo_bubbles.h)
static float text_live_pct(const StereoBox& b) {
    const float k = camera_in_projection() ? 0.0f : std::clamp(eye_k_base(), 0.0f, 0.5f);
    return stereo_text_clear(&text_depth, b, k, stereo_packed_k(eye_k_base(), !camera_in_projection()), conv_frame, hud_percent(), line_float_floor());
}
// What a dialogue box in b (its panel, name tab and choices) floats at to clear the scene it covers: a subtitle's, one stray sample
static float text_panel_pct(const StereoBox& b) {
    const float k = camera_in_projection() ? 0.0f : std::clamp(eye_k_base(), 0.0f, 0.5f);
    return stereo_panel_clear(&text_depth, b, k, stereo_packed_k(eye_k_base(), !camera_in_projection()), conv_frame, hud_percent(), panel_float_floor());
}
// The bottom band's float, at the frame's end. Not in conv_read: conv_frame is still the last frame's there, and after a cut the
// last shot's, so the first depth of a new shot was reckoned from the old one's plane (and a panel held it)
static void sub_float() {
    text_ready = text_depth.n > 0;
    if (sub_have) sub_hud_target = text_clear_pct(sub_z);
    if (sub_have && sub_hud_cut_wait) {
        sub_hud_cut_wait = false, sub_moving = 0;
        sub_hud_pct = sub_hud_target;
    } else if (text_hold_on()) {
        sub_hud_pct = stereo_float_step(sub_hud_pct, sub_hud_target, &sub_moving);
    } else {
        const float diff = sub_hud_target - sub_hud_pct;
        sub_hud_pct += diff < 0.0f ? 0.35f * diff : 0.06f * diff;
    }
}
void conv_read(Readback& r) {
    if (r.conv_frame < conv_cut_frame) return;   // (the shot before the cut, read late)
    if (!invalidate_mapped_checked(r.conv_alloc, 4u * kConvTotal)) {
        logf("vk: stereo: the convergence's depth grid could not be read (invalidation failed)");
        return;
    }
    float dist[kConvTotal];
    const auto* m = static_cast<const uint8_t*>(r.conv_map);
    for (int i = 0; i < kConvTotal; i++) {
        float d = 0.0f;
        if (r.conv_format == VK_FORMAT_D16_UNORM || r.conv_format == VK_FORMAT_D16_UNORM_S8_UINT) {
            uint16_t u;
            memcpy(&u, m + 4 * i, 2);
            d = (float)u / 65535.0f;
        } else if (r.conv_format == VK_FORMAT_X8_D24_UNORM_PACK32 || r.conv_format == VK_FORMAT_D24_UNORM_S8_UINT) {
            uint32_t u;
            memcpy(&u, m + 4 * i, 4);
            d = (float)(u & 0xFFFFFFu) / 16777215.0f;
        } else {
            memcpy(&d, m + 4 * i, 4);
        }
        dist[i] = stereo_depth_distance(d, r.conv_p10, r.conv_p11, r.conv_minus_w);
    }
    // (the middle 75% x 75% sub-grid to StereoConv: covers the rule-of-thirds cutscene framing while skipping extreme edges)
    float center_dist[kConvGX * kConvGY], center_x[kConvGX * kConvGY];   // (and where across the picture: conv_sample's)
    int cn = 0;
    for (int j = 0; j < kConvGY; j++)
        for (int i = 0; i < kConvGX; i++)
            if (i >= 3 && i < 21 && j >= 2 && j < 14)
                center_x[cn] = 0.05f + 0.90f * ((float)i + 0.5f) / (float)kConvGX, center_dist[cn++] = dist[j * kConvGX + i];
    const float near_plane = stereo_near_distance(r.conv_p10, r.conv_p11, r.conv_minus_w);
    if (conv_auto()) conv_state.see_lone(dist, kConvGX * kConvGY);   // (the edges too: someone small as a shot opens)
    if (conv_auto()) conv_state.measure(center_dist, cn, near_plane), conv_state.see_close(center_dist, center_x, cn);
    {   // (HOS_STEREO_CONV_TRACE=1: the whole grid read back, in cm (0: no distance), for the 120 frames after a cut; 2: always)
        static const int trace = [] { const char* e = getenv("HOS_STEREO_CONV_TRACE"); return e ? atoi(e) : 0; }();
        if (trace > 1 || (trace && conv_cut_frame && r.conv_frame < conv_cut_frame + 120)) {
            for (int j0 = 0; j0 < kConvGY; j0 += 4) {   // (four rows a line: a log line holds 1024 characters)
                std::string s;
                char one[16];
                for (int i = j0 * kConvGX; i < (j0 + 4) * kConvGX; i++)
                    snprintf(one, sizeof one, "%s%d", s.empty() ? "" : ",", (int)std::lround(100.0f * dist[i])), s += one;
                logf("vk: stereo: conv grid frame %llu (cut %llu, read at %llu) row %d: %s", (unsigned long long)r.conv_frame,
                     (unsigned long long)conv_cut_frame, (unsigned long long)cur_frame, j0, s.c_str());
            }
        }
    }
    // (near-wall clearance: the right camera sits dx to the left one's right, so only what is near on the right can put it
    // inside a wall: the 10th percentile of the grid's right half and the right-edge strip caps dx (a quarter of it): a
    // surface, not a fairy or a post (Saria's cutscene: Navi by the camera pulled the plane in at the 2nd). Held for
    // kNearHeld readings (the largest of them): something passing the camera, or a fade's frames, do not pull the screen
    // plane in; a wall beside it stays. Before 2026-12-07 the whole grid's 2nd percentile, at once)
    std::vector<float> valid;
    valid.reserve(kConvGX * kConvGY / 2 + kConvEdge);
    for (int j = 0; j < kConvGY; j++)
        for (int i = kConvGX / 2; i < kConvGX; i++) {
            const float v = dist[j * kConvGX + i];
            if (v > 0.0f && std::isfinite(v)) valid.push_back(v);
        }
    for (int i = kConvGX * kConvGY; i < kConvGX * kConvGY + kConvEdge; i++)
        if (dist[i] > 0.0f && std::isfinite(dist[i])) valid.push_back(dist[i]);
    if (valid.size() >= 4) {
        std::sort(valid.begin(), valid.end());
        static const bool held_ready = (near_held_forget(), true);   // (nothing near before the first readings)
        (void)held_ready;
        const float z_near = clearance.note(valid[std::min(valid.size() - 1, (size_t)(0.10f * (float)valid.size()))], in_talk());
        const float np = near_plane > 0.01f ? near_plane : 0.10f;
        near_cap_target = std::clamp(z_near * 0.25f, std::max(0.06f, np * 0.8f), 2.0f);
        near_cap_have = true;
    }
    // (subtitle / lower-band depth clearance: if geometry in the bottom subtitle band pops out in front of convergence,
    // float HUD/subtitles gently in front of it so text never collides with foreground geometry)
    {
        std::vector<float> sub_d;
        sub_d.reserve(kConvSub);
        const int sub0 = kConvGX * kConvGY + kConvEdge;
        for (int i = 0; i < kConvSub; i++)
            if (dist[sub0 + i] > 0.0f && std::isfinite(dist[sub0 + i])) sub_d.push_back(dist[sub0 + i]);
        sub_z = 0.0f, sub_have = true;   // (made a float at the frame's end, with the plane the next frame is drawn with: sub_float)
        if (sub_d.size() >= 2) {
            std::sort(sub_d.begin(), sub_d.end());
            const float share = text_hold_on() ? 0.20f : 0.05f;
            sub_z = sub_d[std::min(sub_d.size() - 1, (size_t)(share * (float)sub_d.size()))];
        }
        for (int i = 0; i < kConvText; i++)
            if (!std::isfinite(dist[kConvText0 + i])) dist[kConvText0 + i] = 0.0f;
        text_depth.su = picture_shape().su;
        stereo_text_note(&text_depth, dist + kConvText0);
    }
    // (aiming reticle depth: nearest valid distance among the 3x3 tap right under the crosshair dot; 0 = sky / infinity)
    {
        const int aim0 = kConvGX * kConvGY + kConvEdge + kConvSub;
        const float z_min = near_plane > 0.01f ? near_plane : 0.05f;
        float z_aim = 0.0f;
        for (int i = 0; i < kConvAim; i++) {
            const float d = dist[aim0 + i];
            if (d > z_min && std::isfinite(d) && (z_aim == 0.0f || d < z_aim)) z_aim = d;
        }
        const float z_held = stereo_aim_hold(&aim_held, z_aim);   // (not an arrow's, passing)
        aim_depth_z = reticle_hold_on() ? z_held : z_aim;
        aim_depth_have = true;
    }
    static int told;
    if (conv_auto() && (told < 3 || (conv_state.measurements % 600) == 0)) {
        told++;
        int n = 0;
        for (int i = 0; i < kConvGX * kConvGY; i++) n += dist[i] > 0.0f;
        float lo = 1e30f, hi = 0.0f, rlo = 1e30f, rhi = -1e30f;
        for (int i = 0; i < kConvGX * kConvGY; i++)
            if (dist[i] > 0.0f) lo = std::min(lo, dist[i]), hi = std::max(hi, dist[i]);
        for (int i = 0; i < kConvGX * kConvGY; i++) {
            float d;
            memcpy(&d, m + 4 * i, 4);
            rlo = std::min(rlo, d), rhi = std::max(rhi, d);
        }
        logf("vk: stereo: the grid's raw depth %g to %g", rlo, rhi);
        logf("vk: stereo: convergence measured: %d of %d samples (%.2f to %.2f m), the 10th percentile %.2f m, the centre %.2f "
             "m (near %.3f m, depth terms %g %g%s); the convergence %.2f m", n, kConvGX * kConvGY, n ? lo : 0.0f, hi,
             conv_state.last_measure, dist[(kConvGY / 2) * kConvGX + kConvGX / 2],
             near_plane, r.conv_p10, r.conv_p11, r.conv_minus_w ? ", -1..1" : ", 0..1", conv_state.conv);
    }
}
// (the frame's grid: a copy of 1x1 regions of the main depth into a host buffer when the gameplay upscale has read it, before
// the HUD: the world's depth is whole there. At the frame's end the game has cleared it (0 of 384 samples in Hyrule Field).
// Kept here until the frame's end hands it to that frame's marker, read once its work is done)
Readback grid_pending;
void conv_sample(VkCommandBuffer cmd) {
    const StereoShape shape = picture_shape();
    const Texture* t = conv_depth;
    conv_depth = nullptr;
    if (grid_pending.conv_buf || !t || t->id != conv_depth_id || !t->image || !(t->usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT) ||
        !(t->aspect & VK_IMAGE_ASPECT_DEPTH_BIT) || t->samples != VK_SAMPLE_COUNT_1_BIT)
        return;
    Readback& r = grid_pending;
    // (cached memory: conv_read reads it a sample at a time, and the sequential-write kind is uncached)
    if (!create_buffer_cached(4u * kConvTotal, VK_BUFFER_USAGE_TRANSFER_DST_BIT, r.conv_buf, r.conv_alloc, &r.conv_map) ||
        !r.conv_map) {
        r.conv_buf = VK_NULL_HANDLE;
        return;
    }
    VkBufferImageCopy regions[kConvTotal];
    for (int j = 0; j < kConvGY; j++)
        for (int i = 0; i < kConvGX; i++) {
            // (cover 5%..95% of the screen: the near-wall clearance reads its right side; center [6..17]x[3..12] feeds StereoConv)
            const float fx = stereo_shape_out(shape.su, 0.05f + 0.90f * ((float)i + 0.5f) / (float)kConvGX);
            const float fy = stereo_shape_out(shape.sv, 0.05f + 0.90f * ((float)j + 0.5f) / (float)kConvGY);
            const uint32_t x = std::min<uint32_t>(t->width ? t->width - 1 : 0, (uint32_t)((float)t->width * fx));
            const uint32_t y = std::min<uint32_t>(t->height ? t->height - 1 : 0, (uint32_t)((float)t->height * fy));
            VkBufferImageCopy& c = regions[j * kConvGX + i];
            c = VkBufferImageCopy{};
            c.bufferOffset = 4u * (uint32_t)(j * kConvGX + i);
            c.imageSubresource = {VK_IMAGE_ASPECT_DEPTH_BIT, 0, 0, 1};
            c.imageOffset = {(int32_t)x, (int32_t)y, 0}, c.imageExtent = {1, 1, 1};
        }
    // (right-edge clearance strip: 4 x 4 samples across x in [0.76..0.97], y in [0.20..0.92])
    static constexpr float ex[4] = {0.76f, 0.83f, 0.90f, 0.97f}, ey[4] = {0.20f, 0.45f, 0.70f, 0.92f};
    for (int j = 0; j < 4; j++)
        for (int i = 0; i < 4; i++) {
            const uint32_t idx = (uint32_t)(kConvGX * kConvGY + j * 4 + i);
            const uint32_t x = std::min<uint32_t>(t->width ? t->width - 1 : 0, (uint32_t)((float)t->width * ex[i]));
            const uint32_t y = std::min<uint32_t>(t->height ? t->height - 1 : 0, (uint32_t)((float)t->height * ey[j]));
            VkBufferImageCopy& c = regions[idx];
            c = VkBufferImageCopy{};
            c.bufferOffset = 4u * idx;
            c.imageSubresource = {VK_IMAGE_ASPECT_DEPTH_BIT, 0, 0, 1};
            c.imageOffset = {(int32_t)x, (int32_t)y, 0}, c.imageExtent = {1, 1, 1};
        }
    // (subtitle / dialogue panel band: 8 x 3 samples across x in [0.20..0.80], y in [0.74, 0.83, 0.92])
    static constexpr float sy_sub[3] = {0.74f, 0.83f, 0.92f};
    for (int j = 0; j < 3; j++)
        for (int i = 0; i < 8; i++) {
            const uint32_t idx = (uint32_t)(kConvGX * kConvGY + kConvEdge + j * 8 + i);
            const float fx = stereo_shape_out(shape.su, 0.20f + 0.60f * ((float)i + 0.5f) / 8.0f);
            const uint32_t x = std::min<uint32_t>(t->width ? t->width - 1 : 0, (uint32_t)((float)t->width * fx));
            const uint32_t y = std::min<uint32_t>(t->height ? t->height - 1 : 0, (uint32_t)((float)t->height * sy_sub[j]));
            VkBufferImageCopy& c = regions[idx];
            c = VkBufferImageCopy{};
            c.bufferOffset = 4u * idx;
            c.imageSubresource = {VK_IMAGE_ASPECT_DEPTH_BIT, 0, 0, 1};
            c.imageOffset = {(int32_t)x, (int32_t)y, 0}, c.imageExtent = {1, 1, 1};
        }
    // (aiming reticle 3x3 centre tap: the point the game aims at, the middle of its own picture, the left eye's, where the
    // crosshair is drawn: stereo_eyes_hud_xform. With HOS_STEREO_RETICLE_AIM=0 the middle of the packed one, [shift..W])
    {
        const int32_t aim_shift = t->width ? std::clamp(window_shift_pixels(t->width), 0, (int32_t)t->width - 1) : 0;
        const float u_aim = reticle_aim_on() || !t->width ? 0.5f : ((float)aim_shift + 0.5f * (float)(t->width - (uint32_t)aim_shift)) / (float)t->width;
        static constexpr float dx_aim[3] = {-0.004f, 0.0f, 0.004f};
        static constexpr float dy_aim[3] = {-0.007f, 0.0f, 0.007f};
        for (int j = 0; j < 3; j++)
            for (int i = 0; i < 3; i++) {
                const uint32_t idx = (uint32_t)(kConvGX * kConvGY + kConvEdge + kConvSub + j * 3 + i);
                const float fx = std::clamp(u_aim + dx_aim[i], 0.0f, 1.0f);
                const float fy = std::clamp(0.5f + dy_aim[j], 0.0f, 1.0f);
                const uint32_t x = std::min<uint32_t>(t->width ? t->width - 1 : 0, (uint32_t)((float)t->width * fx));
                const uint32_t y = std::min<uint32_t>(t->height ? t->height - 1 : 0, (uint32_t)((float)t->height * fy));
                VkBufferImageCopy& c = regions[idx];
                c = VkBufferImageCopy{};
                c.bufferOffset = 4u * idx;
                c.imageSubresource = {VK_IMAGE_ASPECT_DEPTH_BIT, 0, 0, 1};
                c.imageOffset = {(int32_t)x, (int32_t)y, 0}, c.imageExtent = {1, 1, 1};
            }
    }
    // (the scene behind the subtitles: stereo_bubbles.h stereo_text_clear)
    for (int j = 0; j < STEREO_TEXT_ROWS; j++)
        for (int i = 0; i < STEREO_TEXT_COLS; i++) {
            const uint32_t idx = (uint32_t)(kConvText0 + j * STEREO_TEXT_COLS + i);
            const uint32_t x = std::min<uint32_t>(t->width ? t->width - 1 : 0, (uint32_t)((float)t->width * stereo_shape_out(shape.su, stereo_text_u(i))));
            const uint32_t y = std::min<uint32_t>(t->height ? t->height - 1 : 0, (uint32_t)((float)t->height * stereo_text_v(j)));
            VkBufferImageCopy& c = regions[idx];
            c = VkBufferImageCopy{};
            c.bufferOffset = 4u * idx;
            c.imageSubresource = {VK_IMAGE_ASPECT_DEPTH_BIT, 0, 0, 1};
            c.imageOffset = {(int32_t)x, (int32_t)y, 0}, c.imageExtent = {1, 1, 1};
        }
    static int told_depth;
    if (told_depth++ < 3)
        logf("vk: stereo: the convergence's depth #%u %ux%u format %d", t->id, t->width, t->height, (int)t->format);
    end_pass(cmd);
    GprofSpan span(cmd, "stereo convergence depth grid");
    full_barrier(cmd, "barrier (before the convergence's depth grid)");
    vkCmdCopyImageToBuffer(cmd, left_general(cmd, t), VK_IMAGE_LAYOUT_GENERAL, r.conv_buf, kConvTotal, regions);
    full_barrier(cmd, "barrier (after the convergence's depth grid)");
    r.conv_format = t->format, r.conv_p10 = conv_p10, r.conv_p11 = conv_p11;
    r.conv_minus_w = host && host->depth_minus_w && host->depth_minus_w() != 0;
    r.conv_frame = cur_frame;
}


void destroy_twin(Twin& w) {
    for (const auto& v : w.views) vkDestroyImageView(dev.device, v.view, nullptr);
    destroy_image(w.image, w.allocation);
}

void release_twins() {
    for (auto& [t, w] : twins) destroy_twin(w);
    twins.clear(), twins_gen++;
    if (pack_image.image) destroy_twin(pack_image), pack_image = Twin{};
    for (Twin& h : il_half)
        if (h.image) destroy_twin(h), h = Twin{};
    for (Twin& m : pack_mid)
        if (m.image) destroy_twin(m), m = Twin{};
    if (il_buf.buffer) destroy_buffer(il_buf.buffer, il_buf.allocation), il_buf = Scratch{};
    il_w = il_h = 0;
    ::mkwvk::movie_stereo_release();
    ::mkwvk::pack_scale_release();
    for (const Scratch& s : scratches) destroy_buffer(s.buffer, s.allocation);
    scratches.clear();
    aa_edges = AaEdges{};
    fog_table = FogTable{};
    for (const Scratch& s : scratch_pool) destroy_buffer(s.buffer, s.allocation);
    scratch_pool.clear(), scratch_pooled = 0;
    refused.clear();
}

// The map's answer: the texture's twin, while it is still the texture the twin was made for (its id)
__declspec(noinline) Twin* twin_of_map(const Texture* t) {
    const auto it = twins.find(t);
    if (it == twins.end() || it->second.id != t->id) return nullptr;
    it->second.used = cur_frame;
    return &it->second;
}
// RX_VK_STEREO_TWIN_CACHE (1): twin_of's answers kept in a small direct-mapped table in front of the map, by the texture,
// its id and twins_gen (counted up at every change to the map, so a kept answer, a twin or none, is the map's until then;
// a map node's address holds while it is in the map). 0.38 ms a frame of twin_of in Market_Child (2026-12-05), most of it
// the map's hash. Each thread its own table (the replay's, today). 0: the map at every call, as before; 2: both, compared
// at every call, the differences logged. Read once
int twin_cache_mode() {
    static const int v = [] {
        const char* e = getenv("RX_VK_STEREO_TWIN_CACHE");
        const int m = e && *e ? atoi(e) : 1;
        const int mode = m >= 0 && m <= 2 ? m : 1;
        if (mode != 1)
            logf("vk: stereo: the eye images looked up %s (RX_VK_STEREO_TWIN_CACHE=%d)",
                 mode ? "in the table and the map, compared" : "in the map at every call, as before", mode);
        return mode;
    }();
    return v;
}
struct TwinCacheEntry {   // (all zero: empty, as twins_gen starts at 1)
    const Texture* t;
    uint32_t id;
    uint64_t gen;
    Twin* w;
};
struct TwinCacheStats {
    uint64_t hits, misses, compared, differed, frame;
};
constexpr unsigned kTwinCache = 256;
thread_local TwinCacheEntry twin_cache[kTwinCache];
thread_local TwinCacheStats twin_cache_stats;
inline unsigned twin_cache_slot(const Texture* t) {
    return (unsigned)(((uintptr_t)t >> 4) * 0x9E3779B97F4A7C15ull >> 56) & (kTwinCache - 1);
}
// (every 600 frames, when the table is used: evidence it ran, and the comparison's result)
__declspec(noinline) void twin_cache_report() {
    if (!twin_cache_stats.frame) {   // (the first period starts at the first look)
        twin_cache_stats = TwinCacheStats{};
        twin_cache_stats.frame = cur_frame ? cur_frame : 1;
        return;
    }
    const double frames = (double)(cur_frame - twin_cache_stats.frame);
    logf("vk: stereo: eye image lookups %.1f a frame from the table, %.1f from the map; %.1f a frame compared, %llu differed "
         "(RX_VK_STEREO_TWIN_CACHE=%d)", twin_cache_stats.hits / frames, twin_cache_stats.misses / frames,
         twin_cache_stats.compared / frames, (unsigned long long)twin_cache_stats.differed, twin_cache_mode());
    twin_cache_stats = TwinCacheStats{};
    twin_cache_stats.frame = cur_frame;
}
__declspec(noinline) Twin* twin_of_compared(const Texture* t, TwinCacheEntry& e) {
    const bool kept = e.t == t && e.id == t->id && e.gen == twins_gen;
    Twin* const from_table = kept ? e.w : nullptr;
    Twin* const w = twin_of_map(t);
    twin_cache_stats.compared++;
    if (kept && from_table != w && twin_cache_stats.differed++ < 8)
        logf("vk: stereo: the eye image table's answer for texture #%u differs from the map's: %p / %p", t->id, (void*)from_table, (void*)w);
    e = {t, t->id, twins_gen, w};
    if (cur_frame >= twin_cache_stats.frame + 600 || !twin_cache_stats.frame) twin_cache_report();
    return w;
}

Twin* twin_of(const Texture* t) {
    if (!t) return nullptr;
    const int mode = twin_cache_mode();
    if (mode == 0) return twin_of_map(t);
    TwinCacheEntry& e = twin_cache[twin_cache_slot(t)];
    if (mode == 2) return twin_of_compared(t, e);
    if (cur_frame >= twin_cache_stats.frame + 600 || !twin_cache_stats.frame) twin_cache_report();
    if (e.t == t && e.id == t->id && e.gen == twins_gen) {
        twin_cache_stats.hits++;
        if (e.w) e.w->used = cur_frame;
        return e.w;
    }
    Twin* const w = twin_of_map(t);
    e = {t, t->id, twins_gen, w};
    twin_cache_stats.misses++;
    return w;
}

// The bytes of a texel as copied to a buffer, and those that carry it (D24's high byte is not)
bool texel(VkFormat f, VkImageAspectFlags aspect, uint32_t& stride, uint32_t& significant) {
    if (aspect & (VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT)) {
        switch (f) {
        case VK_FORMAT_D16_UNORM: stride = significant = 2; return true;
        case VK_FORMAT_X8_D24_UNORM_PACK32: case VK_FORMAT_D24_UNORM_S8_UINT: stride = 4, significant = 3; return true;
        case VK_FORMAT_D32_SFLOAT: case VK_FORMAT_D32_SFLOAT_S8_UINT: stride = significant = 4; return true;
        default: return false;
        }
    }
    switch (f) {
    case VK_FORMAT_R8_UNORM: case VK_FORMAT_R8_UINT: stride = 1; break;
    case VK_FORMAT_R8G8_UNORM: case VK_FORMAT_R16_SFLOAT: case VK_FORMAT_R16_UNORM: case VK_FORMAT_R16_UINT: stride = 2; break;
    case VK_FORMAT_R8G8B8A8_UNORM: case VK_FORMAT_R8G8B8A8_SRGB: case VK_FORMAT_R8G8B8A8_UINT: case VK_FORMAT_R8G8B8A8_SNORM:
    case VK_FORMAT_B8G8R8A8_UNORM: case VK_FORMAT_B8G8R8A8_SRGB: case VK_FORMAT_R16G16_SFLOAT: case VK_FORMAT_R16G16_UNORM:
    case VK_FORMAT_R16G16_UINT: case VK_FORMAT_R32_SFLOAT: case VK_FORMAT_R32_UINT: case VK_FORMAT_A2B10G10R10_UNORM_PACK32:
    case VK_FORMAT_A2R10G10B10_UNORM_PACK32: case VK_FORMAT_B10G11R11_UFLOAT_PACK32: case VK_FORMAT_E5B9G9R9_UFLOAT_PACK32:
        stride = 4; break;
    case VK_FORMAT_R16G16B16A16_SFLOAT: case VK_FORMAT_R16G16B16A16_UNORM: case VK_FORMAT_R16G16B16A16_UINT:
    case VK_FORMAT_R32G32_SFLOAT: case VK_FORMAT_R32G32_UINT: stride = 8; break;
    case VK_FORMAT_R32G32B32A32_SFLOAT: case VK_FORMAT_R32G32B32A32_UINT: stride = 16; break;
    default: return false;
    }
    significant = stride;
    return true;
}

// ---- HOS_STEREO_HOT (diag): where the right eye's saturated patches start (2026-11-24, white flashes seen in play). At each
// right-eye segment's end, every eye image it wrote (its passes' colour targets, its dispatches' written images; level 0,
// layer 0, 2D) and its left image are reduced on the GPU by 2:1 linear blits to block means of about 32 x 18 texels or
// fewer (RGBA16F), and read back with the frame; a segment whose right image has a block far brighter than any of the left
// image's, or texels not finite where the left has none, is logged with its frame, its number in the frame and its programs.
// A saturated patch survives the means; a real difference of the eyes' views rarely doubles a block's brightest mean ----
bool hot_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_HOT");
        return e && *e && strcmp(e, "0") != 0;
    }();
    return on;
}
std::vector<const Texture*> hot_seg_images, hot_seg_reads;   // (written; read, with HOS_STEREO_HOT=2)
std::vector<const Texture*> hot_seg_shared;   // (HOS_STEREO_HOT_DUMP: images the right eye reads with no twin: the left eye's)
uint64_t hot_seg_ops = 0;                      // (HOS_STEREO_HOT_DUMP: the kinds of op the right eye ran in the segment, 1 << NOP_*)
std::vector<const Texture*> hot_seg_depths;     // (HOS_STEREO_HOT_DUMP: the segment's right-eye depth targets)
std::vector<uint64_t> hot_seg_ubos;             // (HOS_STEREO_HOT_DUMP: stage << 56 | slot << 48 | size of its uniform blocks)
bool hot_dump_on() {
    static const bool on = getenv("HOS_STEREO_HOT_DUMP") != nullptr;
    return on;
}
bool hot_reads_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_HOT");
        return e && !strcmp(e, "2");
    }();
    return on;
}
uint64_t hot_seg_progs[32] = {};
int hot_seg_nprogs = 0;
uint64_t hot_seg_frame = 0;
uint32_t hot_seg_no = 0;
struct HotLevel {
    VkImage image = VK_NULL_HANDLE;
    VmaAllocation allocation = nullptr;
    uint32_t size = 0;
};
HotLevel hot_levels[7];   // (1024 x 1024 down to 16 x 16, RGBA16F)
bool hot_levels_made = false, hot_levels_failed = false;
void hot_note(const Texture* t) {
    if (!hot_on() || !t || !twin_of(t) || t->type != VK_IMAGE_TYPE_2D) return;
    for (const Texture* x : hot_seg_images)
        if (x == t) return;
    if (hot_seg_images.size() < 16) hot_seg_images.push_back(t);
}
bool hot_blittable(VkFormat f) {
    static std::unordered_map<int, bool> known;
    if (auto it = known.find((int)f); it != known.end()) return it->second;
    VkFormatProperties fp{};
    vkGetPhysicalDeviceFormatProperties(dev.physical, f, &fp);
    const VkFormatFeatureFlags need = VK_FORMAT_FEATURE_BLIT_SRC_BIT | VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT;
    return known[(int)f] = (fp.optimalTilingFeatures & need) == need;
}
bool hot_make_levels(VkCommandBuffer cmd) {
    if (hot_levels_made || hot_levels_failed) return hot_levels_made;
    for (int i = 0; i < 7; i++) {
        HotLevel& l = hot_levels[i];
        l.size = 1024u >> i;
        VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        ci.imageType = VK_IMAGE_TYPE_2D, ci.format = VK_FORMAT_R16G16B16A16_SFLOAT, ci.extent = {l.size, l.size, 1};
        ci.mipLevels = 1, ci.arrayLayers = 1, ci.samples = VK_SAMPLE_COUNT_1_BIT;
        ci.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
        if (!create_image(ci, l.image, l.allocation, false, true)) {
            logf("vk: stereo hot: no scratch image: the trace is off");
            hot_levels_failed = true;
            return false;
        }
        VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
        b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT, b.dstAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
        b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
        b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        b.image = l.image, b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
        di.imageMemoryBarrierCount = 1, di.pImageMemoryBarriers = &b;
        vkCmdPipelineBarrier2(cmd, &di);
    }
    hot_levels_made = true;
    logf("vk: stereo hot: tracing where the right eye's bright blocks start (HOS_STEREO_HOT)");
    return true;
}
// (the block means' size for a w x h image: halved until 32 wide or less, at least once, at most 1024 after the first)
void hot_final(uint32_t w, uint32_t h, uint32_t& fw, uint32_t& fh) {
    int i = 0;
    do {
        const bool halve = w > 32;
        w = std::min(halve ? std::max(1u, w / 2) : w, hot_levels[i].size), h = std::min(halve ? std::max(1u, h / 2) : h, hot_levels[i].size);
        i++;
    } while (w > 32 && i < 7);
    fw = w, fh = h;
}
void hot_reduce(VkCommandBuffer cmd, VkImage src, uint32_t w, uint32_t h, VkBuffer buf, VkDeviceSize off) {
    VkImage cur = src;
    int i = 0;
    do {
        const bool halve = w > 32;
        const uint32_t dw = std::min(halve ? std::max(1u, w / 2) : w, hot_levels[i].size);
        const uint32_t dh = std::min(halve ? std::max(1u, h / 2) : h, hot_levels[i].size);
        VkImageBlit b{};
        b.srcSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, b.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        b.srcOffsets[1] = {(int32_t)w, (int32_t)h, 1}, b.dstOffsets[1] = {(int32_t)dw, (int32_t)dh, 1};
        vkCmdBlitImage(cmd, cur, VK_IMAGE_LAYOUT_GENERAL, hot_levels[i].image, VK_IMAGE_LAYOUT_GENERAL, 1, &b, VK_FILTER_LINEAR);
        full_barrier(cmd, "barrier (the hot trace's halving)");
        cur = hot_levels[i].image, w = dw, h = dh, i++;
    } while (w > 32 && i < 7);
    const VkBufferImageCopy c{off, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {}, {w, h, 1}};
    vkCmdCopyImageToBuffer(cmd, cur, VK_IMAGE_LAYOUT_GENERAL, buf, 1, &c);
    full_barrier(cmd, "barrier (the hot trace's read)");
}
float hot_half(uint16_t x) {
    const uint32_t e = (x >> 10) & 31, m = x & 1023;
    const float v = e == 0 ? ldexpf((float)m, -24) : e == 31 ? (m ? NAN : INFINITY) : ldexpf((float)(m | 1024), (int)e - 25);
    return x & 0x8000 ? -v : v;
}
void hot_report(const Readback& r) {
    static uint64_t lines = 0;
    const auto* map = static_cast<const uint8_t*>(r.map);
    for (const Entry& e : r.entries) {
        float m[2] = {-INFINITY, -INFINITY};
        uint32_t bad[2] = {0, 0};
        for (int eye = 0; eye < 2; eye++) {
            const auto* px = reinterpret_cast<const uint16_t*>(map + (eye ? e.right : e.left));
            for (uint32_t i = 0; i < e.width * e.height; i++)
                for (int c = 0; c < 3; c++) {
                    const float v = hot_half(px[i * 4 + c]);
                    if (!std::isfinite(v)) bad[eye]++;
                    else m[eye] = std::max(m[eye], v);
                }
        }
        const bool hot = bad[1] > bad[0] || (m[1] > 8.0f * std::max(m[0], 0.05f) && m[1] > 1.0f);
        if (!hot || lines >= 8000) continue;
        lines++;
        char progs[32 * 17 + 8] = "";
        for (int i = 0, k = 0; i < r.hot_nprogs && i < 32; i++)
            k += snprintf(progs + k, sizeof progs - k, " %016llx", (unsigned long long)r.hot_progs[i]);
        logf("vk: stereo hot: frame %llu segment %u #%u %s f%d: right %.3g (%u not finite), left %.3g (%u); programs%s",
             (unsigned long long)r.hot_frame, r.hot_seg, e.id, e.where, (int)e.format, m[1], bad[1], m[0], bad[0], progs);
    }
}
// (HOS_STEREO_HOT=3) Each watched segment's snapshots, both eyes: block maxima (20 x 11 at 1280 x 720) before each draw and
// after the last, with the program of the draw before each. The right eye replays a segment after the left eye has drawn all
// of it, so one eye's picture against the other's at the same moment needs each eye's own snapshots, paired by draw
struct HotPairSeg {
    std::vector<std::vector<float>> g[2];
    std::vector<uint64_t> k[2];
    uint32_t w = 0, h = 0;
    bool done[2] = {false, false};
};
std::map<std::pair<uint64_t, uint32_t>, HotPairSeg> hot_pairs;
void hot_pair_analyse(uint64_t frame, uint32_t seg, const HotPairSeg& s) {
    static uint64_t lines = 0;
    if (lines >= 20000) return;
    const size_t nl = s.g[0].size(), nr = s.g[1].size(), n = std::min(nl, nr), nb = (size_t)s.w * s.h;
    if (nl != nr) {
        lines++;
        logf("vk: stereo hot pair: frame %llu segment %u: %zu snapshots in the left eye, %zu in the right (draws not paired past %zu)",
             (unsigned long long)frame, seg, nl, nr, n);
    }
    // (a draw that changed a block in one eye and left it in the other: a block's maximum moved by more than 1 there, and by
    // less than a quarter of that in the other eye. The scene's sky reads 10 to 30, a lit surface 0.1 to 2)
    for (size_t d = 1; d < n; d++) {
        const std::vector<float>&L0 = s.g[0][d - 1], &L1 = s.g[0][d], &R0 = s.g[1][d - 1], &R1 = s.g[1][d];
        if (L0.size() != nb || L1.size() != nb || R0.size() != nb || R1.size() != nb) continue;
        int count = 0;
        size_t worst = 0;
        float worst_big = 0.0f;
        for (size_t b = 0; b < nb; b++) {
            const float dl = L1[b] - L0[b], dr = R1[b] - R0[b];
            const float big = std::max(fabsf(dl), fabsf(dr)), small = std::min(fabsf(dl), fabsf(dr));
            if (big > 1.0f && small < 0.25f * big) {
                count++;
                if (big > worst_big) worst_big = big, worst = b;
            }
        }
        if (!count || lines >= 20000) continue;
        lines++;
        logf("vk: stereo hot pair: frame %llu segment %u draw %zu (left %016llx, right %016llx): %d blocks changed in one eye only; "
             "worst (%u, %u): left %+.2f to %.2f, right %+.2f to %.2f",
             (unsigned long long)frame, seg, d - 1, (unsigned long long)s.k[0][d], (unsigned long long)s.k[1][d], count,
             (unsigned)(worst % s.w), (unsigned)(worst / s.w), L1[worst] - L0[worst], L1[worst], R1[worst] - R0[worst], R1[worst]);
    }
    // (the segment's end: blocks the right eye leaves far brighter than the left)
    const std::vector<float>&Le = s.g[0][nl - 1], &Re = s.g[1][nr - 1];
    if (Le.size() == nb && Re.size() == nb) {
        int count = 0;
        size_t worst = 0;
        float worst_d = 0.0f;
        for (size_t b = 0; b < nb; b++) {
            const float d = Re[b] - Le[b];
            if (d > 1.0f && Re[b] > 2.0f * Le[b] + 0.2f) {
                count++;
                if (d > worst_d) worst_d = d, worst = b;
            }
        }
        if (count && lines < 20000) {
            lines++;
            logf("vk: stereo hot pair: frame %llu segment %u ends with %d blocks brighter in the right eye; worst (%u, %u): right %.2f, left %.2f",
                 (unsigned long long)frame, seg, count, (unsigned)(worst % s.w), (unsigned)(worst / s.w), Re[worst], Le[worst]);
        }
    }
}
void hot_pair_report(const Readback& r) {
    if (r.entries.empty()) return;
    const Entry& e = r.entries[0];
    const auto* px = reinterpret_cast<const uint16_t*>(static_cast<const uint8_t*>(r.map));
    std::vector<float> g((size_t)e.width * e.height);
    for (size_t i = 0; i < g.size(); i++) {
        float m = 0.0f;
        for (int c = 0; c < 3; c++) {
            const float v = hot_half(px[i * 4 + c]);
            m = std::max(m, std::isfinite(v) ? v : 1e4f);
        }
        g[i] = m;
    }
    HotPairSeg& s = hot_pairs[{r.hot_frame, r.hot_seg}];
    s.w = e.width, s.h = e.height;
    const int eye = r.hot_eye ? 1 : 0;
    if (s.g[eye].size() <= r.hot_idx) s.g[eye].resize(r.hot_idx + 1), s.k[eye].resize(r.hot_idx + 1, 0);
    s.g[eye][r.hot_idx] = std::move(g);
    s.k[eye][r.hot_idx] = r.hot_nprogs ? r.hot_progs[0] : 0;
    if (r.hot_pair_final) s.done[eye] = true;
    if (s.done[0] && s.done[1]) {
        hot_pair_analyse(r.hot_frame, r.hot_seg, s);
        hot_pairs.erase({r.hot_frame, r.hot_seg});
    }
    for (auto it = hot_pairs.begin(); it != hot_pairs.end();)   // (a segment an eye never finished: dropped after a few frames)
        it = it->first.first + 4 < r.hot_frame ? hot_pairs.erase(it) : std::next(it);
}

const std::string& leaf_trace_directory() {
    static const std::string dir = [] {
        const char* e = getenv("HOS_STEREO_LEAF_TRACE");
        return e && *e && strcmp(e, "0") != 0 ? std::string(e) : std::string{};
    }();
    return dir;
}

struct LeafHit {
    uint32_t area = 0;
    uint32_t x0 = 0, y0 = 0, x1 = 0, y1 = 0;
};

const uint8_t* leaf_eye_row(const uint8_t* rgba, uint32_t w, uint32_t h, uint32_t sample_y, int parity, bool right) {
    uint32_t y = sample_y * h / kLeafEyeH;
    if (parity < 0) return rgba + ((size_t)y * w + (right ? w / 2 : 0)) * 4;
    y = (y & ~1u) + (uint32_t)(right ? parity : 1 - parity);
    if (y >= h) y -= 2;
    return rgba + (size_t)y * w * 4;
}

// Match the brightness and horizontal disparity of the leaves2 positives in the finished SDR picture.
// Test a 1280x720 grid so the bounds are expressed in the same pixel coordinates as the headless shots.
LeafHit leaf_finished_hit(const uint8_t* rgba, uint32_t width, uint32_t height, int parity) {
    constexpr int tile = 4, disparity = 22;
    constexpr int cols = kLeafEyeW / tile, rows = kLeafEyeH / tile;
    const uint32_t eye_width = parity < 0 ? width / 2 : width;
    std::array<uint16_t, cols * rows> active{};
    for (int y = 260; y < 650; y++) {
        const uint8_t* left = leaf_eye_row(rgba, width, height, y, parity, false);
        const uint8_t* right = leaf_eye_row(rgba, width, height, y, parity, true);
        int bright_l[kLeafEyeW + 1]{};
        for (int x = 0; x < kLeafEyeW; x++) {
            const uint8_t* l = left + (x * eye_width / kLeafEyeW) * 4;
            bright_l[x + 1] = bright_l[x] + (l[0] >= 240 && l[1] >= 234 && l[2] >= 174);
        }
        for (int x = 48; x < kLeafEyeW - 48; x++) {
            if (x >= 475 && y >= 512) continue;   // (the minimap and its action labels)
            const uint8_t* r = right + (x * eye_width / kLeafEyeW) * 4;
            if (r[0] < 250 || r[1] < 240 || r[2] < 175) continue;
            if (bright_l[x - disparity] == bright_l[x + disparity + 1]) active[(y / tile) * cols + x / tile]++;
        }
    }
    LeafHit best;
    std::vector<int> region;
    for (int seed = 0; seed < cols * rows; seed++) {
        if (!active[seed]) continue;
        region.clear();
        region.push_back(seed);
        uint32_t area = active[seed];
        int x0 = cols, x1 = 0, y0 = rows, y1 = 0;
        active[seed] = 0;
        for (size_t at = 0; at < region.size(); at++) {
            const int x = region[at] % cols, y = region[at] / cols;
            x0 = std::min(x0, x), x1 = std::max(x1, x), y0 = std::min(y0, y), y1 = std::max(y1, y);
            for (int j = std::max(0, y - 1); j <= std::min(rows - 1, y + 1); j++) {
                for (int i = std::max(0, x - 1); i <= std::min(cols - 1, x + 1); i++) {
                    const int k = j * cols + i;
                    if (!active[k]) continue;
                    region.push_back(k);
                    area += active[k];
                    active[k] = 0;
                }
            }
        }
        if (area >= 32 && area > best.area && x1 > x0 && y1 > y0 && x1 - x0 <= 28 && y1 - y0 <= 29) {
            best = {area, (uint32_t)(x0 * tile), (uint32_t)(y0 * tile), (uint32_t)((x1 + 1) * tile - 1),
                    (uint32_t)((y1 + 1) * tile - 1)};
        }
    }
    return best;
}

bool leaf_write_picture(const char* path, const uint8_t* rgba, const LeafTrace& trace) {
    if (trace.right_parity < 0) return write_png(path, rgba, trace.present_w, trace.present_h);
    // Put the rows actually presented for each eye into the matching half of the diagnostic PNG.
    constexpr uint32_t w = 2 * kLeafEyeW, h = kLeafEyeH;
    std::vector<uint8_t> sbs(w * h * 4);
    for (uint32_t y = 0; y < h; y++) {
        for (int e = 0; e < 2; e++) {
            const auto* row = leaf_eye_row(rgba, trace.present_w, trace.present_h, y, trace.right_parity, e == 1);
            auto* out = sbs.data() + (y * w + e * kLeafEyeW) * 4;
            for (uint32_t x = 0; x < kLeafEyeW; x++)
                std::memcpy(out + x * 4, row + (x * trace.present_w / kLeafEyeW) * 4, 4);
        }
    }
    return write_png(path, sbs.data(), w, h);
}

void leaf_write_capture(const Readback& r, const LeafHit& hit, const LeafHit& scene, bool history) {
    const auto& trace = *r.leaf;
    const std::string path = leaf_trace_directory() + "/f" + std::to_string(trace.frame);
    const auto* rgba = static_cast<const uint8_t*>(r.map) + trace.present_at;
    if (!leaf_write_picture((path + ".png").c_str(), rgba, trace)) {
        logf("vk: stereo leaf: failed to write the finished frame %llu", (unsigned long long)trace.frame);
        return;
    }
    logf("vk: stereo leaf: finished stereo frame %llu, %u bright samples at x%u..%u y%u..%u of the right eye (640x720 grid); "
         "scene x%u..%u y%u..%u, %s, %u omitted",
         (unsigned long long)trace.frame, hit.area, hit.x0, hit.x1, hit.y0, hit.y1, scene.x0, scene.x1, scene.y0, scene.y1,
         history ? "complete draw history" : "image only", trace.omitted);
    if (!history) return;
    FILE* data = fopen((path + ".bin").c_str(), "wb");
    if (!data) return;
    const bool raw_ok = fwrite(r.map, 1, (size_t)trace.present_at, data) == trace.present_at;
    const int close = fclose(data);
    if (!raw_ok || close != 0) {
        logf("vk: stereo leaf: failed to write frame %llu", (unsigned long long)trace.frame);
        return;
    }
    FILE* meta = fopen((path + ".tsv").c_str(), "wb");
    if (!meta) return;
    fprintf(meta, "frame\t%llu\tcrop\t%u\t%u\t%u\t%u\t%u\tomitted\t%u\n",
            (unsigned long long)trace.frame, trace.x, trace.y, kLeafW, kLeafRows, kLeafStep, trace.omitted);
    fprintf(meta, "present-hit\t%u\t%u\t%u\t%u\t%u\t%u\t%u\t%d\n",
            trace.present_w, trace.present_h, hit.area, hit.x0, hit.y0, hit.x1, hit.y1, trace.right_parity);
    fprintf(meta, "scene-hit\t%u\t%u\t%u\t%u\n", scene.x0, scene.y0, scene.x1, scene.y1);
    fprintf(meta, "# draw\tindex\tsegment\teye\topcode\tpacket\tkey\toutcome\tindirect\tcount_addr\targs_stride\targs_records\targs_at\targs_bytes\tcount_at\tdepth_flags\tcull\tblend\tcolor_mask\tscissor\tUBOs(v,t,m,f)\tSSBO0s(t,m,f)\tsampled\n");
    for (size_t i = 0; i < trace.work.size(); i++) {
        const auto& w = trace.work[i];
        const auto& op = w.op;
        fprintf(meta, "draw\t%zu\t%u\t%c\t%u\t%llx\t%016llx\t%s\t%llx\t%llx\t%u\t%u\t%llu\t%u\t%llu\t%x\t%u\t%x\t%x\t%d,%d,%d,%d\t%llx,%llx,%llx,%llx\t%llx,%llx,%llx\t",
                i, w.segment, w.eye ? 'R' : 'L', op.opcode, (unsigned long long)op.packet, (unsigned long long)op.key, op.outcome,
                (unsigned long long)op.indirect, (unsigned long long)op.count_addr, op.args_stride, op.args_records,
                (unsigned long long)w.args_at, w.args_bytes, (unsigned long long)w.count_at, op.depth, op.cull, op.blend,
                op.color_mask, op.scissor[0], op.scissor[1], op.scissor[2], op.scissor[3], (unsigned long long)op.vertex_ubo,
                (unsigned long long)op.task_ubo, (unsigned long long)op.mesh_ubo, (unsigned long long)op.fragment_ubo,
                (unsigned long long)op.task_ssbo, (unsigned long long)op.mesh_ssbo, (unsigned long long)op.fragment_ssbo);
        for (const uint32_t id : op.sampled) if (id) fprintf(meta, "%u,", id);
        fputc('\n', meta);
    }
    fprintf(meta, "# image\tdraw\ttexture\tlayer\tlevel\taspect\tformat\ttexel_bytes\toffset\n");
    for (const auto& i : trace.images)
        fprintf(meta, "image\t%u\t%u\t%u\t%u\t%u\t%d\t%u\t%llu\n",
                i.work, i.id, i.layer, i.level, i.aspect, (int)i.format, i.texel_bytes, (unsigned long long)i.at);
    fclose(meta);
}

void leaf_report(const Readback& r) {
    static uint64_t checked = 0, incomplete = 0, last_history = 0, last_picture = 0;
    static uint32_t saved = 0, pictures = 0;
    const auto& trace = *r.leaf;
    if (!trace.present_w || !trace.present_h) return;
    ++checked;
    incomplete += trace.omitted != 0;
    if (checked == 1 || checked % 240 == 0)
        logf("vk: stereo leaf: %llu finished frames read through %llu, %llu incomplete histories; latest %zu attachment copies",
             (unsigned long long)checked, (unsigned long long)trace.frame, (unsigned long long)incomplete, trace.images.size());
    const auto* rgba = static_cast<const uint8_t*>(r.map) + trace.present_at;
    const LeafHit hit = leaf_finished_hit(rgba, trace.present_w, trace.present_h, trace.right_parity);
    if (!hit.area) return;
    const uint32_t span_x = trace.present_right - trace.present_left, span_y = trace.present_bottom - trace.present_top;
    const LeafHit scene{hit.area, trace.present_left + hit.x0 * span_x / 640, trace.present_top + hit.y0 * span_y / 720,
                        trace.present_left + hit.x1 * span_x / 640, trace.present_top + hit.y1 * span_y / 720};
    // Keep this position in the history while the camera continues to pan. An isolated hit still gets its own packed PNG.
    leaf_x = (uint32_t)std::clamp((int)((scene.x0 + scene.x1) / 2) - (int)kLeafW / 2, 0, 1280 - (int)kLeafW);
    leaf_y = (uint32_t)std::clamp((int)((scene.y0 + scene.y1) / 2) - (int)kLeafH / 2, 0, 720 - (int)kLeafH);
    const uint32_t first_row = scene.y0 >= trace.y ? (scene.y0 - trace.y + kLeafStep - 1) / kLeafStep : 0;
    const bool history = !trace.omitted && !trace.images.empty() && scene.x0 >= trace.x && scene.x1 < trace.x + kLeafW &&
                         scene.y0 >= trace.y && scene.y1 < trace.y + kLeafH && trace.y + first_row * kLeafStep <= scene.y1;
    if (history && saved < 6 && (!last_history || trace.frame > last_history + 8)) {
        last_history = trace.frame;
        ++saved;
        leaf_write_capture(r, hit, scene, true);
    } else if (!history && pictures < 3 && (!last_picture || trace.frame > last_picture + 8)) {
        last_picture = trace.frame;
        ++pictures;
        leaf_write_capture(r, hit, scene, false);
    }
}
void report(Readback& r) {
    if (!invalidate_mapped_checked(r.allocation, r.bytes)) {
        logf("vk: stereo eyes: readback invalidation failed");
        return;
    }
    if (r.leaf) {
        leaf_report(r);
        return;
    }
    if (r.hot_dump) {
        for (const Entry& e : r.entries)
            for (int eye = 0; eye < 2; eye++) {
                char path[512];
                snprintf(path, sizeof path, "%s/f%llu-s%u-%u-%s-f%d-%c.bin", r.hot_dir.c_str(), (unsigned long long)r.hot_frame,
                         r.hot_seg, e.id, e.where, (int)e.format, eye ? 'R' : 'L');
                if (FILE* f = fopen(path, "wb")) {
                    fwrite(static_cast<const uint8_t*>(r.map) + (eye ? e.right : e.left), 1,
                           (size_t)e.width * e.height * e.stride, f);
                    fclose(f);
                }
            }
        logf("vk: stereo hot: dumped frame %llu segment %u (%zu images, both eyes) to %s", (unsigned long long)r.hot_frame,
             r.hot_seg, r.entries.size(), r.hot_dir.c_str());
        return;
    }
    if (r.hot) {
        if (r.hot_pair) hot_pair_report(r);
        else hot_report(r);
        return;
    }
    const auto* map = static_cast<const uint8_t*>(r.map);
    size_t images = 0, differ = 0;
    for (const Entry& e : r.entries) {
        const uint8_t* a = map + e.left;
        const uint8_t* b = map + e.right;
        size_t different = 0, nonzero = 0;
        const size_t texels = (size_t)e.width * e.height;
        for (size_t i = 0; i < texels; i++, a += e.stride, b += e.stride) {
            bool d = false, z = false;
            for (uint32_t k = 0; k < e.significant; k++) d |= a[k] != b[k], z |= a[k] != 0;
            different += d, nonzero += z;
        }
        images++, differ += different != 0;
        logf("vk: stereo eyes: %s #%u %ux%u f%d: %s (%zu of %zu texels different, %zu not zero on the left)", e.where, e.id,
             e.width, e.height, (int)e.format, different ? "DIFFERENT" : "same", different, texels, nonzero);
    }
    if (!r.entries.empty())
        logf("vk: stereo eyes: %s: %zu images compared, %zu different", r.entries.front().where, images, differ);
}

void finish(Readback& r) {
    if (r.conv_buf) {
        conv_read(r);
        destroy_buffer(r.conv_buf, r.conv_alloc);
    }
    if (r.buffer) {
        report(r);
        destroy_buffer(r.buffer, r.allocation);
    }
    for (Twin& w : r.free_twins) destroy_twin(w);
    // (a frame freed by counting presents, no timeline nor fence to tell its end by: its scratch is not handed to another)
    for (const Scratch& s : r.free_bufs)
        if (r.blind_frame) destroy_buffer(s.buffer, s.allocation);
        else give_back(s);
    for (PackCheck& c : r.packs) {
        const uint64_t half_bytes = (uint64_t)c.w * ((c.h + 1) / 2) * c.bpp, packed_bytes = (uint64_t)c.w * c.h * c.bpp;
        if (invalidate_mapped_checked(c.half_alloc[0], half_bytes) && invalidate_mapped_checked(c.half_alloc[1], half_bytes) &&
            invalidate_mapped_checked(c.packed_alloc, packed_bytes)) {
            const size_t row = (size_t)c.w * c.bpp;
            uint32_t own = 0, other_only = 0, neither = 0;
            for (uint32_t y = 0; y < c.h; y++) {
                const int eye = (y & 1u) == c.right_parity ? 1 : 0;   // (0 left, 1 right)
                const uint8_t* got = (const uint8_t*)c.packed_map + y * row;
                const uint8_t* mine = (const uint8_t*)c.half_map[eye] + (y / 2) * row;
                const uint8_t* theirs = (const uint8_t*)c.half_map[1 - eye] + (y / 2) * row;
                if (!std::memcmp(got, mine, row)) own++;
                else if (!std::memcmp(got, theirs, row)) other_only++;
                else neither++;
            }
            logf("vk: stereo: pack check, interlaced %ux%u, the right eye on rows %s: %u of %u rows from their own eye, %u from "
                 "the other only, %u from neither", c.w, c.h, c.right_parity ? "odd" : "even", own, c.h, other_only, neither);
        }
        for (int e = 0; e < 2; e++) destroy_buffer(c.half[e], c.half_alloc[e]);
        destroy_buffer(c.packed, c.packed_alloc);
    }
    for (DiffJob& j : r.diffs) {
        if (invalidate_mapped_checked(j.before_alloc, j.r.size) && invalidate_mapped_checked(j.after_alloc, j.r.size)) {
            const uint8_t* b = (const uint8_t*)j.before_map;
            const uint8_t* a = (const uint8_t*)j.after_map;
            uint64_t changed = 0, first = UINT64_MAX, last = 0;
            for (uint64_t i = 0; i < j.r.size; i += 4096) {
                const uint64_t n = std::min<uint64_t>(4096, j.r.size - i);
                if (!std::memcmp(b + i, a + i, n)) continue;
                for (uint64_t k = i; k < i + n; k++)
                    if (b[k] != a[k]) changed++, first = std::min(first, k), last = k;
            }
            logf("vk: stereo: save diff, frame %llu, op %016llx, range +%llx:%llx (%.2f MB): %llu bytes changed by the right eye%s",
                 (unsigned long long)j.frame, (unsigned long long)j.key, (unsigned long long)j.r.offset,
                 (unsigned long long)j.r.size, j.r.size / 1048576.0, (unsigned long long)changed,
                 changed ? (" (from +" + std::to_string(first) + " to +" + std::to_string(last) + ")").c_str() : "");
        }
        destroy_buffer(j.before, j.before_alloc);
        destroy_buffer(j.after, j.after_alloc);
    }
    if (r.last) release_twins();
}

// ---- continuous mode (RX_VK_STEREO) ----
/// The modes' names, by stereo_eyes_mode's number (RX_VK_STEREO's words; 0 off)
const char* const kStereoModeNames[10] = {"off", "sbs", "sbs_full", "xview", "interlaced", "interlaced_reversed", "tab", "leia", "frame_packing", "headset"};
int mode_parse() {
    const char* e = getenv("RX_VK_STEREO");
    if (!e || !*e) return stereo_eyes_row();   // (the Stereo 3D row, read at the start; the same numbers)
    if (!strcmp(e, "off") || !strcmp(e, "0")) return 0;
    for (int i = 1; i < (int)std::size(kStereoModeNames); i++)
        if (!strcmp(e, kStereoModeNames[i])) return i;
    logf("vk: stereo: RX_VK_STEREO=%s is none of sbs, sbs_full, xview, interlaced, interlaced_reversed, tab, leia, frame_packing, headset: off", e);
    return 0;
}
// (a store to global memory lands in one of the op's own bound storage buffers, or nowhere: the shaders' stores follow
// pointers through the guest page table only with RX_VK_FOLLOW_STORES (spirv_emit_context.cpp define_body,
// guest_lookup). So the bound storage buffers of an op that stores to global memory are all it can write there: noted
// whole (vk_draw.cpp build_descriptors), saved and put back as written storage buffers are)
bool stores_followed() {
    static const bool on = env_on("RX_VK_FOLLOW_STORES");
    return on;
}
// (RX_VK_STEREO_GLOBALS: 1 saved (default), 2 all, 0 none; with RX_VK_FOLLOW_STORES: 1 and 2 draws unprotected)
int global_policy() {
    static const int p = [] {
        const char* e = getenv("RX_VK_STEREO_GLOBALS");
        if (e && !strcmp(e, "none")) return 0;
        if (e && !strcmp(e, "all")) return 2;
        if (e && *e && strcmp(e, "saved"))
            logf("vk: stereo: RX_VK_STEREO_GLOBALS=%s is none of saved, all, none: saved", e);
        return 1;
    }();
    return p;
}
bool segment_request = false;
uint64_t st_period_frames = 0, st_period_segments = 0, st_period_dispatches = 0, st_period_cameras = 0;
VkImage pack_tmp = VK_NULL_HANDLE;
VmaAllocation pack_tmp_alloc = nullptr;
VkFormat pack_tmp_format = VK_FORMAT_UNDEFINED;
uint32_t pack_tmp_w = 0, pack_tmp_h = 0;

} // namespace


int stereo_eyes_row() { return std::clamp(settings_start().stereo, 0, (int)std::size(kStereoModeNames) - 1); }
float stereo_eyes_wide() { return host && host->aspect_ratio ? host->aspect_ratio() : 0.0f; }

int stereo_eyes_mode() {
    // (the VR Headset row on beside a monitor's 3D mode: the headset would show the packed picture flat, both eyes in each; the
    // 3D is the headset's then)
    static const int m = [] {
        const int asked = mode_parse();
        if (!asked || asked == 9 || !settings_start().headset) return asked;
        logf("vk: stereo: the VR Headset row is on: the 3D (%s) goes to the headset", kStereoModeNames[asked]);
        return 9;
    }();
    return m;
}

void stereo_eyes_arm(uint64_t frame, const Texture* root, bool globals, bool shifted) {
    if (stereo_eyes_mode() || stereo_eyes_live || !readbacks.empty() || !root) return;   // (one eye frame at a time)
    armed = frame, armed_root = root, armed_root_id = root->id, allow_globals = globals, shift = shifted;
    logf("vk: stereo eyes: armed for frame %llu from #%u", (unsigned long long)frame, root->id);
}

bool stereo_eyes_is_eye(const Texture* t) { return stereo_eyes_live && twin_of(t) != nullptr; }
uint64_t stereo_eyes_twins_gen() { return twins_gen; }

bool can_twin(const Texture* t) {
    return t && !refused.count(t) && t->image && (t->type == VK_IMAGE_TYPE_2D || t->type == VK_IMAGE_TYPE_3D) &&
           t->samples == VK_SAMPLE_COUNT_1_BIT &&
           !t->sparse && !t->bc && !t->astc && (t->usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
}

bool stereo_eyes_twin(VkCommandBuffer cmd, const Texture* t) {
    if (!stereo_eyes_live || !t) return false;
    if (twin_of(t)) return true;
    if (refused.count(t)) return false;
    if (const auto stale = twins.find(t); stale != twins.end()) {   // (a texture made again at that address: its old twin goes)
        if (stereo_eyes_mode()) {
            Readback r;   // (after the work that may use it: with this frame's end)
            r.marker = true, r.cmd = VK_NULL_HANDLE;
            r.free_twins.push_back(std::move(stale->second));
            readbacks.push_back(std::move(r));
        } else {
            destroy_twin(stale->second);
        }
        twins.erase(stale), twins_gen++;
    }
    if (!can_twin(t)) {
        refused.insert(t);
        stereo_eyes_uncovered("an attachment no twin can be made for", t);
        return false;
    }
    Twin w;
    w.id = t->id, w.format = t->format, w.aspect = t->aspect;
    w.width = t->width, w.height = t->height, w.levels = t->levels, w.layers = t->layers;
    w.type = t->type, w.depth = t->type == VK_IMAGE_TYPE_3D ? std::max(1u, t->depth) : 1u;   // (3D: the fog's volumes)
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.flags = t->create_flags & (VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT | VK_IMAGE_CREATE_CUBE_COMPATIBLE_BIT |
                                  VK_IMAGE_CREATE_EXTENDED_USAGE_BIT | VK_IMAGE_CREATE_2D_ARRAY_COMPATIBLE_BIT);
    ci.imageType = w.type;
    ci.format = t->format;
    ci.extent = {t->width, t->height, w.depth};
    ci.mipLevels = t->levels, ci.arrayLayers = t->layers;
    ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.usage = t->usage | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (!create_image(ci, w.image, w.allocation, false, true)) {
        refused.insert(t);
        stereo_eyes_uncovered("a twin's image could not be made", t);
        return false;
    }
    end_pass(cmd);
    GprofSpan span(cmd, "stereo twin seeded");
    full_barrier(cmd, "barrier (before seeding a right-eye twin)");
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT, b.dstAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = w.image, b.subresourceRange = {w.aspect, 0, w.levels, 0, w.layers};
    VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    di.imageMemoryBarrierCount = 1, di.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &di);
    std::vector<VkImageCopy> regions;
    for (uint32_t l = 0; l < w.levels; l++)
        regions.push_back({{w.aspect, l, 0, w.layers}, {}, {w.aspect, l, 0, w.layers}, {},
                           {std::max(1u, w.width >> l), std::max(1u, w.height >> l),
                            w.type == VK_IMAGE_TYPE_3D ? std::max(1u, w.depth >> l) : 1u}});
    vkCmdCopyImage(cmd, left_general(cmd, t), VK_IMAGE_LAYOUT_GENERAL, w.image, VK_IMAGE_LAYOUT_GENERAL, (uint32_t)regions.size(),
                   regions.data());
    full_barrier(cmd, "barrier (a right-eye twin seeded)");
    w.upload_gen = t->content_upload_gen;
    twins.emplace(t, std::move(w)), twins_gen++;
    return true;
}

VkImageView twin_view_on(Twin& tw, VkImageViewType type, VkFormat format, VkImageAspectFlags aspect, uint32_t level,
                         uint32_t levels, uint32_t layer, uint32_t layers, VkComponentMapping cm, VkImageUsageFlags usage);

VkImageView stereo_eyes_twin_view(const Texture* t, VkImageViewType type, VkFormat format, VkImageAspectFlags aspect,
                                  uint32_t level, uint32_t levels, uint32_t layer, uint32_t layers, VkComponentMapping cm,
                                  VkImageUsageFlags usage) {
    Twin* w = twin_of(t);
    return w ? twin_view_on(*w, type, format, aspect, level, levels, layer, layers, cm, usage) : VK_NULL_HANDLE;
}

VkImageView twin_view_on(Twin& tw, VkImageViewType type, VkFormat format, VkImageAspectFlags aspect, uint32_t level,
                         uint32_t levels, uint32_t layer, uint32_t layers, VkComponentMapping cm, VkImageUsageFlags usage) {
    Twin* w = &tw;
    // (a 3D image's slices are its 2D views' layers: as many as its depth at that level)
    const uint32_t have = w->type == VK_IMAGE_TYPE_3D && type != VK_IMAGE_VIEW_TYPE_3D ? std::max(1u, w->depth >> level)
                                                                                       : w->layers;
    if (level + levels > w->levels || layer + layers > have) return VK_NULL_HANDLE;
    for (const auto& v : w->views)
        if (v.type == type && v.format == format && v.aspect == aspect && v.level == level && v.levels == levels &&
            v.layer == layer && v.layers == layers && !std::memcmp(&v.cm, &cm, sizeof cm) && v.usage == usage)
            return v.view;
    VkImageViewUsageCreateInfo vu{VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO};
    vu.usage = usage;
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    if (usage) vi.pNext = &vu;
    vi.image = w->image;
    vi.viewType = type;
    vi.format = format;
    vi.components = cm;
    vi.subresourceRange = {aspect, level, levels, layer, layers};
    VkImageView view = VK_NULL_HANDLE;
    if (vkCreateImageView(dev.device, &vi, nullptr, &view) != VK_SUCCESS) return VK_NULL_HANDLE;
    w->views.push_back({type, format, aspect, level, levels, layer, layers, cm, usage, view});
    return view;
}

VkImageView stereo_eyes_view(const Texture* t, VkFormat format, uint32_t level, uint32_t layer, VkImageAspectFlags aspect) {
    // (an attachment's view asks for that use alone: one inheriting the image's storage use is invalid in a format with no
    // storage, an sRGB one)
    const VkImageUsageFlags use = aspect & (VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT)
                                      ? VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT : VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
    if (stereo_eye_right && use == VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT && level == 0 && layer == 0) hot_note(t);
    if (stereo_eye_right)
        if (Twin* w = twin_of(t)) w->right_frame = cur_frame;   // (the right eye draws into it this frame)
    return stereo_eyes_twin_view(t, VK_IMAGE_VIEW_TYPE_2D, format, aspect, level, 1, layer, 1, VkComponentMapping{}, use);
}

// ---- the images a draw or dispatch reads and writes, noted as its descriptors are made ----
struct NotedImage {
    const Texture* t;
    bool written;
};
std::vector<NotedImage> noted_images, graphics_images;   // (the last build's, and the last graphics build's)
std::vector<NotedImage> right_noted, right_images;   // (the right eye's last build's, and last graphics build's: the HUD's rule)
std::vector<Range> pre_left;   // (the storage a right-eye dispatch's left run wrote, and its contents before that run)
VkBuffer pre_in = VK_NULL_HANDLE, post_in = VK_NULL_HANDLE;
bool images_unsafe = false, dispatch_pending = false;
uint64_t st_twin_reads = 0, st_dispatches = 0, st_unprotected = 0;

void stereo_eyes_images_begin() { noted_images.clear(), right_noted.clear(), images_unsafe = false; }

void stereo_eyes_note_image(const Texture* t, bool written) {
    if (!stereo_eyes_live) return;
    if (!t) {   // (a written image the descriptor did not resolve: it binds a shared dummy, the left eye's too)
        if (stereo_eye_right && written) images_unsafe = true;
        return;
    }
    if (stereo_eye_right) {
        // (the right eye resolves eye images to twins, texture_view_of; one it writes that is not an eye image is the left's)
        if (twin_of(t)) st_twin_reads++;
        else if (written) images_unsafe = true;
        if (written) hot_note(t);
        else if (hot_reads_on() && twin_of(t) && (t->type == VK_IMAGE_TYPE_2D || (t->type == VK_IMAGE_TYPE_3D && hot_dump_on())) &&
                 hot_seg_reads.size() < 16 &&
                 std::find(hot_seg_reads.begin(), hot_seg_reads.end(), t) == hot_seg_reads.end())
            hot_seg_reads.push_back(t);
        if (!written && hot_dump_on() && !twin_of(t) && hot_seg_shared.size() < 32 &&
            std::find(hot_seg_shared.begin(), hot_seg_shared.end(), t) == hot_seg_shared.end())
            hot_seg_shared.push_back(t);
        right_noted.push_back({t, written});
        return;
    }
    noted_images.push_back({t, written});
}

void stereo_eyes_hot_target(const Texture* t) { hot_note(t); }
bool stereo_eyes_skip_right(uint64_t key) {
    static const std::vector<uint64_t> keys = [] {
        std::vector<uint64_t> v;
        const char* e = getenv("HOS_STEREO_SKIP_RIGHT");
        for (const char* p = e; p && *p;) {
            size_t n = strspn(p, "0123456789abcdefABCDEF");
            if (n == 16) v.push_back(strtoull(std::string(p, 16).c_str(), nullptr, 16));
            p += n ? n : 1;
        }
        if (!v.empty()) logf("vk: stereo: HOS_STEREO_SKIP_RIGHT: %zu programs left out of the right eye", v.size());
        return v;
    }();
    for (const uint64_t k : keys)
        if (k == key) return true;
    return false;
}
uint64_t hot_last_key = 0;
uint32_t hot_draw_no = 0;
const Texture* hot_last_target = nullptr;
bool stereo_eyes_hot_draws() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_HOT");
        return e && !strcmp(e, "3");
    }();
    return on && stereo_eyes_live;
}
// (HOS_STEREO_HOT=3: the segments it watches, HOS_STEREO_HOT_SEGS=<first>-<last> (68-86, Link's house in November), from
// frame HOS_STEREO_HOT_FROM)
struct HotRange {
    uint32_t lo = 68, hi = 86;
    uint64_t from = 0;
};
const HotRange& hot_range() {
    static const HotRange r = [] {
        HotRange h;
        if (const char* e = getenv("HOS_STEREO_HOT_SEGS")) {
            unsigned a = 0, z = 0;
            if (sscanf(e, "%u-%u", &a, &z) == 2 && a <= z) h.lo = a, h.hi = z;
        }
        if (const char* e = getenv("HOS_STEREO_HOT_FROM")) h.from = strtoull(e, nullptr, 10);
        logf("vk: stereo hot: each draw, both eyes, in segments %u to %u from frame %llu", h.lo, h.hi, (unsigned long long)h.from);
        return h;
    }();
    return r;
}
uint64_t hot_left_frame = 0, hot_left_key = 0;
uint32_t hot_left_seg = 0, hot_left_draw = 0;
bool hot_left_open = false;
const Texture* hot_left_target = nullptr;
// One eye's scene target (B10G11R11, 640 wide or more) reduced to block means and read back: eye 0 the image, 1 its twin
void hot_pair_take(VkCommandBuffer cmd, const Texture* t, int eye, uint32_t seg, uint32_t idx, uint64_t prev, bool final) {
    const HotRange& hr = hot_range();
    if (seg < hr.lo || seg > hr.hi || cur_frame < hr.from) return;
    const Twin* w = twin_of(t);
    if (!w || !t->image || t->width < 640 || t->format != VK_FORMAT_B10G11R11_UFLOAT_PACK32) return;
    end_pass(cmd);
    if (!hot_make_levels(cmd)) return;
    Readback r;
    r.cmd = cmd, r.marker = true, r.hot = true, r.hot_pair = true, r.hot_pair_final = final, r.hot_eye = eye, r.hot_idx = idx;
    r.hot_frame = cur_frame, r.hot_seg = seg;
    if (prev) r.hot_progs[0] = prev, r.hot_nprogs = 1;
    Entry e{};
    e.id = w->id, e.format = t->format;
    hot_final(t->width, t->height, e.width, e.height);
    const VkDeviceSize bytes = (VkDeviceSize)e.width * e.height * 8;
    e.left = e.right = 0;
    r.bytes = (bytes + 15) & ~VkDeviceSize{15};
    r.entries.push_back(e);
    if (!create_buffer(r.bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, true, r.buffer, r.allocation, &r.map) || !r.map) return;
    full_barrier(cmd, "barrier (before the hot trace of a draw)");
    hot_reduce(cmd, eye ? w->image : t->image, t->width, t->height, r.buffer, 0);
    readbacks.push_back(std::move(r));
}
void stereo_eyes_hot_draw(VkCommandBuffer cmd, const Texture* t) {
    if (!stereo_eye_right) {   // (the left eye, inside a segment the right eye will replay)
        if (!hot_left_open) return;
        hot_left_target = t;
        hot_pair_take(cmd, t, 0, hot_left_seg, hot_left_draw++, hot_left_key, false);
        return;
    }
    if (hot_seg_frame != cur_frame) hot_seg_frame = cur_frame, hot_seg_no = 0;
    hot_last_target = t;
    hot_pair_take(cmd, t, 1, hot_seg_no + 1, hot_draw_no++, hot_last_key, false);
}
bool stereo_eyes_hot_left_on() { return hot_left_open; }
void stereo_eyes_hot_left_open() {
    if (!stereo_eyes_hot_draws()) return;
    if (hot_left_frame != cur_frame) hot_left_frame = cur_frame, hot_left_seg = 0;
    hot_left_seg++, hot_left_draw = 0, hot_left_key = 0, hot_left_target = nullptr, hot_left_open = true;
}
void stereo_eyes_hot_left_close(VkCommandBuffer cmd) {
    if (!hot_left_open) return;
    hot_left_open = false;
    if (hot_left_target) hot_pair_take(cmd, hot_left_target, 0, hot_left_seg, hot_left_draw, hot_left_key, true);
}
void stereo_eyes_hot_prog_left(uint64_t key) { hot_left_key = key; }
void stereo_eyes_hot_depth(const Texture* t) {
    if (t && hot_dump_on() && hot_seg_depths.size() < 8 && std::find(hot_seg_depths.begin(), hot_seg_depths.end(), t) == hot_seg_depths.end())
        hot_seg_depths.push_back(t);
}
void stereo_eyes_hot_ubo(int stage, int slot, uint64_t size) {
    if (!hot_dump_on()) return;
    const uint64_t k = (uint64_t)(stage & 0xff) << 56 | (uint64_t)(slot & 0xff) << 48 | (size & 0xffffffffffffull);
    if (hot_seg_ubos.size() < 24 && std::find(hot_seg_ubos.begin(), hot_seg_ubos.end(), k) == hot_seg_ubos.end()) hot_seg_ubos.push_back(k);
}
void stereo_eyes_hot_op(uint32_t op) {
    if (op < 64 && hot_dump_on()) hot_seg_ops |= 1ull << op;
}
void stereo_eyes_hot_prog(uint64_t key) {
    hot_last_key = key;
    if (!hot_on()) return;
    for (int i = 0; i < hot_seg_nprogs; i++)
        if (hot_seg_progs[i] == key) return;
    if (hot_seg_nprogs < 32) hot_seg_progs[hot_seg_nprogs++] = key;
}

bool stereo_eyes_leaf_trace_active() {
    if (!stereo_eyes_live || leaf_trace_directory().empty()) return false;
    if (!dev.offscreen) return leaf_manual_until != std::chrono::steady_clock::time_point{};
    static uint64_t checked = UINT64_MAX;
    static bool armed = false;
    if (checked != cur_frame) {
        checked = cur_frame;
        if (FILE* f = fopen((leaf_trace_directory() + "/armed").c_str(), "rb")) {
            fclose(f);
            if (!armed) logf("vk: stereo leaf: armed at frame %llu", (unsigned long long)cur_frame);
            armed = true;
        } else {
            armed = false;
        }
    }
    return armed;
}

static void leaf_manual_key() {
    if (dev.offscreen || leaf_trace_directory().empty() || !host || !host->take_key_press) return;
    const auto now = std::chrono::steady_clock::now();
    const bool active = leaf_manual_until > now;
    if (host->take_key_press(0x76) == MKW_VK_KEY_PRESS_OWN) {   // (F7 in this game's window)
        if (active) {
            leaf_manual_until = {};
            logf("vk: stereo leaf: F7 stopped the manual capture");
        } else {
            leaf_manual_until = now + kLeafManualWindow;
            // The archived ground-level interlaced capture puts the leaf near the bottom of the view.
            leaf_x = (1280 - kLeafW) / 2;
            leaf_y = 720 - kLeafH - 45;
            logf("vk: stereo leaf: F7 armed the manual capture for %lld seconds at frame %llu",
                 (long long)kLeafManualWindow.count(), (unsigned long long)(cur_frame + 1));
        }
    } else if (!active && leaf_manual_until != std::chrono::steady_clock::time_point{}) {
        leaf_manual_until = {};
        logf("vk: stereo leaf: the manual capture window ended");
    }
}

static bool leaf_readback_ready() {
    Readback& r = leaf_pending;
    static uint64_t missed = UINT64_MAX;
    if (r.leaf) return true;
    if (missed == cur_frame) return false;
    const auto pending = std::count_if(readbacks.begin(), readbacks.end(), [](const Readback& x) { return x.leaf != nullptr; });
    if (pending >= 3 || !create_buffer(kLeafBytes + kLeafPresentBytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, true,
                                      r.buffer, r.allocation, &r.map) || !r.map) {
        if (r.buffer) destroy_buffer(r.buffer, r.allocation);
        r = {};
        logf("vk: stereo leaf: frame %llu has no readback slot", (unsigned long long)cur_frame);
        missed = cur_frame;
        return false;
    }
    r.leaf = std::make_shared<LeafTrace>();
    r.leaf->frame = cur_frame;
    r.leaf->x = leaf_x, r.leaf->y = leaf_y;
    return true;
}

void stereo_eyes_leaf_trace_op(VkCommandBuffer cmd, const StereoLeafOp& op, const StereoLeafAttachment* images,
                               uint32_t nimages) {
    Readback& r = leaf_pending;
    if ((!r.leaf && !nimages) || !leaf_readback_ready()) return;
    LeafTrace& trace = *r.leaf;
    const uint32_t work_id = (uint32_t)trace.work.size();
    if (work_id >= 8192) {
        trace.omitted++;
        return;
    }
    LeafTrace::Work& work = trace.work.emplace_back(LeafTrace::Work{op, trace.segment, (uint32_t)stereo_eye_right});
    bool copying = false;
    const auto reserve = [&](VkDeviceSize bytes, VkDeviceSize align) {
        const VkDeviceSize at = (r.bytes + align - 1) / align * align;
        if (at + bytes > kLeafBytes) {
            trace.omitted++;
            return VK_WHOLE_SIZE;
        }
        if (!copying) {
            end_pass(cmd);
            full_barrier(cmd, "barrier (before the leaf trace)");
            copying = true;
        }
        r.bytes = at + bytes;
        return at;
    };
    for (uint32_t i = 0; i < nimages; i++) {
        const auto& a = images[i];
        Texture* t = a.texture;
        const Twin* w = stereo_eye_right ? twin_of(t) : nullptr;
        if (stereo_eye_right && !w) continue;
        if (!t->image || t->type != VK_IMAGE_TYPE_2D || t->samples != VK_SAMPLE_COUNT_1_BIT || t->sparse ||
            !(t->usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT) || t->block_w != 1 || t->block_h != 1 ||
            a.level >= t->levels || a.layer >= t->layers || (t->width >> a.level) < trace.x + kLeafW ||
            (t->height >> a.level) < trace.y + kLeafH)
            continue;
        const uint32_t bytes = a.aspect == VK_IMAGE_ASPECT_STENCIL_BIT ? 1u : a.aspect == VK_IMAGE_ASPECT_DEPTH_BIT ?
            (t->format == VK_FORMAT_D16_UNORM || t->format == VK_FORMAT_D16_UNORM_S8_UINT ? 2u : 4u) : (uint32_t)t->bpb;
        if (!bytes) continue;
        const auto at = reserve((VkDeviceSize)bytes * kLeafW * kLeafRows, std::lcm(bytes, 4u));
        if (at == VK_WHOLE_SIZE) continue;
        const VkImageLayout layout = t->layout;
        const VkImage image = w ? w->image : left_general(cmd, t);
        VkBufferImageCopy rows[kLeafRows]{};
        for (uint32_t y = 0; y < kLeafRows; y++) {
            rows[y].bufferOffset = at + (VkDeviceSize)bytes * kLeafW * y;
            rows[y].imageSubresource = {a.aspect, a.level, a.layer, 1};
            rows[y].imageOffset = {(int32_t)trace.x, (int32_t)(trace.y + y * kLeafStep), 0};
            rows[y].imageExtent = {kLeafW, 1, 1};
        }
        vkCmdCopyImageToBuffer(cmd, image, VK_IMAGE_LAYOUT_GENERAL, r.buffer, kLeafRows, rows);
        if (!w && layout != VK_IMAGE_LAYOUT_GENERAL) texture_transition_layout(cmd, t, layout);
        trace.images.push_back({work_id, t->id, a.layer, a.level, a.aspect, bytes, t->format, at});
    }
    if (op.args && op.args_records && op.args_stride && op.args_stride <= 256 && op.args_stride % 4 == 0) {
        const uint32_t size = std::min(op.args_records, 64u) * op.args_stride;
        const auto at = reserve(size, 4);
        if (at != VK_WHOLE_SIZE) {
            work.args_at = at, work.args_bytes = size;
            const VkBufferCopy c{op.args_offset, at, size};
            vkCmdCopyBuffer(cmd, op.args, r.buffer, 1, &c);
        }
        if (op.count) {
            const auto count_at = reserve(4, 4);
            if (count_at != VK_WHOLE_SIZE) {
                work.count_at = count_at;
                const VkBufferCopy c{op.count_offset, count_at, 4};
                vkCmdCopyBuffer(cmd, op.count, r.buffer, 1, &c);
            }
        }
    }
    if (copying) full_barrier(cmd, "barrier (after the leaf trace)");
}

static void leaf_capture_finished(VkCommandBuffer cmd, const Twin& packed, VkOffset3D first, VkOffset3D end,
                                  uint32_t source_w, uint32_t source_h, int right_parity) {
    const VkDeviceSize size = (VkDeviceSize)packed.width * packed.height * 4;
    if (packed.format != VK_FORMAT_R8G8B8A8_UNORM && packed.format != VK_FORMAT_R8G8B8A8_SRGB) return;
    if (packed.width < 2 || packed.height < 2 || (right_parity < 0 && (packed.width & 1u)) ||
        size > kLeafPresentBytes || !leaf_readback_ready()) return;
    Readback& r = leaf_pending;
    LeafTrace& trace = *r.leaf;
    if (trace.present_w) return;
    trace.present_at = (r.bytes + 3u) & ~VkDeviceSize{3u};
    trace.present_w = packed.width, trace.present_h = packed.height;
    trace.right_parity = right_parity;
    trace.present_left = (uint32_t)first.x * 1280u / source_w, trace.present_right = (uint32_t)end.x * 1280u / source_w;
    trace.present_top = (uint32_t)first.y * 720u / source_h, trace.present_bottom = (uint32_t)end.y * 720u / source_h;
    const VkBufferImageCopy copy{trace.present_at, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {},
                                 {packed.width, packed.height, 1}};
    vkCmdCopyImageToBuffer(cmd, packed.image, VK_IMAGE_LAYOUT_GENERAL, r.buffer, 1, &copy);
    full_barrier(cmd, "barrier (the finished SBS leaf trace)");
    r.bytes = trace.present_at + size;
}

void stereo_eyes_hot_segment(VkCommandBuffer cmd) {
    if (leaf_pending.leaf) leaf_pending.leaf->segment++;
    if (!hot_on()) return;
    if (stereo_eyes_hot_draws()) {   // (per draw: the right eye's picture after the segment's last draw, then nothing more)
        if (hot_seg_frame != cur_frame) hot_seg_frame = cur_frame, hot_seg_no = 0;
        if (hot_last_target) hot_pair_take(cmd, hot_last_target, 1, hot_seg_no + 1, hot_draw_no, hot_last_key, true);
        hot_seg_no++;
        hot_draw_no = 0, hot_last_key = 0, hot_last_target = nullptr;
        hot_seg_images.clear(), hot_seg_reads.clear(), hot_seg_shared.clear(), hot_seg_nprogs = 0, hot_seg_ops = 0;
        hot_seg_depths.clear(), hot_seg_ubos.clear();
        return;
    }
    if (hot_seg_frame != cur_frame) hot_seg_frame = cur_frame, hot_seg_no = 0;
    hot_seg_no++;
    std::vector<const Texture*> list, reads, shared;
    list.swap(hot_seg_images), reads.swap(hot_seg_reads), shared.swap(hot_seg_shared);
    const uint64_t ops = hot_seg_ops;
    hot_seg_ops = 0;
    std::vector<const Texture*> depths;
    std::vector<uint64_t> ubos;
    depths.swap(hot_seg_depths), ubos.swap(hot_seg_ubos);
    // (HOS_STEREO_HOT_DUMP_GO: every segment while the file exists, depth-only ones too: programs, kinds of op, depth targets, the
    // uniform blocks' sizes by stage and slot)
    if (const char* go_path = getenv("HOS_STEREO_HOT_DUMP_GO")) {
        if (FILE* go = fopen(go_path, "rb")) {
            fclose(go);
            char line[1600];
            int k = snprintf(line, sizeof line, "vk: stereo hot: segment frame %llu segment %u: programs", (unsigned long long)cur_frame, hot_seg_no);
            for (int i = 0; i < hot_seg_nprogs && i < 32 && k < 900; i++)
                k += snprintf(line + k, sizeof line - k, " %016llx", (unsigned long long)hot_seg_progs[i]);
            k += snprintf(line + k, sizeof line - k, "; ops %016llx; depth", (unsigned long long)ops);
            for (const Texture* t : depths)
                if (k < 1100) k += snprintf(line + k, sizeof line - k, " #%u %ux%u f%d%s", t->id, t->width, t->height, (int)t->format, twin_of(t) ? " (eye)" : " (shared)");
            k += snprintf(line + k, sizeof line - k, "; ubos");
            for (uint64_t u : ubos)
                if (k < 1550) k += snprintf(line + k, sizeof line - k, " s%u:%u:%#llx", (unsigned)(u >> 56), (unsigned)(u >> 48 & 0xff), (unsigned long long)(u & 0xffffffffffffull));
            logf("%s", line);
        }
    }
    const size_t written = list.size();
    for (const Texture* t : reads)
        if (std::find(list.begin(), list.end(), t) == list.end()) list.push_back(t);
    Readback r;
    r.cmd = cmd, r.marker = true, r.hot = true, r.hot_frame = cur_frame, r.hot_seg = hot_seg_no;
    r.hot_nprogs = hot_seg_nprogs;
    memcpy(r.hot_progs, hot_seg_progs, sizeof r.hot_progs);
    hot_seg_nprogs = 0;
    if (!stereo_eyes_live || list.empty()) return;
    end_pass(cmd);
    if (!hot_make_levels(cmd)) return;
    std::vector<const Texture*> keep;
    for (size_t li = 0; li < list.size(); li++) {
        const Texture* t = list[li];
        const Twin* w = twin_of(t);
        if (!w || !t->image || w->width != t->width || w->height != t->height || !(w->aspect & VK_IMAGE_ASPECT_COLOR_BIT) ||
            !hot_blittable(t->format))
            continue;
        Entry e{};
        e.id = w->id, e.format = t->format;
        snprintf(e.where, sizeof e.where, "%ux%u%s", t->width, t->height, li < written ? "" : " read");
        hot_final(t->width, t->height, e.width, e.height);
        const VkDeviceSize bytes = (VkDeviceSize)e.width * e.height * 8;
        e.left = (r.bytes + 15) & ~VkDeviceSize{15};
        e.right = (e.left + bytes + 15) & ~VkDeviceSize{15};
        r.bytes = e.right + bytes;
        r.entries.push_back(e);
        keep.push_back(t);
    }
    // (HOS_STEREO_HOT_DUMP=<program key>@<folder>: that program's segments from frame 1500, forty at most,
    // their images raw in both eyes)
    // (HOS_STEREO_HOT_DUMP_FROM=<frame>, 1500 by default; HOS_STEREO_HOT_DUMP_EVERY=<n>: every n-th of its segments, 1;
    // a key of ffffffffffffffff: every segment; HOS_STEREO_HOT_DUMP_GO=<file>: only while that file exists;
    // HOS_STEREO_HOT_DUMP_MAX=<n>: at most n dumps, 40)
    static const char* const dump_go = getenv("HOS_STEREO_HOT_DUMP_GO");
    static const int dump_max = getenv("HOS_STEREO_HOT_DUMP_MAX") ? std::max(1, atoi(getenv("HOS_STEREO_HOT_DUMP_MAX"))) : 40;
    static const std::string dump_spec = getenv("HOS_STEREO_HOT_DUMP") ? getenv("HOS_STEREO_HOT_DUMP") : "";
    static const uint64_t dump_from = getenv("HOS_STEREO_HOT_DUMP_FROM") ? strtoull(getenv("HOS_STEREO_HOT_DUMP_FROM"), nullptr, 10) : 1500;
    static const int dump_every = getenv("HOS_STEREO_HOT_DUMP_EVERY") ? std::max(1, atoi(getenv("HOS_STEREO_HOT_DUMP_EVERY"))) : 1;
    static int dump_seen = 0, dumped = 0;
    if (dump_spec.size() > 17 && dump_spec[16] == '@' && cur_frame >= dump_from && dumped < dump_max) {
        const uint64_t want = strtoull(dump_spec.substr(0, 16).c_str(), nullptr, 16);
        bool has = want == ~0ull;
        for (int i = 0; i < r.hot_nprogs; i++) has |= r.hot_progs[i] == want;
        if (has && dump_go) {
            FILE* go = fopen(dump_go, "rb");
            has = go != nullptr;
            if (go) fclose(go);
        }
        if (has && dump_seen++ % dump_every == 0) {
            Readback d;
            d.cmd = cmd, d.marker = true, d.hot_dump = true, d.hot_frame = cur_frame, d.hot_seg = hot_seg_no;
            d.hot_dir = dump_spec.substr(17);
            std::vector<const Texture*> raw;
            for (size_t li = 0; li < list.size(); li++) {
                const Texture* t = list[li];
                const Twin* w = twin_of(t);
                Entry e{};
                if (!w || !t->image || !(w->aspect & VK_IMAGE_ASPECT_COLOR_BIT) ||
                    !texel(t->format, VK_IMAGE_ASPECT_COLOR_BIT, e.stride, e.significant))
                    continue;
                e.id = w->id, e.format = t->format, e.width = t->width, e.height = t->height;
                const uint32_t slices = t->type == VK_IMAGE_TYPE_3D ? std::max(1u, t->depth) : 1u;   // (3D: every slice)
                if (slices > 1) snprintf(e.where, sizeof e.where, "%ux%ux%u%s", t->width, t->height, slices, li < written ? "w" : "r");
                else snprintf(e.where, sizeof e.where, "%ux%u%s", t->width, t->height, li < written ? "w" : "r");
                e.height *= slices;   // (the slices one after another: the file is width x (height x slices))
                const VkDeviceSize bytes = (VkDeviceSize)e.width * e.height * e.stride;
                e.left = (d.bytes + 15) & ~VkDeviceSize{15};
                e.right = (e.left + bytes + 15) & ~VkDeviceSize{15};
                d.bytes = e.right + bytes;
                d.entries.push_back(e);
                raw.push_back(t);
            }
            if (!d.entries.empty() &&
                create_buffer(d.bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, true, d.buffer, d.allocation, &d.map) && d.map) {
                end_pass(cmd);
                full_barrier(cmd, "barrier (before the hot dump)");
                for (size_t i = 0; i < raw.size(); i++) {
                    const uint32_t slices = raw[i]->type == VK_IMAGE_TYPE_3D ? std::max(1u, raw[i]->depth) : 1u;
                    VkBufferImageCopy c{d.entries[i].left, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {}, {raw[i]->width, raw[i]->height, slices}};
                    vkCmdCopyImageToBuffer(cmd, left_general(cmd, raw[i]), VK_IMAGE_LAYOUT_GENERAL, d.buffer, 1, &c);
                    c.bufferOffset = d.entries[i].right;
                    vkCmdCopyImageToBuffer(cmd, twin_of(raw[i])->image, VK_IMAGE_LAYOUT_GENERAL, d.buffer, 1, &c);
                }
                full_barrier(cmd, "barrier (the hot dump)");
                dumped++;
                // (what the segment ran and read: its programs, its eye images, and the images it read with no twin)
                char line[1600];
                int k = snprintf(line, sizeof line, "vk: stereo hot: dump frame %llu segment %u: programs",
                                 (unsigned long long)cur_frame, hot_seg_no);
                for (int i = 0; i < r.hot_nprogs && i < 32 && k < 1400; i++)
                    k += snprintf(line + k, sizeof line - k, " %016llx", (unsigned long long)r.hot_progs[i]);
                k += snprintf(line + k, sizeof line - k, "; ops %016llx; shared reads:", (unsigned long long)ops);
                for (const Texture* t : shared)
                    if (k < 1550) k += snprintf(line + k, sizeof line - k, " #%u %ux%ux%u f%d", t->id, t->width, t->height, t->depth, (int)t->format);
                logf("%s", line);
                readbacks.push_back(std::move(d));
            }
        }
    }
    if (r.entries.empty()) return;
    if (!create_buffer(r.bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, true, r.buffer, r.allocation, &r.map) || !r.map) return;
    full_barrier(cmd, "barrier (before the hot trace)");
    for (size_t i = 0; i < keep.size(); i++) {
        const Texture* t = keep[i];
        hot_reduce(cmd, t->image, t->width, t->height, r.buffer, r.entries[i].left);
        hot_reduce(cmd, twin_of(t)->image, t->width, t->height, r.buffer, r.entries[i].right);
    }
    readbacks.push_back(std::move(r));
}

bool stereo_eyes_images_unsafe() { return images_unsafe; }

// (the fog's first pass, STEREO_FOG_PROG, always an eye's own; the three after it read what it writes. Where no floor mist is
// drawn the four read no eye image but their own volumes: those twins gone after 120 frames of a menu, nothing made them again
// and the right eye was shown the left eye's fog, at the greatest depth. HOS_STEREO_FOG_ROOT=0: as before)
static bool fog_root(uint64_t key) {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_FOG_ROOT");
        return !(e && *e && !strcmp(e, "0"));
    }();
    return on && key == STEREO_FOG_PROG;
}

bool stereo_eyes_dispatch_left(VkCommandBuffer cmd, uint64_t key, bool right_runs) {
    if (!stereo_eyes_live || stereo_eye_right) return false;
    if (key == STEREO_FOG_TABLE_PROG) fog_table = FogTable{};   // (a new table: the one before is no longer the scene's)
    bool eye = false;
    eye |= right_runs && fog_root(key);   // (a pass the right eye rejects would leave its twins stale)
    for (const NotedImage& n : noted_images) eye |= twin_of(n.t) != nullptr;
    if (!eye) {
        writes_open = false;   // (no right-eye run: nothing to keep)
        return false;
    }
    for (const NotedImage& n : noted_images)   // (all of them or none: a twin of one output and not another would go stale)
        if (n.written && !twin_of(n.t) && !can_twin(n.t)) {
            writes_open = false;
            stereo_eyes_skipped("a dispatch writes an image no twin can be made for", key);
            return false;
        }
    for (const NotedImage& n : noted_images)   // (what it writes is per eye from here on, seeded before the left eye writes it)
        if (n.written && !stereo_eyes_twin(cmd, n.t)) {
            writes_open = false;
            stereo_eyes_skipped("a dispatch's output twin could not be made", key);
            return false;
        }
    // (the storage it writes, as it was before the left eye's run: the right eye's run starts from it, eye_close)
    writes_open = false;
    if (!noted.empty() && right_runs) {   // (a right eye that rejects the dispatch starts from nothing: the loops would only move bytes back)
        VkDeviceSize total = 0;
        for (const Range& r : noted) total += (r.size + 15) & ~VkDeviceSize{15};
        Scratch sc;
        if (!take_scratch(total, sc)) {
            stereo_eyes_skipped("no scratch for a dispatch's storage before the left eye's run", key);
            return false;
        }
        GprofSpan span(cmd, "stereo dispatch storage kept");
        full_barrier(cmd, "barrier (before the storage a dispatch writes is kept for the right eye)");
        VkDeviceSize at = 0;
        for (const Range& r : noted) {
            const VkBufferCopy c{r.offset, at, r.size};
            vkCmdCopyBuffer(cmd, r.buffer, sc.buffer, 1, &c);
            at += (r.size + 15) & ~VkDeviceSize{15};
        }
        full_barrier(cmd, "barrier (the storage a dispatch writes, kept for the right eye)");
        pre_left = noted, pre_in = sc.buffer;
    }
    dispatch_pending = true;
    left_dispatch = key;
    st_dispatches++;
    return true;
}

void stereo_eyes_right_inputs(VkCommandBuffer cmd) {
    if (pre_left.empty()) return;
    VkDeviceSize total = 0;
    for (const Range& r : pre_left) total += (r.size + 15) & ~VkDeviceSize{15};
    Scratch sc;
    if (!take_scratch(total, sc)) {
        logf("vk: stereo eyes: no scratch for the left eye's storage: the right eye's dispatch reads it");
        pre_left.clear();
        return;
    }
    GprofSpan span(cmd, "stereo right dispatch inputs");
    full_barrier(cmd, "barrier (before the right eye's dispatch inputs)");
    // (the left eye's results kept, then the storage as it was before them put in place: two passes with a barrier between,
    // as a range is read by the first copy and written by the second, and ranges can overlap)
    VkDeviceSize at = 0;
    for (const Range& r : pre_left) {
        const VkBufferCopy keep{r.offset, at, r.size};
        vkCmdCopyBuffer(cmd, r.buffer, sc.buffer, 1, &keep);
        at += (r.size + 15) & ~VkDeviceSize{15};
    }
    full_barrier(cmd, "barrier (the left eye's dispatch results kept)");
    at = 0;
    for (const Range& r : pre_left) {
        const VkBufferCopy back{at, r.offset, r.size};
        vkCmdCopyBuffer(cmd, pre_in, r.buffer, 1, &back);
        at += (r.size + 15) & ~VkDeviceSize{15};
    }
    full_barrier(cmd, "barrier (the right eye's dispatch inputs)");
    post_in = sc.buffer;
}

void stereo_eyes_left_results(VkCommandBuffer cmd) {
    if (pre_left.empty()) return;
    if (post_in) {
        GprofSpan span(cmd, "stereo left dispatch results");
        full_barrier(cmd, "barrier (before the left eye's dispatch results are put back)");
        VkDeviceSize at = 0;
        for (const Range& r : pre_left) {
            const VkBufferCopy c{at, r.offset, r.size};
            vkCmdCopyBuffer(cmd, post_in, r.buffer, 1, &c);
            at += (r.size + 15) & ~VkDeviceSize{15};
        }
        full_barrier(cmd, "barrier (the left eye's dispatch results put back)");
    }
    pre_left.clear(), pre_in = post_in = VK_NULL_HANDLE;
}

void stereo_eyes_dispatch_right(uint64_t key) { right_dispatch = key; }

/// (the ranges' bytes to or from one scratch buffer, packed as stereo_eyes_dispatch_left packs them; barriers are the caller's)
static void aa_edges_copy(VkCommandBuffer cmd, VkBuffer scratch, bool to_scratch) {
    VkDeviceSize at = 0;
    for (const Range& r : aa_edges.ranges) {
        const VkBufferCopy c{to_scratch ? r.offset : at, to_scratch ? at : r.offset, r.size};
        vkCmdCopyBuffer(cmd, to_scratch ? r.buffer : scratch, to_scratch ? scratch : r.buffer, 1, &c);
        at += (r.size + 15) & ~VkDeviceSize{15};
    }
}

static bool aa_edges_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_AA_EDGES");
        return !(e && *e && !strcmp(e, "0"));
    }();
    return on;
}

void stereo_eyes_aa_edges_in(VkCommandBuffer cmd) {
    const uint64_t key = std::exchange(left_dispatch, 0);
    right_dispatch = 0;
    if (key != kAaWeightsProg || aa_edges.ranges.empty()) return;
    VkDeviceSize total = 0;
    for (const Range& r : aa_edges.ranges) total += (r.size + 15) & ~VkDeviceSize{15};
    Scratch sc;
    if (aa_edges.frame != cur_frame || !take_scratch(total, sc)) {   // (an earlier frame's scratch is no longer ours)
        aa_edges.ranges.clear();
        return;
    }
    GprofSpan span(cmd, "stereo right edge list");
    full_barrier(cmd, "barrier (before the right eye's edge list)");
    aa_edges_copy(cmd, sc.buffer, true);
    full_barrier(cmd, "barrier (the left eye's edge list kept)");
    aa_edges_copy(cmd, aa_edges.right, false);
    full_barrier(cmd, "barrier (the right eye's edge list in place)");
    aa_edges.left = sc.buffer;
}

void stereo_eyes_aa_edges_out(VkCommandBuffer cmd) {
    const uint64_t ran = std::exchange(right_dispatch, 0);
    if (aa_edges.left) {
        GprofSpan span(cmd, "stereo left edge list");
        full_barrier(cmd, "barrier (before the left eye's edge list is put back)");
        aa_edges_copy(cmd, aa_edges.left, false);
        full_barrier(cmd, "barrier (the left eye's edge list put back)");
        aa_edges.left = VK_NULL_HANDLE;
        aa_edges.ranges.clear();
        return;
    }
    if (ran != kAaEdgesProg || !post_in || !aa_edges_on()) return;
    VkDeviceSize total = 0;
    for (const Range& r : pre_left) total += (r.size + 15) & ~VkDeviceSize{15};
    Scratch sc;
    aa_edges.ranges.clear();
    if (total > kAaEdgesMax || !take_scratch(total, sc)) return;   // (the weights read the left eye's list, as before)
    GprofSpan span(cmd, "stereo right edge list kept");
    aa_edges.ranges = pre_left, aa_edges.right = sc.buffer, aa_edges.frame = cur_frame;
    full_barrier(cmd, "barrier (before the right eye's edge list is kept)");
    aa_edges_copy(cmd, sc.buffer, true);   // (stereo_eyes_left_results starts with a full barrier)
}

static bool fog_table_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_FOG_TABLE");
        return !(e && *e && !strcmp(e, "0"));
    }();
    return on;
}

static void fog_table_copy(VkCommandBuffer cmd, VkBuffer scratch, bool to_scratch) {
    const VkDeviceSize at = fog_table.range.offset;
    const VkBufferCopy c{to_scratch ? at : 0, to_scratch ? 0 : at, fog_table.range.size};
    vkCmdCopyBuffer(cmd, to_scratch ? fog_table.range.buffer : scratch, to_scratch ? scratch : fog_table.range.buffer, 1, &c);
}

bool stereo_eyes_fog_table_in(VkCommandBuffer cmd, VkBuffer buffer, VkDeviceSize at) {
    // (an earlier frame's scratch is no longer ours)
    if (!fog_table.right || fog_table.left || fog_table.frame != cur_frame || fog_table.range.buffer != buffer || fog_table.range.offset != at)
        return false;
    Scratch sc;
    if (!take_scratch(fog_table.range.size, sc)) return false;
    GprofSpan span(cmd, "stereo right fog table");
    full_barrier(cmd, "barrier (before the right eye's fog table)");
    fog_table_copy(cmd, sc.buffer, true);
    full_barrier(cmd, "barrier (the left eye's fog table kept)");
    fog_table_copy(cmd, fog_table.right, false);
    full_barrier(cmd, "barrier (the right eye's fog table in place)");
    fog_table.left = sc.buffer;
    static bool told = false;
    if (!std::exchange(told, true))
        logf("vk: stereo: the right eye's fog skips cells by its own tile depths from frame %llu", (unsigned long long)cur_frame);
    return true;
}

void stereo_eyes_fog_table_out(VkCommandBuffer cmd) {
    if (fog_table.left) {
        GprofSpan span(cmd, "stereo left fog table");
        full_barrier(cmd, "barrier (before the left eye's fog table is put back)");
        fog_table_copy(cmd, fog_table.left, false);
        full_barrier(cmd, "barrier (the left eye's fog table put back)");
        fog_table.left = VK_NULL_HANDLE;
        return;
    }
    if (right_dispatch != STEREO_FOG_TABLE_PROG || !post_in || !fog_table_on()) return;
    for (const Range& r : pre_left) {   // (the scene buffer, bound whole and from its start)
        if (r.size < STEREO_FOG_TABLE_AT + STEREO_FOG_TABLE_BYTES || r.size > STEREO_FOG_SCENE_MAX) continue;
        Scratch sc;
        if (!take_scratch(STEREO_FOG_TABLE_BYTES, sc)) return;   // (the fog skips no cell, as with no table)
        GprofSpan span(cmd, "stereo right fog table kept");
        fog_table = FogTable{{r.buffer, r.offset + STEREO_FOG_TABLE_AT, STEREO_FOG_TABLE_BYTES}, sc.buffer, VK_NULL_HANDLE, cur_frame};
        full_barrier(cmd, "barrier (before the right eye's fog table is kept)");
        fog_table_copy(cmd, sc.buffer, true);   // (stereo_eyes_left_results starts with a full barrier)
        return;
    }
}

bool stereo_eyes_take_dispatch() {
    const bool was = dispatch_pending;
    dispatch_pending = false;
    return was;
}

bool stereo_eyes_allow_globals() { return allow_globals; }
bool stereo_eyes_allow_global_draws() { return stereo_eyes_mode() ? global_policy() >= 1 : allow_globals; }
// (a dispatch's global stores can go through the page table only with RX_VK_FOLLOW_STORES: then nothing can put them back)
bool stereo_eyes_allow_global_dispatches() {
    return stereo_eyes_mode() ? global_policy() >= 1 && !stores_followed() : allow_globals;
}
bool stereo_eyes_globals_saved() { return stereo_eyes_live && !stores_followed() && global_policy() >= 1; }
bool stereo_eyes_globals_all() { return global_policy() == 2; }

int stereo_eyes_vrs_wanted() {
    static const int r = [] {
        const char* e = getenv("RX_VK_STEREO_VRS");
        if (e && *e && !strcmp(e, "0")) return 0;
        return stereo_vrs_rate(stereo_eyes_mode());
    }();
    return r;
}
void stereo_eyes_vrs_device(bool on) {
    vrs_device = on;
    if (stereo_eyes_vrs_wanted())
        logf("vk: stereo: shading rate matched to the output: %s", on ? (stereo_eyes_vrs_wanted() == 1 ? "2x1 in each eye's main view"
                                                                                                        : "1x2 in each eye's main view")
                                                                       : "the device has no pipeline fragment shading rate: off");
}
int stereo_eyes_vrs_rate() { return vrs_device ? stereo_eyes_vrs_wanted() : 0; }
int stereo_eyes_draw_rate(const Texture* color0, const Texture* depth, uint32_t width, uint32_t height, bool see_through) {
    const int r = stereo_eyes_vrs_rate();
    if (!r || !stereo_eyes_live) return 0;
    const Texture* t = color0 ? color0 : depth;
    if (!stereo_vrs_draw(r, t && twin_of(t), width, height, main_w, main_h, color0 && color0 == hud_picture, packed_w,
                         packed_h, see_through))
        return 0;
    st_vrs_draws++;
    return r;
}

// (HOS_STEREO_HUD_TRACE=<frame>: the first frame from then; HOS_STEREO_HUD_TRACE_FILE=<path>: the frame after the file
// appeared, which is then removed (a script traces the moment it wants). 0: none)
uint64_t hud_trace_at() {
    static const char* const e = getenv("HOS_STEREO_HUD_TRACE");
    static uint64_t at = e && *e ? strtoull(e, nullptr, 10) : 0;
    static const char* const f = getenv("HOS_STEREO_HUD_TRACE_FILE");
    static uint64_t checked = UINT64_MAX;
    if (f && *f && checked != cur_frame) {
        checked = cur_frame;
        if (FILE* t = fopen(f, "rb")) {
            fclose(t);
            std::remove(f);
            at = cur_frame + 1;
            logf("vk: stereo: hud trace asked for frame %llu", (unsigned long long)at);
        }
    }
    return at;
}
bool hud_tracing() {   // (this frame is the one traced)
    const uint64_t at = hud_trace_at();
    return at && cur_frame == at;
}

bool stereo_eyes_hud_tracing() { return hud_tracing(); }

namespace { bool skin_line(const std::string& s); }   // (HOS_STEREO_SKIN_PROBE, below)
bool stereo_eyes_draw_left(VkCommandBuffer cmd, const Texture* const* colors, int n, const Texture* depth, uint64_t key,
                           const char* blocks) {
    if (!stereo_eyes_live || stereo_eye_right) return false;
    {   // (the traced frame's left-eye draws into a target 240 or more wide: target, what they sample, after the HUD's mark or not)
        if (hud_tracing() && n && colors[0] && colors[0]->width >= 240) {
            char line[600];
            int k = snprintf(line, sizeof line, "vk: stereo: hud trace %s %016llx into #%u %ux%u%s samples", hud_picture ? "after" : "before", (unsigned long long)key,
                             n && colors[0] ? colors[0]->id : 0u, n && colors[0] ? colors[0]->width : 0u,
                             n && colors[0] ? colors[0]->height : 0u, n && colors[0] && twin_of(colors[0]) ? " (eye)" : "");
            for (const NotedImage& m : graphics_images)
                if (m.t && k < 560) k += snprintf(line + k, sizeof line - k, " #%u %ux%u%s", m.t->id, m.t->width, m.t->height, twin_of(m.t) ? "(eye)" : "");
            logf("%s%s%s", line, blocks && *blocks ? "; blocks" : "", blocks ? blocks : "");
        }
    }
    bool reads = n && stereo_eyes_mirror_target(colors[0]), all_eye = true;   // (a mirror's picture: the right eye's own too)
    for (const NotedImage& m : graphics_images) reads |= twin_of(m.t) != nullptr;
    for (int i = 0; i < n; i++) all_eye &= !colors[i] || twin_of(colors[i]) != nullptr;
    all_eye &= !depth || twin_of(depth) != nullptr;
    if (stereo_skin_probe(key)) {   // (HOS_STEREO_SKIN_PROBE: why a draw's targets became eye images or did not)
        char b[200];
        snprintf(b, sizeof b, "left draw %016llx into #%u at %#llx format %d%s: %zu images noted, %s an eye image read; targets all eye: %s", (unsigned long long)key,
                 n && colors[0] ? colors[0]->id : 0u, n && colors[0] ? (unsigned long long)colors[0]->gpu : 0ull, n && colors[0] ? (int)colors[0]->format : 0,
                 n && colors[0] && twin_of(colors[0]) ? " (eye)" : "", graphics_images.size(),
                 reads ? "" : "NOT", all_eye ? "yes" : "no");
        skin_line(b);
    }
    if (!reads) return false;
    if (all_eye) return false;   // (an eye segment already: it is replayed as one)
    for (int i = 0; i < n; i++)
        if (colors[i] && !twin_of(colors[i]) && !can_twin(colors[i])) return stereo_eyes_skipped("a draw that reads an eye image into a target no twin can be made for", key), false;
    if (depth && !twin_of(depth) && !can_twin(depth))
        return stereo_eyes_skipped("a draw that reads an eye image into a depth target no twin can be made for", key), false;
    for (int i = 0; i < n; i++)
        if (colors[i] && !stereo_eyes_twin(cmd, colors[i])) return false;
    if (depth && !stereo_eyes_twin(cmd, depth)) return false;
    segment_request = true;
    return true;
}

bool stereo_eyes_take_segment() {
    const bool was = segment_request;
    segment_request = false;
    return was;
}

// ---- Stereo 3D sidecar for pre-rendered movies (host/nn_video.c: a Full-SBS AV1 WebM, 3840 x 1080 NV12) ----
// The movie target is the 2560 x 1440 RGBA8 picture the game's movie upscale writes and its draws sample. Before the first
// draw that samples it while a movie is on screen with a sidecar frame, the sidecar's left eye is written into the target and
// its right eye into the target's right-eye twin (movie_stereo_inject, from draw through stereo_eyes_movie_draw). The right
// eye's replay then follows the game's draws from there: each one that samples the target writes its twin, so the title
// logo, the menus, the prompts, subtitles and fades reach both eyes at screen depth. Each eye is the sidecar's own: no
// comparison with the game's pixels decides anything.
struct MovieStereo {
    static constexpr uint32_t kSbsW = 3840, kSbsH = 1080;
    static constexpr VkDeviceSize kYBytes = (VkDeviceSize)kSbsW * kSbsH;
    static constexpr VkDeviceSize kUvBytes = (VkDeviceSize)kSbsW * (kSbsH / 2);
    static constexpr VkDeviceSize kFrameBytes = kYBytes + kUvBytes;
    static constexpr int kStageRing = 4;

    bool init_tried = false, ready = false;
    VkDescriptorSetLayout dsl = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline pipe = VK_NULL_HANDLE;

    Twin y_img, uv_img;   // (the sidecar's planes: R8 and R8G8, GENERAL)
    VkImageView y_view = VK_NULL_HANDLE, uv_view = VK_NULL_HANDLE;
    Scratch stage[kStageRing];
    void* stage_map[kStageRing] = {};
    uint32_t stage_idx = 0;
    uint64_t last_seq = 0;    // (the sidecar frame the planes hold)
    bool frame_on = false;    // (this frame: a movie target took the sidecar, so the present packs the twins; frame end clears it)
    uint32_t logged_target = 0;
    std::mutex mu;            // (the draws of a frame may be recorded on several threads)
};
MovieStereo movie_st;

void movie_stereo_release() {
    auto& m = movie_st;
    std::lock_guard<std::mutex> lk(m.mu);
    m.last_seq = 0, m.frame_on = false, m.logged_target = 0;
    if (m.y_view) vkDestroyImageView(dev.device, m.y_view, nullptr), m.y_view = VK_NULL_HANDLE;
    if (m.uv_view) vkDestroyImageView(dev.device, m.uv_view, nullptr), m.uv_view = VK_NULL_HANDLE;
    if (m.y_img.image) destroy_twin(m.y_img), m.y_img = Twin{};
    if (m.uv_img.image) destroy_twin(m.uv_img), m.uv_img = Twin{};
    for (int i = 0; i < MovieStereo::kStageRing; i++) {
        if (m.stage[i].buffer) destroy_buffer(m.stage[i].buffer, m.stage[i].allocation), m.stage[i] = Scratch{};
        m.stage_map[i] = nullptr;
    }
    if (m.pipe) vkDestroyPipeline(dev.device, m.pipe, nullptr), m.pipe = VK_NULL_HANDLE;
    if (m.layout) vkDestroyPipelineLayout(dev.device, m.layout, nullptr), m.layout = VK_NULL_HANDLE;
    if (m.dsl) vkDestroyDescriptorSetLayout(dev.device, m.dsl, nullptr), m.dsl = VK_NULL_HANDLE;
    m.init_tried = m.ready = false;
}

// (push descriptors, as movie_upscale: the four bindings are set at each dispatch, none is shared between recordings)
bool movie_stereo_init() {
    auto& m = movie_st;
    if (m.init_tried) return m.ready;
    m.init_tried = true;
    if (!dev.push_descriptor || !vkCmdPushDescriptorSetKHR) return false;
    VkDescriptorSetLayoutBinding b[4]{};
    b[0] = {0, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    b[1] = {1, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    b[2] = {2, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    b[3] = {3, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo dci{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    dci.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    dci.bindingCount = 4, dci.pBindings = b;
    if (vkCreateDescriptorSetLayout(dev.device, &dci, nullptr, &m.dsl) != VK_SUCCESS) return false;
    VkPushConstantRange pcr{VK_SHADER_STAGE_COMPUTE_BIT, 0, 16};
    VkPipelineLayoutCreateInfo lci{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    lci.setLayoutCount = 1, lci.pSetLayouts = &m.dsl, lci.pushConstantRangeCount = 1, lci.pPushConstantRanges = &pcr;
    if (vkCreatePipelineLayout(dev.device, &lci, nullptr, &m.layout) != VK_SUCCESS) return false;
    VkShaderModuleCreateInfo sci{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    const auto spv = BUILTIN_SPV(STEREO_MOVIE_WARP_COMP_SPV);
    sci.codeSize = spv.size, sci.pCode = spv.code;
    VkShaderModule mod = VK_NULL_HANDLE;
    if (extern_guarded_shader_module(&sci, &mod) != VK_SUCCESS || !mod) return false;
    VkComputePipelineCreateInfo pci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    pci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, mod, "main", nullptr};
    pci.layout = m.layout;
    const VkResult pr = texture_compute_pipeline(pci, m.pipe);
    vkDestroyShaderModule(dev.device, mod, nullptr);
    if (pr != VK_SUCCESS) return false;
    m.ready = true;
    return true;
}

// The sidecar's planes: made on first use, and the host's newest frame copied into them when it is new. False: no sidecar
// frame is active now (absent, late, or not decoded), so nothing is injected this time
bool movie_stereo_planes(VkCommandBuffer cmd) {
    auto& m = movie_st;
    uint64_t probe = m.last_seq;
    int sw = 0, sh = 0;
    if (!host->movie_sbs_copy(&probe, &sw, &sh, nullptr, nullptr)) return false;
    if (sw != (int)MovieStereo::kSbsW || sh != (int)MovieStereo::kSbsH) return false;
    if (!m.y_img.image || !m.uv_img.image) {
        auto make_plane = [&](Twin& t, VkImageView& v, VkFormat fmt, uint32_t pw, uint32_t ph) -> bool {
            VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
            ci.imageType = VK_IMAGE_TYPE_2D, ci.format = fmt, ci.extent = {pw, ph, 1};
            ci.mipLevels = ci.arrayLayers = 1, ci.samples = VK_SAMPLE_COUNT_1_BIT;
            ci.usage = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
            if (!create_image(ci, t.image, t.allocation)) return false;
            t.format = fmt, t.aspect = VK_IMAGE_ASPECT_COLOR_BIT, t.width = pw, t.height = ph;
            VkImageViewCreateInfo vci{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
            vci.image = t.image, vci.viewType = VK_IMAGE_VIEW_TYPE_2D, vci.format = fmt;
            vci.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
            return vkCreateImageView(dev.device, &vci, nullptr, &v) == VK_SUCCESS;
        };
        if (!make_plane(m.y_img, m.y_view, VK_FORMAT_R8_UNORM, MovieStereo::kSbsW, MovieStereo::kSbsH) ||
            !make_plane(m.uv_img, m.uv_view, VK_FORMAT_R8G8_UNORM, MovieStereo::kSbsW / 2, MovieStereo::kSbsH / 2))
            return false;
        for (int i = 0; i < MovieStereo::kStageRing; i++) {
            if (!create_buffer(MovieStereo::kFrameBytes, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, true, m.stage[i].buffer,
                               m.stage[i].allocation, &m.stage_map[i]) || !m.stage_map[i])
                return false;
            m.stage[i].size = MovieStereo::kFrameBytes;
        }
        end_pass(cmd);
        VkImageMemoryBarrier2 bs[2]{};
        VkImage imgs[2] = {m.y_img.image, m.uv_img.image};
        for (int i = 0; i < 2; i++) {
            bs[i] = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
            bs[i].dstStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT, bs[i].dstAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
            bs[i].oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, bs[i].newLayout = VK_IMAGE_LAYOUT_GENERAL;
            bs[i].srcQueueFamilyIndex = bs[i].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            bs[i].image = imgs[i], bs[i].subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        }
        VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
        di.imageMemoryBarrierCount = 2, di.pImageMemoryBarriers = bs;
        vkCmdPipelineBarrier2(cmd, &di);
    }
    const uint32_t si = m.stage_idx % MovieStereo::kStageRing;
    uint8_t* dst = static_cast<uint8_t*>(m.stage_map[si]);
    const int rc = host->movie_sbs_copy(&m.last_seq, &sw, &sh, dst, dst + MovieStereo::kYBytes);
    if (rc == 0) return false;
    if (rc == 2) {   // (a new frame: copied into the staging slot by the host; its planes uploaded in this recording)
        m.stage_idx++;
        flush_mapped(m.stage[si].allocation, MovieStereo::kFrameBytes);
        end_pass(cmd);
        full_barrier(cmd, "barrier (before the movie sidecar's NV12 upload)");
        const VkBufferImageCopy cy{0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {MovieStereo::kSbsW, MovieStereo::kSbsH, 1}};
        const VkBufferImageCopy cuv{MovieStereo::kYBytes, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                                    {MovieStereo::kSbsW / 2, MovieStereo::kSbsH / 2, 1}};
        vkCmdCopyBufferToImage(cmd, m.stage[si].buffer, m.y_img.image, VK_IMAGE_LAYOUT_GENERAL, 1, &cy);
        vkCmdCopyBufferToImage(cmd, m.stage[si].buffer, m.uv_img.image, VK_IMAGE_LAYOUT_GENERAL, 1, &cuv);
        full_barrier(cmd, "barrier (the movie sidecar's NV12 upload)");
    }
    return true;
}

// The movie target's left eye and right eye from the sidecar, written into the target and its twin before a draw samples it.
// False: not a movie frame with a sidecar frame, or no twin or pipeline: the target stays the game's picture (both eyes)
bool movie_stereo_inject(VkCommandBuffer cmd, const Texture* target) {
    if (!host || !host->movie_state || !host->movie_sbs_copy || !target || !target->image) return false;
    // (each reason a movie target is passed over said once in the log, stereo_eyes_uncovered: what the right eye misses)
    if (target->width != 2560 || target->height != 1440) return false;
    if (target->format != VK_FORMAT_R8G8B8A8_UNORM || !(target->usage & VK_IMAGE_USAGE_STORAGE_BIT))
        return stereo_eyes_uncovered("movie: the 2560x1440 target is not RGBA8 with storage use", target), false;
    char name[64] = "";
    int64_t pts = 0;
    if (!host->movie_state(name, sizeof name, &pts))
        return stereo_eyes_uncovered("movie: a 2560x1440 target sampled, but the host says no movie plays", target), false;
    auto& m = movie_st;
    std::lock_guard<std::mutex> lk(m.mu);
    if (!movie_stereo_init()) return stereo_eyes_uncovered("movie: the sidecar's warp pipeline was not made", target), false;
    if (!movie_stereo_planes(cmd))
        return stereo_eyes_uncovered("movie: no sidecar frame at a movie draw (absent, late or not decoded)", target), false;
    Texture* t = const_cast<Texture*>(target);
    if (!stereo_eyes_twin(cmd, t))   // (the right eye's twin: made if it is not, then written below)
        return stereo_eyes_uncovered("movie: no twin for the movie target", target), false;
    nvn_tex nt{};   // (the target's own descriptor: texture_view takes its storage view, cached on the texture)
    nt.d = t->d, nt.L = t->L, nt.gpu = t->gpu;
    const VkImageView left = texture_view(t, &nt, nullptr, VK_IMAGE_VIEW_TYPE_2D, ViewUse::Storage, nullptr, VK_FORMAT_R8G8B8A8_UNORM);
    const VkImageView right = stereo_eyes_twin_view(t, VK_IMAGE_VIEW_TYPE_2D, VK_FORMAT_R8G8B8A8_UNORM, VK_IMAGE_ASPECT_COLOR_BIT,
                                                    0, 1, 0, 1, VkComponentMapping{}, VK_IMAGE_USAGE_STORAGE_BIT);
    if (!left || !right) return stereo_eyes_uncovered("movie: no storage view of the target or its twin", target), false;
    end_pass(cmd);
    full_barrier(cmd, "barrier (before the movie sidecar's split)");   // (after the target's last writer, the upscale)
    const VkDescriptorImageInfo ii[4] = {
        {VK_NULL_HANDLE, m.y_view, VK_IMAGE_LAYOUT_GENERAL},
        {VK_NULL_HANDLE, m.uv_view, VK_IMAGE_LAYOUT_GENERAL},
        {VK_NULL_HANDLE, left, VK_IMAGE_LAYOUT_GENERAL},
        {VK_NULL_HANDLE, right, VK_IMAGE_LAYOUT_GENERAL},
    };
    VkWriteDescriptorSet wr[4]{};
    for (uint32_t i = 0; i < 4; i++) {
        wr[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        wr[i].dstBinding = i, wr[i].descriptorCount = 1;
        wr[i].descriptorType = i < 2 ? VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE : VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        wr[i].pImageInfo = &ii[i];
    }
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, m.pipe);
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, m.layout, 0, 4, wr);
    const uint32_t pc[4] = {t->width, t->height, MovieStereo::kSbsW / 2, MovieStereo::kSbsH};
    vkCmdPushConstants(cmd, m.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof pc, pc);
    vkCmdDispatch(cmd, (t->width + 7) / 8, (t->height + 7) / 8, 1);
    descriptors_disturbed();
    full_barrier(cmd, "barrier (after the movie sidecar's split)");
    texture_written(t, "the movie sidecar's split");
    m.frame_on = true;
    if (m.logged_target != t->id) {
        m.logged_target = t->id;
        logf("vk: stereo: movie #%u %ux%u: the sidecar of %s (%.3f s) in both eyes, its right eye into the right eye's twin", t->id,
             t->width, t->height, name, (double)pts / 1e9);
    }
    return true;
}

// (vk_draw.cpp draw, the left eye, before stereo_eyes_draw_left) a movie target this draw samples: see movie_stereo_inject
void stereo_eyes_movie_draw(VkCommandBuffer cmd) {
    if (!stereo_eyes_live || stereo_eye_right) return;
    for (const NotedImage& n : graphics_images) {
        if (n.t && n.written && n.t->width == 2560 && n.t->height == 1440)
            stereo_eyes_uncovered("movie: a 2560x1440 image this draw writes, not a movie target it samples", n.t);
        if (n.t && !n.written && n.t->width == 2560 && n.t->height == 1440 && movie_stereo_inject(cmd, n.t)) return;
    }
}

namespace {
/// The packing's filter (shaders/stereo_scale.comp), for the two formats the game presents: RGBA8, and RGB10A2 with Native HDR.
/// The presenting thread's alone
struct PackScale {
    bool tried = false, made = false, pipe_tried[2]{}, told = false;
    VkDescriptorSetLayout set = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline pipe[2]{};   // [RGB10A2]
};
PackScale pack_filter;

bool pack_scale_init(int rgb10) {
    PackScale& p = pack_filter;
    if (!p.tried) {
        p.tried = true;
        if (!dev.push_descriptor || !vkCmdPushDescriptorSetKHR) return false;
        VkDescriptorSetLayoutBinding b[2]{};
        b[0] = {0, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        b[1] = {1, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
        li.bindingCount = 2, li.pBindings = b;
        if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &p.set) != VK_SUCCESS) return false;
        const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(StereoScale)};
        VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        pi.setLayoutCount = 1, pi.pSetLayouts = &p.set, pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
        if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &p.layout) != VK_SUCCESS) return false;
        p.made = true;
    }
    if (!p.made) return false;
    if (!p.pipe_tried[rgb10]) {
        p.pipe_tried[rgb10] = true;
        const BuiltinSpv spv = rgb10 ? BUILTIN_SPV(STEREO_SCALE_RGB10_COMP_SPV) : BUILTIN_SPV(STEREO_SCALE_COMP_SPV);
        VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        mi.codeSize = spv.size, mi.pCode = spv.code;
        VkShaderModule m = VK_NULL_HANDLE;
        if (extern_guarded_shader_module(&mi, &m) != VK_SUCCESS || !m) return false;
        VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, m, "main", nullptr};
        ci.layout = p.layout;
        if (texture_compute_pipeline(ci, p.pipe[rgb10]) != VK_SUCCESS) p.pipe[rgb10] = VK_NULL_HANDLE;
        vkDestroyShaderModule(dev.device, m, nullptr);
    }
    return p.pipe[rgb10] != VK_NULL_HANDLE;
}

/// Whether the filter writes pictures of this format (the packed picture and the interlaced halves then ask for storage)
bool pack_scale_format(VkFormat format) {
    static const bool off = getenv("RX_VK_STEREO_PACK_FILTER") && !strcmp(getenv("RX_VK_STEREO_PACK_FILTER"), "0");
    if (off || (format != VK_FORMAT_R8G8B8A8_UNORM && format != VK_FORMAT_A2B10G10R10_UNORM_PACK32)) return false;
    if (format == VK_FORMAT_A2B10G10R10_UNORM_PACK32 && !dev.features.shaderStorageImageExtendedFormats) return false;
    VkFormatProperties props{};
    vkGetPhysicalDeviceFormatProperties(dev.physical, format, &props);
    const VkFormatFeatureFlags need = VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT | VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT;
    return (props.optimalTilingFeatures & need) == need;
}

/// The picture between the filter's two steps, made again when it is another size; nullptr: no memory for it. The two by turns, as a
/// packing scales two halves with no barrier between them: with no right eye both are of the left one's picture
Twin* pack_mid_image(VkCommandBuffer cmd, uint32_t w, uint32_t h, VkFormat format) {
    static uint32_t turn = 0;
    Twin& m = pack_mid[turn++ & 1];
    if (m.image && m.width == w && m.height == h && m.format == format) return &m;
    if (m.image) {
        Readback old;   // (the last one freed once the work that used it is done)
        old.marker = true;
        old.free_twins.push_back(std::move(m));
        readbacks.push_back(std::move(old));
    }
    m = Twin{};
    m.format = format, m.aspect = VK_IMAGE_ASPECT_COLOR_BIT, m.width = w, m.height = h, m.storage = true;
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D, ci.format = format, ci.extent = {w, h, 1};
    ci.mipLevels = ci.arrayLayers = 1, ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.usage = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT;
    if (!create_image(ci, m.image, m.allocation)) {
        m = Twin{};
        return nullptr;
    }
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.dstStageMask = VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT, b.dstAccessMask = VK_ACCESS_2_SHADER_STORAGE_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = m.image, b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    di.imageMemoryBarrierCount = 1, di.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &di);
    return &m;
}

/// An eye of the presented picture (tex, right: its twin, or the picture itself when it has none) into dst, as b would blit it,
/// with the packing's filter when a side of it grows or shrinks by no whole number. False: not its case, or not here, and nothing
/// scaled: b's linear blit
bool pack_scale(VkCommandBuffer cmd, const Texture* tex, bool right, Twin& dst, const VkImageBlit& b) {
    const auto size = [](const VkOffset3D* o, int axis) { return axis ? o[1].y - o[0].y : o[1].x - o[0].x; };
    const StereoScale pc{{b.srcOffsets[0].x, b.srcOffsets[0].y}, {size(b.srcOffsets, 0), size(b.srcOffsets, 1)},
                         {b.dstOffsets[0].x, b.dstOffsets[0].y}, {size(b.dstOffsets, 0), size(b.dstOffsets, 1)}};
    if (pc.src_size[0] <= 0 || pc.src_size[1] <= 0 || pc.dst_size[0] <= 0 || pc.dst_size[1] <= 0 ||
        !(stereo_pack_grows(pc.src_size[0], pc.src_size[1], pc.dst_size[0], pc.dst_size[1]) ||
          stereo_pack_uneven(pc.src_size[0], pc.dst_size[0]) || stereo_pack_uneven(pc.src_size[1], pc.dst_size[1])))
        return false;
    const int rgb10 = dst.format == VK_FORMAT_A2B10G10R10_UNORM_PACK32;
    if (!dst.storage || !(tex->usage & VK_IMAGE_USAGE_SAMPLED_BIT) || tex->format != dst.format || !pack_scale_init(rgb10)) return false;
    nvn_tex nt{};   // (the picture's own descriptor, its channels as they are: a blit moves none)
    nt.d = tex->d, nt.L = tex->L, nt.gpu = tex->gpu;
    nt.d.swizzle_r = NVN_TEXTURE_SWIZZLE_R, nt.d.swizzle_g = NVN_TEXTURE_SWIZZLE_G;
    nt.d.swizzle_b = NVN_TEXTURE_SWIZZLE_B, nt.d.swizzle_a = NVN_TEXTURE_SWIZZLE_A;
    const VkImageView from = right ? stereo_eyes_twin_view(tex, VK_IMAGE_VIEW_TYPE_2D, dst.format, VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1,
                                                           VkComponentMapping{}, VK_IMAGE_USAGE_SAMPLED_BIT)
                                   : texture_view(const_cast<Texture*>(tex), &nt, nullptr, VK_IMAGE_VIEW_TYPE_2D, ViewUse::Sample, nullptr,
                                                  dst.format);
    if (!from) return false;
    const auto view = [](Twin& w, VkImageUsageFlags usage) {
        return twin_view_on(w, VK_IMAGE_VIEW_TYPE_2D, w.format, VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1, VkComponentMapping{}, usage);
    };
    StereoScale step[2];
    const int steps = stereo_pack_steps(pc, step);
    // (the picture between: as wide or as high as the whole picture along the side its step leaves alone, as the crop moves with the row)
    Twin* const mid = steps == 2 ? pack_mid_image(cmd, step[0].dst_size[0] == pc.src_size[0] ? tex->width : (uint32_t)step[0].dst_size[0],
                                                  step[0].dst_size[1] == pc.src_size[1] ? tex->height : (uint32_t)step[0].dst_size[1], dst.format)
                                 : nullptr;
    if (steps == 2 && !mid) return false;
    const VkImageView in[2] = {from, mid ? view(*mid, VK_IMAGE_USAGE_SAMPLED_BIT) : VK_NULL_HANDLE};
    const VkImageView out[2] = {mid ? view(*mid, VK_IMAGE_USAGE_STORAGE_BIT) : view(dst, VK_IMAGE_USAGE_STORAGE_BIT),
                                mid ? view(dst, VK_IMAGE_USAGE_STORAGE_BIT) : VK_NULL_HANDLE};
    for (int s = 0; s < steps; s++)
        if (!in[s] || !out[s]) return false;
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pack_filter.pipe[rgb10]);
    for (int s = 0; s < steps; s++) {
        if (s) full_barrier(cmd, "barrier (between the packing's filter's steps)");
        const VkDescriptorImageInfo ii[2] = {{VK_NULL_HANDLE, in[s], VK_IMAGE_LAYOUT_GENERAL}, {VK_NULL_HANDLE, out[s], VK_IMAGE_LAYOUT_GENERAL}};
        VkWriteDescriptorSet wr[2]{};
        for (uint32_t i = 0; i < 2; i++) {
            wr[i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
            wr[i].dstBinding = i, wr[i].descriptorCount = 1, wr[i].pImageInfo = &ii[i];
            wr[i].descriptorType = i ? VK_DESCRIPTOR_TYPE_STORAGE_IMAGE : VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE;
        }
        vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pack_filter.layout, 0, 2, wr);
        vkCmdPushConstants(cmd, pack_filter.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof step[s], &step[s]);
        vkCmdDispatch(cmd, ((uint32_t)step[s].dst_size[0] + 7) / 8, ((uint32_t)step[s].dst_size[1] + 7) / 8, 1);
    }
    draw_state_disturbed();
    if (!pack_filter.told) {
        pack_filter.told = true;
        logf("vk: stereo: the packing's filter: Catmull-Rom on the sides an eye's picture grows, Lanczos-3 where one shrinks unevenly "
             "(%dx%d of it shown in %dx%d), %s",
             pc.src_size[0], pc.src_size[1], pc.dst_size[0], pc.dst_size[1], rgb10 ? "RGB10A2" : "RGBA8");
    }
    return true;
}

/// An eye into its place in dst: the packing's filter where it applies, else the linear blit
void pack_eye(VkCommandBuffer cmd, const Texture* tex, bool right, VkImage from, Twin& dst, const VkImageBlit& b) {
    if (pack_scale(cmd, tex, right, dst, b)) return;
    vkCmdBlitImage(cmd, from, VK_IMAGE_LAYOUT_GENERAL, dst.image, VK_IMAGE_LAYOUT_GENERAL, 1, &b, VK_FILTER_LINEAR);
}
}  // namespace

void pack_scale_release() {
    PackScale& p = pack_filter;
    for (VkPipeline& pipe : p.pipe)
        if (pipe) vkDestroyPipeline(dev.device, pipe, nullptr);
    if (p.layout) vkDestroyPipelineLayout(dev.device, p.layout, nullptr);
    if (p.set) vkDestroyDescriptorSetLayout(dev.device, p.set, nullptr);
    p = PackScale{};
}

VkImage stereo_eyes_pack(VkCommandBuffer cmd, const Texture* tex, const int crop[4], uint32_t* width, uint32_t* height) {
    const int mode = stereo_eyes_mode();
    packed_from = nullptr;
    if (!mode || !tex) return VK_NULL_HANDLE;
    // (only treat as a 3D stereo pair when a 3D scene camera actually ran this frame, or a movie frame whose sidecar the right
    // eye's draws carried into this picture's twin; 2D videos/menus/title reuse swapchain textures that may still have a stale
    // twin, and must pack flat at screen depth with shift=0, vcrop=0)
    const bool movie = movie_st.frame_on;
    const Twin* w = (stereo_eyes_live && (st_cameras > 0 || movie)) ? twin_of(tex) : nullptr;
    if (w && movie && w->right_frame != cur_frame) w = nullptr;   // (a movie frame's twin that no right-eye draw wrote this frame)
    VkImage left_img = tex->image, right_img = w ? w->image : tex->image;
    VkFormat src_fmt = w ? w->format : tex->format;
    uint32_t src_w = w ? w->width : tex->width, src_h = w ? w->height : tex->height;
    const bool mono_pair = !w;
    if (mono_pair) {
        static int told;
        if (told++ < 4) logf("vk: stereo: the presented picture #%u has no right eye: packed as 2D in both eyes", tex->id);
    }
    // (what the game shows of its picture, its crop, is what each eye gives: the packed picture is shown whole)
    int32_t sx = 0, sy = 0;
    uint32_t W = src_w, H = src_h;
    if (crop && crop[2] > 0 && crop[3] > 0 && crop[0] >= 0 && crop[1] >= 0 &&
        (uint32_t)crop[0] + (uint32_t)crop[2] <= src_w && (uint32_t)crop[1] + (uint32_t)crop[3] <= src_h)
        sx = crop[0], sy = crop[1], W = (uint32_t)crop[2], H = (uint32_t)crop[3];
    // (sbs_full: both eyes at full width, side by side, for XR glasses; leia, 7: the same pair, which vk_leia.h scales into
    // the views the SR SDK asks for and has woven)
    // (headset, 9: the same pair, each eye's half on the headset's screen for that eye: vk_headset_picture.cpp; the window shows the left)
    const bool full_pair = mode == 2 || mode == 7 || mode == 9;
    uint32_t PW = full_pair ? 2 * W : W;
    uint32_t PH = H;
    // (HDMI frame packing: both eyes at full size with the signal's gap between, row for row when the display runs that signal)
    const FramePacking fp = stereo_frame_packing(W, H, dev.swap_extent.width, dev.swap_extent.height);
    if (mode == 8) {
        PW = fp.w, PH = fp.height();
        static uint32_t told_w = 0, told_h = 0;
        if (told_w != dev.swap_extent.width || told_h != dev.swap_extent.height) {
            told_w = dev.swap_extent.width, told_h = dev.swap_extent.height;
            const bool exact = stereo_frame_packed_window(told_w, told_h);
            logf_at(exact ? log_info : log_warn, "vk: stereo: HDMI frame packing: each eye %ux%u, %u rows between, in a %ux%u window: %s", fp.w, fp.eye_h,
                    fp.gap, told_w, told_h, exact ? "the signal's own size, row for row"
                    : "not the signal's size, so shown fitted: set the display to 1920x2205 (24 Hz) or 1280x1470 (60 Hz)");
        }
    }
    // (the size the picture is shown at in the window (vk_present_rect.h, as the present works it out): what the packing
    // keeps of each eye, which the shading rate's rule compares the main view with. Interlaced is packed at that size, so the
    // present copies it 1:1 and each eye keeps its screen rows; at the picture's size if its format cannot go through a buffer)
    const bool il = mode == 4 || mode == 5;
    PresentRect rect{0, 0, W, H};
    uint32_t bpp = 0;
    if (dev.swap_extent.width && dev.swap_extent.height) {
        const PresentAspect aspect{host && host->aspect_ratio ? host->aspect_ratio() : 0.0f};
        const int whole[4] = {0, 0, (int)W, (int)H};
        rect = present_rect(W, H, whole, dev.swap_extent.width, dev.swap_extent.height, aspect);
        if (!rect.w || !rect.h) rect = PresentRect{0, 0, W, H};
    }
    // (side by side and cross-view keep half of min(picture, window) columns, top and bottom half of min(picture, window)
    // rows, interlaced half of the window's rows (each eye scaled into them): stereo_vrs_draw compares 2x those)
    packed_w = std::min(W, rect.w), packed_h = il ? std::min(2 * H, rect.h) : std::min(H, rect.h);
    if (il) {
        bpp = pack_texel_bytes(src_fmt);
        if (bpp && rect.w && rect.h) PW = rect.w, PH = rect.h;
        else bpp = 0, rect = PresentRect{0, 0, W, H};
    }
    // (the packed picture: an image of its own of the picture's format and usage, so the window's present takes it as it
    // takes the game's (its sampled view the same, stereo_eyes_redirect); the game's picture stays the left eye's)
    if (pack_image.image && (pack_image.format != src_fmt || pack_image.width != PW || pack_image.height != PH ||
                             pack_image.id != tex->id)) {
        Readback r;
        r.marker = true;
        r.free_twins.push_back(std::move(pack_image));
        readbacks.push_back(std::move(r));
        pack_image = Twin{};
    }
    if (!pack_image.image) {
        Twin p;
        p.id = tex->id, p.format = src_fmt, p.aspect = VK_IMAGE_ASPECT_COLOR_BIT, p.width = PW, p.height = PH;
        VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        ci.flags = tex->create_flags & (VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT | VK_IMAGE_CREATE_EXTENDED_USAGE_BIT);
        ci.imageType = VK_IMAGE_TYPE_2D, ci.format = src_fmt, ci.extent = {PW, PH, 1};
        ci.mipLevels = ci.arrayLayers = 1, ci.samples = VK_SAMPLE_COUNT_1_BIT;
        ci.usage = (tex->usage & (VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT)) | VK_IMAGE_USAGE_SAMPLED_BIT |
                   VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
        // (the filter's only where the game's own picture has storage: the window's views of this one are made as that one's)
        p.storage = (tex->usage & VK_IMAGE_USAGE_STORAGE_BIT) && pack_scale_format(src_fmt);
        if (!create_image(ci, p.image, p.allocation)) {
            logf("vk: stereo: no image for the packed picture: the left eye shown");
            return VK_NULL_HANDLE;
        }
        end_pass(cmd);
        VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
        b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT, b.dstAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
        b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
        b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        b.image = p.image, b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
        di.imageMemoryBarrierCount = 1, di.pImageMemoryBarriers = &b;
        vkCmdPipelineBarrier2(cmd, &di);
        pack_image = std::move(p);
    }
    end_pass(cmd);
    GprofSpan span(cmd, "stereo packing");
    full_barrier(cmd, "barrier (before the stereo packing)");
    const VkImageSubresourceLayers sub{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    const VkOffset3D at{sx, sy, 0};
    // (symmetric stereo-window crop: left eye keeps [shift..W], right eye keeps [0..W-shift], both cropped vertically by
    // vcrop = shift * H / (2 * W) to keep 16:9 aspect with zero black bar on either eye)
    // (the right eye's window begins r_in columns in while a cut's ramp moves the pair less than the window's shift)
    // (no right eye, but panes in the left one's window: that window for both eyes)
    const int32_t shift = stereo_pack_whole(movie, mono_pair, hud_windowed) ? 0 : std::clamp(window_shift_pixels(W), 0, (int32_t)W - 1);
    const int32_t r_in = !shift ? 0 : mono_pair ? shift : std::min(window_start_pixels(W), shift);
    const int32_t vcrop = shift ? std::min<int32_t>((int32_t)((uint64_t)shift * H / (2u * W)), (int32_t)(H / 2u) - 1) : 0;
    VkOffset3D l_src0{sx + shift, sy + vcrop, 0}, l_src1{sx + (int32_t)W, sy + (int32_t)H - vcrop, 1};
    VkOffset3D r_src0{sx + r_in, sy + vcrop, 0}, r_src1{sx + r_in + (int32_t)W - shift, sy + (int32_t)H - vcrop, 1};
    if (mode == 9 && movie && !mono_pair) {   // (a 3D movie on a very wide headset screen: its farthest brought to the eyes' limit)
        const int32_t in = (int32_t)std::lround((double)headset_rules::movie_crop(headset_limit()) * W), v = (int32_t)((int64_t)in * H / (2 * W));
        l_src1.x -= in, r_src0.x += in;
        l_src0.y += v, r_src0.y += v, l_src1.y -= v, r_src1.y -= v;
    }
    auto black = [&](VkImage image) {
        const VkClearColorValue zero{{0.0f, 0.0f, 0.0f, 1.0f}};
        const VkImageSubresourceRange all{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        vkCmdClearColorImage(cmd, image, VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &all);
    };
    st_period_shift = shift;   // (the 600-frame line's)
    if (shift) {
        static bool told_shift = false;
        if (!told_shift) {
            told_shift = true;
            logf("vk: stereo: symmetric stereo window crop %d px (vcrop %d px, of %ux%u: no black margin)", shift, vcrop, W, H);
        }
    }
    int capture_right_parity = -1;
    if (il && bpp) {
        // (interlaced: the left eye on the screen's even rows and the right eye on its odd ones; reversed: the other way, as
        // Star Fox's. Rows are the screen's: counted from the window's first row there, and the picture's rectangle in it)
        const uint32_t rw = PW, rh = PH, hh = stereo_interlace_half_height(rh);
        const uint32_t first = stereo_interlace_right_parity(mode, (uint32_t)stereo_window_row_parity(), rect.y);   // (the right's)
        capture_right_parity = (int)first;
        if (il_w != rw || il_h != rh || il_format != src_fmt || !il_half[0].image || !il_half[1].image || !il_buf.buffer) {
            Readback old;   // (the last ones freed once the work that used them is done)
            old.marker = true;
            for (Twin& h : il_half)
                if (h.image) old.free_twins.push_back(std::move(h)), h = Twin{};
            if (il_buf.buffer) old.free_bufs.push_back(il_buf), il_buf = Scratch{};
            readbacks.push_back(std::move(old));
            il_w = il_h = 0;
            bool ok = true;
            for (Twin& h : il_half) {
                h.format = src_fmt, h.aspect = VK_IMAGE_ASPECT_COLOR_BIT, h.width = rw, h.height = hh;
                VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
                ci.imageType = VK_IMAGE_TYPE_2D, ci.format = src_fmt, ci.extent = {rw, hh, 1};
                ci.mipLevels = ci.arrayLayers = 1, ci.samples = VK_SAMPLE_COUNT_1_BIT;
                ci.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
                h.storage = pack_scale_format(src_fmt);
                if (h.storage) ci.usage |= VK_IMAGE_USAGE_STORAGE_BIT;
                ok = ok && create_image(ci, h.image, h.allocation);
            }
            ok = ok && create_buffer((uint64_t)rw * rh * bpp, VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                                     false, il_buf.buffer, il_buf.allocation, nullptr);
            if (!ok) {
                logf("vk: stereo: no memory to interlace at the window's size: the left eye shown");
                return VK_NULL_HANDLE;
            }
            il_buf.size = (uint64_t)rw * rh * bpp;
            for (Twin& h : il_half) {
                VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
                b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT, b.dstAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
                b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
                b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
                b.image = h.image, b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
                VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
                di.imageMemoryBarrierCount = 1, di.pImageMemoryBarriers = &b;
                vkCmdPipelineBarrier2(cmd, &di);
            }
            il_w = rw, il_h = rh, il_format = src_fmt;
            logf("vk: stereo: %s at the window's size: the picture %ux%u shown as %ux%u at (%u, %u) in a %ux%u window, the "
                 "window's first screen row %s, the right eye on the screen's %s rows", mode == 4 ? "interlaced" : "interlaced reversed",
                 W, H, rw, rh, rect.x, rect.y, dev.swap_extent.width, dev.swap_extent.height,
                 stereo_window_row_parity() ? "odd" : "even", mode == 4 ? "odd" : "even");
        }
        {   // (CRT filter reads neighbouring rows and mixes eyes; sharpening now steps +/-2 rows in interlaced mode)
            static bool told_fx = false;
            int crt = 0;   // (Longshot: the CRT filter is the crt system mod's row, read by its key)
            if (!told_fx && game_setting_value("crt_filter", &crt) && crt) {
                told_fx = true;
                logf("vk: stereo: interlaced with the CRT filter on: it reads neighbouring rows, which are the other eye's; turn it off for "
                     "clean interlacing");
            }
        }
        // (1, 2: each eye symmetrically cropped to the shared stereo window and scaled to the window's width and half its height)
        for (int e = 0; e < 2; e++) {
            VkImageBlit b{};
            b.srcSubresource = b.dstSubresource = sub;
            b.srcOffsets[0] = e ? r_src0 : l_src0;
            b.srcOffsets[1] = e ? r_src1 : l_src1;
            b.dstOffsets[0] = {0, 0, 0}, b.dstOffsets[1] = {(int32_t)rw, (int32_t)hh, 1};
            pack_eye(cmd, tex, e && w, e ? right_img : left_img, il_half[e], b);
        }
        full_barrier(cmd, "barrier (the eyes' halves for interlacing)");
        // (3, 4: each half into the buffer, two rows a row: its rows land on every other row, the right eye's on `first`'s)
        for (int e = 0; e < 2; e++) {
            const InterlaceCopy ic = stereo_interlace_copy(e, first, rw, rh, bpp);
            if (!ic.rows) continue;   // (a picture one row tall: that row is the other eye's)
            const VkBufferImageCopy c{ic.offset, ic.row_length, 0, sub, {0, 0, 0}, {rw, ic.rows, 1}};
            vkCmdCopyImageToBuffer(cmd, il_half[e].image, VK_IMAGE_LAYOUT_GENERAL, il_buf.buffer, 1, &c);
        }
        full_barrier(cmd, "barrier (the eyes' rows interlaced)");
        // (5: the buffer into the packed picture)
        const VkBufferImageCopy back{0, rw, 0, sub, {0, 0, 0}, {rw, rh, 1}};
        vkCmdCopyBufferToImage(cmd, il_buf.buffer, pack_image.image, VK_IMAGE_LAYOUT_GENERAL, 1, &back);
        {   // (HOS_STEREO_PACK_CHECK=<frame>: both halves and the packed picture read back once, compared at the frame's end)
            static const char* const e = getenv("HOS_STEREO_PACK_CHECK");
            static bool done = false;
            if (e && *e && !done && cur_frame >= strtoull(e, nullptr, 10)) {
                done = true;
                PackCheck c;
                c.w = rw, c.h = rh, c.bpp = bpp, c.right_parity = first;
                const uint64_t half_bytes = (uint64_t)rw * hh * bpp, packed_bytes = (uint64_t)rw * rh * bpp;
                bool ok = true;
                for (int k = 0; k < 2; k++)
                    ok = ok && create_buffer_cached(half_bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, c.half[k], c.half_alloc[k],
                                                    &c.half_map[k]);
                ok = ok && create_buffer_cached(packed_bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, c.packed, c.packed_alloc, &c.packed_map);
                if (ok) {
                    full_barrier(cmd, "barrier (the pack check's copies)");
                    for (int k = 0; k < 2; k++) {
                        const VkBufferImageCopy h{0, rw, 0, sub, {0, 0, 0}, {rw, hh, 1}};
                        vkCmdCopyImageToBuffer(cmd, il_half[k].image, VK_IMAGE_LAYOUT_GENERAL, c.half[k], 1, &h);
                    }
                    const VkBufferImageCopy p{0, rw, 0, sub, {0, 0, 0}, {rw, rh, 1}};
                    vkCmdCopyImageToBuffer(cmd, pack_image.image, VK_IMAGE_LAYOUT_GENERAL, c.packed, 1, &p);
                    VkMemoryBarrier2 hb{VK_STRUCTURE_TYPE_MEMORY_BARRIER_2};   // (the copies, read by the host)
                    hb.srcStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT, hb.srcAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
                    hb.dstStageMask = VK_PIPELINE_STAGE_2_HOST_BIT, hb.dstAccessMask = VK_ACCESS_2_HOST_READ_BIT;
                    VkDependencyInfo hd{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
                    hd.memoryBarrierCount = 1, hd.pMemoryBarriers = &hb;
                    vkCmdPipelineBarrier2(cmd, &hd);
                    pack_checks.push_back(c);
                } else {
                    logf("vk: stereo: pack check: no readback memory");
                    for (int k = 0; k < 2; k++)
                        if (c.half[k]) destroy_buffer(c.half[k], c.half_alloc[k]);
                    if (c.packed) destroy_buffer(c.packed, c.packed_alloc);
                }
            }
        }
    } else if (il) {
        // (a picture format the buffer does not take: rows copied one by one at the picture's size, as before; shown scaled to
        // the window, where its rows mix unless the window is the picture's size)
        const uint32_t first = ((mode == 4 ? 1u : 0u) + (uint32_t)stereo_window_row_parity()) & 1u;
        static int told_format;
        if (told_format++ < 2)
            logf("vk: stereo: interlacing format %d one row at a time at the picture's size %ux%u", (int)src_fmt, W, H);
        if (shift) {   // (the right eye's rows moved: the left eye's rows alone, on black)
            black(pack_image.image);
            full_barrier(cmd, "barrier (the packed picture cleared for the right eye's move)");
            std::vector<VkImageCopy> rows;
            for (uint32_t y = 1 - first; y < H; y += 2)
                rows.push_back({sub, {sx, sy + (int32_t)y, 0}, sub, {0, (int32_t)y, 0}, {W, 1, 1}});
            if (!rows.empty())
                vkCmdCopyImage(cmd, left_img, VK_IMAGE_LAYOUT_GENERAL, pack_image.image, VK_IMAGE_LAYOUT_GENERAL,
                               (uint32_t)rows.size(), rows.data());
        } else {
            const VkImageCopy whole{sub, at, sub, {}, {W, H, 1}};
            vkCmdCopyImage(cmd, left_img, VK_IMAGE_LAYOUT_GENERAL, pack_image.image, VK_IMAGE_LAYOUT_GENERAL, 1, &whole);
            full_barrier(cmd, "barrier (the left eye in the packed picture)");
        }
        std::vector<VkImageCopy> rows;
        for (uint32_t y = first; y < H; y += 2)
            rows.push_back({sub, {sx, sy + (int32_t)y, 0}, sub, {shift, (int32_t)y, 0}, {W - (uint32_t)shift, 1, 1}});
        if (!rows.empty())
            vkCmdCopyImage(cmd, right_img, VK_IMAGE_LAYOUT_GENERAL, pack_image.image, VK_IMAGE_LAYOUT_GENERAL,
                           (uint32_t)rows.size(), rows.data());
    } else if (full_pair) {   // (full side by side, and Leia SR's pair: each eye into its WxH half of a 2WxH picture)
        if (!shift) {
            const VkImageCopy left{sub, at, sub, {}, {W, H, 1}},
                right{sub, at, sub, {(int32_t)W, 0, 0}, {W, H, 1}};
            vkCmdCopyImage(cmd, left_img, VK_IMAGE_LAYOUT_GENERAL, pack_image.image, VK_IMAGE_LAYOUT_GENERAL, 1, &left);
            vkCmdCopyImage(cmd, right_img, VK_IMAGE_LAYOUT_GENERAL, pack_image.image, VK_IMAGE_LAYOUT_GENERAL, 1, &right);
        } else {
            VkImageBlit lb{}, rb{};
            lb.srcSubresource = lb.dstSubresource = rb.srcSubresource = rb.dstSubresource = sub;
            lb.srcOffsets[0] = l_src0, lb.srcOffsets[1] = l_src1;
            lb.dstOffsets[0] = {0, 0, 0}, lb.dstOffsets[1] = {(int32_t)W, (int32_t)H, 1};
            rb.srcOffsets[0] = r_src0, rb.srcOffsets[1] = r_src1;
            rb.dstOffsets[0] = {(int32_t)W, 0, 0}, rb.dstOffsets[1] = {(int32_t)(2 * W), (int32_t)H, 1};
            pack_eye(cmd, tex, false, left_img, pack_image, lb);
            pack_eye(cmd, tex, w != nullptr, right_img, pack_image, rb);
        }
    } else if (mode == 8) {   // (HDMI frame packing: the left eye, the gap, black as the signal's, the right eye)
        black(pack_image.image);
        full_barrier(cmd, "barrier (the packed picture cleared for the frame packing's gap)");
        for (int e = 0; e < 2; e++) {
            VkImageBlit b{};
            b.srcSubresource = b.dstSubresource = sub;
            b.srcOffsets[0] = e ? r_src0 : l_src0, b.srcOffsets[1] = e ? r_src1 : l_src1;
            const int32_t y = e ? (int32_t)fp.right_y() : 0;
            b.dstOffsets[0] = {0, y, 0}, b.dstOffsets[1] = {(int32_t)fp.w, y + (int32_t)fp.eye_h, 1};
            pack_eye(cmd, tex, e && w, e ? right_img : left_img, pack_image, b);
        }
    } else {   // (side by side, cross-view, top and bottom: both pictures scaled into halves)
        const bool tab = mode == 6, swap = mode == 3;
        const VkImage first = swap ? right_img : left_img, second = swap ? left_img : right_img;
        const int32_t hw = (int32_t)(W / 2), hh = (int32_t)(H / 2);
        VkImageBlit a{}, c{};
        a.srcSubresource = c.srcSubresource = a.dstSubresource = c.dstSubresource = sub;
        a.srcOffsets[0] = swap ? r_src0 : l_src0;
        a.srcOffsets[1] = swap ? r_src1 : l_src1;
        c.srcOffsets[0] = swap ? l_src0 : r_src0;
        c.srcOffsets[1] = swap ? l_src1 : r_src1;
        a.dstOffsets[1] = tab ? VkOffset3D{(int32_t)W, hh, 1} : VkOffset3D{hw, (int32_t)H, 1};
        c.dstOffsets[0] = tab ? VkOffset3D{0, hh, 0} : VkOffset3D{hw, 0, 0};
        c.dstOffsets[1] = {(int32_t)W, (int32_t)H, 1};
        pack_eye(cmd, tex, swap && w, first, pack_image, a);
        pack_eye(cmd, tex, !swap && w, second, pack_image, c);
    }
    full_barrier(cmd, "barrier (after the stereo packing)");
    if ((mode == 1 || capture_right_parity >= 0) && !mono_pair && stereo_eyes_leaf_trace_active())
        leaf_capture_finished(cmd, pack_image, r_src0, r_src1, src_w, src_h, capture_right_parity);
    packed_from = tex;
    if (width) *width = PW;
    if (height) *height = PH;
    return pack_image.image;
}

void stereo_eyes_redirect(bool on) { redirect_views = on; }

VkImageView stereo_eyes_packed_view(const Texture* t, VkImageViewType type, VkFormat format, VkImageAspectFlags aspect,
                                    uint32_t level, uint32_t levels, uint32_t layer, uint32_t layers, VkComponentMapping cm,
                                    VkImageUsageFlags usage) {
    if (!redirect_views || !t || t != packed_from || !pack_image.image) return VK_NULL_HANDLE;
    return twin_view_on(pack_image, type, format, aspect, level, levels, layer, layers, cm, usage);
}

void stereo_eyes_texture_gone(const Texture* t) {
    if (packed_from == t) packed_from = nullptr;
    if (conv_depth == t) conv_depth = nullptr;   // (a grid already copied from it is its own buffer)
    if (hud_picture == t) hud_picture = nullptr;
    for (Mirror& m : mirrors)
        if (m.t == t) m = Mirror{};
    refused.erase(t);
    const auto it = twins.find(t);
    if (it == twins.end()) return;
    Readback r;   // (its twin, once the work that may use it is done: with this frame's end)
    r.marker = true;
    r.free_twins.push_back(std::move(it->second));
    readbacks.push_back(std::move(r));
    twins.erase(it), twins_gen++;
}

VkImage stereo_eyes_image(const Texture* t) {
    Twin* w = stereo_eye_right ? twin_of(t) : nullptr;
    if (w) w->right_frame = cur_frame;   // (the right eye writes it this frame: a clear or a copy)
    return w ? w->image : t->image;
}

void stereo_eyes_replay_begin(VkCommandBuffer cmd) {
    // (a texture uploaded again from the game's memory since its twin was seeded: the same contents for both eyes, copied
    // again before this command buffer's work, which comes after the upload)
    bool any = false;
    for (auto& [t, w] : twins) {
        if (w.id != t->id || w.upload_gen == t->content_upload_gen) continue;
        w.upload_gen = t->content_upload_gen;
        if (t->gpu_written) continue;   // (the GPU rendered both eyes into it since the upload: never overwrite the right eye with the left)
        if (!any) end_pass(cmd), full_barrier(cmd, "barrier (before a right-eye twin is copied again)"), any = true;
        std::vector<VkImageCopy> regions;
        for (uint32_t l = 0; l < w.levels; l++)
            regions.push_back({{w.aspect, l, 0, w.layers}, {}, {w.aspect, l, 0, w.layers}, {},
                               {std::max(1u, w.width >> l), std::max(1u, w.height >> l),
                                w.type == VK_IMAGE_TYPE_3D ? std::max(1u, w.depth >> l) : 1u}});
        vkCmdCopyImage(cmd, left_general(cmd, t), VK_IMAGE_LAYOUT_GENERAL, w.image, VK_IMAGE_LAYOUT_GENERAL, (uint32_t)regions.size(),
                       regions.data());
    }
    if (any) full_barrier(cmd, "barrier (right-eye twins copied again)");
}

void stereo_eyes_graphics_noted() {
    if (stereo_eye_right) right_images = right_noted;
    else graphics_images = noted_images;
}

bool seg_unprotected = false;
bool stereo_eyes_segment_unprotected(bool start) {
    if (start) return seg_unprotected = false;
    return seg_unprotected;
}
void stereo_eyes_unprotected(uint64_t key) {
    replay_audit::note_storage();
    static uint64_t told_unprotected = 0;   // (said a few times a run, not a frame)
    st_unprotected++;
    seg_unprotected = true;
    if (told_unprotected++ < 8)
        logf("vk: stereo eyes: right-eye %016llx stores to global memory UNPROTECTED", (unsigned long long)key);
}

bool stereo_eyes_shifting() { return stereo_eyes_live && shift; }

// The game's boxes that light or shade the scene by its depth: the actors' shadows (HookshotVR's STE-34) and Navi's light.
// Their blocks: slot 0 (the box's P V M) and slot 2 (view-space 3x4s). HOS_STEREO_BOXES=0: left as the game made them
constexpr uint64_t kStereoBoxes[] = {0x99e9ef57bd48daa9ull, 0x3427a1dbefd5e02cull, 0x1e26755d8cb22dc8ull,
                                     0x400207de30ce5e79ull, 0x32ea38b24b9ccdfdull};
bool stereo_eyes_box(uint64_t prog, int slot) {
    static const bool off = [] {
        const char* e = getenv("HOS_STEREO_BOXES");
        return e && !strcmp(e, "0");
    }();
    if (off || (slot != 0 && slot != 2) || camera_in_projection()) return false;
    for (const uint64_t k : kStereoBoxes)
        if (k == prog) return true;
    return false;
}

// (diag, HOS_STEREO_PVM_PROBE=1) A right-eye block (not a camera, effects' or culling block) holding a P V M the game made
// with the picture's camera (stereo_pvm_patch's shape, at any 16-byte step of its first 0x400 bytes), from a program not in
// kStereoBoxes: drawn where the left eye sees it, its lookups by the left eye's view. Each (program, slot, offset) once
bool stereo_pvm_probe_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_PVM_PROBE");
        return e && *e && strcmp(e, "0") != 0;
    }();
    return on && stereo_eyes_shifting();
}
void stereo_pvm_probe(uint64_t prog, int slot, uint64_t size, const uint8_t* b, uint64_t n) {
    if (!(pic_two_near > 0.0f)) return;
    bool listed = false;
    for (const uint64_t k : kStereoBoxes) listed |= k == prog;
    static std::mutex mu;
    static std::set<std::string> told;
    for (uint64_t off = 0; off + 64 <= n && off < 0x400; off += 16) {
        uint8_t m[64];
        memcpy(m, b + off, sizeof m);
        if (!stereo_pvm_patch(m, 0, pic_p00, pic_two_near, 0.0f)) continue;
        float r0[4];
        memcpy(r0, b + off, sizeof r0);
        char key[96];
        snprintf(key, sizeof key, "%016llx %d %llx", (unsigned long long)prog, slot, (unsigned long long)off);
        std::lock_guard lk(mu);
        if (told.size() < 128 && told.insert(key).second)
            logf("vk: stereo: pvm probe: prog %016llx slot %d (block 0x%llx bytes) at 0x%llx: a P V M of the picture's camera%s "
                 "(row 0 %.3f %.3f %.3f %.3f)", (unsigned long long)prog, slot, (unsigned long long)size,
                 (unsigned long long)off, listed ? ", a listed box" : ", NOT a listed box", r0[0], r0[1], r0[2], r0[3]);
    }
}

// (test, HOS_STEREO_PVM=1) every P V M of the picture's camera in a right-eye block that is not a camera, effects', culling or
// listed box block, moved for the right eye: P T(dx) V M, row 0's w gaining P00 dx, right whatever M is. The number moved
uint64_t st_pvm_blocks = 0;
bool stereo_pvm_all_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_PVM");
        return e && !strcmp(e, "1");
    }();
    return on && stereo_eyes_shifting() && !camera_in_projection();
}
/// The screen plane's distance as the controller and the clearance cap have it now (conv_frame, fixed for a frame)
static float plane_now() {
    static const char* const c_env = getenv("HOS_STEREO_CONV");
    if (c_env && *c_env && strcmp(c_env, "auto") != 0) return (float)atof(c_env);
    // (Auto's distance trimmed by the player: Auto convergence trim, the hotkeys' nearer and farther while Auto is on)
    const float base = conv_auto() ? conv_state.conv * conv_trim() : (float)settings_now().stereo_conv / 10.0f;
    const float k = eye_k();
    if (k > 0.0f && pic_p00 > 0.0f && near_cap_dx > 0.0f)
        return std::max(0.5f, std::min(base, near_cap_dx * pic_p00 / (2.0f * k)));
    return base;
}
/// Link's depth along a view, from his place and its view-projection; 0 when he is at the eye (first person) or off the picture
static float subject_depth(const float vp[16], const float pos[3], float c[4], bool* too_near, bool* off_pic) {
    const float x = pos[0], y = pos[1] + kSubjectRise, z = pos[2];
    for (int r = 0; r < 4; r++) c[r] = vp[r * 4] * x + vp[r * 4 + 1] * y + vp[r * 4 + 2] * z + vp[r * 4 + 3];
    *too_near = !(c[3] > 0.6f && std::isfinite(c[3]));
    *off_pic = !*too_near && !(std::fabs(c[0]) <= 1.1f * c[3] && std::fabs(c[1]) <= 1.1f * c[3]);
    return *too_near || *off_pic ? 0.0f : c[3];
}
/// The game's camera pushed in on Link since was, his depth then: the plane goes with it, his depth stays (StereoPush)
static bool push_follow(float was, float dt) {
    const float way = StereoPush::follow(was, conv_state.subject, eye_k_base(), dt);
    if (way == 0.0f) return false;
    conv_state.conv = std::clamp(conv_state.conv * std::exp(way), conv_state.lo, StereoConv::kMax);
    near_cap_dx = StereoPush::cap(near_cap_dx, near_cap_target, way);
    return true;
}
// (this frame: a right-eye camera already made with conv_frame; the push already looked for. And for the log: the frames whose
// plane moved in time, and those whose camera came too late for it)
static bool conv_used = false, push_looked = false;
static uint64_t st_push_now = 0, st_push_late = 0;
/// The frame's own camera, before the right eye draws anything with the plane. Set at the end of the frame before, it was a frame
/// late: as the camera jumped, that one frame had Link 28 px of 1920 nearer, then back (the user's second recording, 2026-12-23)
static void push_look(const float vp[16]) {
    if (push_looked || !clearance_ease_on() || !conv_auto() || conv_state.after_cut || hud_late) return;
    push_looked = true;
    float pos[3], c[4];
    bool too_near, off_pic;
    if (!(conv_state.subject > 0.0f) || !host || !host->stereo_subject || !host->stereo_subject(pos)) return;
    const float z = subject_depth(vp, pos, c, &too_near, &off_pic);
    if (!(z > 0.0f)) return;
    if (conv_used) {   // (one frame with two planes would be worse: a depth pass with one, its colour pass with the other)
        st_push_late++;
        return;
    }
    const float was = conv_state.subject;
    conv_state.see_subject(z);
    if (push_follow(was, last_frame_s)) conv_frame = plane_now(), st_push_now++;
}
static float effective_conv(float k, float p00) {
    (void)k; (void)p00;
    if (hud_late && menu_fit_on()) return kStereoMenuConv;   // (the pause menu's own camera: its models are not at play's distance)
    return conv_frame;
}
/// The previous frame's right-eye offset over this frame's, for the blocks' previous-frame matrices (stereo_math.h, the
/// _prev patches): k conv then over k conv now; 1 when there is no offset now
static float prev_scale(float k, float conv) {
    const float kc = k * conv;
    return kc > 0.0f && std::isfinite(kc) ? kc_prev / kc : 1.0f;
}

int stereo_pvm_all(uint8_t* b, uint64_t n) {
    const float k = eye_k();
    conv_used = true;
    const float conv = effective_conv(k, pic_p00);
    if (!(pic_p00 > 0.0f) || !(pic_two_near > 0.0f) || !(k > 0.0f) || !(conv > 0.0f)) return 0;
    const float dx = -2.0f * k * conv / pic_p00;
    int moved = 0;
    for (uint64_t off = 0; off + 64 <= n && off < 0x400; off += 16)
        if (stereo_pvm_patch(b, (unsigned)off, pic_p00, pic_two_near, dx)) moved++, off += 48;
    if (moved) {
        st_pvm_blocks++;
        static int told = 0;
        if (told++ < 4) logf("vk: stereo: HOS_STEREO_PVM: a block's %d P V M moved for the right eye", moved);
    }
    return moved;
}

// The culling block's planes widened to hold both eyes, in both eyes' runs (stereo_math.h stereo_cull_widen):
// HOS_STEREO_CULL=0 leaves them as the game made them, to compare
bool stereo_eyes_cull_block(uint64_t size) {
    static const bool off = [] {
        const char* e = getenv("HOS_STEREO_CULL");
        return e && !strcmp(e, "0");
    }();
    return size == STEREO_CULL_BLOCK_BYTES && !off && stereo_eyes_shifting() && !camera_in_projection();
}
uint64_t st_culls = 0, st_period_culls = 0, st_occlusion = 0, st_period_occlusion = 0, st_cull_cameras = 0, st_period_cull_cameras = 0;
std::atomic<int> cull_mm{0};   // (the eye distance for the game's culling, set at each frame's end: stereo_eyes_cull_mm)
int stereo_eyes_cull_mm() { return cull_mm.load(std::memory_order_relaxed); }
// (2k conv / P00, the picture's: what the right eye is moved by; a tenth more and 2 cm, for a convergence that moves
// between the game's snapshot and the frame that draws it)
std::atomic<int> lens_ppm{0};   // (set at each frame's end too: stereo_eyes_lens_ppm)
int stereo_eyes_lens_ppm() { return lens_ppm.load(std::memory_order_relaxed); }
void lens_ppm_update() {
    const bool on = lens_on() && stereo_eyes_shifting() && !camera_in_projection();
    lens_ppm.store(on ? (int)std::lround(1e6 * (double)stereo_pair_shift(eye_k_base()) / 2.0) : 0, std::memory_order_relaxed);
}
void cull_mm_update() {
    // (the game reads it a frame or two later: from the separation without a cut's gain (it comes back meanwhile), and the
    // largest of the last 30 frames' (a convergence or the clearance easing out meanwhile), never less than what is drawn)
    const float k = eye_k_base();
    const float conv = effective_conv(k, pic_p00);
    int mm = 0;
    if (stereo_eyes_cull_block(STEREO_CULL_BLOCK_BYTES) && pic_p00 > 0.0f && k > 0.0f && conv > 0.0f)
        mm = (int)std::lround(std::min(20.0f, 1.1f * 2.0f * k * conv / pic_p00 + 0.02f) * 1000.0f);
    static int recent[30] = {};
    static int at = 0;
    recent[at] = mm, at = (at + 1) % 30;
    int held = mm;
    if (mm > 0)
        for (int v : recent) held = std::max(held, v);
    cull_mm.store(held, std::memory_order_relaxed);
}
bool stereo_eyes_cull(uint8_t* block, uint64_t n) {
    const float k = eye_k();
    const float conv = effective_conv(k, pic_p00);
    const unsigned len = (unsigned)std::min<uint64_t>(n, STEREO_CULL_BLOCK_BYTES);
    const bool done = stereo_cull_widen(block, len, k, conv) != 0;
    // (the right eye's copy: its own camera in it too, P00 from the copy's own P V)
    if (done && stereo_eye_right && len >= 0x10) {
        float row[3];
        memcpy(row, block, sizeof row);
        const float p00 = stereo_norm3(row);
        if (p00 > 0.0f) st_cull_cameras += stereo_cull_camera(block, len, -2.0f * k * conv / p00);
    }
    st_culls += done;
    return done;
}
bool stereo_eyes_occlusion_left(uint8_t* block, uint64_t n) {
    if (stereo_eye_right || !stereo_eyes_cull_block(STEREO_CULL_BLOCK_BYTES)) return false;
    const float k = eye_k();
    const float conv = effective_conv(k, pic_p00);
    const unsigned len = (unsigned)std::min<uint64_t>(n, STEREO_BLOCK_BYTES);
    if (len < STEREO_OCC_AT + 4u * STEREO_OCC_W * STEREO_OCC_H || !(k > 0.0f) || !(conv > 0.0f)) return false;
    float p[16];
    memcpy(p, block + 0x70, sizeof p);
    if (!dlss_picture_projection(p, stereo_eyes_wide()) || !(p[0] > 0.0f)) return false;
    const bool done = stereo_occlusion_clear(block, len) != 0;
    st_occlusion += done;
    return done;
}

// (HOS_STEREO_MIST_ROOT=0: the mist's own depth drawn for the right eye only when its image has a twin already, as before)
static bool mist_root_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_MIST_ROOT");
        return !(e && *e && !strcmp(e, "0"));
    }();
    return on;
}
bool stereo_eyes_mist_picture(const uint8_t* block, uint64_t n) {
    // (pic_p00, pic_two_near: the picture's camera as the right eye last had it, the world's depth of this same frame, drawn
    // before any mist. None yet, at a stereo start: 0, and the segment stays the left eye's)
    return stereo_eyes_live && !stereo_eye_right && mist_root_on() &&
           stereo_mist_block_picture(block, (unsigned)std::min<uint64_t>(n, STEREO_MIST_BLOCK_BYTES), pic_p00, pic_two_near) != 0;
}
bool stereo_screen_noise_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_SCREEN_NOISE");
        const bool v = !(e && *e && !strcmp(e, "0"));
        if (!v) logf("vk: stereo: a noise read at the screen's place is the same in both eyes, as before (HOS_STEREO_SCREEN_NOISE=0)");
        return v;
    }();
    return on;
}
float stereo_eyes_screen_du() {
    if (!stereo_eye_right || !stereo_screen_noise_on() || !stereo_eyes_shifting() || camera_in_projection()) return 0.0f;
    const float k = eye_k();
    conv_used = true;
    const float conv = effective_conv(k, pic_p00);
    const float du = k * conv;
    return k > 0.0f && conv > 0.0f && std::isfinite(du) ? du : 0.0f;
}
void stereo_eyes_mist_note(uint64_t prog, uint32_t w, uint32_t h) {
    if (!stereo_eyes_live) return;
    static std::set<uint64_t> told_mist;
    if (told_mist.size() < 16 && told_mist.insert(prog).second)
        logf("vk: stereo: the mist's block made a segment of %016llx (%ux%u) an eye root, frame %llu", (unsigned long long)prog, w, h,
             (unsigned long long)cur_frame);
}

bool stereo_eyes_view_projection(float vp[16], const float p[16]) {
    if (!stereo_eye_right) return false;
    const float k = eye_k();
    conv_used = true;
    if (!stereo_eyes_shifting() || !(k > 0.0f)) return true;   // (one camera for both eyes)
    return stereo_view_projection_patch(vp, p, stereo_eyes_wide(), k, effective_conv(k, pic_p00), camera_in_projection()) != 0;
}

static bool eye_camera_patch(uint8_t* block, uint64_t n, uint64_t size, uint64_t prog, int slot) {
    const float k = eye_k();
    const float conv = effective_conv(k, pic_p00);
    if (size != STEREO_BLOCK_BYTES && size != STEREO_FX_BLOCK_BYTES) {   // (a light/shadow box, froxel/SS camera, mist mesh, or particle frag block)
        if (camera_in_projection()) return false;
        if (size == STEREO_FROXEL_BLOCK_BYTES) {
            const bool fr = stereo_froxel_block_patch_prev(block, (unsigned)std::min<uint64_t>(n, STEREO_FROXEL_BLOCK_BYTES), stereo_eyes_wide(), k, conv,
                                                           prev_scale(k, conv)) != 0;
            st_fx_cameras += fr;
            return fr;
        }
        if (size == STEREO_SS_BLOCK_BYTES || size == STEREO_SS_BLOCK_SHORT_BYTES) {
            const bool ss = stereo_ss_block_patch_prev(block, (unsigned)std::min<uint64_t>(n, size), stereo_eyes_wide(), k, conv,
                                                       prev_scale(k, conv)) != 0;
            if (ss) {
                st_fx_cameras += 1;
                return true;
            }
            if (size == STEREO_SS_BLOCK_SHORT_BYTES && slot == 1 && pic_p00 > 0.0f && k > 0.0f && conv > 0.0f) {
                const float dx = -2.0f * k * conv / pic_p00;
                const bool sh = stereo_ss_shadow_patch(block, (unsigned)std::min<uint64_t>(n, size), dx) != 0;
                st_boxes += sh;
                return sh;
            }
            return false;
        }
        if (!(pic_p00 > 0.0f) || !(k > 0.0f) || !(conv > 0.0f)) return false;
        const float dx = -2.0f * k * conv / pic_p00;
        if (size == STEREO_MIST_BLOCK_BYTES && (slot == 0 || slot == 2)) {
            const bool mist = stereo_mist_block_patch(block, (unsigned)std::min<uint64_t>(n, STEREO_MIST_BLOCK_BYTES), pic_p00, pic_two_near, dx) != 0;
            st_fx_cameras += mist;
            return mist;
        }
        if (size == STEREO_FX_FRAG_BLOCK_BYTES && slot == 4) {
            const bool fxf = stereo_fx_frag_block_patch_prev(block, (unsigned)std::min<uint64_t>(n, STEREO_FX_FRAG_BLOCK_BYTES), pic_p00,
                                                             pic_two_near, dx, dx * prev_scale(k, conv)) != 0;
            st_fx_cameras += fxf;
            return fxf;
        }
        if (stereo_eyes_box(prog, slot)) {
            const bool box = stereo_box_patch(block, (unsigned)std::min<uint64_t>(n, 0x1000), slot, pic_p00, pic_two_near, dx) != 0;
            st_boxes += box;
            return box;
        }
        if (size == STEREO_BOX_BLOCK_BYTES && (slot == 0 || slot == 2)) {
            const bool box = stereo_box_shape_patch(block, (unsigned)std::min<uint64_t>(n, STEREO_BOX_BLOCK_BYTES), slot, pic_p00, pic_two_near, dx) != 0;
            st_boxes += box;
            return box;
        }
        if (size == STEREO_LIGHT_BLOCK_BYTES && prog == STEREO_LIGHT_CULL_PROG) {
            const bool lg = stereo_light_block_patch(block, (unsigned)std::min<uint64_t>(n, STEREO_LIGHT_BLOCK_BYTES), dx) != 0;
            st_boxes += lg;
            return lg;
        }
        return false;
    }
    if (size == STEREO_FX_BLOCK_BYTES) {   // (the effects' view: moved as the camera's, in both versions; its own count)
        float saved_eye[4], saved_vinv[16];
        const bool keep_fresnel = stereo_eyes_keeps_left_eye(prog);
        if (keep_fresnel && n >= 16) memcpy(saved_eye, block, 16);
        if (keep_fresnel && n >= 0x140) memcpy(saved_vinv, block + 0x100, 64);
        const bool fx = !camera_in_projection() &&
                        stereo_fx_block_patch(block, (unsigned)std::min<uint64_t>(n, STEREO_FX_BLOCK_BYTES), stereo_eyes_wide(), k, conv) != 0;
        // (window light shaft ribbon 5b2f3e8c5fd94e0c: keep eyePos and V^-1 at left eye so Fresnel/facing brightness matches both
        // eyes; and the path leaves' colour pass 4a91d92f1b5a8d3e, which must match that program's depth: stereo_eyes_keeps_left_eye)
        if (fx && keep_fresnel) {
            if (n >= 16) memcpy(block, saved_eye, 16);
            if (n >= 0x140) memcpy(block + 0x100, saved_vinv, 64);
        }
        st_fx_cameras += fx;
        // (a few, with what was read: a layout the patch does not know. Not shorter reads (the eye, its direction, near and far
        // alone) nor an orthographic view (0ddde357..., bc5cacd1...: a 32 m square seen from above, not the picture's)
        if (!fx && !camera_in_projection() && n >= 0xc0 && stereo_cm(block, 0x80, 3, 2) != 0.0f) {
            static int told_fx = 0;
            if (told_fx++ < 8) {   // (its P's terms and V's rows' lengths, column major: which check refused it)
                const auto cm = [&](unsigned m, int r, int c) { return stereo_cm(block, m, r, c); };
                logf("vk: stereo: an effects' view block of %016llx left as it is (%llu bytes read): P00 %.4f P11 %.4f P32 %.3f "
                     "P23 %.4f, V rows %.4f %.4f %.4f", (unsigned long long)prog, (unsigned long long)n, cm(0x80, 0, 0),
                     cm(0x80, 1, 1), cm(0x80, 3, 2), cm(0x80, 2, 3),
                     std::sqrt(cm(0x40, 0, 0) * cm(0x40, 0, 0) + cm(0x40, 0, 1) * cm(0x40, 0, 1) + cm(0x40, 0, 2) * cm(0x40, 0, 2)),
                     std::sqrt(cm(0x40, 1, 0) * cm(0x40, 1, 0) + cm(0x40, 1, 1) * cm(0x40, 1, 1) + cm(0x40, 1, 2) * cm(0x40, 1, 2)),
                     std::sqrt(cm(0x40, 2, 0) * cm(0x40, 2, 0) + cm(0x40, 2, 1) * cm(0x40, 2, 1) + cm(0x40, 2, 2) * cm(0x40, 2, 2)));
            }
        }
        return fx;
    }
    const unsigned len = (unsigned)std::min<uint64_t>(n, STEREO_BLOCK_BYTES);
    // (HOS_STEREO_CASCADES=0, HOS_STEREO_MAPS=0: the shadow cascades, the projected maps left as the game made them, to compare)
    static const int view_lookups = [] {
        const char* c = getenv("HOS_STEREO_CASCADES");
        const char* m = getenv("HOS_STEREO_MAPS");
        return (c && !strcmp(c, "0") ? 0 : STEREO_VIEW_CASCADES) | (m && !strcmp(m, "0") ? 0 : STEREO_VIEW_MAPS);
    }();
    float p[16];
    if (len >= 0xb0) memcpy(p, block + 0x70, sizeof p);
    if (mirror_right && slot == 0 && pic_p00 > 0.0f && stereo_mirror_camera(block, len)) {   // (a mirror's own camera)
        Mirror& m = *mirror_right;
        memcpy(m.row0, block, sizeof m.row0);
        m.dx = stereo_mirror_move(block, -2.0f * k * conv / pic_p00);
        stereo_block_move(block, len, m.dx, m.dx * prev_scale(k, conv), view_lookups);
        if (st_mirror_views++ == 0) logf("vk: stereo: a mirror's picture %ux%u drawn for the right eye too", mirror_right->t->width, mirror_right->t->height);
        return true;
    }
    const bool done = (camera_in_projection() ? stereo_block_patch_projection(block, len, stereo_eyes_wide(), k, conv)
                                              : stereo_block_patch_prev(block, len, stereo_eyes_wide(), k, conv, view_lookups, prev_scale(k, conv))) != 0;
    if (done) pic_p00 = p[0], pic_two_near = -p[11];   // (P23 = -2n: the boxes' P V M is told by it)
    // (the occlusion grid, the left eye's view: widened to what both eyes have covered, with the culling planes' switch)
    if (done && stereo_eyes_cull_block(STEREO_CULL_BLOCK_BYTES)) {
        const int occ = stereo_occlusion_widen(block, len, -2.0f * k * conv / p[0], p[0]);
        if (occ) stereo_occlusion_clear(block, len);
        st_occlusion += occ;
    }
    st_cameras += done;
    // (a mirrored camera, a planar reflection's: V's rotation of negative determinant with the picture's projection. The same
    // patch holds: it moves the eye along the view's x after V, and the mirror is in V, so the reflection is seen from the
    // moved eye (Star Fox's stereo_bloc_miroir: Tx(-e) V S = Tx(-e) V_reflected))
    if (done && n >= 0x30) {
        float v[12];
        memcpy(v, block, sizeof v);
        const float det = stereo_view_det(v);
        if (det < -0.5f && det > -2.0f) {
            st_mirrors++;
            static int told_mirror;
            if (told_mirror++ < 4) logf("vk: stereo: a mirrored camera (its view's determinant %.3f): patched as the main one", det);
        }
    }
    return done;
}

bool stereo_eyes_camera(uint8_t* block, uint64_t n, uint64_t size, uint64_t prog, int slot) {
    if (!stereo_eye_right || !stereo_eyes_shifting()) return false;
    // (the frame's first right-eye camera is this block itself, the picture's, before any depth of the main view is bound)
    if (!push_looked && size == STEREO_BLOCK_BYTES && n >= 0xb0) {
        float view[12], vp[16], p[16];
        memcpy(view, block, sizeof view), memcpy(vp, block + 0x30, sizeof vp), memcpy(p, block + 0x70, sizeof p);
        if (dlss_picture_projection(p, stereo_eyes_wide()) && stereo_view_det(view) > 0.0f) push_look(vp);   // (never a mirror's camera)
    }
    const bool patched = eye_camera_patch(block, n, size, prog, slot);
    conv_used |= patched;   // (a block left as it is, a light's view from above that comes first in some frames, has not used the plane)
    return patched;
}

bool stereo_eyes_matcap(uint64_t prog) {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_MATCAP");
        return !(e && *e && atoi(e) == 0);
    }();
    return on && stereo_eyes_shifting() && !camera_in_projection() && stereo_matcap_prog(prog);
}

int stereo_eyes_matcap_blend(uint64_t prog) { return stereo_matcap_blend(prog); }
float stereo_eyes_matcap_gain(float w) { return stereo_matcap_gain(w); }
float stereo_eyes_matcap_margin() { return matcap_margin; }

bool stereo_eyes_mirror_on() {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_MIRROR");
        return !(e && *e && atoi(e) == 0);
    }();
    return on && stereo_eyes_shifting() && !camera_in_projection();
}

void stereo_eyes_mirror_seen(const Texture* t, const uint8_t* camera) {
    if (!t || !stereo_mirror_camera(camera, 0xb0)) return;
    Mirror* m = &mirrors[0];
    for (Mirror& x : mirrors) {
        if (x.t == t && x.id == t->id) { m = &x; break; }
        if (x.frame < m->frame) m = &x;   // (else the one seen longest ago)
    }
    if (m->t != t || m->id != t->id) *m = Mirror{}, m->t = t, m->id = t->id;
    m->frame = cur_frame;
    if (!memcmp(m->v[m->last], camera, sizeof m->v[0])) return;
    m->last = (m->last + 1) % 3;
    memcpy(m->v[m->last], camera, sizeof m->v[0]), memcpy(&m->p00[m->last], camera + 0x70, 4);
}

static Mirror* mirror_sampled() {
    for (Mirror& m : mirrors)
        if (m.t)
            for (const NotedImage& i : graphics_images)
                if (i.t == m.t && i.t->id == m.id) return &m;
    return nullptr;
}
bool stereo_eyes_mirror_sampled() { return mirror_sampled() != nullptr; }

static const Mirror* mirror_fitting(const uint8_t* block) {
    float o[16];
    memcpy(o, block + STEREO_MIRROR_MATRIX_AT, sizeof o);
    for (const Mirror& m : mirrors)
        for (int i = 0; m.t && i < 3; i++)
            if (m.p00[i] > 0.0f && stereo_mirror_fits(o, m.v[i], m.p00[i])) return &m;
    return nullptr;
}

void stereo_eyes_mirror_known(uint64_t prog, const uint8_t* block) {
    Mirror* m = mirror_sampled();
    if (!m || mirror_fitting(block) != m) return;
    if (!m->known) logf("vk: stereo: a mirror's picture %ux%u, looked up by %016llx", m->t->width, m->t->height, (unsigned long long)prog);
    m->known = true;
    if (!stereo_eyes_mirror_reader(prog)) mirror_readers.push_back(prog);
}

bool stereo_eyes_mirror_target(const Texture* t) {
    if (!t) return false;
    for (const Mirror& m : mirrors)
        if (m.known && m.t == t && m.id == t->id) return stereo_eyes_mirror_on();
    return false;
}

bool stereo_eyes_mirror_reader(uint64_t prog) {
    return !mirror_readers.empty() && std::find(mirror_readers.begin(), mirror_readers.end(), prog) != mirror_readers.end();
}

void stereo_eyes_mirror_right(const Texture* t) {
    mirror_right = nullptr;
    if (t)
        for (Mirror& m : mirrors)
            if (m.known && m.t == t && m.id == t->id) mirror_right = &m;
}

bool stereo_eyes_mirror_lookup(uint8_t* block) {
    const Mirror* m = mirror_fitting(block);
    if (!m || !m->known || m->dx == 0.0f || !twin_of(m->t)) return false;
    float o[16];
    memcpy(o, block + STEREO_MIRROR_MATRIX_AT, sizeof o);
    stereo_mirror_lookup(o, m->row0, m->dx);
    memcpy(block + STEREO_MIRROR_MATRIX_AT, o, sizeof o);
    return true;
}

void stereo_eyes_matcap_turn(uint8_t* block, uint64_t n, const uint8_t* obj, bool vertex, float gain) {
    matcap_margin = stereo_matcap_margin(block, (unsigned)std::min<uint64_t>(n, STEREO_BLOCK_BYTES), obj);
    const float k = eye_k(), conv = effective_conv(k, pic_p00);
    if (!(pic_p00 > 0.0f) || !(k > 0.0f) || !(conv > 0.0f)) return;
    float dx = -2.0f * k * conv / pic_p00;
    if (mirror_right) dx = stereo_mirror_move(block, dx);
    const float turn = stereo_matcap_turn(block, (unsigned)std::min<uint64_t>(n, STEREO_BLOCK_BYTES), obj, dx, vertex, gain);
    st_matcaps += turn != 0.0f;
}

void stereo_eyes_copy(VkCommandBuffer cmd, const Texture& src, const Texture& dst, const VkImageCopy& copy) {
    if (!stereo_eyes_live) return;
    Twin* from = twin_of(&src);
    if (!from && !twin_of(&dst)) return;   // (no eye image in it: once, for both eyes)
    if (!stereo_eyes_twin(cmd, &dst)) return;
    Twin* to = twin_of(&dst);
    to->right_frame = cur_frame;   // (the right eye's copy writes it this frame)
    from = twin_of(&src);
    GprofSpan span(cmd, "stereo right texture copy");
    full_barrier(cmd, "barrier (before the right eye's texture copy)");
    vkCmdCopyImage(cmd, from ? from->image : left_general(cmd, &src), VK_IMAGE_LAYOUT_GENERAL, to->image, VK_IMAGE_LAYOUT_GENERAL, 1, &copy);
    full_barrier(cmd, "barrier (after the right eye's texture copy)");
}

void stereo_eyes_blit(VkCommandBuffer cmd, const Texture& src, const Texture& dst, VkImageBlit& left_bl, VkFilter filter) {
    if (!stereo_eyes_live) return;
    Twin* from = twin_of(&src);
    if (!from && !twin_of(&dst)) return;   // (no eye image in it: once, for both eyes)
    VkImageBlit right_bl = left_bl;
    const bool of_menu = menu_copy_of_picture(src, dst, left_bl);
    // (a HUD background capture from hud_picture, e.g. the Deku Tree minimap's #956 torn-edge mask: both eyes' HUD draws
    // are mapped through stereo_eyes_hud_xform, so each eye's capture must sample its own eye's hud_picture at that eye's
    // transformed rect; otherwise pasting it back leaves a shifted 2D halo in both eyes)
    if (stereo_eyes_shifting() && stereo_eyes_hud_candidate(&src) && src.width && src.height) {
        const int32_t w = (int32_t)src.width, h = (int32_t)src.height;
        const int32_t shift = std::clamp(window_shift_pixels(src.width), 0, w - 1);
        const int32_t vcrop = shift ? std::min<int32_t>((int32_t)((uint64_t)shift * src.height / (2u * src.width)), h / 2 - 1) : 0;
        const float sx = (float)(w - shift) / (float)w;
        const float sy = (float)(h - 2 * vcrop) / (float)h;
        const float oy = (float)vcrop;
        const float u0 = (float)std::min(left_bl.srcOffsets[0].x, left_bl.srcOffsets[1].x) / (float)w;
        const float u1 = (float)std::max(left_bl.srcOffsets[0].x, left_bl.srcOffsets[1].x) / (float)w;
        const float v0 = (float)std::min(left_bl.srcOffsets[0].y, left_bl.srcOffsets[1].y) / (float)h;
        const float v1 = (float)std::max(left_bl.srcOffsets[0].y, left_bl.srcOffsets[1].y) / (float)h;
        const float su = picture_shape().su;
        const StereoBox cap_box{stereo_shape_in(su, u0), v0, stereo_shape_in(su, u1), v1};
        const float vc = 0.5f * (v0 + v1);
        float eff_hud = hud_percent();
        if (vc >= STEREO_BAND_TOP && !stereo_minimap_pane(cap_box))
            eff_hud = std::min(eff_hud, sub_hud_pct);
        if (of_menu) eff_hud = 0.0f;   // (laid back among the menu's panes, which are at the screen: stereo_eyes_hud_xform)
        const float ox_left = (float)shift;
        const float ox_right = (float)window_start_pixels(src.width) + (float)stereo_hud_pixels(eff_hud, src.width) * sx;
        stereo_hud_blit_src(w, h, ox_left, oy, sx, sy,
                            left_bl.srcOffsets[0].x, left_bl.srcOffsets[0].y, left_bl.srcOffsets[1].x, left_bl.srcOffsets[1].y);
        stereo_hud_blit_src(w, h, ox_right, oy, sx, sy,
                            right_bl.srcOffsets[0].x, right_bl.srcOffsets[0].y, right_bl.srcOffsets[1].x, right_bl.srcOffsets[1].y);
    }
    if (!stereo_eyes_twin(cmd, &dst)) return;
    Twin* to = twin_of(&dst);
    to->right_frame = cur_frame, to->menu = of_menu;
    from = twin_of(&src);
    GprofSpan span(cmd, "stereo right texture blit");
    full_barrier(cmd, "barrier (before the right eye's texture blit)");
    vkCmdBlitImage(cmd, from ? from->image : left_general(cmd, &src), VK_IMAGE_LAYOUT_GENERAL,
                   to->image, VK_IMAGE_LAYOUT_GENERAL, 1, &right_bl, filter);
    full_barrier(cmd, "barrier (after the right eye's texture blit)");
}

void stereo_eyes_uncovered(const char* what, const Texture* t) {
    replay_audit::note_uncovered();
    if (told.size() < 64 && told.insert(what).second)
        logf("vk: stereo eyes: not followed: %s (#%u %ux%u f%d)", what, t ? t->id : 0u, t ? t->width : 0u, t ? t->height : 0u,
             t ? (int)t->format : 0);
}

// ---- HOS_STEREO_SKIN_PROBE (diag): what Link's skin samples in each eye, and who writes what it samples that is no eye
// image (Astra's probe, 2026-11-24). The skin programs and the filter that makes #669 log each sampled binding once per
// distinct line; a sampled texture without a twin is watched, and every write to it is logged once per writer
uint64_t stereo_probe_prog();   // (vk_draw.cpp)
namespace {
constexpr uint64_t kSkinProbeKeys[] = {0x0842c9c7a2ea271aull, 0x6ef52a0afe08a594ull, 0xff18796828013d28ull, 0x806e3014f75c5b7eull};
std::set<std::string> skin_lines;
std::atomic<uint32_t> skin_watch[8];
std::atomic<int> skin_watch_n{0};
bool skin_line(const std::string& s) {   // (once each, 160 at most)
    static std::mutex m;
    std::lock_guard<std::mutex> lk(m);
    if (skin_lines.size() >= 160 || !skin_lines.insert(s).second) return false;
    logf("vk: stereo: skin probe: %s", s.c_str());
    return true;
}
}  // namespace
bool stereo_skin_probe(uint64_t key) {
    static const bool on = [] {
        const char* e = getenv("HOS_STEREO_SKIN_PROBE");
        return e && *e && strcmp(e, "0");
    }();
    if (!on || !stereo_eyes_live) return false;
    for (const uint64_t k : kSkinProbeKeys)
        if (k == key) return true;
    // (HOS_STEREO_SKIN_PROBE=<keys>: 16-digit program keys, any separator, probed too)
    static const std::vector<uint64_t> more = [] {
        std::vector<uint64_t> v;
        const char* e = getenv("HOS_STEREO_SKIN_PROBE");
        for (const char* p = e; p && *p;) {
            size_t n = strspn(p, "0123456789abcdefABCDEF");
            if (n == 16) v.push_back(strtoull(std::string(p, 16).c_str(), nullptr, 16));
            p += n ? n : 1;
        }
        return v;
    }();
    for (const uint64_t k : more)
        if (k == key) return true;
    return false;
}
void stereo_skin_probe_sampled(uint64_t key, uint32_t binding, uint32_t cbuf, uint32_t offset, uint32_t element, const Texture* t) {
    const bool eye = t && stereo_eyes_is_eye(t);
    char b[256];
    snprintf(b, sizeof b, "%s eye: %016llx binding %u (c%u+%#x[%u]) samples %s%u %ux%u at %#llx format %d, %s", stereo_eye_right ? "right" : "left",
             (unsigned long long)key, binding, cbuf, offset, element, t ? "#" : "nothing ", t ? t->id : 0u, t ? t->width : 0u,
             t ? t->height : 0u, t ? (unsigned long long)t->gpu : 0ull, t ? (int)t->format : 0,
             !t ? "-" : eye ? "an eye image (twinned)" : "NOT an eye image: both eyes read the left's");
    skin_line(b);
    if (t && !eye) {   // (watched: its writers logged)
        const int n = skin_watch_n.load();
        for (int i = 0; i < n; i++)
            if (skin_watch[i].load() == t->id) return;
        if (n < 8) skin_watch[n].store(t->id), skin_watch_n.store(n + 1);
    }
}
void stereo_skin_probe_written(const Texture* t, const char* why) {
    const int n = skin_watch_n.load(std::memory_order_relaxed);
    if (!n || !t) return;
    for (int i = 0; i < n; i++)
        if (skin_watch[i].load(std::memory_order_relaxed) == t->id) {
            char b[256];
            snprintf(b, sizeof b, "#%u %ux%u written by %s, program %016llx, in the %s eye's run", t->id, t->width, t->height,
                     why ? why : "?", (unsigned long long)stereo_probe_prog(), stereo_eye_right ? "right" : "left");
            skin_line(b);
            return;
        }
}

void stereo_skin_probe_target(uint64_t key, const Texture* t, bool mesh) {
    const int n = skin_watch_n.load(std::memory_order_relaxed);
    for (int i = 0; i < n; i++)
        if (skin_watch[i].load(std::memory_order_relaxed) == t->id) {
            char b[200];
            snprintf(b, sizeof b, "%s %016llx draws into #%u (%s eye's run, stereo frame %d)", mesh ? "mesh" : "draw",
                     (unsigned long long)key, t->id, stereo_eye_right ? "right" : "left", (int)stereo_eyes_frame());
            skin_line(b);
            return;
        }
}

void stereo_eyes_skipped(const char* why, uint64_t key) {
    st_skipped++;
    replay_audit::note_skipped();
    // (each program and reason once, the first 64 pairs, with the frame: the first 16 lines alone hid what a walk met later)
    static std::set<std::pair<uint64_t, std::string>> told;
    if (told.size() < 64 && told.insert({key, why}).second)
        logf("vk: stereo eyes: right-eye draw of %016llx left out: %s (frame %llu)", (unsigned long long)key, why,
             (unsigned long long)cur_frame);
}


void stereo_eyes_writes_begin() { noted.clear(), writes_open = true; }

void stereo_eyes_note_write(VkBuffer buffer, VkDeviceSize offset, VkDeviceSize size) {
    if (stereo_eye_right) replay_audit::note_storage();
    if (!writes_open) return;
    for (const Range& r : noted)
        if (r.buffer == buffer && r.offset == offset && r.size == size) return;
    noted.push_back({buffer, offset, size});
}

void stereo_eyes_save_op(uint64_t key, bool dispatch, bool camera) { save_key = key, save_dispatch = dispatch, save_camera = camera; }

int stereo_eyes_save(VkCommandBuffer cmd) {
    writes_open = false;
    if (noted.empty()) return 0;
    // (left out: what the segment holds already, saved before any of its ops wrote it, and, for a right-eye dispatch, what
    // the left eye's results put back cover: stereo_eyes_left_results writes all of pre_left after it)
    std::vector<Range> want;
    for (const Range& r : noted) {
        // (the parts of r no held range of its buffer covers: so saves of one buffer never overlap, and a binding shifted
        // past a held one copies only what is new)
        std::vector<Range> parts{r};
        const auto cut = [&](const Range& h) {
            if (h.buffer != r.buffer) return;
            std::vector<Range> rest;
            for (const Range& q : parts) {
                const VkDeviceSize q_end = q.offset + q.size, h_end = h.offset + h.size;
                if (h_end <= q.offset || h.offset >= q_end) {
                    rest.push_back(q);
                    continue;
                }
                if (h.offset > q.offset) rest.push_back({q.buffer, q.offset, h.offset - q.offset});
                if (h_end < q_end) rest.push_back({q.buffer, h_end, q_end - h_end});
            }
            parts.swap(rest);
        };
        for (const SavedRange& e : seg_saved) cut(e.r);
        for (const Range& e : pre_left) cut(e);
        for (const Range& q : parts)
            if (q.size) want.push_back(q);
    }
    noted.clear();
    if (want.empty()) return 0;
    VkDeviceSize total = 0;
    for (const Range& r : want) total += (r.size + 15) & ~VkDeviceSize{15};
    Scratch sc;
    if (!take_scratch(total, sc)) {
        logf("vk: stereo eyes: no scratch for %llu bytes of storage writes", (unsigned long long)total);
        return -1;
    }
    end_pass(cmd);
    GprofSpan span(cmd, "stereo right storage saved");
    full_barrier(cmd, "barrier (before saving a right-eye op's storage)");
    VkDeviceSize at = 0;
    for (const Range& r : want) {
        const VkBufferCopy c{r.offset, at, r.size};
        vkCmdCopyBuffer(cmd, r.buffer, sc.buffer, 1, &c);
        seg_saved.push_back({r, sc.buffer, at, save_key});
        at += (r.size + 15) & ~VkDeviceSize{15};
    }
    full_barrier(cmd, "barrier (a right-eye op's storage saved)");
    {   // (HOS_STEREO_SAVE_LOG=n: the first n saves' ranges)
        static const int wanted = getenv("HOS_STEREO_SAVE_LOG") ? atoi(getenv("HOS_STEREO_SAVE_LOG")) : 0;
        static int said;
        if (said < wanted) {
            said++;
            char line[512];
            int eye_reads = 0, eye_writes = 0;
            for (const NotedImage& m : right_noted)
                if (twin_of(m.t)) (m.written ? eye_writes : eye_reads)++;
            int n = snprintf(line, sizeof line, "frame %llu, %s %016llx (camera %d, eye images read %d written %d), %zu ranges, "
                             "%.2f MB:", (unsigned long long)cur_frame, save_dispatch ? "dispatch" : "draw",
                             (unsigned long long)save_key, (int)save_camera, eye_reads, eye_writes, want.size(),
                             total / 1048576.0);
            for (const Range& r : want)
                if (n < (int)sizeof line - 40)
                    n += snprintf(line + n, sizeof line - n, " %p+%llx:%llx", (void*)r.buffer, (unsigned long long)r.offset,
                                  (unsigned long long)r.size);
            logf("vk: stereo: save %s", line);
        }
    }
    st_period_saves++, st_period_save_bytes += total, st_period_save_ranges += want.size();
    st_saves++;
    return 1;
}

/// (the segment's end: everything its ops wrote put back, latest save first, so where saves overlap the earliest one,
/// taken before any write, is the last copy)
bool stereo_eyes_split_blocked() {
    return !seg_saved.empty() || !pre_left.empty();
}

void stereo_eyes_restore(VkCommandBuffer cmd) {
    if (seg_saved.empty()) return;
    end_pass(cmd);
    GprofSpan span(cmd, "stereo left storage restored");
    full_barrier(cmd, "barrier (before restoring the left eye's storage)");
    {
        // (one frame in n: all its segments with saves, so a run through several areas samples each)
        static const int every = getenv("HOS_STEREO_SAVE_DIFF") ? atoi(getenv("HOS_STEREO_SAVE_DIFF")) : 0;
        if (every > 0 && cur_frame % (uint64_t)every == 0) {
            for (const SavedRange& e : seg_saved) {
                DiffJob j;
                j.r = e.r, j.key = e.key, j.frame = cur_frame;
                if (!create_buffer_cached(e.r.size, VK_BUFFER_USAGE_TRANSFER_DST_BIT, j.before, j.before_alloc, &j.before_map) ||
                    !create_buffer_cached(e.r.size, VK_BUFFER_USAGE_TRANSFER_DST_BIT, j.after, j.after_alloc, &j.after_map)) {
                    if (j.before) destroy_buffer(j.before, j.before_alloc);
                    logf("vk: stereo: save diff: no readback memory for %llu bytes", (unsigned long long)e.r.size);
                    continue;
                }
                const VkBufferCopy b{e.at, 0, e.r.size}, a{e.r.offset, 0, e.r.size};
                vkCmdCopyBuffer(cmd, e.in, j.before, 1, &b);
                vkCmdCopyBuffer(cmd, e.r.buffer, j.after, 1, &a);
                diff_jobs.push_back(j);
            }
            full_barrier(cmd, "barrier (the save diff's copies)");
        }
    }
    for (int i = (int)seg_saved.size() - 1; i >= 0; i--) {
        const SavedRange& e = seg_saved[i];
        bool order = i + 1 < (int)seg_saved.size() && seg_saved[i + 1].r.buffer != e.r.buffer;   // (aliases: vk_memory.cpp)
        for (int k = i + 1; k < (int)seg_saved.size() && !order; k++) order = overlap(e.r, seg_saved[k].r);
        if (order) full_barrier(cmd, "barrier (between restores that may overlap)");
        const VkBufferCopy c{e.at, e.r.offset, e.r.size};
        vkCmdCopyBuffer(cmd, e.in, e.r.buffer, 1, &c);
    }
    full_barrier(cmd, "barrier (the left eye's storage restored)");
    seg_saved.clear();
}

void stereo_eyes_consumer() { consumer_seen = !stereo_eyes_mode(); }   // (the one-frame check's: no comparison in continuous mode)

bool stereo_eyes_take_consumer() {
    const bool was = consumer_seen && !consumer_compared;
    consumer_seen = false;
    if (was) consumer_compared = true;
    return was;
}

void stereo_eyes_segment_done(uint64_t ops) { st_segments++, st_ops += ops; }

void stereo_eyes_compare(VkCommandBuffer cmd, const char* where, const Texture* const* list, int n) {
    Readback r;
    r.cmd = cmd;
    for (int i = 0; i < n; i++) {
        const Texture* t = list[i];
        const Twin* w = twin_of(t);
        if (!w) continue;
        bool dup = false;
        for (const Entry& e : r.entries) dup |= e.id == w->id;
        if (dup) continue;
        Entry e{};
        snprintf(e.where, sizeof e.where, "%s", where);
        e.id = w->id, e.width = w->width, e.height = w->height, e.format = w->format;
        const VkImageAspectFlags aspect = w->aspect & VK_IMAGE_ASPECT_DEPTH_BIT ? VK_IMAGE_ASPECT_DEPTH_BIT
                                          : w->aspect & VK_IMAGE_ASPECT_COLOR_BIT ? VK_IMAGE_ASPECT_COLOR_BIT : 0;
        if (!aspect || !texel(w->format, aspect, e.stride, e.significant)) {
            stereo_eyes_uncovered("an eye image of a format not compared", t);
            continue;
        }
        const VkDeviceSize bytes = (VkDeviceSize)e.width * e.height * e.stride;
        if (r.bytes + 2 * bytes > (768ull << 20)) {
            stereo_eyes_uncovered("eye images past the comparison's 768 MB", t);
            continue;
        }
        e.left = (r.bytes + 15) & ~VkDeviceSize{15};
        e.right = (e.left + bytes + 15) & ~VkDeviceSize{15};
        r.bytes = e.right + bytes;
        r.entries.push_back(e);
    }
    if (r.entries.empty()) return;
    if (!create_buffer(r.bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, true, r.buffer, r.allocation, &r.map) || !r.map) {
        logf("vk: stereo eyes: no readback buffer for %llu bytes", (unsigned long long)r.bytes);
        return;
    }
    end_pass(cmd);
    full_barrier(cmd, "barrier (before the eyes' readback)");
    for (const Entry& e : r.entries) {
        const Texture* t = nullptr;
        for (int i = 0; i < n && !t; i++)
            if (list[i] && list[i]->id == e.id) t = list[i];
        const Twin* w = twin_of(t);
        const VkImageAspectFlags aspect = w->aspect & VK_IMAGE_ASPECT_DEPTH_BIT ? VK_IMAGE_ASPECT_DEPTH_BIT : w->aspect;
        VkBufferImageCopy c{e.left, 0, 0, {aspect, 0, 0, 1}, {}, {e.width, e.height, 1}};
        vkCmdCopyImageToBuffer(cmd, left_general(cmd, t), VK_IMAGE_LAYOUT_GENERAL, r.buffer, 1, &c);
        c.bufferOffset = e.right;
        vkCmdCopyImageToBuffer(cmd, w->image, VK_IMAGE_LAYOUT_GENERAL, r.buffer, 1, &c);
    }
    full_barrier(cmd, "barrier (the eyes' readback)");
    readbacks.push_back(std::move(r));
}

void stereo_eyes_frame_end(VkCommandBuffer cmd, uint64_t frame) {
    movie_st.frame_on = false;   // (the present packed this frame already: the next frame's movie targets set it again)
    if (leaf_pending.leaf) {
        leaf_pending.cmd = cmd;
        leaf_pending.marker = true;
        readbacks.push_back(std::move(leaf_pending));
        leaf_pending = {};
    }
    leaf_manual_key();
    cull_mm_update();
    lens_ppm_update();
    if (replay_audit::enabled()) {   // (RX_VK_STEREO_REPLAY_AUDIT: a window's lines, one log line each)
        const std::string text = replay_audit::frame_end();
        for (size_t at = 0; at < text.size();) {
            const size_t nl = text.find('\n', at);
            logf("%s", text.substr(at, nl == std::string::npos ? std::string::npos : nl - at).c_str());
            at = nl == std::string::npos ? text.size() : nl + 1;
        }
    }
    if (stereo_eyes_mode()) {   // (continuous: every frame runs the right eye; its twins keep their history)
        if (!stereo_eyes_live) {
            stereo_eyes_live = true, shift = true, twins_gen++;
            logf("vk: stereo: %s from frame %llu, the right eye's camera %s; global stores in the right eye: %s",
                 // (the mode's name: from the Stereo 3D row there is no RX_VK_STEREO, and %s of a null pointer is undefined)
                 kStereoModeNames[std::clamp(stereo_eyes_mode(), 0, (int)std::size(kStereoModeNames) - 1)], (unsigned long long)(frame + 1), "shifted",
                 global_policy() == 0     ? "left out"
                 : !stores_followed()     ? (global_policy() == 2 ? "run, all the op's storage buffers saved and put back"
                                                                      : "run, the op's storage buffers saved and put back but "
                                                                        "its read-only pool reach")
                                          : "draws run UNPROTECTED (RX_VK_FOLLOW_STORES), dispatches left out");
        } else {
            Readback r;   // (this frame's scratch, and twins no longer used, freed once its work is done)
            r.marker = true, r.cmd = cmd;
            r.free_bufs = std::move(scratches);
            scratches.clear();
            r.diffs = std::move(diff_jobs);
            diff_jobs.clear();
            r.packs = std::move(pack_checks);
            pack_checks.clear();
            for (auto it = twins.begin(); it != twins.end();) {
                // (the menu's copies of the picture are made once, as it opens: gone after two seconds on another page, the right eye
                // showed the left's, and what is behind an empty slot lay flat at the screen: run pm-all, 2026-12-30)
                if (it->second.used + 120 < frame && !(it->second.menu && hud_late)) {
                    r.free_twins.push_back(std::move(it->second));
                    it = twins.erase(it), twins_gen++;
                } else {
                    ++it;
                }
            }
            for (Readback& older : readbacks)   // (retired earlier in this frame, waiting for a recording to be told by)
                if (older.marker && !older.cmd) older.cmd = cmd;
            if (grid_pending.conv_buf) {   // (the frame's depth grid, read with its marker)
                r.conv_buf = grid_pending.conv_buf, r.conv_alloc = grid_pending.conv_alloc, r.conv_map = grid_pending.conv_map;
                r.conv_format = grid_pending.conv_format, r.conv_p10 = grid_pending.conv_p10, r.conv_p11 = grid_pending.conv_p11;
                r.conv_minus_w = grid_pending.conv_minus_w, r.conv_frame = grid_pending.conv_frame;
                grid_pending = Readback{};
            }
            readbacks.push_back(std::move(r));
        }
        // (automatic convergence & near-wall clearance: a cut by the camera's move or turn since the last frame; then fixed for the next frame)
        const float drawn = conv_frame;   // (for the trace: the plane this frame was drawn with)
        kc_prev = eye_k() * conv_frame;   // (this frame's right-eye offset, before the next frame's numbers are set)
        if (hud_late && menu_fit_on()) kc_prev = eye_k() * kStereoMenuConv;   // (the pause menu's: effective_conv)
        const auto now = std::chrono::steady_clock::now();
        // (only a frame the gameplay upscale drew is play's: the pause menu draws views of its own (a page's 3D render as its
        // pages change), and their camera taken for play's was a cut, the separation at 0 for some 46 frames and every pane
        // at the screen, then back: a jump of the menu's depth at each page (run menu-gap-1, "a camera cut (10.0 m, 10
        // degrees)" after frame 1313, 2026-12-13). Such a frame's camera neither cuts, nor moves the convergence, nor is
        // the camera the next frame of play is compared with)
        const bool play_frame = hud_picture && !hud_late;
        if (play_frame) {
            double move = 0, turn = 0;
            const double ms = last_frame_at.time_since_epoch().count()
                                  ? std::chrono::duration<double, std::milli>(now - last_frame_at).count() : 16.7;
            if (conv_have_vp && last_have_vp && dlss_math::camera_cut(last_vp, conv_vp, ms, &move, &turn)) {
                if (conv_auto()) conv_state.cut();
                conv_cut_frame = cur_frame;
                {   // (a held bubble depth is the last shot's: the new shot's anchors only)
                    std::lock_guard lk(bubbles.mu);
                    for (BubbleFrame::Held& h : bubbles.held) h.frame = 0;
                }
                // (nothing near until the new shot's own readings say so (held, kNearHeld): a reset to 0.25 m capped the plane for
                // a few frames at every cut, a quick dip in fixed convergence, which has no gain ramp to hide it)
                near_cap_dx = near_cap_target = 2.0f, near_cap_have = false;
                near_held_forget();
                stereo_aim_forget(&aim_held);
                sub_hud_pct = sub_hud_target = hud_percent();
                sub_hud_cut_wait = true;
                sub_have = false, text_depth.n = text_depth.at = 0, text_cuts++;
                static int told_cut;
                if (conv_auto() && told_cut++ < 6)
                    logf("vk: stereo: a camera cut (%.1f m, %.0f degrees): the separation at 0 until it is measured", move, turn);
            }
            if (conv_auto()) {
                // (the subject: Link's middle under this frame's main view-projection; its clip w is his depth along the
                // view. Only while he is on the picture and not at the eye (first person))
                float subject_z = 0.0f;
                float pos[3];
                bool nobody = conv_state.nobody;   // (an event plays, or no Link: someone close at a cut may be the shot's. A frame with no view: as it was)
                if (conv_have_vp) nobody = false;
                if (conv_have_vp && host && host->stereo_subject && host->stereo_subject(pos)) {   // (none while an event plays)
                    float c[4];
                    bool too_near, off_pic;
                    subject_z = subject_depth(conv_vp, pos, c, &too_near, &off_pic);
                    st_subject_near += too_near, st_subject_off += off_pic;
                    static int told_reject = 0;
                    if ((too_near || off_pic) && told_reject < 6 && (cur_frame % 120) == 0) {
                        told_reject++;
                        logf("vk: stereo: the subject not taken (%s): Link at %.2f %.2f %.2f, clip %.2f %.2f %.2f w %.2f; the main "
                             "depth #%u", too_near ? "near or behind" : "off the picture", pos[0], pos[1], pos[2], c[0], c[1], c[2], c[3],
                             conv_depth_id);
                    }
                } else if (conv_have_vp) {
                    st_subject_nopos++, nobody = true;
                }
                static const bool near_env = [] {   // (HOS_STEREO_CONV_NEAR=0: a cut takes the grid's distance alone, as before)
                    const char* e = getenv("HOS_STEREO_CONV_NEAR");
                    return !(e && *e && atoi(e) == 0);
                }();
                static const bool pass_env = [] {   // (HOS_STEREO_CONV_PASS=1: the separation eases as something passes close; off, the background's depth jumps with it)
                    const char* e = getenv("HOS_STEREO_CONV_PASS");
                    return e && *e && atoi(e) != 0;
                }();
                static const bool instant_env = [] {   // (HOS_STEREO_CONV_INSTANT=0: a cutscene's cut fades in over 15 frames, as play's)
                    const char* e = getenv("HOS_STEREO_CONV_INSTANT");
                    return !(e && *e && atoi(e) == 0);
                }();
                conv_state.near_on = near_env, conv_state.nobody = nobody, conv_state.instant_on = instant_env;
                conv_state.pass_on = pass_env;
                conv_state.wide = conv_wide();
                const float subject_was = conv_state.after_cut ? 0.0f : conv_state.subject;   // (this frame's already, if push_look took it)
                conv_state.see_subject(subject_z);
                if (clearance_ease_on()) push_follow(subject_was, (float)(ms / 1000.0));
                if (subject_z > 0.0f) st_subject_frames++, st_subject_sum += subject_z;
                conv_state.step(eye_k_base(), (float)(ms / 1000.0));
                st_conv_sum += conv_state.conv;
            }
        }
        if (near_cap_have) {
            // (in play, no hard step of the scene's depth as something passes beside the camera)
            static StereoClearanceEase ease;
            if (clearance_ease_on() && !in_talk()) {
                const float free_m = conv_auto() ? conv_state.conv * conv_trim() : (float)settings_now().stereo_conv / 10.0f;
                near_cap_dx = ease.step(near_cap_dx, near_cap_target, pic_p00 > 0.0f ? 2.0f * eye_k_base() * free_m / pic_p00 : 0.0f, last_frame_s);
            } else {
                ease.speed = 0.0f;
                near_cap_dx = stereo_clearance_step(near_cap_dx, near_cap_target, in_talk());
            }
        }
        if (last_frame_at.time_since_epoch().count()) last_frame_s = std::chrono::duration<float>(now - last_frame_at).count();
        last_frame_at = now;
        if (conv_have_vp && play_frame) memcpy(last_vp, conv_vp, sizeof last_vp), last_have_vp = true;
        conv_have_vp = false;
        gain_frame = conv_auto() ? conv_state.gain * conv_state.ease : 1.0f;
        k_frame = eye_k_setting();   // (the next frame's separation, whole: eye_k_base)
        lens_frame = lens_setting() ? 1 : 0;
        conv_frame = plane_now();
        conv_used = push_looked = false;
        sub_float();
        conv_state.plane = conv_frame;   // (what comes out, and by how much: against the plane drawn with)
        {   // (HOS_STEREO_CONV_TRACE=1: each frame's screen plane and what set it, for measuring a scene's depth motion)
            static const bool trace = env_on("HOS_STEREO_CONV_TRACE");
            if (trace)
                logf("vk: stereo: conv trace frame %llu: plane %.3f m, auto %d (conv %.3f, target %.2f, subject %.2f, close one %d, moving %d), "
                     "clearance dx %.3f (target %.3f), gain %.2f, k %.4f, P00 %.4f, eased %.2f%s, drawn %.3f, pushes in time %llu, late %llu", (unsigned long long)cur_frame, conv_frame, (int)conv_auto(),
                     conv_state.conv, conv_state.target(), conv_state.subject, (int)!conv_state.nears.empty(), (int)conv_state.moving, near_cap_dx, near_cap_target,
                     gain_frame, eye_k(), pic_p00, conv_auto() ? conv_state.ease : 1.0f, hud_late ? " (a menu)" : hud_picture ? "" : " (no picture)",
                     drawn, (unsigned long long)st_push_now, (unsigned long long)st_push_late);
        }
        if (hud_tracing()) logf("vk: stereo: hud trace: frame %llu ends", (unsigned long long)cur_frame);
        hud_picture = nullptr, conv_depth = nullptr, hud_late = false;   // (the frame's own)
        last_flat = !st_cameras, hud_windowed = false;
        if (frame_main_w) main_w = frame_main_w, main_h = frame_main_h;   // (the next frame's draws: this frame's main view)
        frame_main_w = frame_main_h = 0;
        st_period_vrs += st_vrs_draws, st_vrs_draws = 0;
        prune_pool();   // (scratch unused for 300 frames freed, also while nothing is returned)
        st_period_hud += st_hud, st_period_mirrors += st_mirrors, st_hud = st_mirrors = 0;
        st_period_matcaps += st_matcaps, st_matcaps = 0;
        cur_frame = frame + 1;
        st_period_frames++, st_period_segments += st_segments, st_period_dispatches += st_dispatches;
        st_period_cameras += st_cameras;
        st_period_fx += st_fx_cameras, st_fx_cameras = 0;
        st_period_boxes += st_boxes, st_boxes = 0;
        st_period_culls += st_culls, st_culls = 0;
        st_period_occlusion += st_occlusion, st_occlusion = 0;
        st_period_cull_cameras += st_cull_cameras, st_cull_cameras = 0;
        if (st_period_frames == 600) {
            if (conv_auto())   // (the calm controller's period: stereo_conv.h)
                logf("vk: stereo: auto convergence, 600 frames: %.2f m on average (now %.2f m); the subject (Link) seen in %llu "
                     "at %.2f m on average (not taken: %llu with no position, %llu near or behind, %llu off the picture); the grid's "
                     "last measurement %.2f m; %llu cuts so far, %llu on someone close",
                     st_conv_sum / 600.0, conv_state.conv, (unsigned long long)st_subject_frames,
                     st_subject_frames ? st_subject_sum / (double)st_subject_frames : 0.0, (unsigned long long)st_subject_nopos,
                     (unsigned long long)st_subject_near, (unsigned long long)st_subject_off, conv_state.last_measure,
                     (unsigned long long)conv_state.cuts, (unsigned long long)conv_state.near_cuts);
            st_subject_frames = 0, st_subject_sum = 0.0, st_conv_sum = 0.0;
            st_subject_nopos = st_subject_near = st_subject_off = 0;
            logf("vk: stereo: 600 frames: %.1f right-eye segments, %.1f dispatches, %.1f camera blocks (%.1f mirrored), %.1f effects' views, %.1f light and shadow box blocks, %.1f culling blocks widened (%.1f with the right eye's camera, %.1f occlusion grids), %.1f "
                 "HUD draws a frame (%llu flat overlays left at the screen); %zu twins, %llu draws left out; convergence %s %.2f m, "
                 "%llu cuts; the right eye's picture moved %d px at the packing",
                 st_period_segments / 600.0, st_period_dispatches / 600.0, st_period_cameras / 600.0, st_period_mirrors / 600.0, st_period_fx / 600.0, st_period_boxes / 600.0, st_period_culls / 600.0, st_period_cull_cameras / 600.0, st_period_occlusion / 600.0,
                 st_period_hud / 600.0, (unsigned long long)st_period_flat, twins.size(), (unsigned long long)st_skipped, conv_auto() ? "auto" : "fixed",
                 conv_auto() ? conv_state.conv : StereoConv::kDefault, (unsigned long long)conv_state.cuts, (int)st_period_shift);
            st_period_frames = st_period_segments = st_period_dispatches = st_period_cameras = 0;
            st_period_hud = st_period_mirrors = st_period_flat = st_period_fx = st_period_boxes = st_period_culls = st_period_occlusion = st_period_cull_cameras = 0;
            if (st_period_matcaps) logf("vk: stereo: %.1f camera blocks a frame turned for painted reflections", st_period_matcaps / 600.0);
            st_period_matcaps = 0;
            const auto ms = [](int64_t ns) { return ns / 1e6 / 600.0; };
            char phases[320] = "";
            static const char* const names[] = {"submit", "present", "draw", "descriptors", "texture lookups", "uploads",
                                                "pipelines", "programs", "commands", "dispatch", "memsync", "queue submit",
                                                "slot wait"};
            for (int i = 0, at = 0; i < st_right_phases && i < 13; i++)
                if (st_right_phase[i] > 600000)   // (over 0.001 ms a frame)
                    at += snprintf(phases + at, sizeof phases - (size_t)at, "%s%s %.2f", at ? ", " : "", names[i],
                                   ms(st_right_phase[i]));
            logf("vk: stereo: render thread, ms a frame: replay %.2f; right eye %.2f (its replay %.2f [%s], around it %.2f); "
                 "eye roots %.2f, ops again %.2f, replay begin %.2f, submit hooks %.2f, packing %.2f, frame end %.2f; "
                 "%.1f submits a frame forced by stereo work; %.1f storage saves a frame (%.1f ranges, %.2f MB), %.2f scratch "
                 "allocations, %.0f MB pooled; %.1f draws a frame set to %s (main view %ux%u, picture %ux%u)",
                 ms(st_time[STT_REPLAY]), ms(st_time[STT_RIGHT]), ms(st_time[STT_RIGHT_REPLAY]), phases,
                 ms(st_time[STT_RIGHT] - st_time[STT_RIGHT_REPLAY]), ms(st_time[STT_ROOTS]), ms(st_time[STT_AGAIN]),
                 ms(st_time[STT_BEGIN]), ms(st_time[STT_SUBMIT]), ms(st_time[STT_PACK]), ms(st_time[STT_END]),
                 st_forced_submits / 600.0, st_period_saves / 600.0, st_period_save_ranges / 600.0,
                 st_period_save_bytes / 600.0 / 1048576.0, st_period_allocs / 600.0, scratch_pooled / 1048576.0,
                 st_period_vrs / 600.0, stereo_eyes_vrs_rate() == 1 ? "2x1" : stereo_eyes_vrs_rate() == 2 ? "1x2" : "1x1 (off)",
                 main_w, main_h, packed_w, packed_h);
            st_period_vrs = 0;
            st_period_saves = st_period_save_bytes = st_period_save_ranges = st_period_allocs = 0;
            {   // (each eye's draws a frame: reused descriptors, and builds by their first reason)
                static const char* const why[12] = {"reused", "no reuse", "early rebind", "writes", "hud", "none valid",
                                                    "program", "bindings", "uniforms", "dgen", "slots", "uniforms only"};
                for (int e = 0; e < 2; e++) {
                    char line[400];
                    int k = snprintf(line, sizeof line, "vk: stereo: %s eye's draws a frame:", e ? "right" : "left");
                    for (int r = 0; r < 12; r++)
                        if (st_desc_why[e][r] >= 600) k += snprintf(line + k, sizeof line - k, " %s %.1f", why[r], st_desc_why[e][r] / 600.0);
                    logf("%s", line);
                    for (uint64_t& c : st_desc_why[e]) c = 0;
                }
            }
            for (int64_t& t : st_time) t = 0;
            for (int64_t& t : st_right_phase) t = 0;
            st_forced_submits = 0;
        }
        st_segments = st_ops = st_saves = st_dispatches = st_twin_reads = st_unprotected = st_cameras = 0;
        return;
    }
    if (stereo_eyes_live && frame_on <= frame) {
        std::vector<const Texture*> all;
        for (const auto& [t, w] : twins)
            if (w.id == t->id) all.push_back(t);
        stereo_eyes_compare(cmd, "present", all.data(), (int)all.size());
        // (twins and scratch go once the present's recording is done, after every earlier one: also when nothing was read)
        if (readbacks.empty() || readbacks.back().cmd != cmd) {
            Readback marker;
            marker.cmd = cmd;
            readbacks.push_back(marker);
        }
        readbacks.back().last = true;
        logf("vk: stereo eyes: frame %llu: %llu right-eye segments, %llu ops, %zu eye images, %llu draws left out, %llu "
             "storage saves, %llu right-eye dispatches, %llu eye images read or written through twins, %llu unprotected "
             "global-store ops, %llu right-eye camera blocks%s", (unsigned long long)frame, (unsigned long long)st_segments,
             (unsigned long long)st_ops, all.size(), (unsigned long long)st_skipped, (unsigned long long)st_saves,
             (unsigned long long)st_dispatches, (unsigned long long)st_twin_reads, (unsigned long long)st_unprotected,
             (unsigned long long)st_cameras,
             consumer_compared ? "" : ", the consumer draw not seen");
        stereo_eyes_live = false, twins_gen++;
    }
    if (armed && armed == frame + 1) {
        armed = 0;
        stereo_eyes_live = true, frame_on = frame + 1, twins_gen++;
        st_segments = st_ops = st_skipped = st_saves = st_dispatches = st_twin_reads = st_unprotected = st_cameras = 0;
        dispatch_pending = false;
        consumer_seen = consumer_compared = false;
        told.clear();
        // (the first eye image: the producer's depth target, a twin made at its first segment)
        if (armed_root && armed_root->id == armed_root_id) stereo_eyes_twin(cmd, armed_root);
        logf("vk: stereo eyes: frame %llu runs the right eye", (unsigned long long)(frame + 1));
    }
}

void stereo_eyes_conv_note(const Texture* depth, const uint8_t* block, uint64_t n) {
    if (!stereo_eyes_live || stereo_eye_right || !depth || n < 0xb0 || !depth->height) return;
    float p[16];
    memcpy(p, block + 0x70, sizeof p);
    // (the view's own depth: the projection's shape. A shadow map's pass binds the picture's camera too: Hyrule Field's 2200 x
    // 2200 D16 was the largest)
    if (!(p[0] > 0.0f) || std::fabs((float)depth->width / (float)depth->height - p[5] / p[0]) > 0.02f * (p[5] / p[0])) return;
    if ((uint64_t)depth->width * depth->height > (uint64_t)frame_main_w * frame_main_h)   // (the shading rate's main view)
        frame_main_w = depth->width, frame_main_h = depth->height;
    if (!stereo_eyes_shifting()) return;
    if (conv_depth && conv_depth != depth &&
        (uint64_t)conv_depth->width * conv_depth->height >= (uint64_t)depth->width * depth->height)
        return;   // (the main view's: the largest)
    conv_depth = depth, conv_depth_id = depth->id, conv_p10 = p[10], conv_p11 = p[11];
    memcpy(conv_vp, block + 0x30, sizeof conv_vp), conv_have_vp = true;
    // (any depth of the view's, a quarter-size one too: in some frames a light's block is the right eye's first, before the main
    // depth; the left eye has shown the frame's camera by then. Never a mirror's)
    float view[12];
    memcpy(view, block, sizeof view);
    if (stereo_view_det(view) > 0.0f) push_look(conv_vp);
}

void stereo_eyes_hud_mark(VkCommandBuffer cmd, const Texture* picture) {
    if (!stereo_eyes_live || stereo_eye_right || !picture) return;
    // (the gameplay picture's formats only, as framegen_hud_before: a movie's RGBA8 upscale through the stub is not one)
    if (picture->format != VK_FORMAT_B10G11R11_UFLOAT_PACK32 && picture->format != VK_FORMAT_R16G16B16A16_SFLOAT) return;
    static int told_mark;
    if (told_mark++ < 2) logf("vk: stereo: the HUD's picture #%u %ux%u (the gameplay upscale's)", picture->id, picture->width, picture->height);
    if (hud_tracing()) logf("vk: stereo: hud trace mark #%u frame %llu", picture->id, (unsigned long long)cur_frame);
    hud_picture = picture, hud_picture_id = picture->id, hud_last_mark_id = picture->id, hud_late = false;
    if (stereo_eyes_shifting()) conv_sample(cmd);   // (the world's depth, whole: the upscale has just read it)
}

// (stereo) The pause menu runs no gameplay upscale: the game blurs its last picture through targets of its own, draws that over
// the picture and the menu's panes over it, and no mark came, so the panes were the world's, replayed as they were in each
// eye: at the far depth the picture's shift gives a flat image, about 6 % of the width apart at 1920 (left eye left), moving
// with the convergence, and the button hints at the bottom right off the right eye's picture (run menu-conv-1, 2026-12-13).
// A gameplay frame draws nothing into its picture before the upscale's mark (runs menu-conv-1, neon-deku-conv-check-1,
// deku-map-fix-2: none in their traced frames; every upscale route, the stand-ins and the stub included, marks), so the
// first draw into the last mark's picture in a frame with no mark is a frame like the menu's. Marked there, at its first
// draw, so both eyes take every draw on it alike; the world's depth is not sampled (the picture holds no new world)
void stereo_eyes_hud_late_mark(const Texture* color0) {
    if (!stereo_eyes_live || stereo_eye_right || hud_picture || !color0 || !hud_last_mark_id || color0->id != hud_last_mark_id)
        return;
    if (color0->format != VK_FORMAT_B10G11R11_UFLOAT_PACK32 && color0->format != VK_FORMAT_R16G16B16A16_SFLOAT) return;
    static int told;
    if (told++ < 2) logf("vk: stereo: a frame with no gameplay upscale (a menu): its picture #%u marked at its first draw, its panes at the HUD's depth", color0->id);
    if (hud_tracing()) logf("vk: stereo: hud trace late mark #%u frame %llu", color0->id, (unsigned long long)cur_frame);
    hud_picture = color0, hud_picture_id = color0->id, hud_late = true;
}

void stereo_eyes_view_seen(const uint8_t* block, bool picture) {
    if (!stereo_eyes_live || stereo_eye_right) return;
    float v[12];
    memcpy(v, block, sizeof v);
    const float det = stereo_view_det(v);
    if (!(det < -0.5f && det > -2.0f)) return;
    static int told;
    if (told++ < 4)
        logf("vk: stereo: a mirrored camera block at a segment (its view's determinant %.3f), %s", det,
             picture ? "the picture's projection: patched as the main one" : "another projection: left as it is");
}

bool stereo_eyes_hud_note(uint64_t key, int px, bool camera) {
    if (hud_tracing())
        logf("vk: stereo: hud trace shift %016llx %+d px%s", (unsigned long long)key, px, camera ? ": reads the picture's camera, left" : "");
    return camera;
}

bool stereo_eyes_hud_candidate(const Texture* color0) {
    // (a late mark's frame: its picture alone, not every target of its size: the menu's own targets are drawn before it)
    return stereo_eyes_shifting() && color0 && hud_picture && hud_picture->id == hud_picture_id &&
           !stereo_flat_frame(last_flat, st_cameras, movie_st.frame_on) &&
           (hud_late ? color0->id == hud_picture_id : color0->width == hud_picture->width && color0->height == hud_picture->height) &&
           (window_shift_pixels(color0->width) != 0 || (stereo_eye_right && (hud_percent() != 0.0f || sub_hud_pct != 0.0f)));
}

int stereo_eyes_hud_shift(const Texture* color0, uint32_t width) {
    if (!stereo_eye_right || !stereo_eyes_hud_candidate(color0)) return 0;
    const int back = pair_shift_pixels(width);
    HudSample samples[32];
    int n = 0;
    for (const NotedImage& m : right_images)
        if (m.t && !m.written && n < 32) samples[n++] = {(uint64_t)m.t->width * m.t->height, twin_of(m.t) != nullptr};
    if (!stereo_hud_moves(samples, n, (uint64_t)color0->width * color0->height)) {
        st_period_flat += n == 0;
        return n == 0 ? -back : 0;
    }
    const int px = stereo_hud_pixels(std::min(hud_percent(), sub_hud_pct), width) - back;
    st_hud += px != 0;
    return px;
}

// (stereo) A small pane of the playfield: off the picture's edges, the corners and the bottom band
static bool hud_pane_compact(const float* ui_uv) {
    const float uc = 0.5f * (ui_uv[0] + ui_uv[2]), vc = 0.5f * (ui_uv[1] + ui_uv[3]);
    const float uw = ui_uv[2] - ui_uv[0], vh = ui_uv[3] - ui_uv[1];
    const bool corner_hud = (uc < 0.24f && vc < 0.16f) || (uc > 0.76f && vc < 0.18f) || (uc > 0.70f && vc > 0.62f);
    return !corner_hud && uc >= 0.08f && uc <= 0.92f && vc >= 0.08f && vc <= 0.72f && uw < 0.45f && vh < 0.30f;
}

// (stereo) The speech bubbles' depth (stereo_bubbles.h): the left eye's list holds every pane the right eye will place
static void bubble_note_left(const float* ui_uv) {
    std::lock_guard lk(bubbles.mu);
    if (bubbles.frame != cur_frame) {
        bubbles.aim = bubbles.frame + 1 == cur_frame ? stereo_reticle_seed(bubbles.boxes, bubbles.n) : StereoReticleCluster{};
        bubbles.frame = cur_frame, bubbles.n = 0;
    }
    if (bubbles.n < 192) bubbles.boxes[bubbles.n++] = StereoBox{ui_uv[0], ui_uv[1], ui_uv[2], ui_uv[3]};
}

// Whether a pane is the aiming crosshair's or its ammo count's: by the last frame's panes, all of them, so that both eyes
// answer alike. The left eye draws the count before the crosshair that tells what it is
static bool aim_pane(const float* ui_uv) {
    if (!reticle_aim_on()) return false;
    std::lock_guard lk(bubbles.mu);
    return bubbles.frame == cur_frame && stereo_reticle_member(&bubbles.aim, StereoBox{ui_uv[0], ui_uv[1], ui_uv[2], ui_uv[3]});
}

// The depth of the bubble a right-eye pane belongs to, metres; 0 when it is pinned to nothing
static float bubble_depth(const float* ui_uv, StereoBox* group_out) {
    std::lock_guard lk(bubbles.mu);
    const StereoBox pane{ui_uv[0], ui_uv[1], ui_uv[2], ui_uv[3]};
    StereoBox g = pane;
    if (bubbles.anchors_frame != cur_frame) {
        bubbles.anchors_frame = cur_frame;
        bubbles.anchors_n = host && host->stereo_ui_anchors ? std::clamp(host->stereo_ui_anchors(&bubbles.anchors[0][0], 16), 0, 16) : 0;
        for (int i = 0; i < bubbles.anchors_n; i++) bubbles.anchors[i][0] = stereo_shape_in(picture_shape().su, bubbles.anchors[i][0]);
    }
    const int n = bubbles.frame == cur_frame ? bubbles.n : 0;
    const int a = stereo_bubble_anchor(bubbles.boxes, n, pane, bubbles.anchors, bubbles.anchors_n, &g);
    *group_out = g;
    if (a >= 0) {   // (kept for its close: its own slot, a free one, else the oldest)
        BubbleFrame::Held* slot = nullptr;
        for (BubbleFrame::Held& h : bubbles.held)
            if (h.frame != 0 && cur_frame - h.frame <= kBubbleHoldFrames && stereo_box_touch(h.box, g, STEREO_BUBBLE_TOUCH)) {
                slot = &h;
                break;
            }
        if (!slot) {
            slot = &bubbles.held[0];
            for (BubbleFrame::Held& h : bubbles.held)
                if (h.frame == 0 || h.frame < slot->frame) slot = &h;
        }
        *slot = {g, bubbles.anchors[a][2], cur_frame};
        return bubbles.anchors[a][2];
    }
    for (const BubbleFrame::Held& h : bubbles.held)   // (a bubble still open is the anchors' above: a pane over it is not its own)
        if (h.frame != 0 && cur_frame - h.frame <= kBubbleHoldFrames && stereo_bubble_closing(bubbles.boxes, n, pane, h.box) &&
            !stereo_bubble_open(bubbles.boxes, n, bubbles.anchors, bubbles.anchors_n, h.box))
            return h.z;
    return 0.0f;
}

StereoHudXform stereo_eyes_hud_xform(const Texture* color0, uint32_t width, uint32_t height,
                                     const float* ui_uv, const float* far_uv) {
    StereoHudXform xf{};
    if (!stereo_eyes_hud_candidate(color0) || !width || !height) return xf;
    // (the boxes in the 16:9 frame's places from here on: every rule below was measured on a 16:9 picture)
    float ui_frame[4], far_frame[4];
    if (ui_uv) stereo_shape_box(picture_shape(), ui_uv, ui_frame), ui_uv = ui_frame;
    if (far_uv) stereo_shape_box(picture_shape(), far_uv, far_frame), far_uv = far_frame;
    const auto& imgs = stereo_eye_right ? right_images : graphics_images;
    HudSample samples[32];
    int n = 0;
    for (const NotedImage& m : imgs)
        if (m.t && !m.written && n < 32)
            samples[n++] = {(uint64_t)m.t->width * m.t->height, twin_of(m.t) != nullptr,
                            stereo_picture_shaped(m.t->width, m.t->height, color0->width, color0->height)};
    if (!ui_uv && far_uv && !hud_late && stereo_hud_rooms(samples, n, (uint64_t)color0->width * color0->height)) ui_uv = far_uv;
    if (!stereo_hud_moves(samples, n, (uint64_t)color0->width * color0->height, ui_uv, hud_late)) {
        if (stereo_eye_right) st_period_flat += n == 0;
        // (HOS_STEREO_BUBBLE_TRACE=1: a draw left at the screen, X, its box if it has one and what it samples; e: an eye image)
        static const bool left_trace = env_on("HOS_STEREO_BUBBLE_TRACE");
        static std::atomic<int> left_lines{0};
        if (left_trace && stereo_eye_right && n && left_lines.fetch_add(1, std::memory_order_relaxed) < 20000) {
            char of[160];
            int at = 0;
            for (const NotedImage& m : imgs)
                if (m.t && !m.written && at < 120)
                    at += snprintf(of + at, sizeof of - (size_t)at, " %ux%u%s", m.t->width, m.t->height, twin_of(m.t) ? "e" : "");
            const float* b = ui_uv;
            logf("vk: stereo: bubble trace frame %llu X %s[%.3f..%.3f, %.3f..%.3f]%s", (unsigned long long)cur_frame, b ? "" : "no box ",
                 b ? b[0] : 0.0f, b ? b[2] : 0.0f, b ? b[1] : 0.0f, b ? b[3] : 0.0f, of);
        }
        return xf;   // (flat overlays and world copy keep full target so both cropped eye windows stay 100% covered)
    }
    // (the minimap's rooms: the HUD's depth, as the map's other panes, and none of the play's rules: a large dungeon's pane is as
    // large as a dialogue box's or a title card's, and stands where theirs do as Link moves over the map)
    const bool rooms = !hud_late && ui_uv && stereo_hud_rooms(samples, n, (uint64_t)color0->width * color0->height);
    const int32_t shift = std::clamp(window_shift_pixels(width), 0, (int32_t)width - 1);
    const int32_t vcrop = shift ? std::min<int32_t>((int32_t)((uint64_t)shift * height / (2u * width)), (int32_t)(height / 2u) - 1) : 0;
    hud_windowed |= !stereo_eye_right && shift;
    xf.sx = (float)(width - (uint32_t)shift) / (float)width;
    xf.sy = (float)(height - 2u * (uint32_t)vcrop) / (float)height;
    xf.oy = (float)vcrop;
    // (a subtitle: one depth a line; a dialogue panel, the grey box at the bottom, its name tab and any choice buttons stacked
    // above it: one depth, held while it shows: stereo_bubbles.h. Their shift is shared by the eyes, half each way: all of it
    // in the right eye's picture, the text was seen half of it to the left, 4 % of the width for a line 8.5 % out (the user's
    // report, 2026-12-20). So their depth is settled as the left eye draws them, and the right eye's panes take what the same
    // pane was moved by in the left one off theirs, whatever their depth: the two apart by the depth alone)
    static StereoLineLock line{};
    static bool line_on = false;
    static StereoPromptRows prompts{};   // (a button prompt's icon, word and plate: no line, stereo_bubbles.h)
    static StereoPanelLock panel{};
    static StereoReticleCluster reticle{};
    static uint64_t panel_seed_frame = 0;
    static int panel_seed_n = -1;
    static uint64_t line_live_frame = 0, panel_live_frame = 0;
    static float line_live = 0.0f, panel_live = 0.0f;
    // (a dialogue box's depth moves as a subtitle's does, the same spring: stereo_line_percent. Until 2026-12-21 it was chosen
    // from the bottom band's 24 samples less their nearest fifth, and came nearer only after 12 frames, by a third of the gap a
    // frame: the ferns on a box's edge, and Link, stood in front of it (the user's reports))
    static StereoLineLock panel_line{};
    static struct {
        uint64_t frame = 0;
        int n = 0;
        StereoBox box[64];
        int px[64];
    } halves{};
    const auto line_percent = [&](float hud) {
        if (line_live_frame != cur_frame) line_live_frame = cur_frame, line_live = text_live_pct(line.box);
        return std::max(stereo_line_percent(&line, cur_frame, std::min(hud, line_live), text_ready, text_cuts, last_frame_s), std::min(line_float_floor(), hud));
    };
    // (from all the left eye's boxes so far: its top choices and panes drawn before the panel join its cluster too)
    const auto seed = [&] {
        static const bool reticle_on = [] {
            const char* e = getenv("HOS_STEREO_RETICLE");
            return !e || !*e || strcmp(e, "0") != 0;
        }();
        std::lock_guard lk(bubbles.mu);
        const int n = bubbles.frame == cur_frame ? bubbles.n : 0;
        if (!hud_late && (panel_seed_frame != cur_frame || panel_seed_n != n)) {
            panel_seed_frame = cur_frame;
            panel_seed_n = n;
            // (gone, with no pane drawn since to note it: the next one chooses again)
            if (panel.seen == 0 || cur_frame - panel.seen > STEREO_CARD_HOLD) panel.held = 0;
            if (line.seen == 0 || cur_frame - line.seen > STEREO_CARD_HOLD) line.held = 0;
            if (line.held && !panel.held) panel.pct = line.pct, panel_line = line;   // (and how it moves: no jump as it grows into a box)
            const bool was_line = line.held != 0;
            stereo_prompt_seed(&prompts, cur_frame, bubbles.boxes, n);
            line_on = text_hold_on() && stereo_line_seed_of(&line, cur_frame, bubbles.boxes, n, &prompts) != 0;
            stereo_panel_seed(&panel, cur_frame, bubbles.boxes, n);
            if (was_line && !line_on && panel.seen == cur_frame) panel.held = 1;   // (a dialogue box, small as it opens: on at its depth)
            reticle = reticle_on ? stereo_reticle_seed(bubbles.boxes, n) : StereoReticleCluster{0, {0, 0, 0, 0}};
        }
        return reticle_on;
    };
    const auto panel_percent = [&](float hud) {   // (the same whichever eye asks, however often, within a frame)
        if (panel_live_frame != cur_frame) {   // (the scene under the whole box: its panel, name tab and choices)
            panel_live_frame = cur_frame;
            panel_live = text_panel_pct(panel.cluster.u1 > panel.cluster.u0 ? panel.cluster : panel.panel);
        }
        const bool chosen = panel.held != 0;
        if (!chosen) panel.held = 1, panel_line.held = 0;   // (a new box: it opens where it clears the scene)
        panel.pct = std::max(stereo_line_percent(&panel_line, cur_frame, std::min(hud, panel_live), text_ready, text_cuts, last_frame_s),
                             std::min(panel_float_floor(), hud));
        const float pct = panel.pct;
        if (sub_hud_cut_wait) panel.held = 0;   // (don't freeze pre-readback depth on a cut frame)
        static int told_panel = 0;
        if (!chosen && !sub_hud_cut_wait && told_panel < 12) {
            told_panel++;
            logf("vk: stereo: a dialogue panel [%.2f..%.2f, %.2f..%.2f]: the bottom band and its name tab held at %+.2f%%",
                 panel.panel.u0, panel.panel.u1, panel.panel.v0, panel.panel.v1, pct);
        }
        return pct;
    };
    // (a title card, the area's name in its frame: its panes at one depth, held while it shows: stereo_bubbles.h. Its shift is
    // shared by the eyes, every pane of it: the frame's lower quarters touch the panel its name's backdrop is taken for, and
    // moved by half of theirs in the left eye, the upper ones by none: the frame broken in two, 38 px of 1920 aside (the
    // user's report, 2026-12-23))
    static StereoCardLock card{};
    card.shape = picture_shape();
    const auto card_percent = [&](float at) {
        return std::max(stereo_card_percent(&card, std::min(at, sub_hud_pct)), std::min(text_float_floor(), at));
    };
    if (stereo_eye_right && rooms) {
        xf.ox = (float)window_start_pixels(width) + (float)stereo_hud_pixels(hud_percent(), width) * xf.sx;
        st_hud += (shift != 0 || xf.ox != 0.0f);
    } else if (stereo_eye_right) {
        float eff_hud = hud_percent();
        // (HOS_STEREO_BUBBLE_TRACE=1: each right-eye pane off the corners and the bottom band, and every bubble's, every
        // frame: its box, the bubble's frame and depth, and the shift; U for a pane with no box. For the speech bubbles' depth, 2026-12-07)
        static const bool bubble_trace = env_on("HOS_STEREO_BUBBLE_TRACE");
        static std::atomic<int> bubble_lines{0};
        char bubble_kind = 0;
        float bubble_z = -1.0f;
        StereoBox group{};
        const StereoBox pane_box = ui_uv ? StereoBox{ui_uv[0], ui_uv[1], ui_uv[2], ui_uv[3]} : StereoBox{};
        // (a speech bubble first, anywhere on the picture, every pane of it together, at the depth of the point the game
        // pins it to: its speaker. Every other pane is the HUD's, below)
        // (a menu's frame, a late mark's: none of the play's rules, its panes flat at the HUD's depth, below. Nor do they feed
        // the bubbles', cards' and panels' bookkeeping)
        const float z = ui_uv && !hud_late ? bubble_depth(ui_uv, &group) : 0.0f;
        const StereoBox* const hud_pane = ui_uv && !hud_late && !(z > 0.0f) ? &pane_box : nullptr;
        const bool card_on = stereo_card_note(&card, cur_frame, hud_pane) != 0;
        const bool reticle_on = seed();
        const bool panel_on = stereo_panel_note(&panel, cur_frame, hud_pane) != 0;
        if (panel_on) dialogue_seen_frame = cur_frame;   // (a talk: in_talk)
        if (hud_late) {
            // (the menu, the map screen, a loading screen: at the screen, as Longshot's own menu over it; not the HUD's depth
            // (the setting's, -1 %), which put the game's menu 19 px in front of Longshot's at 1920 (the user's capture,
            // interlaced reversed, 2026-12-13). A screen of its own, 2D: the screen is its depth)
            eff_hud = 0.0f;
            bubble_kind = 'P';
        } else if (z > 0.0f) {
            eff_hud = stereo_bubble_percent(stereo_packed_k(eye_k(), !camera_in_projection()), conv_frame, z);
            bubble_kind = 'A', bubble_z = z;
        } else if (card_on && !(ui_uv && 0.5f * (ui_uv[1] + ui_uv[3]) < 0.72f && hud_pane_compact(ui_uv))) {
            eff_hud = card_percent(eff_hud);
            bubble_kind = 'C';
        } else if (line_on && ui_uv && stereo_line_pane(pane_box) && !stereo_prompt_member(&prompts, pane_box)) {
            eff_hud = line_percent(eff_hud);
            bubble_kind = 'S', bubble_z = line_live;   // (the trace: S, and what the scene asks, %)
        } else if (panel_on && ui_uv && stereo_guide_pane(pane_box)) {
            bubble_kind = 'G';   // (the talk's button guide: the HUD's depth, not the box's float: stereo_bubbles.h)
        } else if (panel_on && (!ui_uv || stereo_panel_member(&panel, pane_box))) {
            eff_hud = panel_percent(eff_hud);
            bubble_kind = 'D', bubble_z = panel_live;   // (the trace: D, and what the scene under the box asks, %)
        } else if (ui_uv && reticle_on && aim_depth_have && stereo_reticle_member(&reticle, pane_box)) {
            eff_hud = stereo_reticle_percent(eye_k(), conv_frame, aim_depth_z, !camera_in_projection());
            group = reticle.box;
            bubble_kind = 'R', bubble_z = aim_depth_z;
            if (hud_tracing())
                logf("vk: stereo: hud reticle [%.2f..%.2f, %.2f..%.2f] z %.2f -> eff_hud %+.2f%%",
                     ui_uv[0], ui_uv[2], ui_uv[1], ui_uv[3], aim_depth_z, eff_hud);
        } else if (ui_uv) {
            const float vc = 0.5f * (ui_uv[1] + ui_uv[3]);
            if (vc >= 0.72f && stereo_minimap_pane(pane_box)) {
                // (the minimap's corner: the HUD's depth, as the other corners, not the band's float: stereo_bubbles.h)
                bubble_kind = 'M';
            } else if (vc >= 0.72f) {
                // (bottom subtitle / dialogue / prompt band: float smoothly in front of popping-out foreground geometry)
                eff_hud = std::min(eff_hud, sub_hud_pct);
            } else if (hud_pane_compact(ui_uv)) {
                bubble_kind = 'N';   // (a name card, a menu, a prompt by a bubble: the HUD's depth)
            } else if (vc < 0.72f) {
                bubble_kind = 'W';
            }
            if (hud_tracing())
                logf("vk: stereo: hud uv [%.2f..%.2f, %.2f..%.2f] -> eff_hud %+.2f%%", ui_uv[0], ui_uv[2], ui_uv[1], ui_uv[3], eff_hud);
        } else {
            // (unit-quad / instanced UI without screen-space vertex bbox: still float clear of popping-out subtitle-band geometry)
            eff_hud = std::min(eff_hud, sub_hud_pct);
            bubble_kind = 'U';
        }
        if (bubble_trace && bubble_kind && bubble_lines.fetch_add(1, std::memory_order_relaxed) < 60000) {
            if (ui_uv)
                logf("vk: stereo: bubble trace frame %llu %c [%.3f..%.3f, %.3f..%.3f] group [%.3f..%.3f, %.3f..%.3f] z %.2f conv %.2f k %.4f -> %+.3f%%",
                     (unsigned long long)cur_frame, bubble_kind, ui_uv[0], ui_uv[2], ui_uv[1], ui_uv[3], group.u0, group.u1,
                     group.v0, group.v1, bubble_z, conv_frame, eye_k(), eff_hud);
            else
                logf("vk: stereo: bubble trace frame %llu U -> %+.3f%%", (unsigned long long)cur_frame, eff_hud);
        }
        int half = 0;   // (what the left eye's was moved by)
        for (int i = 0; ui_uv && !hud_late && halves.frame == cur_frame && i < halves.n; i++)
            if (stereo_box_same(halves.box[i], pane_box)) half = halves.px[i];
        xf.ox = (float)window_start_pixels(width) + (float)(stereo_hud_pixels(eff_hud, width) + half) * xf.sx;
        st_hud += (shift != 0 || xf.ox != 0.0f);
    } else {
        xf.ox = (float)shift;
        if (ui_uv && !hud_late && !rooms) bubble_note_left(ui_uv);
        const StereoBox box = ui_uv ? StereoBox{ui_uv[0], ui_uv[1], ui_uv[2], ui_uv[3]} : StereoBox{};
        if (ui_uv && !hud_late && !rooms) {
            // (the panel as the last frame left it, whole: its tab, its choices and the hints beside it may be drawn before it, and
            // a choice's letters and button touch the choice alone. The band's panes apart from it stay where they are; so does a speech bubble, over its speaker)
            static uint64_t left_frame = 0;
            static StereoBox was{};
            const auto shown = [&] { return panel.seen != 0 && cur_frame >= panel.seen && cur_frame - panel.seen <= STEREO_CARD_HOLD; };
            if (left_frame != cur_frame) left_frame = cur_frame, was = shown() ? panel.cluster : StereoBox{};
            const auto on = [&](const StereoBox& whole) { return whole.u1 > whole.u0 && stereo_box_touch(box, whole, STEREO_PANEL_TOUCH); };
            const bool on_it = on(was) || (panel.seen == cur_frame && on(panel.cluster));
            bool bubble = false;
            {
                std::lock_guard lk(bubbles.mu);
                for (const BubbleFrame::Held& h : bubbles.held)
                    bubble |= h.frame != 0 && h.frame + 1 == cur_frame && stereo_box_inside(box, h.box, STEREO_BUBBLE_TOUCH);
            }
            const bool of_card = !bubble && stereo_card_note(&card, cur_frame, &box) &&
                                 !(0.5f * (box.v0 + box.v1) < 0.72f && hud_pane_compact(ui_uv));   // (the right eye's rule for a card's pane)
            if (!bubble && (of_card || on_it || stereo_panel_pane(box) || stereo_line_pane(box))) {
                seed();
                const bool of_line = !of_card && line_on && stereo_line_pane(box) && !stereo_prompt_member(&prompts, box);
                const bool of_panel = !of_card && !of_line && !stereo_guide_pane(box) && shown() && (on_it || on(panel.cluster));
                if (halves.frame != cur_frame) halves.frame = cur_frame, halves.n = 0;
                if ((of_card || of_line || of_panel) && halves.n < 64) {
                    const int px = -stereo_hud_pixels(of_card ? card_percent(hud_percent()) : of_line ? line_percent(hud_percent()) : panel_percent(hud_percent()), width) / 2;
                    halves.box[halves.n] = box, halves.px[halves.n++] = px;
                    xf.ox += (float)px * xf.sx;
                }
            }
        }
    }
    // (the crosshair on the point aimed at. The game aims from its own camera, the left eye's, at that picture's middle, and
    // the window cuts `shift` off its left side: the point is shift / 2 left of the window's middle, in both eyes the same,
    // the right one's depth shift apart. masterotaku's report, 2026-12-16: right of it, further the wider the separation)
    if (shift && ui_uv && !hud_late && aim_pane(ui_uv)) xf.ox -= (float)(shift / 2);
    xf.active = (shift != 0 || xf.ox != 0.0f || xf.oy != 0.0f);
    return xf;
}

// (stereo) The pause menu's 3D models in the window its panes are in, and the picture behind it the eyes' own (stereo_menu.h).
static StereoMenuEye menu_eyes[2];   // (left, right)

bool stereo_eyes_menu_candidate(const Texture* color0) {
    return hud_late && menu_fit_on() && stereo_eyes_shifting() && color0 && hud_picture && hud_picture->id == hud_picture_id &&
           color0->id != hud_picture_id && stereo_menu_stage(menu_eyes[stereo_eye_right], cur_frame) == STEREO_MENU_OPEN &&
           (color0->format == VK_FORMAT_B10G11R11_UFLOAT_PACK32 || color0->format == VK_FORMAT_R16G16B16A16_SFLOAT) &&
           window_shift_pixels(hud_picture->width) != 0 &&
           stereo_menu_picture_shape(color0->width, color0->height, hud_picture->width, hud_picture->height);
}

bool stereo_eyes_menu_xform(const Texture* color0, const float* ui_uv, StereoHudXform* out) {
    *out = StereoHudXform{};
    const bool other = stereo_eyes_menu_candidate(color0);
    const bool opening = !hud_late && menu_fit_on() && stereo_menu_opened(menu_backdrop, cur_frame);   // (play still drawn under it)
    if (!other && !((hud_late || opening) && menu_fit_on() && stereo_eyes_hud_candidate(color0))) return false;
    const uint32_t W = hud_picture->width, H = hud_picture->height;
    int sampled = 0, pictures = 0;
    bool of_picture = false;
    for (const NotedImage& m : stereo_eye_right ? right_images : graphics_images) {
        if (!m.t || m.written) continue;
        sampled++;
        of_picture |= m.t->id == hud_picture_id;
        pictures += twin_of(m.t) && stereo_menu_picture_shape(m.t->width, m.t->height, W, H);
    }
    if (opening) {
        if (color0->id != hud_picture_id || !stereo_menu_behind_play(menu_backdrop, cur_frame, pictures, ui_uv)) return false;
        menu_backdrop.frame = cur_frame;
        return true;   // (left as it is)
    }
    const StereoMenuDraw what = stereo_menu_step(menu_eyes[stereo_eye_right], cur_frame, !other, of_picture && sampled == 1, pictures, ui_uv);
    if (what == STEREO_MENU_NONE) return false;
    const int32_t shift = std::clamp(window_shift_pixels(W), 0, (int32_t)W - 1);
    if (what == STEREO_MENU_BEHIND && ui_uv) menu_backdrop.frame = cur_frame;
    if (!shift || what == STEREO_MENU_BEHIND) return true;   // (left as it is)
    const int32_t vcrop = std::min<int32_t>((int32_t)((uint64_t)shift * H / (2u * W)), (int32_t)(H / 2u) - 1);
    StereoMenuMap m = stereo_menu_in(W, H, shift, vcrop, stereo_eye_right);
    if (stereo_eye_right) m.ox += (float)window_start_pixels(W) * (1.0f - m.sx);   // (its window's start, and the turn it has now)
    if (what == STEREO_MENU_COPY) m = stereo_menu_out(m, W, H, color0->width, color0->height);
    out->sx = m.sx, out->sy = m.sy, out->ox = m.ox, out->oy = m.oy, out->active = true;
    if (stereo_eye_right) {
        out->again = stereo_menu_again(m, color0->width, what == STEREO_MENU_COPY);
        // (in a cut's ramp the window begins further in, so it ends further in too: the copy's second draw keeps to the columns
        // past its end, as many as the pair is moved by)
        const int32_t start = std::min(window_start_pixels(W), shift);
        if (start && what == STEREO_MENU_COPY)
            out->again_from = (int32_t)color0->width - (int32_t)((uint64_t)(shift - start) * color0->width / W);
    }
    static int told;
    if (told++ < 4 || hud_tracing())
        logf("vk: stereo: the menu's 3D picture %s in the %s eye, into #%u %ux%u: x %+.1f + %.4f, y %+.1f + %.4f",
             what == STEREO_MENU_COPY ? "copied out" : "put back", stereo_eye_right ? "right" : "left", color0->id, color0->width,
             color0->height, out->ox, out->sx, out->oy, out->sy);
    return true;
}

float stereo_eyes_convergence() { return conv_auto() ? conv_frame : 0.0f; }

void stereo_eyes_time(int which, int64_t ns) {
    if (which >= 0 && which < STT_COUNT) st_time[which] += ns;
}
void stereo_eyes_right_phases(const int64_t* delta, int n) {
    st_right_phases = std::min(n, 16);
    for (int i = 0; i < st_right_phases; i++) st_right_phase[i] += delta[i];
}
void stereo_eyes_forced_submit() { st_forced_submits++; }
void stereo_eyes_desc_note(bool right, int why) {
    if (why >= 0 && why < 12) st_desc_why[right ? 1 : 0][why]++;
}

bool stereo_eyes_recorded(VkCommandBuffer cmd) {
    for (const Readback& r : readbacks)
        if (r.cmd == cmd && !r.pending_seq) return true;
    return false;
}

void stereo_eyes_submitted(VkCommandBuffer cmd, VkSemaphore recordings, uint64_t sequence, VkFence fence) {
    for (size_t i = 0; i < readbacks.size();) {
        Readback& r = readbacks[i];
        bool done = false;
        if (r.pending_seq) {
            uint64_t value = 0;
            done = vkGetSemaphoreCounterValue(dev.device, recordings, &value) == VK_SUCCESS && value >= r.pending_seq;
        } else if (r.marker && r.cmd == cmd) {   // (never waited for: told by a later submission's look at the timeline)
            if (recordings && sequence) r.pending_seq = sequence;
            else if (fence) done = vkWaitForFences(dev.device, 1, &fence, VK_TRUE, 5000000000ull) == VK_SUCCESS;
            else if (!r.blind_frame) r.blind_frame = cur_frame;
        } else if (r.blind_frame) {
            done = cur_frame > r.blind_frame + 8;
        } else if (r.cmd == cmd) {
            VkResult result = VK_NOT_READY;
            if (recordings && sequence) {
                VkSemaphoreWaitInfo info{VK_STRUCTURE_TYPE_SEMAPHORE_WAIT_INFO};
                info.semaphoreCount = 1, info.pSemaphores = &recordings, info.pValues = &sequence;
                result = vkWaitSemaphores(dev.device, &info, 5000000000ull);
                if (result == VK_TIMEOUT) r.pending_seq = sequence;
            } else if (fence) {
                result = vkWaitForFences(dev.device, 1, &fence, VK_TRUE, 5000000000ull);
            }
            done = result == VK_SUCCESS;
            if (!done && result != VK_TIMEOUT) logf("vk: stereo eyes: completion wait returned %d", (int)result);
        }
        if (done) {
            finish(r);
            readbacks.erase(readbacks.begin() + (ptrdiff_t)i);
        } else {
            i++;
        }
    }
}

} // namespace mkwvk
