#!/usr/bin/env python3
"""The Full view row (stereo_full_view, HOS_STEREO_LENS; gpu/vk/vk_stereo_eyes.cpp stereo_eyes_lens_ppm).

Both eyes' pictures are cropped to the window they share and enlarged to the screen: what is seen is smaller than the game's
frame and larger than without 3D, more the wider the separation (masterotaku, 2026-12-16). With the row on the game's main camera
is opened by as much (game/crates/game-core/src/camera/lens.rs, its own tests), so what is left is the game's frame.

The camera is opened a frame or two ahead of the picture, so the window keeps its size while a cut's gain takes the pair's
distance to 0 and back: only the right eye's window moves. The real functions are cut out and compiled; a point of the world is
followed through the opened camera, the right eye's move and each eye's window to the screen. No game or GPU needed.

python -I -B tests/test_stereo_full_view.py [--cxx clang++]
"""
import argparse
import os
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
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "stereo_math.h"
#include "stereo_pack.h"
#include "headset_rules.h"
using namespace mkwvk;
int failures = 0;
#define CHECK(x) do { if (!(x)) { if (failures++ < 20) std::printf("FAIL line %d (k %.3f, gain %.2f): %s\n", __LINE__, k_frame, gain_frame, #x); } } while (0)
struct Settings { int stereo_full_view; } row{1};
const Settings& settings_now() { return row; }
float k_frame = 0.03f, gain_frame = 1.0f;
bool shifting = true, projection = false;
int lens_frame = -1;
float eye_k_base() { return k_frame; }
float eye_k() { return k_frame * gain_frame; }
bool stereo_eyes_shifting() { return shifting; }
bool camera_in_projection() { return projection; }
// PRODUCTION

constexpr int32_t W = 1920, H = 1080;
struct VkOffset3D { int32_t x, y, z; };
struct Windows { VkOffset3D l0, l1, r0, r1; };
// The packing's two windows of a W x H picture, its own lines
Windows windows() {
    const bool movie = false, mono_pair = false, hud_windowed = false;
    const int mode = 9;   // (the headset's, on a screen so wide that a 3D movie is cropped: play is not)
    const auto headset_limit = [] { return 0.004f; };
    const int32_t sx = 0, sy = 0;
    PACKING
    return {l_src0, l_src1, r_src0, r_src1};
}
// Where a point stands on the screen, -1..1, in an eye. (x, y): its place in the game's own frame, at the distance z. The main
// camera shows `open` times the frame; the right eye's picture is moved by the pair's 2 k (1 - conv / z) less its turn 2 k
double across(double x, double z, bool right, double open) {
    const Windows v = windows();
    double ndc = x / open;
    if (right) ndc -= 2.0 * eye_k() * 5.0 / z;
    const double px = (ndc + 1.0) * 0.5 * W;
    const VkOffset3D a = right ? v.r0 : v.l0, b = right ? v.r1 : v.l1;
    return (px - a.x) / (b.x - a.x) * 2.0 - 1.0;
}
double down(double y, double open) {
    const Windows v = windows();
    return ((y / open + 1.0) * 0.5 * H - v.l0.y) / (v.l1.y - v.l0.y) * 2.0 - 1.0;
}

int main(int argc, char** argv) {
    const char* const mode = argc > 1 ? argv[1] : "row";
    if (std::strcmp(mode, "row") != 0) {   // (the switch over the row)
        const bool want = !std::strcmp(mode, "on");
        for (const int r : {0, 1}) {
            row.stereo_full_view = r;
            CHECK(lens_on() == want);
        }
        if (!failures) std::printf("ok\n");
        return failures != 0;
    }
    CHECK(lens_on());
    row.stereo_full_view = 0;
    CHECK(!lens_on());
    // (the row fixed for a frame: what the frame began with, whatever the row says since)
    lens_frame = 1;
    CHECK(lens_on());
    row.stereo_full_view = 1, lens_frame = 0;
    CHECK(!lens_on());

    for (const float k : {0.005f, 0.03f, 0.065f, 0.1f}) {
        k_frame = k;
        double size = 0, aside = 0;
        for (const float g : {1.0f, 0.8f, 0.333f, 0.067f, 0.0f, 1.0f}) {
            gain_frame = g, lens_frame = 1;
            lens_ppm_update();
            const double open = 1.0 / (1.0 - stereo_eyes_lens_ppm() / 1e6);
            const Windows v = windows();
            // both windows inside the picture and of one size, and that of the frame: no strip, no zoom, at every gain
            CHECK(v.l0.x >= 0 && v.r0.x >= 0 && v.l1.x <= W && v.r1.x <= W && v.l0.y >= 0 && v.l1.y <= H);
            CHECK(v.l1.x - v.l0.x == v.r1.x - v.r0.x && v.l0.y == v.r0.y && v.l1.y == v.r1.y);
            const double s = (across(0.5, 20, false, open) - across(-0.5, 20, false, open));
            CHECK(std::fabs(s - 1.0) < 2e-3 && std::fabs(down(0.5, open) - down(-0.5, open) - 1.0) < 3e-3 && std::fabs(down(0.0, open)) < 1e-3);
            CHECK(std::fabs(across(0.5, 20, true, open) - across(-0.5, 20, true, open) - 1.0) < 2e-3);
            // the left eye's picture, the game's, does not move in a ramp
            if (!size) size = s, aside = across(0.0, 20, false, open);
            CHECK(s == size && across(0.0, 20, false, open) == aside && std::fabs(aside) <= 2.0 * k);
            // the pair's depth is the ramp's: none at a cut, at the screen's distance none ever
            for (const double z : {2.0, 5.0, 20.0, 1e6}) {
                const double d = (across(0.2, z, true, open) - across(0.2, z, false, open)) / 2.0;   // (of the screen's width)
                CHECK(std::fabs(d - k * g / (1.0 - k) * (1.0 - 5.0 / z)) < 8e-4);
            }
            // the row off: the crop as it was, the pair's move, and the game's own lens
            lens_frame = 0;
            lens_ppm_update();
            CHECK(stereo_eyes_lens_ppm() == 0 && window_shift_pixels(W) == pair_shift_pixels(W) && window_start_pixels(W) == 0);
            const Windows o = windows();
            const int32_t p = (int32_t)std::lround(k * g * W);
            CHECK(std::abs(o.l0.x - p) <= 1 && o.r0.x == 0 && o.l1.x == W && o.r1.x == W - o.l0.x);
        }
    }
    // no 3D, or the first camera (all in the projection): no window and no lens
    lens_frame = 1, gain_frame = 1.0f;
    for (int i = 0; i < 2; i++) {
        shifting = i == 0 ? false : true, projection = i == 1;
        lens_ppm_update();
        CHECK(stereo_eyes_lens_ppm() == 0 && window_shift_pixels(W) == 0 && window_start_pixels(W) == 0);
    }
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def source_checks(eyes):
    end = block(eyes, "void stereo_eyes_frame_end(VkCommandBuffer cmd, uint64_t frame) {")
    need("    lens_ppm_update();\n" in end, "the cameras' opening is not told at the frame's end")
    need("lens_frame = lens_setting() ? 1 : 0;" in end, "the row is not fixed for a frame")
    need(end.index("lens_ppm_update();") < end.index("lens_frame = lens_setting()"), "the opening is told from the next frame's row")
    # (nothing sizes or places a window by the pair's move alone: every other user asks for the window's)
    need(eyes.count("pair_shift_pixels(") == 4, "a window made from the pair's move: %d uses" % eyes.count("pair_shift_pixels("))
    read = lambda f: (ROOT / f).read_text(encoding="utf-8")
    need("t.stereo_lens_ppm = stereo_eyes_lens_ppm;" in read("gpu/vk/vk_replay.cpp"), "the renderer does not give it")
    # (Longshot 4.2: MKWVK_API_VERSION is the header's hash, a host and a renderer of other builds refuse each other: where
    # in the table the member sits no longer matters, only that the renderer table has it)
    api = read("gpu/vk/vk_api.h")
    table = api[:api.index("} MkwVkRenderer;")]
    table = table[table.rindex("typedef struct"):]
    need("    int (*stereo_lens_ppm)(void);\n" in table, "not in the renderer table")
    # (Longshot 4.2: MKWVK_API_VERSION is a hash, never ordered: the member is this build's renderer's)
    need("return vk && vk->stereo_lens_ppm ? vk->stereo_lens_ppm() : 0;" in read("host/rx_backend.c"), "the host does not ask for it")
    need("host_sys::features::stereo_lens_ppm()" in block(read("game/crates/game-core/src/camera/lens.rs"), "pub fn lens(g: &mut GuestCtx<'_>) {"),
         "the lens does not take it")
    need("SW(HOS_STEREO_LENS, diag, bool," in read("gpu/vk/switches.def"), "switches.def has no row for HOS_STEREO_LENS")
    rows = read("game/mods/graphics/mod.toml").split("[[settings]]")
    mine = [r for r in rows if 'id = "stereo_full_view"\n' in r]
    need(len(mine) == 1 and "default = true\n" in mine[0] and 'abi = ["renderer"]' in mine[0], "the Full view row is not there, on by default")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    code = "\n".join([block(eyes, "int pair_shift_pixels(uint32_t w) {"), block(eyes, "bool lens_setting() {"),
                      block(eyes, "bool lens_on() {"), block(eyes, "int window_shift_pixels(uint32_t w) {"),
                      block(eyes, "int window_start_pixels(uint32_t w) {"), "std::atomic<int> lens_ppm{0};",
                      block(eyes, "int stereo_eyes_lens_ppm() {"), block(eyes, "void lens_ppm_update() {")])
    pack = block(eyes, "VkImage stereo_eyes_pack(VkCommandBuffer cmd, const Texture* tex, const int crop[4], uint32_t* width, uint32_t* height) {")
    lines = pack[pack.index("    const int32_t shift = stereo_pack_whole("):pack.index("    auto black = [&](VkImage image) {")]
    with tempfile.TemporaryDirectory(prefix="stereo-full-view-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(HARNESS.replace("// PRODUCTION", code).replace("PACKING", lines), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-missing-field-initializers",
                        "-Wno-sign-compare", "-I", str(ROOT / "gpu/vk"), str(src), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if not k.startswith("HOS_STEREO_")}
        for value, mode in ((None, "row"), ("", "row"), ("1", "on"), ("0", "off")):
            env = dict(base) if value is None else {**base, "HOS_STEREO_LENS": value}
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_LENS=%r, expected %s:\n%s%s" % (value, mode, r.stdout[:2500], r.stderr))
    source_checks(eyes)
    print("stereo full view: ok")


if __name__ == "__main__":
    main()
