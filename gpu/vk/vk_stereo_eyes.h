// Milestone 4a of the stereo plan, the serial same-camera right eye (RX_VK_STEREO_REPLAY_CHECK with "eyes" in the trigger
// file). For one frame, each run of ops that draws into an eye image (a segment: from its first draw or clear to the next
// event, dispatch, transfer, barrier or change of targets) is replayed a second time right after it, from the state at its
// start, into right-eye twins of its attachments (vk_replay.cpp eye_close). The game's effects stay the left eye's: no
// counter reports, events or occlusion queries, the left eye's render conditions, and the storage writes of the right eye's
// draws saved before each one and put back after it. Eye images start from the audited producer's depth target and grow by
// the attachments of an eye segment and the destinations of a texture copy from one. Every twin is compared with its left
// image at the present, and the consumer draw's segment where it ends.
#pragma once

#include <cstdint>

#include "vk_texture.h"

namespace mkwvk {
/// (stereo) The Stereo 3D row as the run started (the game's settings, game/mods/graphics: stereo): 0 off, 1 side by side,
/// 2 full side by side, 3 cross-view, 4 interlaced, 5 interlaced reversed, 6 top and bottom. RX_VK_STEREO goes over it
int stereo_eyes_row();

struct NvnState;

extern thread_local bool stereo_eye_right;   // (the right eye's copy of a segment is being recorded)
extern bool stereo_eyes_live;                // (this frame runs the right eye: read on every op, so a flag)
inline bool stereo_eyes_frame() { return stereo_eyes_live; }
/// The frame the right eye runs in and its first eye image (the producer's depth target). globals: right-eye draws and
/// dispatches that store to global memory run, unprotected (the trigger word "globals": a diagnostic of one frame)
void stereo_eyes_arm(uint64_t frame, const Texture* root, bool globals, bool shift);
bool stereo_eyes_allow_globals();
/// Right-eye draws, and dispatches, that store to global memory: run or left out. Continuous mode: RX_VK_STEREO_GLOBALS
/// (saved, the default: they run, the op's bound storage buffers saved and put back; none); the one-frame check: "globals"
bool stereo_eyes_allow_global_draws();
bool stereo_eyes_allow_global_dispatches();
/// An op's 32-bit and wider global stores land only in its bound storage buffers (RX_VK_FOLLOW_STORES off): build_descriptors
/// notes all of them as written, for both eyes. Not its 8- and 16-bit ones: those always go through the page table
/// (spirv_emit_context.cpp), so a stage with them is unprotected (vk_draw.cpp global_stores_contained)
bool stereo_eyes_globals_saved();
/// RX_VK_STEREO_GLOBALS=all: a read-only binding stretched to its pool's end (vk_draw.cpp build_descriptors' bare reads,
/// up to 1 GB) is saved too. By default it is not: 150 MB a segment in Hyrule Field, and the right eye's run of the one draw
/// that binds it changed none of it (HOS_STEREO_SAVE_DIFF, 2026-11-22); its writes went to its other, small bindings
bool stereo_eyes_globals_all();
/// (the matched shading rate, stereo_vrs.h) The rate this run's mode asks for (RX_VK_STEREO_VRS=0: none), read before the
/// device is made: vk_main.cpp enables VK_KHR_fragment_shading_rate for it
int stereo_eyes_vrs_wanted();
/// vk_main.cpp: whether the device has the pipeline's fragment shading rate on
void stereo_eyes_vrs_device(bool on);
/// The rate the game's pipelines take as dynamic state this run: 0 none (the state is not dynamic, nothing is set)
int stereo_eyes_vrs_rate();
/// A draw's rate (stereo_vrs_draw): its first target or depth, its size
int stereo_eyes_draw_rate(const Texture* color0, const Texture* depth, uint32_t width, uint32_t height, bool see_through);
/// Continuous stereo (RX_VK_STEREO=sbs|sbs_full|xview|interlaced|interlaced_reversed|tab|leia): every frame runs the right eye with
/// its camera moved, and the presented picture is packed (stereo_eyes_pack). 0: off
int stereo_eyes_mode();
/// (left eye, a draw's descriptors made) a draw that samples an eye image into targets that are not: they are made eye images,
/// and the replay opens a segment at this draw (stereo_eyes_take_segment)
bool stereo_eyes_draw_left(VkCommandBuffer cmd, const Texture* const* colors, int n, const Texture* depth, uint64_t key,
                           const char* blocks = nullptr);
/// (HOS_STEREO_HUD_TRACE) whether this frame is traced: the draw then passes its stages' uniform blocks to stereo_eyes_draw_left
bool stereo_eyes_hud_tracing();
bool stereo_eyes_take_segment();
/// (vk_draw.cpp draw, the left eye, before stereo_eyes_draw_left) a pre-rendered movie's 2560 x 1440 target this draw samples,
/// while a movie is on screen with a sidecar frame: the sidecar's left eye written into it and its right eye into its twin,
/// before the draw reads it (vk_stereo_eyes.cpp movie_stereo_inject). Nothing when no such frame or target
void stereo_eyes_movie_draw(VkCommandBuffer cmd);
/// (the present) both eyes into a picture of its own (interlaced, side by side, full side by side twice as wide,
/// cross-view or top and bottom), which the
/// window shows instead of the game's: its image (null: the game's picture as it is). The present's sampled view of the
/// game's picture is that picture's while stereo_eyes_redirect is on (texture_view: stereo_eyes_packed_view)
/// From what the game shows of its picture (crop: null or empty, all of it); width and height: the packed picture's, shown whole
VkImage stereo_eyes_pack(VkCommandBuffer cmd, const Texture* tex, const int crop[4], uint32_t* width, uint32_t* height);
void stereo_eyes_redirect(bool on);
VkImageView stereo_eyes_packed_view(const Texture* t, VkImageViewType type, VkFormat format, VkImageAspectFlags aspect,
                                    uint32_t level, uint32_t levels, uint32_t layer, uint32_t layers, VkComponentMapping cm,
                                    VkImageUsageFlags usage);
/// (vk_texture.cpp) a texture destroyed: its twin goes once the frame's work is done; nothing keeps its pointer
void stereo_eyes_texture_gone(const Texture* t);
/// The image an op writes in this eye: the twin's in the right eye (a texture clear, a buffer-to-texture copy run again)
VkImage stereo_eyes_image(const Texture* t);
/// (each command buffer's replay, the left eye's) twins of textures uploaded again since they were seeded, copied again
void stereo_eyes_replay_begin(VkCommandBuffer cmd);
/// (a draw's descriptors made, the left eye's) the images it reads and writes, kept for the draws that reuse them
void stereo_eyes_graphics_noted();
/// (vk_draw.cpp) the right eye's camera copies forgotten: each command buffer's replay, whose submission may publish new
/// contents at the same addresses
void stereo_camera_cache_reset();
/// (vk_main.cpp) the window's first screen row: even 0, odd 1 (line interlacing counts rows on the screen)
int stereo_window_row_parity();
/// (milestone 4c) The right eye's camera: whether its view blocks are shifted (the trigger word "shift"), and the patch of a
/// copy of one (stereo_math.h stereo_block_patch; HOS_STEREO_STRENGTH and HOS_STEREO_CONV, as the harness). False: not
/// the picture's camera, the left eye's block serves
bool stereo_eyes_shifting();
/// block: a copy of the first n bytes of a view block bound size bytes long, the picture's camera's (0x3500) or the effects'
/// (0x210: stereo_math.h stereo_fx_block_patch)
/// prog, slot: the program whose descriptors are being made, the block's slot: the game's light and shadow boxes' blocks
/// (stereo_eyes_box) are moved too (stereo_math.h stereo_box_patch)
bool stereo_eyes_camera(uint8_t* block, uint64_t n, uint64_t size, uint64_t prog = 0, int slot = -1);
/// (vk_world_layer.cpp, the right eye) The scene's view-projection, row major, made the right eye's; p: its projection. True too
/// when both eyes have one camera (no separation: the same-camera check, a cut's first frame). False: not the picture's camera
bool stereo_eyes_view_projection(float vp[16], const float p[16]);
/// Programs whose effects' block (0x210) keeps the left eye's position (0x000) and V^-1 (0x100) in the right eye: the window
/// light shafts in Link's house (5b2f3e8c5fd94e0c, f0cdc6df0: their brightness alike in both eyes). That program is also the
/// depth pass of the leaves lying on Kokiri's paths, whose colour pass 4a91d92f1b5a8d3e tests EQUAL against it with the same
/// vertex stage (it reads the eye's position): given the right eye's position, the colour pass missed the depth the first
/// wrote and the HDR sky showed through, white leaves in the right eye only (2026-12-09, the F7 trace's frame 2621: 145
/// depth texels, 0 coloured). The pair keeps one camera. vk_draw.cpp keeps their copies out of the shared camera cache.
inline bool stereo_eyes_keeps_left_eye(uint64_t prog) {
    return prog == 0x5b2f3e8c5fd94e0cull || prog == 0x4a91d92f1b5a8d3eull;
}
/// Whether this right-eye draw's painted reflection is given its own place (stereo_matcap_progs.h; HOS_STEREO_MATCAP=0: none), and
/// it done: the draw's camera block, made the right eye's already, turned for its object (obj: the vertex stage's c1 as submitted,
/// 0x100 bytes; stereo_math.h stereo_matcap_turn). Such a draw's block is its own: never kept for another, never in a plan
bool stereo_eyes_matcap(uint64_t prog);
/// gain: how much further, for one blended with the surface's own place: from its reflection's part, the material's number at
/// stereo_eyes_matcap_blend (an index into the fragment stage's c5; -1: not blended)
void stereo_eyes_matcap_turn(uint8_t* block, uint64_t n, const uint8_t* obj, bool vertex, float gain);
int stereo_eyes_matcap_blend(uint64_t prog);
float stereo_eyes_matcap_gain(float w);
/// The depth's margin for the draw whose block was turned last (stereo_matcap_margin): asked as its state is set, after its descriptors
float stereo_eyes_matcap_margin();
/// A mirror's picture (stereo_math.h stereo_mirror_camera; HOS_STEREO_MIRROR=0: none): a target the game draws from the picture's camera
/// mirrored, known for one when a later draw looks it up through that very camera. Then it is an eye image, drawn for both eyes.
/// _seen (the left eye): a draw into a target from such a camera (its block's first 0xb0 bytes)
/// _sampled (the left eye, after its descriptors): whether the draw reads such a target; _known: its object block's matrix, and whether
/// it is that camera's: that program's block is the right eye's own from now on (_reader)
/// _right: the right eye's draw is into such a target (t; null: not), so its camera is moved the mirror's way
/// _lookup: that matrix, the right eye's (block: the object block's copy); false: not one of them, nothing changed
bool stereo_eyes_mirror_on();
void stereo_eyes_mirror_seen(const Texture* t, const uint8_t* camera);
bool stereo_eyes_mirror_sampled();
void stereo_eyes_mirror_known(uint64_t prog, const uint8_t* block);
bool stereo_eyes_mirror_target(const Texture* t);
bool stereo_eyes_mirror_reader(uint64_t prog);
void stereo_eyes_mirror_right(const Texture* t);
bool stereo_eyes_mirror_lookup(uint8_t* block);
/// (vk_draw.cpp uniform_range, the right eye) whether this program's block at this slot is one of a light or shadow box's that
/// stereo_eyes_camera moves (HOS_STEREO_BOXES=0: none)
bool stereo_eyes_box(uint64_t prog, int slot);
/// (diag, HOS_STEREO_PVM_PROBE=1) a right-eye block's bytes looked over for a P V M of the picture's camera, logged once
bool stereo_pvm_probe_on();
void stereo_pvm_probe(uint64_t prog, int slot, uint64_t size, const uint8_t* bytes, uint64_t n);
/// (diag, HOS_STEREO_HOT=1) where the right eye's saturated patches start: a right-eye op's program noted for its segment, and
/// at the segment's end its eye images and their left ones reduced to block means on the GPU and read back with the frame
void stereo_eyes_hot_prog(uint64_t key);
void stereo_eyes_hot_target(const Texture* t);
/// (diag, HOS_STEREO_HOT=3) at each right-eye draw of segments 76-86: its 1280x720 B10G11R11 colour target as the draws before it
/// left it, against the left eye's finished one; a block far brighter names the previous draw's program
bool stereo_eyes_hot_draws();
void stereo_eyes_hot_draw(VkCommandBuffer cmd, const Texture* target);
// (HOS_STEREO_HOT=3, the left eye's side: a segment opened and closed (vk_replay.cpp eye_open, eye_close), whether one is
// open, and its draws' programs)
bool stereo_eyes_hot_left_on();
void stereo_eyes_hot_left_open();
void stereo_eyes_hot_left_close(VkCommandBuffer cmd);
void stereo_eyes_hot_prog_left(uint64_t key);

// (HOS_STEREO_LEAF_TRACE) a draw or clear and the attachment writes it recorded, identified by its guest packet.
struct StereoLeafOp {
    uint64_t packet = 0, key = 0, indirect = 0, count_addr = 0;
    uint32_t opcode = 0, depth = 0, cull = 0, blend = 0, color_mask = 0;
    uint32_t sampled[12]{};
    uint64_t vertex_ubo = 0, task_ubo = 0, mesh_ubo = 0, fragment_ubo = 0;
    uint64_t task_ssbo = 0, mesh_ssbo = 0, fragment_ssbo = 0;
    int32_t scissor[4]{};
    const char* outcome = "unsubmitted";
    VkBuffer args = VK_NULL_HANDLE, count = VK_NULL_HANDLE;
    VkDeviceSize args_offset = 0, count_offset = 0;
    uint32_t args_stride = 0, args_records = 0;
};
struct StereoLeafAttachment {
    Texture* texture;
    uint32_t level, layer;
    VkImageAspectFlags aspect;
};
bool stereo_eyes_leaf_trace_active();
void stereo_eyes_leaf_trace_op(VkCommandBuffer cmd, const StereoLeafOp& op, const StereoLeafAttachment* images,
                               uint32_t nimages);

/// (diag, HOS_STEREO_SKIP_RIGHT=<program keys>) those programs' draws left out of the right eye alone
bool stereo_eyes_skip_right(uint64_t key);
void stereo_eyes_hot_segment(VkCommandBuffer cmd);
/// (test, HOS_STEREO_PVM=1) every P V M of the picture's camera in a right-eye block moved for the right eye; the number moved
bool stereo_pvm_all_on();
int stereo_pvm_all(uint8_t* block, uint64_t n);
/// (vk_draw.cpp uniform_range, both eyes) whether a block this long is the culling block, its planes to be widened to hold both
/// eyes (HOS_STEREO_CULL=0: no)
bool stereo_eyes_cull_block(uint64_t size);
void stereo_eyes_hot_op(uint32_t op);                          // (diag, HOS_STEREO_HOT_DUMP: the right eye's ops in a segment, by kind)
void stereo_eyes_hot_depth(const Texture* t);                  // (diag, HOS_STEREO_HOT_DUMP: a right-eye draw's depth target)
void stereo_eyes_hot_ubo(int stage, int slot, uint64_t size);  // (diag, HOS_STEREO_HOT_DUMP: a right-eye uniform block's size)
/// block: a copy of the culling block's first n bytes; its planes widened (stereo_math.h stereo_cull_widen). Whether they were
bool stereo_eyes_cull(uint8_t* block, uint64_t n);
/// (vk_draw.cpp uniform_range, left eye) widen the camera block's 0xc30 occlusion grid in the left eye's culling passes too
bool stereo_eyes_occlusion_left(uint8_t* block, uint64_t n);
/// (rx_option HOS_OPT_STEREO_CULL, the game's thread) the eye distance the game's CPU culling is widened by
/// (game-core's stereo_cull.rs (the site stereo.cullSnapshot)), millimetres, as of the last frame; 0 when stereo is off, HOS_STEREO_CULL=0 or the camera's
/// projection version
int stereo_eyes_cull_mm();
/// How much of the picture's width the eyes' crop cuts off, in millionths, for the game's cameras to be opened by, so that what
/// is left of their picture is the frame the game was made for (host/rx_backend.c rx_stereo_lens_ppm). 0: not opened
int stereo_eyes_lens_ppm();
void stereo_eyes_unprotected(uint64_t key);
/// (eye_close) start: begins counting the right eye's unprotected stores in its segment (returns false); end: whether there
/// were any (its trailing barrier is kept then)
bool stereo_eyes_segment_unprotected(bool start);
bool stereo_eyes_is_eye(const Texture* t);
/// (HOS_STEREO_SKIN_PROBE, diag) whether this program is one of Link's skin programs or #669's filter; their sampled
/// bindings logged (vk_draw.cpp build_descriptors); writes to the non-eye textures they sample logged (texture_written)
bool stereo_skin_probe(uint64_t key);
void stereo_skin_probe_sampled(uint64_t key, uint32_t binding, uint32_t cbuf, uint32_t offset, uint32_t element, const Texture* t);
void stereo_skin_probe_written(const Texture* t, const char* why);
void stereo_skin_probe_target(uint64_t key, const Texture* t, bool mesh);
/// Counted up at every change of which textures are eye images (a twin made or freed, stereo on or off): vk_draw.cpp's
/// right-eye view cache holds its answers while it stands
uint64_t stereo_eyes_twins_gen();
/// t made an eye image, its twin seeded from it (outside a pass). False: no twin can be made for it
bool stereo_eyes_twin(VkCommandBuffer cmd, const Texture* t);
/// The twin's view in the left view's place (null: no twin): a 2D attachment view, or any view as texture_view makes it
VkImageView stereo_eyes_view(const Texture* t, VkFormat format, uint32_t level, uint32_t layer, VkImageAspectFlags aspect);
VkImageView stereo_eyes_twin_view(const Texture* t, VkImageViewType type, VkFormat format, VkImageAspectFlags aspect,
                                  uint32_t level, uint32_t levels, uint32_t layer, uint32_t layers, VkComponentMapping cm,
                                  VkImageUsageFlags usage);
// The images a draw or dispatch reads and writes, noted as its descriptors are made (build_descriptors). Left eye: a
// dispatch that reads or writes an eye image runs again for the right eye (vk_replay.cpp), every image it writes made an
// eye image first. Right eye: one it writes that is not an eye image would be the left eye's: the op is left out.
void stereo_eyes_images_begin();
void stereo_eyes_note_image(const Texture* t, bool written);
bool stereo_eyes_images_unsafe();
// (right_runs false: the right eye rejects this dispatch before its descriptors, so the storage its run would start from is
// not kept: no save and restore loops, vk_draw.cpp dispatch)
bool stereo_eyes_dispatch_left(VkCommandBuffer cmd, uint64_t key, bool right_runs = true);
bool stereo_eyes_take_dispatch();
/// (vk_replay.cpp eye_close, around a dispatch's right-eye run) the storage its left run wrote: as it was before that run
/// while the right eye's runs, the left eye's results put back after
void stereo_eyes_right_inputs(VkCommandBuffer cmd);
void stereo_eyes_left_results(VkCommandBuffer cmd);
/// (vk_draw.cpp dispatch) the right eye's run of a dispatch was recorded, not left out
void stereo_eyes_dispatch_right(uint64_t key);
/// (vk_replay.cpp eye_close) The game's own anti-aliasing: the edge pass's right-eye list kept (out, before
/// stereo_eyes_left_results puts the left eye's back), in place while the right eye's weights run (in), the left eye's put
/// back after it (out)
void stereo_eyes_aa_edges_in(VkCommandBuffer cmd);
void stereo_eyes_aa_edges_out(VkCommandBuffer cmd);
/// The fog's table of tile depths (stereo_math.h STEREO_FOG_TABLE_PROG), the right eye's own for its own fog. In (vk_draw.cpp
/// fog_cull_copy, before the right eye's fog): this frame's kept table put in the guest's at `at` of `buffer`, the left eye's
/// kept; false: none was kept, or not of that one. Out (vk_replay.cpp eye_close, before stereo_eyes_aa_edges_out and
/// stereo_eyes_left_results): the left eye's put back, or the table the right eye's run just wrote kept
bool stereo_eyes_fog_table_in(VkCommandBuffer cmd, VkBuffer buffer, VkDeviceSize at);
void stereo_eyes_fog_table_out(VkCommandBuffer cmd);
/// A texture copy's right-eye copy, after the left one (outside a pass)
void stereo_eyes_copy(VkCommandBuffer cmd, const Texture& src, const Texture& dst, const VkImageCopy& copy);
/// A scaled/converting texture blit's stereo handling (outside a pass): adjusts left_bl for HUD background captures
/// from hud_picture and records the matching right-eye blit into dst's twin
void stereo_eyes_blit(VkCommandBuffer cmd, const Texture& src, const Texture& dst, VkImageBlit& left_bl, VkFilter filter);
/// An eye image written in a way the right eye does not follow yet (logged once a kind)
void stereo_eyes_uncovered(const char* what, const Texture* t);
/// A right-eye draw left out, and why (counted, the first few logged)
void stereo_eyes_skipped(const char* why, uint64_t key);
// The storage buffer ranges a right-eye draw writes, noted as its descriptors are made, saved before it and put back
// after it (outside a pass), so the game sees the left eye's writes alone.
void stereo_eyes_writes_begin();
void stereo_eyes_note_write(VkBuffer buffer, VkDeviceSize offset, VkDeviceSize size);
/// 1: saved (outside a pass now), 0: nothing to save, -1: it could not be saved (the draw must be left out)
/// (the right eye) Saves what the op about to run writes that its segment has not saved yet; 1 copied, 0 nothing to copy,
/// -1 no scratch (the op is left out). Put back at the segment's end, stereo_eyes_restore
int stereo_eyes_save(VkCommandBuffer cmd);
/// (HOS_STEREO_SAVE_LOG) The op the next save is for: its program, a dispatch or a draw, whether it reads the picture's camera
void stereo_eyes_save_op(uint64_t key, bool dispatch, bool camera);
void stereo_eyes_restore(VkCommandBuffer cmd);
/// True when right-eye storage saves or dispatch pre-left inputs are pending restoration (do not split the part mid-segment)
bool stereo_eyes_split_blocked();
/// The consumer draw was in the segment being recorded (left eye); taken once by the segment's end
void stereo_eyes_consumer();
bool stereo_eyes_take_consumer();
void stereo_eyes_segment_done(uint64_t ops);
/// Left and twin of each read back for comparison once the recording is done
void stereo_eyes_compare(VkCommandBuffer cmd, const char* where, const Texture* const* list, int n);
/// At the present: every twin compared, the eye frame over; the next one begun when armed for it
void stereo_eyes_frame_end(VkCommandBuffer cmd, uint64_t frame);
bool stereo_eyes_recorded(VkCommandBuffer cmd);
void stereo_eyes_submitted(VkCommandBuffer cmd, VkSemaphore recordings, uint64_t sequence, VkFence fence);

// (vk_draw.cpp) whether the state's targets hold an eye image; if so every attachment gets its twin (outside a pass). mesh: the
// segment would start with a mesh draw (the floor mist's own depth, then: HOS_STEREO_MIST_ROOT)
bool stereo_eye_targets(VkCommandBuffer cmd, NvnState& s, bool mesh);
/// Whether a mist block (STEREO_MIST_BLOCK_BYTES, n of them read) holds the picture's camera; false with HOS_STEREO_MIST_ROOT=0
bool stereo_eyes_mist_picture(const uint8_t* block, uint64_t n);
/// A draw of a segment that rule opened: its program logged, each once
void stereo_eyes_mist_note(uint64_t prog, uint32_t w, uint32_t h);
/// (stereo_noise_patch.h) Whether a program's fragment stage that reads a noise at the screen's place is patched to take the
/// right eye's move (vk_progcache.cpp): HOS_STEREO_SCREEN_NOISE=0 leaves it as the game made it, both eyes reading the
/// noise at the same place of their pictures (at the greatest depth), as before. Read once
bool stereo_screen_noise_on();
/// The move a patched stage adds to its noise's places, at depth w as du / w of the picture's width: k conv in the right
/// eye's draws while the eyes are shifted (its camera is the left eye's moved by 2 k conv / P00), 0 in the left eye's and
/// with the cameras' projections given apart (HOS_STEREO_CAMERA=projection)
float stereo_eyes_screen_du();
/// Where it is pushed, and where the patched stage reads it: the 4 bytes after the mesh fallback's indirect input (its block's
/// + 24), which no stage reads since Longshot 4.2 (emit_spirv.h: the fallback's fit shift was there, pushed by its own programs
/// alone) and nothing else pushes; inside every program's push range (vk_draw.cpp kPushSize, which asserts the place)
constexpr uint32_t kStereoNoisePushOffset = 88;
/// (vk_draw.cpp) the state's attachments compared, left and twin
void stereo_eye_compare_targets(VkCommandBuffer cmd, NvnState& s, const char* where);

/// (milestone 5) Automatic convergence (HOS_STEREO_CONV=auto or the Convergence row at Auto): a segment of the left eye that
/// binds the picture's camera block (block: its bytes, n of them) and writes depth names the frame's main depth (the largest)
/// and its projection; its grid is read at the frame's end (stereo_conv.h)
void stereo_eyes_conv_note(const Texture* depth, const uint8_t* block, uint64_t n);
/// The picture's width over its height, which its cameras are told by (dlss_picture_projection's wide; 0: 16:9): stereo_shape.h
float stereo_eyes_wide();
/// The picture the gameplay upscale just wrote: the draws on it after this, in the frame, are the HUD's. The automatic
/// convergence's depth grid is copied here (the world's depth whole, before the game clears it)
void stereo_eyes_hud_mark(VkCommandBuffer cmd, const Texture* picture);
/// A frame with no gameplay upscale (the pause menu: the game blurs its last picture and draws the menu over it): its first
/// draw into the picture the last mark named marks it, and the frame's 2D panes take the HUD's depth, flat. Call before
/// stereo_eyes_hud_candidate for each draw; the left eye's alone count
void stereo_eyes_hud_late_mark(const Texture* color0);
/// A right-eye draw into a target of the HUD's picture's size after its mark (with a HUD depth): its descriptors are built
/// again, so stereo_eyes_hud_shift knows what it samples
bool stereo_eyes_hud_candidate(const Texture* color0);
/// (HOS_STEREO_HUD_TRACE) a HUD candidate's verdict logged; camera: it binds the picture's camera (left as it is). Returns camera
bool stereo_eyes_hud_note(uint64_t key, int px, bool camera);
/// The right eye's HUD shift in pixels for a draw whose first colour target is color0 (0: not the HUD, or no HUD depth)
int stereo_eyes_hud_shift(const Texture* color0, uint32_t width);
/// Per-eye HUD viewport transform matching the symmetric stereo-window crop in stereo_eyes_pack (keeps HUD 1:1 unclipped).
/// ui_uv: optional screen-space [u0, v0, u1, v1] in [0..1] of the UI pane's vertices (for subtitle-band clearance & NPC text globes)
/// far_uv: the box of a pane too far past the picture to have a ui_uv; taken for the minimap's rooms only (stereo_hud_rooms)
struct StereoHudXform {
    float sx = 1.0f, sy = 1.0f, ox = 0.0f, oy = 0.0f;
    bool active = false;
    float again = 0.0f;   // (not 0: the draw once more, its viewport that many pixels aside, unscissored: stereo_menu.h stereo_menu_again)
    int32_t again_from = 0;   // (the first column of the target that second draw may write)
};
StereoHudXform stereo_eyes_hud_xform(const Texture* color0, uint32_t width, uint32_t height,
                                     const float* ui_uv = nullptr, const float* far_uv = nullptr);
/// (HOS_STEREO_MENU_FIT, stereo_menu.h) Whether a draw into color0 may be the pause menu's copy of its picture, to draw a 3D model
/// on: such a draw's descriptors are built again, so stereo_eyes_menu_xform knows what it samples
bool stereo_eyes_menu_candidate(const Texture* color0);
/// The pause menu's own rule for a draw, before the interface's (stereo_eyes_hud_xform): true when it is the picture behind the
/// menu, that copy, or the copy put back with the model; *out is then its transform (not active: left as it is)
bool stereo_eyes_menu_xform(const Texture* color0, const float* ui_uv, StereoHudXform* out);
/// A 0x3500 camera block bound at a left-eye segment's opening (its first 0xb0 bytes): a mirrored one (a planar reflection's,
/// V's determinant negative) is logged, with whether its projection is the picture's (then patched as the main camera)
void stereo_eyes_view_seen(const uint8_t* block, bool picture);
/// The automatic convergence this frame (metres), 0 when it is fixed
float stereo_eyes_convergence();

/// (stereo profiling) the render thread's time by stereo step, summed and logged as ms a frame with the 600-frame line:
/// the whole replay, the right eye's segments (their replay, and the barriers and storage copies around it), finding the
/// eye roots, ops run again into twins, the per-replay renewal, the submit hooks, the packing and the frame's end
enum StereoTime { STT_REPLAY, STT_RIGHT, STT_RIGHT_REPLAY, STT_ROOTS, STT_AGAIN, STT_BEGIN, STT_SUBMIT, STT_PACK, STT_END,
                  STT_COUNT };
void stereo_eyes_time(int which, int64_t ns);
/// Graphics descriptor subphases for the stereo columns in the frame trace, under replay_mu.
struct StereoUniformTime {
    int64_t full = 0, delta = 0;
};
extern StereoUniformTime stereo_uniform_time[2];
extern bool stereo_cpu_timing_frame;
/// The replay's own phase timers (vk_internal.h PROF_*) while the right eye replayed, by phase
void stereo_eyes_right_phases(const int64_t* delta, int n);
/// A command buffer submitted on its own because it holds stereo work (stereo_eyes_recorded)
void stereo_eyes_forced_submit();
/// (stereo profiling) A draw's descriptors in one eye: 0 reused, else the first reason they were built (vk_draw.cpp draw)
void stereo_eyes_desc_note(bool right, int why);

} // namespace mkwvk
