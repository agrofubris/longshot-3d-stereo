#!/usr/bin/env python3
"""A mirror's picture in the right eye (stereo_math.h stereo_mirror_camera to stereo_mirror_lookup): the game draws the characters again
from its camera mirrored in the water, and the water looks them up through that camera's matrix. For any thing above the water, what the
right eye looks up where its line of sight meets the water must be that very thing in the right eye's own mirrored picture. And which
cameras and matrices are taken for a mirror's, and the draw path's hooks."""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CPP = r'''
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "vk/stereo_math.h"
struct Cam { double r[3][3], t[3]; float p00, p11; };
static Cam look(double yaw, double pitch, const double* eye, float p00, float p11) {
    Cam c;
    const double cy = std::cos(yaw), sy = std::sin(yaw), cp = std::cos(pitch), sp = std::sin(pitch);
    const double R[3][3] = {{cy, 0, -sy}, {sy * sp, cp, cy * sp}, {sy * cp, -sp, cy * cp}};
    std::memcpy(c.r, R, sizeof R);
    for (int i = 0; i < 3; i++) c.t[i] = -(R[i][0] * eye[0] + R[i][1] * eye[1] + R[i][2] * eye[2]);
    c.p00 = p00, c.p11 = p11;
    return c;
}
// the camera mirrored in the plane y = h. turned: its x turned round, as the game's is
static Cam mirrored(const Cam& c, double h, bool turned, float p) {
    Cam m = c;
    for (int i = 0; i < 3; i++) m.r[i][1] = -c.r[i][1], m.t[i] = c.t[i] + 2.0 * h * c.r[i][1];
    if (turned) { for (int i = 0; i < 3; i++) m.r[0][i] = -m.r[0][i]; m.t[0] = -m.t[0]; }
    m.p00 = m.p11 = p;
    return m;
}
static void block_of(const Cam& c, unsigned char* b) {
    std::memset(b, 0, STEREO_BLOCK_BYTES);
    float v[12], p[16] = {c.p00, 0, 0, 0, 0, c.p11, 0, 0, 0, 0, -1.002f, -0.2002f, 0, 0, -1, 0}, vp[16];
    for (int i = 0; i < 3; i++) { for (int k = 0; k < 3; k++) v[i * 4 + k] = (float)c.r[i][k]; v[i * 4 + 3] = (float)c.t[i]; }
    for (int i = 0; i < 4; i++) for (int k = 0; k < 4; k++) {
        double s = k == 3 ? p[i * 4 + 3] : 0.0;
        for (int j = 0; j < 3; j++) s += (double)p[i * 4 + j] * v[j * 4 + k];
        vp[i * 4 + k] = (float)s;
    }
    std::memcpy(b, v, sizeof v), std::memcpy(b + 0x30, vp, sizeof vp), std::memcpy(b + 0x70, p, sizeof p);
}
// the matrix the game gives the water: world to the picture's coordinates, 0 to 1 (y down)
static void lookup_of(const Cam& c, float* m) {
    for (int k = 0; k < 4; k++) {
        const double x = k < 3 ? c.r[0][k] : c.t[0], y = k < 3 ? c.r[1][k] : c.t[1], z = k < 3 ? c.r[2][k] : c.t[2];
        m[k] = (float)(0.5 * c.p00 * x - 0.5 * z), m[4 + k] = (float)(-0.5 * c.p11 * y - 0.5 * z), m[8 + k] = (float)(-1.002 * z), m[12 + k] = (float)-z;
    }
    m[11] -= 0.2002f;
}
static void at(const float* m, int row_w, const double* w, double* out) {
    double q[4];
    for (int i = 0; i < 4; i++) q[i] = m[i * 4] * w[0] + m[i * 4 + 1] * w[1] + m[i * 4 + 2] * w[2] + m[i * 4 + 3];
    out[0] = q[0] / q[row_w], out[1] = q[1] / q[row_w];
}
int main() {
    std::srand(7);
    const auto rnd = [](double a, double b) { return a + (b - a) * std::rand() / RAND_MAX; };
    int tried = 0;
    double worst = 0, old = 0;
    for (int n = 0; n < 4000; n++) {
        const bool turned = n & 1;
        const double h = rnd(-20, 300), eye[3] = {rnd(-300, 300), h + rnd(0.5, 3), rnd(-300, 300)};
        const Cam c = look(rnd(-3.1, 3.1), rnd(-0.4, 0.1), eye, 1.82086f, 3.23709f), m = mirrored(c, h, turned, 1.73205f);
        const float dx = -(float)rnd(0.02, 0.12);   // (the picture's right eye: its view's x gains this)
        unsigned char b[STEREO_BLOCK_BYTES], main_b[STEREO_BLOCK_BYTES];
        block_of(m, b), block_of(c, main_b);
        assert(stereo_mirror_camera(b, 0xb0) && !stereo_mirror_camera(main_b, 0xb0) && !stereo_mirror_camera(b, 0xa0));
        float v[12], o[16];
        std::memcpy(v, b, sizeof v), lookup_of(m, o);
        assert(stereo_mirror_fits(o, v, m.p00));
        const float mine = stereo_mirror_move(b, dx);
        assert(mine == (turned ? -dx : dx));
        float was[16];
        std::memcpy(was, o, sizeof o);
        stereo_block_move(b, STEREO_BLOCK_BYTES, mine, mine, 0), stereo_mirror_lookup(o, v, mine);
        float vp[16];
        std::memcpy(vp, b + 0x30, sizeof vp);
        double right[3];   // (where the right eye is)
        for (int i = 0; i < 3; i++) right[i] = eye[i] - dx * c.r[0][i];
        for (int k = 0; k < 8; k++) {
            const double far = rnd(2, 12), side = rnd(-0.4, 0.4) * far;
            double q[3] = {eye[0] - far * c.r[2][0] + side * c.r[0][0], h + rnd(0.05, 1.9), eye[2] - far * c.r[2][2] + side * c.r[0][2]};
            const double under = 2 * h - q[1], s = (right[1] - h) / (right[1] - under);   // (the line of sight to its image meets the water)
            const double w[3] = {right[0] + s * (q[0] - right[0]), h, right[2] + s * (q[2] - right[2])};
            double got[2], before[2], clip[2];
            at(o, 3, w, got), at(was, 3, w, before), at(vp, 3, q, clip);
            const double want[2] = {0.5 + 0.5 * clip[0], 0.5 - 0.5 * clip[1]};
            worst = std::fmax(worst, std::fmax(std::fabs(got[0] - want[0]), std::fabs(got[1] - want[1])));
            old += std::fabs(before[0] - want[0]), tried++;
        }
        // another camera's matrix, or the same one's a little on: not this one's
        float x[16];
        const double on[3] = {eye[0] + 0.3 * c.r[2][0], eye[1], eye[2] + 0.3 * c.r[2][2]};
        lookup_of(mirrored(look(rnd(-3.1, 3.1), -0.7, eye, 1.82086f, 3.23709f), h, turned, 1.73205f), x);
        assert(!stereo_mirror_fits(x, v, m.p00));
        Cam moved = c;
        for (int i = 0; i < 3; i++) moved.t[i] = -(c.r[i][0] * on[0] + c.r[i][1] * on[1] + c.r[i][2] * on[2]);
        lookup_of(mirrored(moved, h, turned, 1.73205f), x);
        assert(!stereo_mirror_fits(x, v, m.p00));
        std::memset(x, 0, sizeof x);
        assert(!stereo_mirror_fits(x, v, m.p00));
    }
    std::printf("mirror: %d things, the lookup at most %.6f of the picture off (the left eye's: %.4f on average)\n", tried, worst, old / tried);
    assert(worst < 5e-4 && old / tried > 5e-3);
    // a shadow map's camera is none
    unsigned char b[STEREO_BLOCK_BYTES];
    const double e[3] = {0, 5, 0};
    block_of(look(0.3, -0.5, e, 1.0f, 1.0f), b);
    const float flat[4] = {0, 0, 0, 1};
    std::memcpy(b + 0xa0, flat, sizeof flat);
    assert(!stereo_mirror_camera(b, STEREO_BLOCK_BYTES));
}
'''


def source_checks():
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    # its target counts as an eye image, so its draws run for the right eye; and only a target looked up through its own camera
    assert "bool reads = n && stereo_eyes_mirror_target(colors[0])" in eyes
    assert "if (!m || mirror_fitting(block) != m) return;" in eyes
    # the matrix is changed only when the picture has a right eye's
    assert "if (!m || !m->known || m->dx == 0.0f || !twin_of(m->t)) return false;" in eyes
    # a destroyed texture is forgotten
    assert "if (m.t == t) m = Mirror{};" in eyes
    # known before the draw is told to the eyes, whose segment starts there
    assert draw.index("stereo_eyes_mirror_known(p.key, own);") < draw.index("stereo_eyes_draw_left(cmd, cols,")
    # the right eye's target is set before the camera block is made; the water's own block is never one kept, and in no plan
    assert draw.index("stereo_eyes_mirror_right(c);") < draw.index("const bool same_desc = !no_reuse && !early_rebind && !matcap && !mirror &&")
    assert "desc_delta_on() && !no_reuse && !matcap && !mirror &&" in draw
    assert "!stereo_eyes_mirror_reader(p.key) && !(at.n && stereo_eyes_mirror_target(at.color[0])) &&" in draw
    assert "SW(HOS_STEREO_MIRROR, kill, bool," in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="clang++")
    a = ap.parse_args()
    source_checks()
    with tempfile.TemporaryDirectory() as t:
        src, exe = Path(t) / "mirror.cpp", Path(t) / "mirror.exe"
        src.write_text(CPP, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu"), "-I" + str(ROOT / "gpu/render"),
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
