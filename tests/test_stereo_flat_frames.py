#!/usr/bin/env python3
"""Frames with no 3D camera (gpu/vk/vk_stereo_eyes.cpp, stereo_pack.h stereo_flat_frame): a movie with no sidecar, the title and
the loading screens fill the screen in both eyes, also once a game has been played.

A frame with no gameplay upscale was always taken for the pause menu's: its panes were put in the window the eyes share. With no
camera in it either, the packing found no right eye and showed the whole picture: the movie was smaller and to the right in both
eyes, more the wider the separation (masterotaku, 2026-12-22). The real decision and the real packing's windows are cut out and
compiled, and frames are run through them in order. No game or GPU needed.

python -I -B tests/test_stereo_flat_frames.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


def need(ok, what):
    if not ok:
        raise SystemExit(what)


def block(source, marker):
    need(source.count(marker) == 1, "Expected exactly one " + marker)
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


HARNESS = r'''
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include "stereo_pack.h"
#include "headset_rules.h"
using namespace mkwvk;
constexpr int32_t W = 1920, H = 1080;
struct Texture { uint32_t id, width, height; } picture{2, W, H};
const Texture* hud_picture = nullptr;
uint32_t hud_picture_id = 0;
bool hud_late = false, stereo_eye_right = false, last_flat = true, hud_windowed = false;
uint64_t st_cameras = 0;
struct { bool frame_on = false; } movie_st;
int window = 96, pair = 96, mode = 4;
float limit = 0.0129f;
float headset_limit() { return limit; }   // (the VR Headset's, mode 9: vk_stereo_eyes.cpp)
float sub_hud_pct = 0.0f;
float hud_percent() { return 0.0f; }
bool stereo_eyes_shifting() { return true; }
int window_shift_pixels(uint32_t) { return window; }
int window_start_pixels(uint32_t) { return std::max(0, window - pair); }
// PRODUCTION
struct VkOffset3D { int32_t x, y, z; };
int failures = 0;
// One frame as the renderer runs it: a pane over the whole picture (or a movie's) drawn in the left eye, and the right eye's where
// it has one. before, after: the cameras run before and after that pane. Where its edges then stand on the screen, in each eye
void frame(const char* what, int before, int after, bool sidecar, bool upscale, bool fills) {
    st_cameras = before, movie_st.frame_on = sidecar;
    hud_picture = &picture, hud_picture_id = picture.id, hud_late = !upscale;   // (marked at the upscale, or at the first draw)
    double x0[2], x1[2], y0[2], y1[2];
    for (int e = 0; e < 2; e++) {
        stereo_eye_right = e;
        double sx = 1, sy = 1, ox = 0, oy = 0;
        if (stereo_eyes_hud_candidate(&picture)) {
            const int32_t width = W, height = H;
            struct { double sx, sy, oy; } xf;
            XFORM
            (void)xf;
            sx = (double)(W - shift) / W, sy = (double)(H - 2 * vcrop) / H, oy = vcrop, ox = e ? window_start_pixels(W) : shift;
        }
        x0[e] = ox, x1[e] = ox + sx * W, y0[e] = oy, y1[e] = oy + sy * H;
    }
    stereo_eye_right = false;
    st_cameras += after;
    const bool movie = movie_st.frame_on, mono_pair = !(st_cameras > 0 || movie);
    const int32_t sx = 0, sy = 0;
    PACKING
    for (int e = 0; e < 2; e++) {
        const int from = mono_pair ? 0 : e;   // (no right eye: the left one's picture in both)
        const VkOffset3D a = e ? r_src0 : l_src0, b = e ? r_src1 : l_src1;
        const double l = (x0[from] - a.x) / (b.x - a.x) * W, r = (x1[from] - a.x) / (b.x - a.x) * W;
        const double t = (y0[from] - a.y) / (b.y - a.y) * H, m = (y1[from] - a.y) / (b.y - a.y) * H;
        const bool whole = std::fabs(l) < 0.01 && std::fabs(r - W) < 0.01 && std::fabs(t) < 0.01 && std::fabs(m - H) < 0.01;
        if (whole != fills) failures++, std::printf("FAIL %s, window %d pair %d, %s eye: %.1f..%.1f, %.1f..%.1f\n", what, window, pair, e ? "right" : "left", l, r, t, m);
    }
    if (mono_pair && !hud_windowed && shift) failures++, std::printf("FAIL %s: a flat picture enlarged\n", what);
    FRAME_END
    hud_picture = nullptr;
}
// A 3D movie on the headset's screen: how far apart its farthest (kMovieFar of the width in the file) then stands, of the width
double movie_far(bool movie, bool mono_pair) {
    const int32_t sx = 0, sy = 0;
    PACKING
    if (l_src1.x - l_src0.x != r_src1.x - r_src0.x || l_src0.x < 0 || r_src1.x > W || l_src0.y != r_src0.y || l_src1.y != r_src1.y)
        failures++, std::printf("FAIL a movie's two windows differ\n");
    const double x = 900, far_off = headset_rules::kMovieFar * W, w = l_src1.x - l_src0.x;
    return (x + far_off - r_src0.x) / w - (x - l_src0.x) / w;
}
int main() {
    window = pair = 0, st_cameras = 0;
    for (const int m : {2, 4, 7, 8, 9})
        for (const float l : {0.0129f, 0.0105f, 0.008f, 0.004f, 0.002f}) {
            mode = m, limit = l;
            const double far_off = movie_far(true, false), want = m == 9 && l < headset_rules::kMovieFar ? l : headset_rules::kMovieFar;
            if (std::fabs(far_off - want) > 0.0006) failures++, std::printf("FAIL mode %d, limit %.4f: a movie's farthest %.4f, not %.4f\n", m, l, far_off, want);
            if (std::fabs(movie_far(false, true) - headset_rules::kMovieFar) > 1e-6) failures++, std::printf("FAIL mode %d: a flat picture cropped\n", m);
        }
    limit = 0.0129f;   // (the headset's screen as it comes: nothing cropped, as on a monitor)
    for (const int m : {4, 9})
    for (int w : {0, 38, 96, 230})
        for (int p : {w, w / 2, 0}) {   // (the pair's own move: less than the window in a cut's ramp)
            mode = m, window = w, pair = p, last_flat = true, hud_windowed = false;
            frame("the title before any play", 0, 0, false, false, true);
            for (int i = 0; i < 3; i++) frame("play", 40, 0, false, true, true);
            for (int i = 0; i < 3; i++) frame("the pause menu, its model first", 2, 0, false, false, true);
            for (int i = 0; i < 3; i++) frame("the pause menu, its model last", 0, 2, false, false, true);
            for (int i = 0; i < 3; i++) frame("a movie with no sidecar, after play", 0, 0, false, false, true);
            for (int i = 0; i < 3; i++) frame("a movie with its sidecar", 0, 0, true, false, true);
            for (int i = 0; i < 2; i++) frame("play again", 40, 0, false, true, true);
            for (int i = 0; i < 2; i++) frame("a sidecar over a scene still drawn", 40, 0, true, false, true);
            frame("play again", 40, 0, false, true, true);
            frame("a loading screen", 0, 0, false, false, true);
            if (hud_windowed || !last_flat) failures++, std::printf("FAIL the frame's end\n");
        }
    if (failures) return 1;
    std::puts("ok");
}
'''


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    pack = block(eyes, "VkImage stereo_eyes_pack(VkCommandBuffer cmd, const Texture* tex, const int crop[4], uint32_t* width, uint32_t* height) {")
    lines = pack[pack.index("    const int32_t shift = stereo_pack_whole("):pack.index("    auto black = [&](VkImage image) {")]
    need("const bool mono_pair = !w;" in pack and "(st_cameras > 0 || movie)) ? twin_of(tex) : nullptr;" in pack, "a flat picture is told otherwise")
    xform = eyes[eyes.index("StereoHudXform stereo_eyes_hud_xform("):]
    xform = xform[xform.index("    const int32_t shift = std::clamp(window_shift_pixels(width)"):xform.index("    // (a subtitle: one depth a line;")]
    end = block(eyes, "void stereo_eyes_frame_end(VkCommandBuffer cmd, uint64_t frame) {")
    last = "        last_flat = !st_cameras, hud_windowed = false;\n"
    need(end.count(last) == 1 and end.index(last) < end.index("st_unprotected = st_cameras = 0;"), "the frame's cameras are not kept before their count is cleared")
    code = HARNESS.replace("// PRODUCTION", block(eyes, "bool stereo_eyes_hud_candidate(const Texture* color0) {"))
    code = code.replace("PACKING", lines).replace("XFORM", xform).replace("FRAME_END", last)
    with tempfile.TemporaryDirectory(prefix="stereo-flat-frames-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(code, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Wno-unused-but-set-variable", "-Wno-sign-compare", "-Wno-missing-field-initializers",
                        "-I", str(ROOT / "gpu/vk"), str(src), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        need(r.returncode == 0 and r.stdout.strip() == "ok", r.stdout[:3000] + r.stderr)
    print("stereo flat frames: ok")


if __name__ == "__main__":
    main()
