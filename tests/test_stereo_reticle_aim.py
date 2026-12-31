#!/usr/bin/env python3
"""The aiming crosshair on the point aimed at, in both eyes (HOS_STEREO_RETICLE_AIM, gpu/vk/vk_stereo_eyes.cpp
stereo_eyes_hud_xform). And a subtitle: its depth shared by the two eyes, so that it stays centred however far it comes out; a dialogue box and what hangs on it too.

The game aims from its own camera, the left eye's, at its picture's middle. The packing shows the left eye's picture from
`shift` pixels on ([shift..W]) and the right's up to W - shift, so that point is shift / 2 left of the middle of what each eye
sees. The interface is drawn into the window, the crosshair at its middle: right of the point aimed at in both eyes, further
the wider the separation (masterotaku, 2026-12-16; measured 1.6 % of the width at 3 %, 5.5 % at 10 %).

The real functions are cut out and compiled with the real stereo_math.h and stereo_bubbles.h; the slingshot's panes are those
of run neon-slingshot-probe-1. Checked over where each pane's middle lands in each eye's picture. No game or GPU needed.

python -I -B tests/test_stereo_reticle_aim.py [--cxx clang++]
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
using namespace mkwvk;
int failures = 0;
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), failures++; } while (0)
struct Texture { uint32_t width, height; };
struct NotedImage { const Texture* t; bool written; };
STRUCTS
std::vector<NotedImage> right_images, graphics_images;
bool stereo_eye_right = false, hud_late = false;
bool last_flat = false, hud_windowed = false;
uint64_t st_cameras = 1;
struct { bool frame_on = false; } movie_st;
uint64_t cur_frame = 100, st_hud = 0, st_period_flat = 0;
int crop = 58, start = 0;   // (start: where the right window begins while a cut's ramp moves the pair by less than the crop)
float k_now = 0.015f, conv_frame = 2.0f, aim_depth_z = 8.0f, sub_hud_pct = 0.0f;
bool aim_depth_have = true, sub_hud_cut_wait = false;
bool stereo_eyes_hud_candidate(const Texture*) { return true; }
const Texture* twin_of(const Texture* t) { return t; }
int window_shift_pixels(uint32_t) { return crop; }
int window_start_pixels(uint32_t) { return start; }
float hud_percent() { return -1.0f; }
float text_float_floor() { return -4.5f; }
float line_float_floor() { return -8.5f; }
float panel_float_floor() { return -15.0f; }
uint64_t dialogue_seen_frame = 0;
float last_frame_s = 1.0f / 60.0f;
bool text_hold_on() { return true; }
float live_now = 0.0f;   // (what the scene asks of a subtitle)
float text_live_pct(const StereoBox&) { return live_now; }
float panel_now = 0.0f;   // (what the scene under a dialogue box asks of it)
float text_panel_pct(const StereoBox&) { return panel_now; }
bool text_ready = true;
uint64_t text_cuts = 0;
float eye_k() { return k_now; }
bool camera_in_projection() { return false; }
bool env_on(const char*) { return false; }
bool hud_tracing() { return false; }
template <class... A> void logf(const char*, A...) {}
float bubble_z_now = 0.0f;
float bubble_depth(const float*, StereoBox*) { return bubble_z_now; }

// PRODUCTION

constexpr uint32_t W = 1920, H = 1080;
const Texture picture{W, H};
// The slingshot's panes: the ammo count first, then the prongs and the dot
const StereoBox aim_panes[6] = {{0.502f, 0.460f, 0.544f, 0.533f}, {0.514f, 0.480f, 0.533f, 0.512f}, {0.494f, 0.450f, 0.506f, 0.494f},
                                {0.473f, 0.493f, 0.500f, 0.535f}, {0.500f, 0.493f, 0.527f, 0.535f}, {0.494f, 0.489f, 0.506f, 0.511f}};
const StereoBox heart = {0.055f, 0.038f, 0.093f, 0.105f}, item = {0.88f, 0.04f, 0.97f, 0.19f}, prompt = {0.40f, 0.90f, 0.60f, 0.97f};
StereoHudXform draw(const StereoBox& b, bool right) {
    stereo_eye_right = right;
    const float uv[4] = {b.u0, b.v0, b.u1, b.v1};
    return stereo_eyes_hud_xform(&picture, W, H, uv, nullptr);
}
// Where a pane's point u lands in the eye's own picture, pixels (dynamic_state's viewport: ox + x sx)
double at(const StereoHudXform& x, double u) { return x.active ? x.ox + u * W * x.sx : u * W; }
struct Frame { StereoHudXform l[9], r[9]; };
Frame frame(bool aiming) {   // (every pane in the left eye, then in the right)
    cur_frame++;
    Frame f;
    std::vector<StereoBox> panes{heart, item, prompt};
    if (aiming) panes.insert(panes.end(), aim_panes, aim_panes + 6);
    for (size_t i = 0; i < panes.size(); i++) f.l[i] = draw(panes[i], false);
    for (size_t i = 0; i < panes.size(); i++) f.r[i] = draw(panes[i], true);
    return f;
}

int main(int argc, char** argv) {
    const bool on = argc < 2 || std::strcmp(argv[1], "off") != 0;


    static const Texture glyphs{512, 512};
    right_images = graphics_images = {{&glyphs, false}};
    const double half = W / 2.0;
    for (const int c : {0, 1, 19, 58, 125, 192})
    for (const int from : {0, c / 2, c}) {
        crop = c, start = from, k_now = (float)(c - from) / W / 2.0f * 1.0f;
        frame(false), frame(false);
        const Frame before = frame(false);
        // the aim starts: one frame may still have it at the window's middle, but both eyes alike
        const Frame first = frame(true);
        const Frame f = frame(true);
        const Frame again = frame(true);
        const double want_left = on ? half + (c - 2 * (c / 2)) * 0.5 : half + c / 2.0;
        for (const Frame* g : {&f, &again}) {
            CHECK(std::fabs(at(g->l[8], 0.5) - want_left) < 0.01);   // (the dot on the game's aim, in the left eye's picture)
            CHECK(!on || std::fabs(at(g->l[8], 0.5) - half) <= 0.5 + 0.01);
            for (int i = 3; i < 9; i++) {   // (the ammo count and the prongs with the dot, in both eyes)
                CHECK(g->l[i].ox == g->l[8].ox && g->l[i].sx == g->l[8].sx);
                CHECK(g->r[i].ox == g->r[8].ox && g->r[i].sx == g->r[8].sx);
            }
            // in the windows the eyes see, the right one's shift is the depth's, as it was: the move is the same in both
            const double wl = (at(g->l[8], 0.5) - c) / (W - c), wr = (at(g->r[8], 0.5) - from) / (W - c);
            const double depth = stereo_hud_pixels(stereo_reticle_percent(eye_k(), conv_frame, aim_depth_z, 1), W) / (double)W;
            CHECK(std::fabs((wr - wl) - depth) < 1e-4);
        }
        CHECK(std::fabs((first.l[8].ox - f.l[8].ox) - (first.r[8].ox - f.r[8].ox)) < 1e-3);
        // the rest of the interface has not moved, aiming or not
        for (int i = 0; i < 3; i++) {
            CHECK(f.l[i].ox == before.l[i].ox && f.r[i].ox == before.r[i].ox);
            if (i < 2) CHECK(f.l[i].ox == (float)c);
            else CHECK(std::fabs((f.l[i].ox - c) + (f.r[i].ox - from)) <= 1.01);   // (low in the middle, as a subtitle: centred)
        }
        // the aim over: nothing near the middle moves any more, from the second frame on
        frame(false);
        const Frame after = frame(false);
        cur_frame++;
        const StereoBox mark = {0.48f, 0.47f, 0.52f, 0.50f};
        CHECK(draw(mark, false).ox == (float)c);
        for (int i = 0; i < 3; i++) CHECK(after.l[i].ox == before.l[i].ox && after.r[i].ox == before.r[i].ox);
        // frames with no interface between: an old aim is not taken
        frame(true), cur_frame += 5;
        CHECK(draw(mark, false).ox == (float)c);
    }
    // a menu's frame: none of it
    crop = 58, start = 0, frame(true), frame(true), cur_frame++;
    draw(heart, false);   // (even with a pane noted before the mark came)
    hud_late = true;
    CHECK(draw(aim_panes[5], false).ox == 58.0f);
    hud_late = false;
    // a draw with no box of its own: as it was
    frame(true), frame(true), cur_frame++;
    stereo_eye_right = false;
    CHECK(stereo_eyes_hud_xform(&picture, W, H, nullptr, nullptr).ox == 58.0f);
    // a subtitle (its shadow's two panes, then its text's): centred in the two windows at any depth, from its first frame, the
    // eyes' apart by its depth alone; nothing else moves with it
    const StereoBox lines[2][2] = {{{0.365f, 0.825f, 0.637f, 0.892f}, {0.373f, 0.839f, 0.629f, 0.879f}}, {{0.250f, 0.800f, 0.752f, 0.920f}, {0.258f, 0.814f, 0.744f, 0.907f}}};
    const StereoBox box = {0.21f, 0.69f, 0.79f, 0.96f}, corner = {0.759f, 0.944f, 0.805f, 0.996f};
    int moved = 0;
    for (const int c : {1, 19, 58, 125, 192})
    for (const int from : {0, c / 2}) {
        crop = c, start = from;
        for (int k = 0; k < 24; k++) {
            const StereoBox* const l = lines[k % 2];
            const StereoBox panes[6] = {heart, l[0], l[0], l[1], item, corner};
            cur_frame += k % 3 ? 1 : 9;   // (another line at once, or after a gap)
            for (int f = 0; f < 140; f++, cur_frame++) {
                live_now = -0.37f * (float)k - (f > 20 ? 0.8f : 0.0f);
                StereoHudXform le[6], ri[6];
                for (int i = 0; i < 6; i++) le[i] = draw(panes[i], false);
                for (int i = 0; i < 6; i++) ri[i] = draw(panes[i], true);
                const double ws = (double)(W - c) / W;
                auto apart = [&](int i) { return ((ri[i].ox - from) - (le[i].ox - c)) / ws; };   // (pixels of the window's own picture)
                auto mean = [&](int i) { return 0.5 * ((ri[i].ox - from) + (le[i].ox - c)) / ws; };
                const double want = std::max(-8.5, std::min(-1.0, (double)live_now)) / 100.0 * W;
                for (int i = 1; i < 4; i++) {
                    CHECK(std::fabs(mean(i)) <= 0.51);
                    CHECK(apart(i) == apart(1) && le[i].ox == le[1].ox);
                    if (f == 0 || f == 139) CHECK(apart(i) <= want + 5.0 && apart(i) >= want - 21.0);   // (the drift's own: a fifth of a percent short, a percent ahead)
                    if (f == 0) CHECK(std::fabs(apart(i) - want) <= 0.51);
                }
                moved += std::fabs(apart(1)) > 100.0;
                for (const int i : {0, 4}) CHECK(le[i].ox == (float)c && std::fabs(apart(i) + 19.0) < 0.01);
                CHECK(le[5].ox == (float)c);
            }
        }
        // a dialogue box: itself, its text, its name tab, the choices beside it and the hints below centred together, letters and
        // buttons with what they are on. What is in the band apart from it stays where it was, at the depth it had; a speech
        // bubble too, over its speaker
        const StereoBox tab = {0.24f, 0.66f, 0.36f, 0.70f}, apart = {0.02f, 0.90f, 0.10f, 0.97f}, bubble = {0.12f, 0.70f, 0.205f, 0.76f};
        // (as the guard at Kakariko's gate has them, run box-1: the hints' row, drawn first, the choices, their letters and B)
        const std::vector<StereoBox> guard = {{0.759f, 0.944f, 0.805f, 0.996f}, {0.792f, 0.937f, 0.829f, 1.002f}, {0.838f, 0.944f, 0.963f, 1.001f}, {0.846f, 0.959f, 0.954f, 0.987f},
            {0.951f, 0.942f, 0.984f, 1.000f}, {0.776f, 0.639f, 0.984f, 0.731f}, {0.801f, 0.674f, 0.916f, 0.704f}, {0.763f, 0.652f, 0.800f, 0.719f}, {0.776f, 0.711f, 0.984f, 0.804f},
            {0.776f, 0.783f, 0.984f, 0.876f}, {0.801f, 0.819f, 0.829f, 0.848f}, {0.954f, 0.830f, 0.979f, 0.874f}, {0.958f, 0.835f, 0.976f, 0.868f}};
        for (const bool first : {false, true})
        for (const float depth : {-1.0f, -2.3f, -4.5f}) {
            cur_frame += 9, panel_now = depth, sub_hud_pct = 0.0f;   // (the scene under the box, not the band's float)
            std::vector<StereoBox> panes = {heart, apart};   // (0 and 1: not the box's)
            if (first) panes.push_back(box), panes.push_back(lines[0][1]);
            panes.insert(panes.end(), guard.begin(), guard.end()), panes.push_back(tab);
            if (!first) panes.push_back(box), panes.push_back(lines[0][1]);
            const int N = (int)panes.size();
            for (int f = 0; f < 30; f++, cur_frame++) {
                std::vector<StereoHudXform> le, ri;
                for (const StereoBox& p : panes) le.push_back(draw(p, false));
                for (const StereoBox& p : panes) ri.push_back(draw(p, true));
                const double ws = (double)(W - c) / W;
                for (int i = 0; i < N; i++) {
                    const double l = (le[i].ox - c) / ws, r = (ri[i].ox - from) / ws;
                    // (the hints' row at the bottom right is the button guide: the HUD's depth, not the box's, and the left eye's own place)
                    const bool guide = i >= 2 && stereo_guide_pane(panes[i]);
                    CHECK(std::fabs((r - l) - stereo_hud_pixels(i == 0 || guide ? -1.0f : depth, W)) < 0.01);   // (apart by the depth alone, every one)
                    if (i < 2 || guide) CHECK(le[i].ox == (float)c);
                    else if (f || i >= N - 2 || (first && i < 4)) CHECK(std::fabs(l + r) <= 1.01);   // (one drawn before it, from its second frame on)
                }
            }
            // a speech bubble open over it: its panes stay over the speaker
            bubbles.held[0] = {bubble, 5.0f, cur_frame - 1}, bubble_z_now = 5.0f;
            draw(box, false);
            CHECK(draw(bubble, false).ox == (float)c);
            bubbles.held[0].frame = 0, bubble_z_now = 0.0f;
        }
        // a subtitle, then a box at once: centred all the way, and the box on at the line's depth
        cur_frame += 9, sub_hud_pct = -1.0f, panel_now = -1.0f, live_now = -4.0f;   // (the scene under the box: behind the line's)
        for (int f = 0; f < 60; f++, cur_frame++) {
            const StereoBox now = f < 30 ? lines[0][0] : box;
            const StereoHudXform le = draw(now, false), tl = draw(lines[0][1], false), ri = draw(now, true), tr = draw(lines[0][1], true);
            CHECK(std::fabs((le.ox - c) + (ri.ox - from)) <= 1.01 && le.ox == tl.ox && ri.ox == tr.ox);
            CHECK(std::fabs(((ri.ox - from) - (le.ox - c)) * W / (W - c) - stereo_hud_pixels(-4.0f, W)) < 0.01);
        }
        // the scene under a showing box comes nearer: the box glides out ahead of it, a subtitle's spring, no step of more than
        // its glide in a frame, never back; and there in under three seconds
        cur_frame += 9, live_now = 0.0f, panel_now = -1.0f;
        {
            double last = 0.0, most = 0.0;
            bool back = false;
            for (int f = 0; f < 240; f++, cur_frame++) {
                if (f == 30) panel_now = -4.0f;
                const StereoHudXform le = draw(box, false), ri = draw(box, true);
                const double pct = ((ri.ox - from) - (le.ox - c)) * W / (W - c) / W * 100.0;
                if (f > 0) most = std::max(most, std::fabs(pct - last)), back = back || pct > last + 1e-4;
                if (f == 29) CHECK(std::fabs(pct + 1.0) < 0.03);   // (to the pixel)
                last = pct;
            }
            CHECK(!back);
            CHECK(most <= 100.0 / W + 0.002);   // (a pixel at most: the glide, 1.5 % a second, is under one a frame at 60)
            CHECK(last < -3.8);
            // further, past a subtitle's 8.5 %: Link close to the camera at his house, 11 % out under the box (the user's
            // capture, 2026-12-21). The box's own reach (panel_float_floor), the same glide; and the box marks a talk
            CHECK(dialogue_seen_frame + 1 == cur_frame);
            panel_now = -11.0f;
            for (int f = 0; f < 480; f++, cur_frame++) {
                const StereoHudXform le = draw(box, false), ri = draw(box, true);
                const double pct = ((ri.ox - from) - (le.ox - c)) * W / (W - c) / W * 100.0;
                most = std::max(most, std::fabs(pct - last)), back = back || pct > last + 1e-4;
                last = pct;
            }
            CHECK(!back);
            CHECK(most <= 100.0 / W + 0.002);
            CHECK(last < -10.8);
        }
        panel_now = 0.0f, sub_hud_pct = 0.0f;
    }
    CHECK(moved > 1000);
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def production(eyes, header):
    structs = block(header, "struct StereoHudXform {") + ";\n" + block(eyes, "struct BubbleFrame {") + ";\nBubbleFrame bubbles;"
    parts = [block(eyes, m) for m in ("static bool hud_pane_compact(const float* ui_uv) {",)]
    for m in ("static bool reticle_aim_on() {",):
        if m in eyes:
            parts.append(block(eyes, m))
    parts.append(block(eyes, "static void bubble_note_left(const float* ui_uv) {"))
    if "static bool aim_pane(const float* ui_uv) {" in eyes:
        parts.append(block(eyes, "static bool aim_pane(const float* ui_uv) {"))
    start = eyes.index("StereoHudXform stereo_eyes_hud_xform(const Texture* color0")
    parts.append(block(eyes[start:], "StereoHudXform stereo_eyes_hud_xform(const Texture* color0"))
    return structs, "\n".join(parts)


def source_checks(eyes):
    # (the depth the crosshair takes is the aimed point's: sampled at the picture's middle, not the window's)
    want = "const float u_aim = reticle_aim_on() || !t->width ? 0.5f : ((float)aim_shift + 0.5f * (float)(t->width - (uint32_t)aim_shift)) / (float)t->width;"
    if eyes.count(want) != 1:
        raise SystemExit("the crosshair's depth is not sampled at the point aimed at")
    if eyes.index("static bool reticle_aim_on() {") > eyes.index(want):
        raise SystemExit("reticle_aim_on is used before it is there")
    if "SW(HOS_STEREO_RETICLE_AIM, diag, bool," not in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8"):
        raise SystemExit("switches.def has no row for HOS_STEREO_RETICLE_AIM")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    structs, code = production(eyes, (ROOT / "gpu/vk/vk_stereo_eyes.h").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="stereo-reticle-aim-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(HARNESS.replace("STRUCTS", structs).replace("// PRODUCTION", code), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-missing-field-initializers",
                        "-Wno-unused-variable", "-I", str(ROOT / "gpu/vk"), str(src), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if not k.startswith("HOS_STEREO_RETICLE")}
        for value, mode in ((None, "on"), ("1", "on"), ("", "on"), ("0", "off")):
            env = dict(base) if value is None else {**base, "HOS_STEREO_RETICLE_AIM": value}
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_RETICLE_AIM=%r, expected %s:\n%s%s" % (value, mode, r.stdout[:1200], r.stderr))
    source_checks(eyes)
    print("stereo crosshair on its aim: ok")


if __name__ == "__main__":
    main()
