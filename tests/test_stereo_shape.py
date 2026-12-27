# SPDX-License-Identifier: GPL-3.0-or-later
"""The 3D on a picture that is not 16:9 (gpu/vk/stereo_shape.h, vk_stereo_eyes.cpp stereo_eyes_wide, host/nn_applet.c hos_stereo_full_pair).

The fault (after-launch-requests.md 28, inTECHiTRUST's AR glasses at 3840x1080, 2026-12-27): the stereo code knew the picture's camera
by a 16:9 projection alone. At 32:9, 21:9 and 16:10 no camera was the picture's: both eyes got the same picture. And side by side at full
size each eye's 32:9 picture was squeezed into its 16:9 half.

Here, compiled: the camera of every shape's picture is moved for the right eye when it is asked for with that picture's ratio, by the
separation at every shape, and one asked for as 16:9 is not (the fault); the 16:9 frame's place in each picture, there and back. And the
source: no call asks for 16:9 whatever the picture is, the ratio is the host's; the start halves a pair's screen in its three places. The sizes
themselves are game/crates/wide-size's tests and host/tests/output/resolution.cpp. No game or GPU is needed.

python -I -B tests/test_stereo_shape.py [--cxx g++]
"""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"

TEST = r"""
#include "stereo_math.h"
#include "stereo_shape.h"
#include <cmath>
#include <cstdio>
#include <cstring>
static int bad = 0;
#define CHECK(ok, ...) do { if (!(ok)) { std::printf("FAIL line %d: ", __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); bad = 1; } } while (0)
static bool near(float a, float b) { return std::fabs(a - b) < 1e-5f; }
int main() {
    const float ratios[] = {32.0f / 9, 21.0f / 9, 3440.0f / 1440, 1.6f, 4.0f / 3, 48.0f / 9, 16.0f / 9};
    for (const float r : ratios) {
        // (a picture's projection, 45 degrees of height, and its camera: V the identity, so VP is P)
        const float y = 2.4142f, x = y / r, k = 0.03f, conv = 8.0f;
        const float p[16] = {x, 0, 0, 0, 0, y, 0, 0, 0, 0, 0.0005f, 0.5f, 0, 0, -1, 0};
        float vp[16];
        std::memcpy(vp, p, sizeof vp);
        const bool sixteen = r == 16.0f / 9;
        CHECK(stereo_view_projection_patch(vp, p, r, k, conv, 1), "%g: its own camera is not the picture's", r);
        // (a point `away` in front: moved in the right eye by 2 k (1 - conv / away) of the half width, whatever the shape)
        for (const float away : {2.0f, 8.0f, 40.0f}) {
            const float at[4] = {0.1f, 0.0f, -away, 1.0f};
            float l = 0, rr = 0;
            for (int i = 0; i < 4; i++) l += p[i] * at[i], rr += vp[i] * at[i];
            CHECK(std::fabs((rr - l) / away - 2 * k * (1 - conv / away)) < 1e-4f,
                  "%g: a point %g away moved %g", r, away, (rr - l) / away);
        }
        std::memcpy(vp, p, sizeof vp);
        CHECK((stereo_view_projection_patch(vp, p, 0.0f, k, conv, 1) != 0) == sixteen, "%g asked for as 16:9", r);
        // (the 16:9 frame: its middle stays, it is 16:9, it lies inside, there and back)
        const StereoShape s = stereo_shape(r);
        CHECK(near(r * s.su / s.sv, 16.0f / 9), "%g: a frame of %g", r, r * s.su / s.sv);
        CHECK(s.su <= 1 && s.sv <= 1 && (s.su == 1 || s.sv == 1), "%g: %g x %g of it", r, s.su, s.sv);
        CHECK(near(stereo_shape_out(s.su, 0.5f), 0.5f), "%g: not in the middle", r);
        for (const float at : {0.0f, 0.3f, 1.0f}) CHECK(near(stereo_shape_in(s.su, stereo_shape_out(s.su, at)), at), "%g: %g there and back", r, at);
    }
    // (32:9: the frame is the middle half; a pane of it, its height kept)
    const float pane[4] = {0.25f, 0.7f, 0.75f, 0.9f};
    float out[4];
    stereo_shape_box(stereo_shape(32.0f / 9), pane, out);
    CHECK(near(out[0], 0) && near(out[1], 0.7f) && near(out[2], 1) && near(out[3], 0.9f), "32:9: %g %g %g %g", out[0], out[1], out[2], out[3]);
    // (16:9, to the bit: nothing moves; no ratio, or none a picture has, is 16:9)
    for (const float r : {16.0f / 9, 0.0f, -1.0f, 100.0f, std::nanf(""), 1920.0f / 1088}) {
        stereo_shape_box(stereo_shape(r), pane, out);
        CHECK(!std::memcmp(out, pane, sizeof pane), "%g moved a 16:9 pane", r);
    }
    int off = 0;
    for (int i = -20000; i <= 120000; i++) off += stereo_shape_out(1, i / 100003.0f) != i / 100003.0f || stereo_shape_in(1, i / 100003.0f) != i / 100003.0f;
    CHECK(!off, "%d places of a 16:9 picture moved by a rounding", off);
    return bad;
}
"""


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def check_source():
    eyes = text("gpu/vk/vk_stereo_eyes.cpp")
    assert "float stereo_eyes_wide() { return host && host->aspect_ratio ? host->aspect_ratio() : 0.0f; }" in eyes
    # (no caller in the stereo code, nor the picture's camera in a draw, says 16:9 itself. Three patches take what the camera found gave
    # them instead, its P00 or its move: the light mist's, a fragment block's, the lights')
    given = ("stereo_mist_block_patch", "stereo_fx_frag_block_patch_prev", "stereo_light_block_patch")
    for name in ("gpu/vk/vk_stereo_eyes.cpp", "gpu/vk/vk_draw.cpp"):
        code = re.sub(r"//[^\n]*", "", text(name))
        calls = re.findall(r"\b(dlss_picture_projection|stereo_\w*block_patch\w*|stereo_view_projection_patch)\(((?:[^()]|\([^()]*\))*(?:\((?:[^()]|\([^()]*\))*\)[^()]*)*)\)", code)
        assert calls, name
        for call, args in calls:
            assert call in given or "stereo_eyes_wide()" in args, "%s: %s(%s) does not ask for the picture's shape" % (name, call, args)
    # (the start: the Output resolution, the picture's shape and the size reported, each an eye's)
    applet, main, backend = text("host/nn_applet.c"), text("host/hos_main.c"), text("host/rx_backend.c")
    assert "if (pair && sw > 0 && sh > 0) sw = (int)hos_eye_width((uint32_t)sw, (uint32_t)sh);" in applet
    for code in (main, backend):
        assert "if (sw > 0 && sh > 0 && hos_stereo_full_pair()) sw = (int)hos_eye_width((uint32_t)sw, (uint32_t)sh);" in code
    # (the present: the pair of eyes is two of them wide)
    assert "host->aspect_ratio() * (stereo_eyes_mode() == 2 ? 2.0f : 1.0f)" in re.sub(r"\s+", " ", text("gpu/vk/vk_replay.cpp"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    check_source()
    with tempfile.TemporaryDirectory(prefix="stereo_shape_") as tmp:
        src, exe = Path(tmp) / "t.cpp", Path(tmp) / "t.exe"
        src.write_text(TEST, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-I", str(VK), "-I", str(ROOT), str(src), "-o", str(exe)],
                       check=True)
        if subprocess.run([str(exe)]).returncode:
            raise SystemExit("FAIL: the 3D at a shape other than 16:9")
    print("the 3D follows the picture's shape: ok")


if __name__ == "__main__":
    main()
