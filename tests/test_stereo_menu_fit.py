#!/usr/bin/env python3
"""The pause menu's 3D models in their frames, and the picture behind the menu at play's depth (HOS_STEREO_MENU_FIT,
gpu/vk/stereo_menu.h, gpu/vk/vk_stereo_eyes.cpp stereo_eyes_menu_xform).

The packing shows [shift..W] of the left eye's picture and [0..W - shift] of the right's, and the menu's panes are fitted into
that window. The model (Link, an item), drawn on a copy of the menu's picture that is then put back whole, was not: left of its
place and larger, in both eyes (Link 5.7 % of the width at 10 %, 2026-12-17), and its camera took play's convergence. The blurred
picture behind the menu was fitted, as a pane, and lost the pair's turn.

The frames a menu opens in are play's by their mark, and the copy of the picture taken in the third of them is what lies behind an
empty slot (2026-12-30): the picture behind is left alone in them too, and the copy, laid back, shows each eye its own picture.

The real functions are cut out and compiled, and a frame of the menu is drawn with them in both eyes, in the order the game draws it
(run s2-b-10-c15's trace): where a point of the model, of a title and of the picture behind lands in each eye's window, what covers
the window, and which draws are left alone. On a tree without the fix the draws take the old path, and the same checks fail.
No game or GPU needed.

python -I -B tests/test_stereo_menu_fit.py [--cxx clang++]
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


def block(source, marker):
    if source.count(marker) != 1:
        raise SystemExit("Expected exactly one " + marker)
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


HARNESS = r'''
#include <algorithm>
#include <atomic>
#include <climits>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <vector>
#include "stereo_math.h"
#include "stereo_conv.h"
#include "stereo_bubbles.h"
#include "stereo_pack.h"
static StereoShape picture_shape() { return stereo_shape(0.0f); }   // (16:9)
MENU_INCLUDE
using namespace mkwvk;
int failures = 0;
#define CHECK(x) do { if (!(x)) { if (failures++ < 25) std::printf("FAIL line %d (crop %d, %s eye, model %ux%u): %s\n", __LINE__, crop, stereo_eye_right ? "right" : "left", model.width, model.height, #x); } } while (0)
enum { VK_FORMAT_B10G11R11_UFLOAT_PACK32 = 122, VK_FORMAT_R16G16B16A16_SFLOAT = 97, VK_FORMAT_R8G8B8A8_UNORM = 37 };
struct Twin { int image = 1; uint64_t right_frame = 0; bool menu = false; };
struct Texture { uint32_t id, width, height; int format; bool eye; mutable Twin twin{}; };
struct NotedImage { const Texture* t; bool written; };
std::vector<NotedImage> right_images, graphics_images;
bool stereo_eye_right = false, hud_late = false, last_flat = false, hud_windowed = false;   // (the menu's frames have cameras)
uint64_t st_cameras = 1;
struct { bool frame_on = false; } movie_st;
uint64_t cur_frame = 100, st_hud = 0, st_period_flat = 0;
int crop = 58, start = 0;   // (start: where the right window begins while a cut's ramp moves the pair by less than the crop)
float k_now = 0.03f, conv_frame = 15.0f, aim_depth_z = 8.0f, sub_hud_pct = 0.0f;
bool aim_depth_have = false, sub_hud_cut_wait = false;
const Texture* hud_picture = nullptr;
uint32_t hud_picture_id = 0;
constexpr uint32_t W = 1920, H = 1080;
Texture picture{2, W, H, VK_FORMAT_B10G11R11_UFLOAT_PACK32, true}, model{801, W, H, VK_FORMAT_B10G11R11_UFLOAT_PACK32, true};
bool stereo_eyes_shifting() { return true; }
Twin* twin_of(const Texture* t) { return t->eye ? &t->twin : nullptr; }
// (what a copy between images asks of Vulkan and of the file around it: only the right eye's rectangle is kept)
using VkCommandBuffer = int; using VkFilter = int;
struct VkImageBlit { struct { int32_t x, y, z; } srcOffsets[2], dstOffsets[2]; } right_eye_blit;
enum { VK_IMAGE_LAYOUT_GENERAL };
bool stereo_eyes_live = true;
struct GprofSpan { GprofSpan(VkCommandBuffer, const char*) {} ~GprofSpan() {} };
void full_barrier(VkCommandBuffer, const char*) {}
int left_general(VkCommandBuffer, const Texture*) { return 0; }
bool stereo_eyes_twin(VkCommandBuffer, const Texture*) { return true; }
void vkCmdBlitImage(VkCommandBuffer, int, int, int, int, int, const VkImageBlit* b, VkFilter) { right_eye_blit = *b; }
int window_shift_pixels(uint32_t w) { return (int)std::lround((double)crop * w / W); }
int window_start_pixels(uint32_t w) { return (int)std::lround((double)start * w / W); }
float hud_percent() { return -1.0f; }
float text_float_floor() { return -4.5f; }
float line_float_floor() { return -8.5f; }
float panel_float_floor() { return -15.0f; }
uint64_t dialogue_seen_frame = 0;
float last_frame_s = 1.0f / 60.0f;
bool text_hold_on() { return true; }
float text_live_pct(const StereoBox&) { return 0.0f; }
float text_panel_pct(const StereoBox&) { return 0.0f; }
bool text_ready = true;
uint64_t text_cuts = 0;
float eye_k() { return k_now; }
bool camera_in_projection() { return false; }
bool env_on(const char*) { return false; }
bool hud_tracing() { return false; }
bool aim_pane(const float*) { return false; }
template <class... A> void logf(const char*, A...) {}
float bubble_depth(const float*, StereoBox*) { return 0.0f; }
void bubble_note_left(const float*) {}
STRUCTS
struct BubbleFrame { std::mutex mu; uint64_t frame = 0; int n = 0; StereoBox boxes[192]; struct Held { StereoBox box; float z; uint64_t frame; } held[8]; } bubbles;

// PRODUCTION

// One draw, as vk_draw.cpp's dynamic_state asks for its transform (main() checks the calls' order there). A point x of what is
// drawn across the target lands at ox + x sx; `again` pixels further for the second draw
struct Map { double sx = 1, ox = 0, again = 0, sy = 1, oy = 0; bool moved = false; double from = 0; };
Map draw(const Texture& into, std::vector<const Texture*> samples, const float* box) {
    std::vector<NotedImage>& notes = stereo_eye_right ? right_images : graphics_images;
    notes.clear();
    for (const Texture* t : samples) notes.push_back({t, false});
    notes.push_back({&into, true});   // (what it writes is noted too)
    StereoHudXform xf{};
    if (stereo_eyes_hud_candidate(&into)) {
        if (!stereo_eyes_menu_xform(&into, box, &xf)) xf = stereo_eyes_hud_xform(&into, into.width, into.height, box, nullptr);
    } else if (stereo_eyes_menu_candidate(&into)) {
        stereo_eyes_menu_xform(&into, nullptr, &xf);
    }
    return xf.active ? Map{xf.sx, xf.ox, again_of(xf), xf.sy, xf.oy, true, from_of(xf)} : Map{};
}
const Texture blur{1826, 640, 360, 122, true}, paper{1269, 341, 341, 37, false}, depth{860, W, H, 126, true}, skin{1149, 768, 768, 37, false},
              graded{1883, W, H, 122, true}, text{1986, 705, 153, 37, false}, icon{1949, 467, 467, 37, true}, grid{1900, 1120, 1333, 37, true};
Texture screen{5, W, H, VK_FORMAT_R8G8B8A8_UNORM, true};
const float whole[4] = {0, 0, 1, 1}, over[4] = {-0.1f, -0.1f, 1.1f, 1.1f}, title[4] = {0.4f, 0.72f, 0.56f, 0.78f}, items[4] = {0, 0.1f, 0.53f, 1};

struct Menu { Map behind, paper, copy, back, title, grid, icon; };
// A page as the game draws it, in one eye. Every draw that is none of the three steps must be the interface's or left alone
Menu page(bool right, bool with_model) {
    stereo_eye_right = right;
    Menu m;
    m.behind = draw(picture, {&blur}, whole);
    m.paper = draw(picture, {&paper}, over);
    if (with_model) {
        CHECK(!draw(model, {}, nullptr).moved && !draw(model, {&skin}, nullptr).moved);   // (what comes before the copy is not it,
        CHECK(!draw(model, {&picture, &depth}, nullptr).moved);             // nor what reads more than the picture)
        m.copy = draw(model, {&picture}, nullptr);
        CHECK(!draw(model, {}, nullptr).moved);                             // (the model's depth, then its colour)
        CHECK(!draw(model, {&skin, &depth}, nullptr).moved);
        CHECK(!draw(model, {&picture}, nullptr).moved);                     // (and one that reads the picture again)
        m.back = draw(picture, {&graded}, nullptr);
    }
    m.title = draw(picture, {&text}, title);
    m.grid = draw(picture, {&grid}, items);
    m.icon = draw(picture, {&icon}, title);
    CHECK(!draw(screen, {&picture}, nullptr).moved);                        // (the finished menu, to the screen: the same program as the copy)
    return m;
}
// A copy of a part of the picture into `to`, asked once for both eyes: where each eye's comes from
struct Taken { VkImageBlit eye[2]; };
Taken copy_out(const Texture& to, const float* part) {
    VkImageBlit b{};
    b.srcOffsets[0] = {(int)std::lround(part[0] * W), (int)std::lround(part[1] * H), 0};
    b.srcOffsets[1] = {(int)std::lround(part[2] * W), (int)std::lround(part[3] * H), 1};
    b.dstOffsets[1] = {(int)to.width, (int)to.height, 1};
    Taken t;
    stereo_eyes_blit(0, picture, to, b, 0);
    t.eye[0] = b, t.eye[1] = right_eye_blit;
    return t;
}
// What the window shows at window fraction w: its place in the eye's picture, pixels
double seen(double w) { return w * (W - crop) + (stereo_eye_right ? start : crop); }
double window(double x) { return (x - (stereo_eye_right ? start : crop)) / (W - crop); }

int main(int argc, char** argv) {
    const bool on = argc < 2 || std::strcmp(argv[1], "off") != 0;
    hud_picture = &picture, hud_picture_id = picture.id, hud_late = true;
    if (!on) {   // (as before the fix: nothing is the menu's own, and play's convergence)
        stereo_eye_right = false, crop = 192;
        CHECK(!stereo_eyes_menu_candidate(&model) && effective_conv(0.1f, 1.0f) == 15.0f);
        const Menu m = page(false, true);
        CHECK(m.behind.moved && !m.copy.moved && !m.back.moved && m.title.moved);
        if (!failures) std::printf("ok\n");
        return failures != 0;
    }
    CHECK(effective_conv(0.1f, 1.0f) > 3.0f && effective_conv(0.1f, 1.0f) < 5.0f);   // (the menu's own screen plane)
    hud_late = false;
    CHECK(effective_conv(0.1f, 1.0f) == 15.0f);                                       // (play's, in play)
    hud_late = true;
    for (const int format : {(int)VK_FORMAT_R8G8B8A8_UNORM, (int)VK_FORMAT_B10G11R11_UFLOAT_PACK32})
    for (const uint32_t mw : {1920u, 1280u, 2560u})
    for (const int c : {1, 19, 58, 125, 192})
    for (const int from : {0, c / 2, c}) {
        const int p = c - from;   // (what the pair is moved by now)
        crop = c, start = from, k_now = (float)p / W, screen.format = format, model.width = mw, model.height = mw * 9 / 16;
        const double conv = effective_conv(k_now, 1.0f), fit = (double)mw / W;
        for (int f = 0; f < 2; f++) {
            cur_frame++;
            for (const bool right : {false, true}) {
                const Menu m = page(right, true);
                stereo_eye_right = right;
                // the titles and the panes in the window, as ever
                for (const double u : {0.0, 0.3, 1.0}) {
                    CHECK(std::fabs(window(m.title.ox + u * W * m.title.sx) - u) < 1e-4);
                    CHECK(std::fabs(window(m.grid.ox + u * W * m.grid.sx) - u) < 1e-4 && m.icon.ox == m.title.ox);
                }
                // the picture behind: the eye's own, not moved
                CHECK(!m.behind.moved && m.paper.ox == m.title.ox);
                // the model: in its frame, at 2D's place and size. u: its place in the 2D picture; z: its distance
                for (const double u : {0.22, 0.47, 0.78})
                    for (const double z : {3.5, 4.35, 4.94}) {
                        const double x = u * W - (right ? p * conv / z : 0.0);   // (in the eye's own picture of it)
                        const double w = window(m.back.ox + x * m.back.sx);
                        CHECK(std::fabs(w - (u + (right ? (double)p / W * (1.0 - conv / z) : 0.0))) < 1e-4);
                        CHECK(!right || std::fabs(w - u) < 0.025);               // (so beside its place by its depth alone)
                    }
                CHECK(std::fabs(m.back.sx * W / (W - c) - 1.0) < 1e-4);
                const int vcrop = (int)((uint64_t)c * H / (2 * W));
                CHECK(std::fabs(m.back.sy * H / (H - 2 * vcrop) - 1.0) < 1e-4 && std::fabs(m.back.oy - vcrop) < 1e-4);
                // what lay under the model comes back where it was, and the whole window is covered by what was graded: no strip
                int bare = 0, off = 0, twice = 0;
                for (int i = 0; i <= 400; i++) {
                    const double at = seen((i + 0.5) / 401.0);
                    int covered = 0;
                    for (const double back : {0.0, m.back.again}) {
                        if (back == 0.0 && covered) break;                                  // (drawn once)
                        const double t = (at - m.back.ox - back) / m.back.sx * fit;          // (the target's pixel shown there)
                        if (t < 0 || t > mw) continue;
                        covered++;
                        double from = -1;                                                    // (the picture's pixel copied there, the last draw's)
                        for (const double out : {0.0, m.copy.again}) {
                            if (out != 0.0 && std::floor(t) < m.copy.from) continue;         // (a column its second draw may not write)
                            const double p = (t - m.copy.ox - out) / (m.copy.sx * fit);
                            if (p >= -1e-6 && p <= W + 1e-6) from = p;
                        }
                        off += std::fabs(from - at) > 0.01;
                    }
                    bare += !covered, twice += covered > 1;
                }
                CHECK(bare == 0);
                CHECK(off == 0);
                CHECK(twice == 0);
                CHECK(right || (m.copy.again == 0 && m.back.again == 0));
                CHECK(m.back.from == 0 && (from || m.copy.from == 0));                       // (no ramp: as it was)
                CHECK(std::fabs(m.copy.oy / (9.0 / 16.0 * mw) + m.back.oy / H / m.back.sy) < 1e-5 && std::fabs(m.copy.sy * m.back.sy - 1) < 1e-5);
            }
            // a page with no model: its picture goes to the screen as it is
            cur_frame++;
            for (const bool right : {false, true}) CHECK(page(right, false).title.moved);
        }
    }
    // the menu as it opens (runs pm-t2 and pm-t3): three of play's frames by their mark. The picture is copied whole in the first and drawn behind
    // the menu at once; in the third the page's place is copied out of it, and laid back there for as long as the page shows
    const Texture small{1009, 640, 360, 122, true}, snap{1075, 1120, 1333, 122, true}, map{1008, 400, 400, 122, true};
    model.width = W, model.height = H;
    for (const int c : {19, 58, 96, 192})
    for (const int from : {0, c / 2}) {
        crop = c, start = from, k_now = (float)(c - from) / W;
        const float place[4] = {0.55f, 0.08f, 0.99f, 0.95f}, corner[4] = {0.75f, 0.7f, 0.95f, 0.98f};
        // (play before it: the minimap's copy opens nothing, and a full pane with a small eye image is a pane)
        cur_frame += 10, hud_late = false, hud_picture = &picture;
        copy_out(map, corner);
        CHECK(!map.twin.menu);
        for (const bool right : {false, true}) {
            stereo_eye_right = right;
            CHECK(draw(picture, {&blur}, whole).moved);
        }
        stereo_eye_right = false;
        Taken taken{};
        const int opening = from ? 6 : 3;   // (a slower one too: each frame that draws it holds it open)
        for (int f = 0; f < opening; f++) {
            cur_frame++, stereo_eye_right = false;
            if (!f) {
                const Taken all = copy_out(small, whole);
                for (const VkImageBlit& b : all.eye) CHECK(b.srcOffsets[0].x == 0 && b.srcOffsets[1].x == (int)W && b.srcOffsets[1].y == (int)H);
                CHECK(small.twin.menu);
            }
            for (const bool right : {false, true}) {
                stereo_eye_right = right;
                CHECK(!draw(picture, {&blur}, whole).moved);
                CHECK(draw(picture, {&paper}, over).moved && draw(picture, {&grid}, items).moved && draw(picture, {&text}, title).moved);
                CHECK(draw(picture, {&blur}, title).moved);               // (a small pane of such an image is a pane)
            }
            stereo_eye_right = false;
            if (f == opening - 1) taken = copy_out(snap, place);
        }
        CHECK(snap.twin.menu);
        hud_late = true;
        for (int f = 0; f < 5; f++) {
            cur_frame++;
            for (const bool right : {false, true}) {
                stereo_eye_right = right;
                CHECK(!draw(picture, {&blur}, whole).moved);
                const Map m = draw(picture, {&snap}, place);
                const VkImageBlit& b = taken.eye[right];
                for (const double t : {0.0, 0.3, 0.7, 1.0}) {   // (each of its points back where the eye's picture had it)
                    const double x0 = std::lround(place[0] * W), x1 = std::lround(place[2] * W), y0 = std::lround(place[1] * H), y1 = std::lround(place[3] * H);
                    CHECK(std::fabs(m.ox + (x0 + t * (x1 - x0)) * m.sx - (b.srcOffsets[0].x + t * (b.srcOffsets[1].x - b.srcOffsets[0].x))) < 1.01);
                    CHECK(std::fabs(m.oy + (y0 + t * (y1 - y0)) * m.sy - (b.srcOffsets[0].y + t * (b.srcOffsets[1].y - b.srcOffsets[0].y))) < 1.01);
                }
            }
        }
        // closed: play's own rules again, two frames later
        cur_frame += 3, hud_late = false;
        for (const bool right : {false, true}) {
            stereo_eye_right = right;
            CHECK(draw(picture, {&blur}, whole).moved);
        }
        stereo_eye_right = false;
        copy_out(map, corner);
        CHECK(!map.twin.menu);
    }
    // the map screen: the copy before the mark, so what is put back is left as it is
    cur_frame++, crop = 192, start = 0, model.width = W, model.height = H;
    for (const bool right : {false, true}) {
        stereo_eye_right = right, hud_late = false, hud_picture = nullptr;
        CHECK(!draw(model, {&picture}, nullptr).moved);
        hud_late = true, hud_picture = &picture;
        CHECK(!draw(picture, {&graded}, nullptr).moved);
        CHECK(draw(picture, {&text}, title).moved);
        CHECK(!draw(screen, {&picture}, nullptr).moved);
        hud_picture = nullptr;
    }
    // play: the world's copy, the minimap's rooms and a copy of the picture are the old rules'
    cur_frame++, hud_late = false, hud_picture = &picture;
    for (const bool right : {false, true}) {
        stereo_eye_right = right;
        CHECK(!draw(picture, {&graded}, nullptr).moved);
        CHECK(!stereo_eyes_menu_candidate(&model));
        StereoHudXform xf{};
        CHECK(!stereo_eyes_menu_xform(&picture, nullptr, &xf));
    }
    // no separation: nothing moves
    cur_frame++, hud_late = true, crop = 0;
    stereo_eye_right = false;
    CHECK(!draw(model, {&picture}, nullptr).moved && !draw(picture, {&graded}, nullptr).moved);
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''

# (a tree without the fix: its draws take the old path)
BEFORE = """
bool stereo_eyes_menu_candidate(const Texture*) { return false; }
bool stereo_eyes_menu_xform(const Texture*, const float*, StereoHudXform*) { return false; }
"""


def production(eyes):
    fixed = "bool stereo_eyes_menu_xform(const Texture* color0" in eyes
    parts = []
    if fixed:
        parts += [block(eyes, "static bool menu_fit_on() {"), "static StereoMenuEye menu_eyes[2];", "static StereoMenuBackdrop menu_backdrop;",
                  block(eyes, "static bool menu_copy_of_picture(const Texture& src, const Texture& dst, const VkImageBlit& bl) {")]
    parts += [block(eyes, "static float effective_conv(float k, float p00) {"),
              block(eyes, "bool stereo_eyes_hud_candidate(const Texture* color0) {"),
              block(eyes, "static bool hud_pane_compact(const float* ui_uv) {"),
              block(eyes[eyes.index("StereoHudXform stereo_eyes_hud_xform(const Texture* color0"):], "StereoHudXform stereo_eyes_hud_xform(const Texture* color0")]
    if fixed:
        parts += [block(eyes, "bool stereo_eyes_menu_candidate(const Texture* color0) {"),
                  block(eyes, "bool stereo_eyes_menu_xform(const Texture* color0, const float* ui_uv, StereoHudXform* out) {")]
    else:
        parts.append(BEFORE)
    if fixed:
        parts.append(block(eyes, "void stereo_eyes_blit(VkCommandBuffer cmd, const Texture& src, const Texture& dst, VkImageBlit& left_bl, VkFilter filter) {"))
    else:
        parts.append("void stereo_eyes_blit(VkCommandBuffer, const Texture&, const Texture&, VkImageBlit&, VkFilter) {}")
    parts.append("double again_of(const StereoHudXform& xf) { return %s; }" % ("xf.again" if fixed else "(void)xf, 0.0"))
    parts.append("double from_of(const StereoHudXform& xf) { return %s; }" % ("xf.again_from" if fixed else "(void)xf, 0.0"))
    return fixed, "\n".join(parts)


def source_checks(eyes, draw):
    """What the harness stands in for: the calls in vk_draw.cpp, and the frame's end"""
    def need(ok, what):
        if not ok:
            raise SystemExit(what)
    dyn = block(draw, "void dynamic_state(VkCommandBuffer cmd, const NvnState& s, const Targets& at, VkPrimitiveTopology topo, bool mesh, const Program& p) {")
    marks = ["menu_again = 0.0f;", "stereo_eyes_hud_late_mark(at.color[0]);", "stereo_eyes_hud_candidate(at.color[0])) {",
             "if (stereo_eyes_menu_xform(at.color[0], have_uv ? ui_uv : nullptr, &menu_xf)) {", "hud_xf = menu_xf;",
             "} else {", "stereo_eyes_hud_xform(at.color[0], at.width, at.height, have_uv ? ui_uv : nullptr, far_uv ? ui_uv : nullptr);",
             "} else if (stereo_eyes_frame() && at.n && stereo_eyes_menu_candidate(at.color[0])) {",
             "stereo_eyes_menu_xform(at.color[0], nullptr, &hud_xf);", "if (!dump_on() && !hud_xf.active &&",
             "menu_again = hud_xf.again, menu_again_from = std::clamp(hud_xf.again_from, 0, (int32_t)at.width);"]
    at = -1
    for m in marks:
        at = dyn.find(m, at + 1)
        need(at >= 0, "dynamic_state: not found, or out of order: " + m)
    # (the copy's descriptors built again in each eye, and never repeated from the left eye's record: the right eye has its own place)
    i = draw.index("const bool menu_copy = stereo_eyes_frame() && at.n && stereo_eyes_menu_candidate(at.color[0]);")
    need("if ((hud_candidate || menu_copy) && stereo_eye_right) replay_audit::note_hud();" in draw[i:i + 400], "the copy is not noted as the HUD's")
    same = draw[draw.index("const bool same_desc =", i):]
    need("!menu_copy" in same[:same.index(";")], "the copy may keep another draw's descriptors")
    delta = draw[draw.index("const bool ubo_delta =", i):]
    need("!menu_copy" in delta[:delta.index(";")], "the copy may take the uniform-only path")
    # (the plain draw's also when it was issued another way than one call of its kind, plan_odd: Longshot 4.2's widened indices,
    # count records, fan split, SegBind's gathers and DrawIdDirect)
    calls = re.findall(r"depth_fb, prev_depth_fb, hud_candidate \|\| menu_copy(?: \|\| plan_odd)?, ", draw)
    need(len(calls) == 4 and draw.count("depth_fb, prev_depth_fb, hud_candidate") == 4,
         "the replay plan may repeat the copy as the left eye drew it")
    again = draw[draw.index("if (menu_again != 0.0f && !d.indirect) {"):]
    again = again[:again.index("\n    }\n")]
    for m in ("DynState strip = bound().dyn;", "strip.vp.x += menu_again, menu_again = 0.0f;", "strip.sc = {{menu_again_from, 0}, {at.width - (uint32_t)menu_again_from, at.height}};",
              "emit_dyn_state(cmd, strip, false);", "vkCmdDrawIndexed(cmd, plain_pod.u0, plain_pod.u1, plain_pod.u2, plain_pod.base_vertex, plain_pod.u3);",
              "vkCmdDraw(cmd, plain_pod.u0, plain_pod.u1, plain_pod.u2, plain_pod.u3);"):
        need(m in again, "the right eye's strip: not found: " + m)
    need("if (hud_late && menu_fit_on()) kc_prev = eye_k() * kStereoMenuConv;" in eyes, "the next frame's previous offset is not the menu's")
    # (the copies are made once: the right eye's kept while the menu is open, whatever page shows; the frame's mark goes after)
    end = block(eyes, "void stereo_eyes_frame_end(VkCommandBuffer cmd, uint64_t frame) {")
    keep = end.find("if (it->second.used + 120 < frame && !(it->second.menu && hud_late)) {")
    need(0 <= keep < end.index("hud_late = false;"), "the open menu's copies of the picture may go while another page shows")
    need("SW(HOS_STEREO_MENU_FIT, diag, bool," in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8"), "switches.def has no row for HOS_STEREO_MENU_FIT")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    fixed, code = production(eyes)
    structs = block((ROOT / "gpu/vk/vk_stereo_eyes.h").read_text(encoding="utf-8"), "struct StereoHudXform {") + ";"
    text = HARNESS.replace("MENU_INCLUDE", '#include "stereo_menu.h"' if fixed else "").replace("STRUCTS", structs).replace("// PRODUCTION", code)
    with tempfile.TemporaryDirectory(prefix="stereo-menu-fit-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(text, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-missing-field-initializers",
                        "-Wno-unused-variable", "-Wno-unused-const-variable", "-Wno-unused-value", "-I", str(ROOT / "gpu/vk"), str(src), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if not k.startswith("HOS_STEREO_")}
        for value, mode in ((None, "on"), ("1", "on"), ("", "on"), ("0", "off")):
            env = dict(base) if value is None else {**base, "HOS_STEREO_MENU_FIT": value}
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_MENU_FIT=%r, expected %s:\n%s%s" % (value, mode, r.stdout[:3000], r.stderr))
    source_checks(eyes, (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8"))
    print("stereo pause menu's models and picture: ok")


if __name__ == "__main__":
    main()
