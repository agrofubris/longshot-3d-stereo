#!/usr/bin/env python3
"""The aiming crosshair's depth held while an arrow passes under it (HOS_STEREO_RETICLE_HOLD, gpu/vk/stereo_bubbles.h
stereo_aim_hold, gpu/vk/vk_stereo_eyes.cpp conv_read).

The crosshair stands at the nearest of 3 x 3 depth samples under it, read back once a frame. An arrow just fired is under it
for one reading, close to the camera, and the crosshair jumped towards the viewer and back in the right eye.

The real block of conv_read is cut out and compiled with the real stereo_bubbles.h, and given the readings of run
feas-bowtrace-k10 (the bow, 2026-12-17): the shot at frame 1644. Checked over the crosshair's shift. No game or GPU needed.

python -I -B tests/test_stereo_reticle_hold.py [--cxx clang++]
"""
import argparse
import os
from pathlib import Path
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
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include "stereo_bubbles.h"
int failures = 0;
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), failures++; } while (0)
constexpr int kConvGX = 24, kConvGY = 16, kConvEdge = 16, kConvSub = 24, kConvAim = 9,
              kConvTotal = kConvGX * kConvGY + kConvEdge + kConvSub + kConvAim;
float aim_depth_z = 0.0f;
bool aim_depth_have = false;
StereoAimHold aim_held{};
// PRODUCTION
void read_aim(const float* dist, float near_plane) {
    BLOCK
}

// One reading: the target under all nine samples, and what passes in front of it (0: nothing) under one of them
float reading(float target, float passing = 0.0f) {
    float dist[kConvTotal];
    for (float& d : dist) d = 1.0f;   // (the other samples are none of its business)
    for (int i = 0; i < kConvAim; i++) dist[kConvTotal - kConvAim + i] = target;
    if (passing > 0.0f) dist[kConvTotal - 4] = passing;
    read_aim(dist, 0.1f);
    CHECK(aim_depth_have);
    return aim_depth_z;
}
float shift(float z) { return stereo_reticle_percent(0.1f, 4.09f, z, 1); }   // (% of the width, at 10 % of separation)

int main(int argc, char** argv) {
    const bool on = argc < 2 || std::strcmp(argv[1], "off") != 0;
    // the shot: frames 1640 to 1658. The arrow is at 4.64 m, then at 15.50, then at 20.36, 22.23 and 24.11, three in a row
    const float shot[] = {25.20f, 25.21f, 25.21f, 25.21f, 4.64f, 25.04f, 25.04f, 25.04f, 25.04f, 15.50f,
                          25.04f, 25.04f, 20.36f, 22.23f, 24.11f, 25.60f, 25.55f, 25.61f, 25.71f};
    float most = 0.0f, last = shift(reading(25.20f));
    for (const float z : shot) {
        const float s = shift(z < 25.0f ? reading(25.71f, z) : reading(z));
        most = std::max(most, std::fabs(s - last)), last = s;
    }
    CHECK(on ? most < 0.1f : most > 7.0f);   // (2 px of 1920; before, 8 % of the width)

    // a target that is near, for good: taken within four readings, not before the third; a further one at once
    stereo_aim_forget(&aim_held);
    for (int i = 0; i < 10; i++) CHECK(reading(25.0f) == 25.0f);
    const float a = reading(5.0f), b = reading(5.0f), c = reading(5.0f), d = reading(5.0f);
    CHECK(a == (on ? 25.0f : 5.0f) && b == a && c == a && d == 5.0f);
    CHECK(reading(12.0f) == 12.0f);

    // the sky is the farthest: an arrow against it is not taken, and it is taken at once itself
    for (int i = 0; i < 10; i++) CHECK(reading(0.0f) == 0.0f);
    CHECK(reading(0.0f, 4.0f) == (on ? 0.0f : 4.0f));
    CHECK(reading(0.0f) == 0.0f);
    for (int i = 0; i < 3; i++) reading(8.0f);
    CHECK(reading(8.0f) == 8.0f);
    CHECK(reading(0.0f) == 0.0f);

    // after a cut the new shot's first reading stands alone, far or sky before it
    stereo_aim_forget(&aim_held);
    CHECK(reading(3.0f) == 3.0f);
    CHECK(reading(3.5f) == 3.5f);
    CHECK(reading(3.2f) == (on ? 3.5f : 3.2f));
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def source_checks(eyes):
    # (the cut's own place forgets the last shot's readings, beside the near wall's)
    cut = block(eyes, "if (conv_have_vp && last_have_vp && dlss_math::camera_cut(last_vp, conv_vp, ms, &move, &turn)) {")
    if cut.count("stereo_aim_forget(&aim_held);") != 1 or eyes.count("stereo_aim_forget(") != 1:
        raise SystemExit("a camera cut does not forget the crosshair's readings")
    if eyes.count("stereo_aim_hold(") != 1:
        raise SystemExit("the crosshair's depth is not held once a reading")
    if "SW(HOS_STEREO_RETICLE_HOLD, diag, bool," not in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8"):
        raise SystemExit("switches.def has no row for HOS_STEREO_RETICLE_HOLD")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    aim = eyes[eyes.index("// (aiming reticle depth: nearest valid distance"):]
    body = block(aim, aim[:aim.index("\n")])
    with tempfile.TemporaryDirectory(prefix="stereo-reticle-hold-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(HARNESS.replace("// PRODUCTION", block(eyes, "static bool reticle_hold_on() {")).replace("BLOCK", body),
                       encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-I", str(ROOT / "gpu/vk"),
                        str(src), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if not k.startswith("HOS_STEREO_RETICLE")}
        for value, mode in ((None, "on"), ("1", "on"), ("", "on"), ("0", "off")):
            env = dict(base) if value is None else {**base, "HOS_STEREO_RETICLE_HOLD": value}
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_RETICLE_HOLD=%r, expected %s:\n%s%s" % (value, mode, r.stdout[:1200], r.stderr))
    source_checks(eyes)
    print("stereo crosshair's depth held: ok")


if __name__ == "__main__":
    main()
