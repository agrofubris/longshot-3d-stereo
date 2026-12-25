"""Game-free checks for the same-camera right eye (RX_VK_STEREO_REPLAY_CHECK "eyes", gpu/vk/vk_stereo_eyes.h).

The segment rules are cut out of gpu/vk/vk_replay.cpp and compiled against the real op list: every op the game can see
(events, transfers, dispatches, buffer clears) or that changes what is drawn into (targets, barriers, a command buffer's
edges) ends a right-eye segment, and every op is either a boundary, a start or drawing state, so a new op needs a decision
here. The rest are source checks of what the right eye leaves to the left eye: counters, occlusion queries, render
conditions, uniform updates and storage writes.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


def block(source, marker):
    if source.count(marker) != 1:
        raise ValueError("Expected exactly one " + marker)
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


TEST = r'''
#include <cassert>
#include <cstdint>
#include "rx_nvn.h"

struct NvnState { bool render_enabled = true, raster_discard = false; };

// PRODUCTION_FUNCTIONS

int main() {
    // what the game sees or what changes the targets: always a segment's end
    const uint32_t boundaries[] = {NOP_SIGNAL_EVENT, NOP_WAIT_EVENT, NOP_DISPATCH, NOP_DISPATCH_INDIRECT, NOP_COPY_B2B,
                                   NOP_COPY_B2T, NOP_COPY_T2B, NOP_COPY_T2T, NOP_CLEAR_BUF, NOP_CLEAR_TEX, NOP_BARRIER,
                                   NOP_SET_RT, NOP_BEGIN, NOP_END, NOP_JUMP, NOP_CALL};
    for (uint32_t op : boundaries) assert(eye_boundary(op));
    // drawing state and the ops the right eye handles inside a segment (counters skipped, conditions reused, updates counted)
    const uint32_t inside[] = {NOP_REPORT_COUNTER, NOP_RESET_COUNTER, NOP_UPDATE_UB, NOP_RENDER_COND, NOP_RENDER_ENABLE,
                               NOP_RASTER_DISCARD, NOP_VIEWPORTS, NOP_SCISSOR, NOP_DEPTH_RANGE, NOP_BIND_PROGRAM,
                               NOP_BIND_STATE, NOP_BIND_VATTR, NOP_BIND_VSTREAM, NOP_BIND_VBUF, NOP_BIND_UBO, NOP_BIND_SSBO,
                               NOP_BIND_TEX, NOP_BIND_SAMP, NOP_BIND_IMG, NOP_BIND_BUFS, NOP_STENCIL, NOP_POLY_OFFSET,
                               NOP_BLEND_COLOR, NOP_SET_TEX_POOL, NOP_SET_SAMP_POOL, NOP_COPY_STRIDE, NOP_DEPTH_CLAMP,
                               NOP_PRIMITIVE_RESTART, NOP_PUSH_CONST,
                               NOP_DISCARD};   // (Longshot 4.2: RX_VK_PERF_LINES' count of NVN's discards, nothing written)
    const uint32_t starts[] = {NOP_DRAW, NOP_DRAW_IDX, NOP_DRAW_INDIRECT, NOP_DRAW_MESH, NOP_CLEAR_COLOR, NOP_CLEAR_DS};
    NvnState on;
    for (uint32_t op : inside) assert(!eye_boundary(op) && !eye_starts(op, on));
    for (uint32_t op : starts) assert(!eye_boundary(op) && eye_starts(op, on));
    // every op decided: a new one fails here until it is put in one of the three lists
    assert(sizeof boundaries / sizeof *boundaries + sizeof inside / sizeof *inside + sizeof starts / sizeof *starts ==
           NOP_COUNT_);
    // nothing drawn, no segment: a draw with rendering off or the rasterizer discarding, a clear with rendering off
    NvnState off;
    off.render_enabled = false;
    for (uint32_t op : starts) assert(!eye_starts(op, off));
    NvnState discard;
    discard.raster_discard = true;
    assert(!eye_starts(NOP_DRAW_MESH, discard) && !eye_starts(NOP_DRAW, discard) && eye_starts(NOP_CLEAR_DS, discard));
    return 0;
}
'''


def source_checks():
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    close = block(replay, "void eye_close(VkCommandBuffer& cmd, const uint8_t* end, NvnState& main_s, const TurfActorSnapshot& turf_actor) {")
    # (the right eye is replay() from the segment's start with stereo_eye_right set (Longshot has no parallel replay's worker
    # mode: the loop skips what only the game's own pass does), its own occlusion queries or none, on the left eye's conditions)
    for text in ("NvnState s = g.s;", "s.occ_on = false;", "g.cond_at = 0;", "ub_limit = g.ub > pruned ? g.ub - pruned : 0;",
                 "replay(cmd, s, g.p, turf_actor, end);", "stereo_eyes_restore(cmd);", "stereo_eye_right = false;",
                 "ub_limit = SIZE_MAX;"):
        assert text in close, text
    assert close.index("stereo_eye_right = true;") < close.index("replay(cmd, s, g.p, turf_actor, end);") < close.index(
        "stereo_eye_right = false;")
    walk = block(replay, "void replay(VkCommandBuffer& cmd, NvnState& s, const uint8_t* p, const TurfActorSnapshot& turf_actor,")
    assert "stereo_eye_right && (h.op == NOP_REPORT_COUNTER || h.op == NOP_RESET_COUNTER)" in walk
    assert "eye_seg.conds.push_back(s.render_enabled ? 1 : 0);" in walk
    assert "if (eye_seg.open && eye_boundary(h.op)) eye_close(cmd, p, s, turf_actor);" in walk
    # (the right eye's own mode in the loop: an update the left eye appended moves its limit on, a condition is the left
    # eye's outcome, and its segment is recorded whole, in the left eye's part)
    assert "if (u.size && u.size <= avail - sizeof u) ub_limit++, ub_gen++;" in walk
    # (Longshot 4.2: the state ops are apply_state's, which replay calls as apply_state<true>; the right eye's condition is
    # the left eye's outcome there, in order, through stereo_right_cond_take)
    take = block(replay, "bool stereo_right_cond_take() {")
    assert "eye_seg.conds[eye_seg.cond_at] != 0" in take and "eye_seg.cond_at++;" in take
    state = block(replay, "[[gnu::always_inline]] inline bool apply_state(NvnState& s, uint32_t op,")
    cond = state[state.index("case NOP_RENDER_COND:"):]
    assert cond.index("if (stereo_eye_right) {") < cond.index("s.render_enabled = stereo_right_cond_take();") < cond.index("break;")
    assert "apply_state<true>(s, h.op, a, avail," in walk
    assert "if (op_is_work(h.op) && !stereo_eye_right) {" in walk and "if (part_end_wanted && !stereo_eye_right" in walk
    # (a segment open at the stream's end is closed there, not left for the next one)
    assert walk.index("if (eye_seg.open && !stereo_eye_right) eye_close(cmd, p, s, turf_actor);") < walk.index("nvn_op_hdr h;")
    assert "ub_pruned_total++;" in block(replay, "void ub_prune(uint64_t done) {")
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    body = block(draw, "void draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {")
    # (a right-eye draw that writes storage makes its descriptors again, noting what it writes, saved before it is issued)
    assert "!eye_writes && !hud_candidate && !prev_depth_fb" in body
    assert "!early_rebind && !eye_writes && !hud_candidate &&\n" in body   # (nor the uniform-only delta path: it builds no descriptors)
    assert body.index("if (eye_writes) stereo_eyes_writes_begin();") < body.index("build_descriptors(s, p);")
    save = body.index("const int saved = stereo_eyes_save(cmd);")
    assert body.index("bind_descriptors)(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, p)") < save
    # (a draw whose storage could not be saved is left out, not drawn unprotected)
    assert body.index('stereo_eyes_skipped("its storage could not be saved", p.key);', save) < body.index(
        "if (saved > 0) begin_pass(cmd, at);", save)
    # (a mesh fallback's compute runs in fallback_record, before that place: its storage is saved before it, or the draw left out)
    first = body.index("if (eye_writes && p.fallback && d.mesh && !batched) {")
    lost = body.index('stereo_eyes_skipped("a mesh fallback\'s storage could not be saved", p.key);', first)
    run = body.index("|| batched || fallback_record(cmd, p, d);")
    assert body.index("build_descriptors(s, p);") < first < body.index("if (stereo_eyes_save(cmd) < 0) {", first) < lost
    assert lost < body.index("SKIP_HERE();", lost) < run and body.count("fallback_record(cmd, p, d)") == 1
    assert "if (stereo_eye_right) {   // (stereo: a history is the left eye's alone)" in body   # (a mod's history blend stays the left eye's)
    # (the storage the right eye's ops wrote is put back once, at its segment's end, after its replay: not at each draw, so a
    # later right-eye op in the segment reads what the earlier ones wrote, and a range is saved once per segment)
    assert "stereo_eyes_restore(cmd)" not in body
    close = block(replay, "void eye_close(VkCommandBuffer& cmd, const uint8_t* end, NvnState& main_s, const TurfActorSnapshot& turf_actor) {")
    # (a draw segment's edges have no full barrier unless RX_VK_STEREO_EDGE_BARRIERS=1; a dispatch's keep them, and the
    # trailing one stays after unprotected stores, which also take one before them)
    assert 'getenv("RX_VK_STEREO_EDGE_BARRIERS") && atoi(getenv("RX_VK_STEREO_EDGE_BARRIERS")) != 0' in close
    assert "const bool edges = all_edges || g.dispatch;" in close
    assert "if (edges) full_barrier(cmd, \"barrier (before the right eye's segment)\");" in close
    assert ("if (edges || stereo_eyes_segment_unprotected(false)) full_barrier(cmd, \"barrier (after the right eye's "
            "segment)\");") in close
    assert 'full_barrier(cmd, "barrier (before a right-eye draw with unprotected stores)");' in body
    assert replay.count("eye_seg.dispatch = true;") == 1
    assert close.index("replay(cmd, s, g.p, turf_actor, end);") < close.index("stereo_eyes_restore(cmd);") < close.index(
        "stereo_eyes_left_results(cmd);")
    eyes_src = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    save_fn = block(eyes_src, "int stereo_eyes_save(VkCommandBuffer cmd) {")
    assert "for (const SavedRange& e : seg_saved) cut(e.r);" in save_fn
    assert "for (const Range& e : pre_left) cut(e);" in save_fn
    restore_fn = block(eyes_src, "void stereo_eyes_restore(VkCommandBuffer cmd) {")
    assert "for (int i = (int)seg_saved.size() - 1; i >= 0; i--)" in restore_fn   # (latest first: the earliest save wins)
    assert "stereo_eye_right && writes_memory(*cp)" in body and 'other = "it stores to global memory"' in body
    targets = block(draw, "Targets targets(NvnState& s) {")
    assert targets.count("stereo_eye_right ? eye_targets(") == 2
    # (slice 2) the right eye resolves sampled and storage eye images to twins, past the memos holding the left's views
    view_of = block(draw, "VkImageView texture_view_of(uint32_t handle,")
    assert view_of.index("if (stereo_eye_right) {") < view_of.index("handle_hits()")
    assert "stereo_eyes_is_eye(tex)" in view_of[:view_of.index("handle_hits()")]
    # (the right eye's answers kept per handle while the slot, the textures and the eye images stand: the twins' generation
    # in the key, counted up at every change of the twins)
    right = view_of[:view_of.index("handle_hits()")]
    assert "rf.twins_gen == rtgen" in right and "rf.pack_gen == rpgen" in right and "rf.version == rversion" in right and "rf.destroy_gen == rdgen" in right
    assert "if (known && rf.eye) {" in right and "if (!known && texture_of(" in right
    eyes_src = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    assert eyes_src.count("twins_gen++") == 8   # (every twins.emplace / erase / clear, and stereo going live or not)
    assert eyes_src.count("twins.emplace(") + eyes_src.count("twins.erase(") + eyes_src.count("twins.clear()") == 5
    texture = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    view = block(texture, "VkImageView texture_view(Texture* tex, const nvn_tex* t, const nvn_view* v, VkImageViewType type,")
    assert view.index("stereo_eyes_twin_view(tex, type, f, aspect, level0, nlevels, layer0, nlayers, cm, usage)") < view.index(
        "return cached_image_view(tex, key,")
    tex_includes = [l for l in texture.splitlines() if l.startswith("#include")]
    assert tex_includes[-1].startswith('#include "vk_work.h"')
    # (a dispatch that reads or writes an eye image: decided once its descriptors are made, before it is recorded; its right
    # eye's copy saves its storage after binding, leaves out an op that would write a left image, runs no stand-in)
    disp = block(draw, "void dispatch(VkCommandBuffer cmd, NvnState& s, uint32_t x, uint32_t y, uint32_t z, uint64_t indirect,")
    build = disp.index("build_descriptors(s, p);")
    assert build < disp.index("stereo_eyes_dispatch_left(cmd, p.key, right_runs);") < disp.index("vkCmdDispatch(cmd, x, y, z);")
    assert build < disp.index("if (stereo_eye_right && stereo_eyes_images_unsafe()) {")
    assert disp.index("bind_descriptors)(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p)") < disp.index(
        "if (stereo_eye_right && stereo_eyes_save(cmd) < 0) {")
    for stand_in in ("fsr3_stand_in", "temporal_stand_in", "taau_stand_in"):
        assert "!stereo_eye_right && %s(cmd, s, p)" % stand_in in disp, stand_in
    assert "if (!stereo_eye_right && fsr3_stand_in" in disp
    assert "stereo_eyes_take_dispatch()" in walk and "eye_close(cmd, p + h.size, s, turf_actor);" in walk
    # (review of slice 2) a storage texel buffer cannot be put back: the right eye's dispatch is left out
    assert disp.index('stereo_eyes_skipped("a dispatch that writes a storage texel buffer", p.key);') < build
    # (an unresolved written image binds a shared dummy: noted as unsafe)
    assert "stereo_eyes_note_image(view ? tex : nullptr, d.is_written);" in draw
    # (DLAA before the bloom and the reactive mask stay the left eye's)
    assert "!stereo_eye_right && (lean_mode != 1 || skin_on) && temporal_pre_bloom(" in body and "if (!stereo_eye_right) reactive_scene_draw(" in body
    # (a dispatch's right-eye run reads the storage as it was before the left eye's, and the left eye's results go back)
    assert close.index("stereo_eyes_right_inputs(cmd);") < close.index("replay(cmd, s, g.p, turf_actor, end);") < close.index(
        "stereo_eyes_left_results(cmd);")
    assert close.index("stereo_eyes_restore(cmd);") < close.index("stereo_eyes_left_results(cmd);")
    eyes_src = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    left = block(eyes_src, "bool stereo_eyes_dispatch_left(VkCommandBuffer cmd, uint64_t key, bool right_runs) {")
    # (all outputs twinned or none: checked before any is made)
    assert left.index("!can_twin(n.t)") < left.index("stereo_eyes_twin(cmd, n.t)")
    check = (ROOT / "gpu/vk/vk_stereo_replay_check.cpp").read_text(encoding="utf-8")
    modes = block(check, "void read_modes(const std::filesystem::path& path) {")
    assert 'words.find("' not in modes and 'has("globals")' in modes   # (whole words: "noglobals" is not "globals")
    # (continuous mode's review) every destroyed texture's twin goes with it: no pointer to a freed texture is kept
    texture_src = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    assert texture_src.count("destroy_later(*") == texture_src.count("stereo_eyes_texture_gone(")
    # (the window shows a packed picture of its own; the game's picture stays the left eye's)
    pack = block(eyes_src, "VkImage stereo_eyes_pack(VkCommandBuffer cmd, const Texture* tex, const int crop[4], uint32_t* width,")
    assert "pack_image.image" in pack and "VK_IMAGE_LAYOUT_GENERAL, tex->image" not in pack.replace(
        "vkCmdCopyImage(cmd, tex->image, VK_IMAGE_LAYOUT_GENERAL, pack_image.image", "")
    present = block(replay, "void do_present(const nvn_tex* t, const int crop[4], uint64_t native_generation = 0) {")
    assert "src = packed, sw = packed_w, sh = packed_h;" in present and "crop = packed_crop;" in present
    assert present.index("stereo_eyes_redirect(packed != VK_NULL_HANDLE);") < present.index(
        "direct_view = texture_view(tex, t, nullptr, VK_IMAGE_VIEW_TYPE_2D, ViewUse::Sample, &sampled_format);") < present.index(
        "stereo_eyes_redirect(false);")
    # (a texture clear or a buffer-to-texture copy into an eye image: run again into its twin)
    xfer = (ROOT / "gpu/vk/vk_xfer.cpp").read_text(encoding="utf-8")
    # (Longshot tracks depth images' layouts: the eye's image is taken first, its twin kept in GENERAL)
    # (Longshot 4.2: the copy's buffer is SegXfer's arena or the span's, `buffer`)
    assert "const VkImage dst_image = stereo_eyes_image(s.tex);" in xfer and "vkCmdCopyBufferToImage(cmd, buffer, dst_image, layout" in xfer
    assert "const VkImage clear_image = stereo_eyes_image(s.tex);" in xfer
    assert "vkCmdClearColorImage(cmd, stereo_eyes_image(s.tex)" in xfer
    assert walk.count("eye_again(") == 2
    # (the right eye's camera copies and re-uploaded twins renewed at each command buffer's replay)
    assert walk.index("stereo_eyes_replay_begin(cmd);") < walk.index("for (;;) {")
    assert walk.index("stereo_camera_cache_reset();") < walk.index("for (;;) {")
    # (a draw that samples an eye image is looked at whether or not its descriptors were made again)
    assert body.index("stereo_eyes_draw_left(cmd, cols, at.n, at.depth, p.key, blocks);") > body.index("} else if (!same_desc) {")
    assert "stereo_eyes_draw_left" not in block(body, "} else if (!same_desc) {")
    # (the right eye's view blocks: the picture's camera's and the effects' (Navi's glow), patched copies in the stream)
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    assert "(u.size == STEREO_BLOCK_BYTES || u.size == STEREO_FX_BLOCK_BYTES || mist_block || fx_frag_block || box_shape_block ||\n               froxel_block || ss_block || light_cull_block || stereo_eyes_box(stereo_desc_prog, stereo_slot))" in draw
    assert "stereo_light_block_patch(block," in eyes_src
    assert "stereo_light_grid_wanted(" in draw and "light_grid_dispatching_right" in draw
    assert "const bool patched = cull_block ? stereo_eyes_cull(p, nc)\n                                         : left_occ_block ? stereo_eyes_occlusion_left(p, nc)\n                                                          : stereo_eyes_camera(p, nc, u.size, stereo_desc_prog, stereo_slot);" in draw
    # (a copy long enough for its patch whatever the stage reads (the camera block's P, the effects' view whole), and none
    # of a range the GPU wrote: that one is bound as it is, as the ordinary path does)
    assert "u.size == STEREO_BLOCK_BYTES ? std::max<uint64_t>(n, 0x100)" in draw
    assert "!stereo_block_gpu_written(s, st, index, u.addr, nc)) {" in draw and "have = memory_read_as_submitted(u.addr, p, nc);" in draw
    # (the culling block: its planes widened in both eyes' runs, as the left eye's culling lists are both eyes')
    assert "const bool cull_block = stereo_eyes_cull_block(u.size);" in draw and "             cull_block || left_occ_block) &&" in draw
    assert "return size == STEREO_CULL_BLOCK_BYTES && !off && stereo_eyes_shifting() && !camera_in_projection();" in eyes_src
    # (the eyes' patched copies kept apart: the left eye's culling blocks never cached, the right eye's own camera in its)
    assert "if (stereo_eye_right && e.rec == cur" in draw and "if (stereo_eye_right && !prog_custom_fx) {\n                            EyeCameras& cams" in draw
    assert "if (done && stereo_eye_right && len >= 0x10) {" in eyes_src and "stereo_cull_camera(block, len," in eyes_src
    assert "stereo_occlusion_widen(block, len, -2.0f * k * conv / p[0], p[0]);" in eyes_src
    # (the light and shadow boxes: told by the program whose descriptors are being made, their slots 0 and 2)
    assert "stereo_desc_prog = p.key;" in draw
    assert "if (off || (slot != 0 && slot != 2) || camera_in_projection()) return false;" in eyes_src
    assert "stereo_box_patch(block," in eyes_src and "if (done) pic_p00 = p[0], pic_two_near = -p[11];" in eyes_src
    assert "if (size == STEREO_FX_BLOCK_BYTES) {" in eyes_src and "stereo_fx_block_patch(block," in eyes_src
    # (screen-space shadow/AO camera block: both full 0x3c0 and short 0x300 without prev V/P, plus 0x300 view->shadow resolve block)
    assert "const bool ss_block = u.size == STEREO_SS_BLOCK_BYTES || u.size == STEREO_SS_BLOCK_SHORT_BYTES;" in draw
    assert "if (size == STEREO_SS_BLOCK_BYTES || size == STEREO_SS_BLOCK_SHORT_BYTES) {" in eyes_src
    assert "stereo_ss_shadow_patch(block," in eyes_src
    # (a 3D twin's 2D views: as many layers as its depth at that level)
    assert "w->type == VK_IMAGE_TYPE_3D && type != VK_IMAGE_VIEW_TYPE_3D" in eyes_src
    # (global stores: they land only in the op's bound storage buffers (RX_VK_FOLLOW_STORES off), so all of those are noted
    # and saved; unprotected only where stores follow the page table)
    assert 'if (st.info.stores_global_memory && !stereo_eyes_allow_global_draws()) other = "it stores to global memory";' in body
    assert "if (st.info.stores_global_memory && (!stereo_eyes_globals_saved() || !global_stores_contained(st))) {" in body
    assert "if (!stereo_eyes_allow_global_dispatches() || !global_stores_contained(st)) {" in disp
    assert "if (!stereo_eyes_globals_saved()) stereo_eyes_unprotected(p.key);" in disp
    # (narrow global stores always go through the page table: no buffer save can hold them)
    assert "static bool global_stores_contained(const Stage& st) {" in draw
    # (a global-store op notes all its bound storage, except read-only ranges stretched to their pool's end in default mode)
    assert "note_globals = stereo_frame && info.stores_global_memory && stereo_eyes_globals_saved();" in draw
    assert "(d.is_written || (note_globals && (!bare || stereo_eyes_globals_all())))" in draw
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    # (its commands go through the recorder, in order with the replay's: vk_work.h last)
    # (twins and scratch are freed only once the present's recording is done, also when nothing was read back)
    end = block(eyes, "void stereo_eyes_frame_end(VkCommandBuffer cmd, uint64_t frame) {")
    assert "release_twins()" not in end and "readbacks.back().last = true;" in end
    assert "if (r.last) release_twins();" in block(eyes, "void finish(Readback& r) {")
    includes = [l for l in eyes.splitlines() if l.startswith("#include")]
    assert includes[-1].startswith('#include "vk_work.h"'), includes[-1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    source_checks()
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    functions = block(replay, "bool eye_boundary(uint32_t op) {") + "\n" + block(
        replay, "bool eye_starts(uint32_t op, const NvnState& s) {")
    with tempfile.TemporaryDirectory(prefix="stereo-eyes-") as tmp:
        src, exe = Path(tmp) / "eyes.cpp", Path(tmp) / "eyes.exe"
        src.write_text(TEST.replace("// PRODUCTION_FUNCTIONS", functions), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/render"),
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("stereo eyes: segment rules and the right eye's hand-offs to the left eye checked")


if __name__ == "__main__":
    main()
