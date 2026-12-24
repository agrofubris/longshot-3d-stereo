#!/usr/bin/env python3
"""The right eye's own place for a painted reflection looked up by the surface's direction in the view alone (stereo_math.h
stereo_matcap_turn, stereo_matcap_progs.h): the object stays where it was drawn, what the stages work out in the world stays, and the
reflection moves as one far away does. And the draw path's hooks: a block for each object, the depth's margin, no plan."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CPP = r'''
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>
#include "vk/stereo_math.h"
#include "vk/stereo_matcap_progs.h"
typedef double D3[3];
static void mul(const float* m, const double* p, double w, int rows, double* out) {   // (row major, 4 columns)
    for (int r = 0; r < rows; r++) out[r] = m[r * 4] * p[0] + m[r * 4 + 1] * p[1] + m[r * 4 + 2] * p[2] + m[r * 4 + 3] * w;
}
static void norm(double* v) { const double l = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); for (int i = 0; i < 3; i++) v[i] /= l; }
static double dot(const double* a, const double* b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
static unsigned char block[STEREO_BLOCK_BYTES];
static float* f(unsigned at) { return reinterpret_cast<float*>(block + at); }
static void camera(double yaw, double pitch, const D3 eye) {
    std::memset(block, 0, sizeof block);
    const double cy = std::cos(yaw), sy = std::sin(yaw), cp = std::cos(pitch), sp = std::sin(pitch);
    const double R[3][3] = {{cy, 0, -sy}, {sy * sp, cp, cy * sp}, {sy * cp, -sp, cy * cp}};
    float *v = f(0), *vi = f(0xb0), *p = f(0x70), *vp = f(0x30);
    for (int r = 0; r < 3; r++) {
        for (int c = 0; c < 3; c++) v[r * 4 + c] = (float)R[r][c], vi[c * 4 + r] = (float)R[r][c];
        v[r * 4 + 3] = (float)-(R[r][0] * eye[0] + R[r][1] * eye[1] + R[r][2] * eye[2]), vi[r * 4 + 3] = (float)eye[r];
    }
    p[0] = 1.2f, p[5] = 2.1333f, p[2] = 0.0004f, p[6] = -0.0003f, p[10] = -1.0f, p[11] = -0.2f, p[14] = -1.0f;
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) vp[r * 4 + c] = p[r * 4] * v[c] + p[r * 4 + 1] * v[4 + c] + p[r * 4 + 2] * v[8 + c] + (c == 3 ? p[r * 4 + 3] : 0);
    const float ortho[48] = {.02f, 0, 0, .1f, 0, .02f, .01f, .2f, 0, 0, .01f, .5f, 0, 0, 0, 1, 1, 0, .3f, 0, 0, 1, 0, 0, 0, 0, 1, .1f, 0, .2f, 1, 3,
                             1, 0, .3f, 0, 0, 1, 0, 0, 0, 0, 1, .1f, 0, .2f, 1, 3};
    std::memcpy(block + STEREO_CASCADES_AT, ortho, sizeof ortho);
    for (int i = 0; i < 24; i++) f(STEREO_MAPS_AT)[i] = .1f * (float)(i % 7) + .05f;
}
static void object(unsigned char* o, double x, double y, double z, float half) {
    std::memset(o, 0, 0x100);
    const float lo[3] = {-half, 0, -half}, hi[3] = {half, 2 * half, half}, at[3] = {(float)x, (float)y - half, (float)z};
    std::memcpy(o + 0xa0, lo, 12), std::memcpy(o + 0xb0, hi, 12), std::memcpy(o + 0xd0, at, 12);
}
int main() {
    const D3 eye = {-1.74, 104.0, 67.9};
    unsigned char obj[0x100], was[STEREO_BLOCK_BYTES];
    for (double yaw : {0.0, 0.7, -2.4})
        for (double side : {-0.9, 0.0, 1.1})
            for (double depth : {0.8, 2.0, 4.0, 30.0}) {
                camera(yaw, -0.11, eye);
                const float dx = -0.12f;
                // (the object in front of the left eye, aside)
                D3 pv = {side, -0.3, -depth}, w;
                for (int i = 0; i < 3; i++) w[i] = f(0xb0)[i * 4] * pv[0] + f(0xb0)[i * 4 + 1] * pv[1] + f(0xb0)[i * 4 + 2] * pv[2] + eye[i];
                object(obj, w[0], w[1], w[2], 0.3f);
                stereo_block_view(block, 0, dx), stereo_block_view_projection(block, 0x30, 0x70, dx), stereo_block_view_inverse(block, 0xb0, dx);
                std::memcpy(was, block, sizeof was);
                const float turn = stereo_matcap_turn(block, sizeof block, obj, dx, 1, 1);
                const double want = 0.5 * (std::atan2(-(side + dx), depth) - std::atan2(-side, depth));
                assert(std::fabs(turn - want) < 1e-5 && turn > 0);
                const float* V = f(0); const float* P = f(0x70); const float* I = f(0xb0);
                const float* V0 = reinterpret_cast<float*>(was); const float* P0 = reinterpret_cast<float*>(was + 0x70);
                for (int k = 0; k < 40; k++) {   // (points of the object: the same place on the screen and in depth)
                    D3 q = {w[0] + .3 * std::sin(k * 1.7), w[1] + .3 * std::cos(k * 2.3), w[2] + .3 * std::sin(k * .9 + 1)};
                    double a[4], b[4], c0[4], c1[4], back[3];
                    mul(V0, q, 1, 3, a), mul(V, q, 1, 3, b);
                    mul(P0, a, 1, 4, c0), mul(P, b, 1, 4, c1);
                    assert(std::fabs(c0[0] / c0[3] - c1[0] / c1[3]) < 2.5e-5 && std::fabs(c0[1] / c0[3] - c1[1] / c1[3]) < 2.5e-5);
                    assert(std::fabs(c0[2] / c0[3] - c1[2] / c1[3]) < 64 * 6e-8);   // (within the margin the draw is given)
                    mul(I, b, 1, 3, back);   // (back to the world)
                    for (int i = 0; i < 3; i++) assert(std::fabs(back[i] - q[i]) < 1e-4);
                    for (unsigned o : {STEREO_MAPS_AT, STEREO_MAPS_AT + 0x30u, STEREO_CASCADES_AT, STEREO_CASCADES_AT + 0x40u, STEREO_CASCADES_AT + 0x80u}) {
                        double m0[4], m1[4];
                        mul(reinterpret_cast<float*>(was + o), a, 1, 3, m0), mul(f(o), b, 1, 3, m1);
                        for (int i = 0; i < 3; i++) assert(std::fabs(m0[i] - m1[i]) < 2e-4 * (1 + std::fabs(m0[i])));
                    }
                }
                assert(!std::memcmp(block + 0x30, was + 0x30, 0x40));   // (VP; the previous frame's below)
                assert(!std::memcmp(block + 0xe0, was + 0xe0, STEREO_MAPS_AT - 0xe0));
                // the reflection: the picture's place for a surface facing us, against the ray the eye's own line makes. A facet
                // looks its colour up by n in the view; the picture holds, at n, what comes along the ray (0 0 1) makes there
                D3 el = {-side, 0, depth}, er = {-(side + dx), 0, depth};
                norm(el), norm(er);
                for (double lean : {-0.5, 0.0, 0.4}) {
                    const D3 n = {std::sin(lean), 0, std::cos(lean)};   // (in the view, as both eyes have it)
                    const double c = std::cos((double)turn), s = std::sin((double)turn);
                    const D3 m = {c * n[0] - s * n[2], 0, s * n[0] + c * n[2]};
                    // (the turned view gives the surface that direction)
                    D3 wn, vn;
                    for (int i = 0; i < 3; i++) wn[i] = I[i * 4] * m[0] + I[i * 4 + 1] * m[1] + I[i * 4 + 2] * m[2];
                    mul(V, wn, 0, 3, vn);
                    D3 w0;
                    const float* I0 = reinterpret_cast<float*>(was + 0xb0);
                    for (int i = 0; i < 3; i++) w0[i] = I0[i * 4] * n[0] + I0[i * 4 + 1] * n[1] + I0[i * 4 + 2] * n[2];
                    for (int i = 0; i < 3; i++) assert(std::fabs(wn[i] - w0[i]) < 1e-5 && std::fabs(vn[i] - m[i]) < 1e-5);
                    // the ray of the picture at m turned from the one at n as the mirror turns the eyes' lines
                    const D3 up = {0, 0, 1};
                    D3 r0, r1, t0, t1;
                    for (int i = 0; i < 3; i++) {
                        r0[i] = 2 * dot(n, up) * n[i] - up[i], r1[i] = 2 * dot(m, up) * m[i] - up[i];
                        t0[i] = 2 * dot(n, el) * n[i] - el[i], t1[i] = 2 * dot(n, er) * n[i] - er[i];
                    }
                    const double got = std::atan2(r1[0], r1[2]) - std::atan2(r0[0], r0[2]), real = std::atan2(t1[0], t1[2]) - std::atan2(t0[0], t0[2]);
                    assert(std::fabs(std::remainder(got - real, 6.283185307179586)) < 1e-5);
                }
                // (a pixel stage's copy: the projection is the game's)
                std::memcpy(block, was, sizeof was);
                assert(stereo_matcap_turn(block, sizeof block, obj, dx, 0, 1) == turn && !std::memcmp(block + 0x70, was + 0x70, 0x40));
                assert(std::memcmp(block, was, 0x30));
            }
    // nothing done: behind the camera, no separation, a block cut short, a box that is none
    camera(0, 0, eye);
    std::memcpy(was, block, sizeof was);
    object(obj, eye[0], eye[1], eye[2] + 3, 0.3f);
    assert(stereo_matcap_turn(block, sizeof block, obj, -.1f, 1, 1) == 0.0f);
    object(obj, eye[0], eye[1], eye[2] - 3, 0.3f);
    assert(stereo_matcap_turn(block, sizeof block, obj, 0.0f, 1, 1) == 0.0f && stereo_matcap_turn(block, 0xb0, obj, -.1f, 1, 1) == 0.0f);
    object(obj, eye[0], eye[1], eye[2] - 3, -0.3f);
    assert(stereo_matcap_turn(block, sizeof block, obj, -.1f, 1, 1) == 0.0f && !std::memcmp(block, was, sizeof was));
    // one blended with the surface's own place, lerp(uv, picture's place, w): it goes as far as a whole one does; and the limits
    assert(stereo_matcap_gain(1.0f) == 1.0f && stereo_matcap_gain(0.0f) == 1.0f && stereo_matcap_gain(-1.0f) == 1.0f && stereo_matcap_gain(3.0f) == 1.0f &&
           stereo_matcap_gain(NAN) == 1.0f && stereo_matcap_gain(0.01f) == 4.0f && std::fabs(stereo_matcap_gain(0.3f) - 1 / .3f) < 1e-5f);
    for (float w : {0.3f, 0.5f, 0.8f}) {
        camera(0.4, 0, eye), std::memcpy(was, block, sizeof was);
        D3 at;
        for (int i = 0; i < 3; i++) at[i] = eye[i] - 3 * f(0xb0)[i * 4 + 2];
        object(obj, at[0], at[1], at[2], 0.3f);
        const float whole = stereo_matcap_turn(block, sizeof block, obj, -.06f, 1, 1);
        std::memcpy(block, was, sizeof was);
        const float more = stereo_matcap_turn(block, sizeof block, obj, -.06f, 1, stereo_matcap_gain(w));
        assert(whole > .009f && std::fabs(more * w - whole) < 1e-5f);
        for (double lean : {-0.4, 0.0, 0.3}) {   // (the lookup's own move, the surface's part of it standing)
            const double a = w * .5 * (std::sin(lean - more) - std::sin(lean)), b = .5 * (std::sin(lean - whole) - std::sin(lean));
            assert(std::fabs(a - b) < .03 * std::fabs(b));
        }
    }
    object(obj, eye[0], eye[1], eye[2] - .5, 0.1f), camera(0, 0, eye);
    assert(std::fabs(std::fabs(stereo_matcap_turn(block, sizeof block, obj, -.12f, 1, 4)) - .35f) < 1e-6f);
    // the margin: the same corners through both cameras, in floats as the GPU has them; off by more than a steady 64 near and far out
    // in the world, never by more than the margin; and the margin is never much in the world itself
    float worst = 0;
    unsigned seed = 1;
    auto rnd = [&] { return (float)((seed = seed * 1103515245u + 12345u) >> 16 & 0x7fff) / 32767.0f - .5f; };
    for (float out : {0.0f, 100.0f, 490.0f})
        for (float d : {0.35f, 0.5f, 0.8f, 2.0f, 8.0f, 30.0f})
            for (int c = 0; c < 40; c++) {
                const D3 e = {-out * .2 + rnd(), 1.5 + rnd(), out + rnd()};
                camera(rnd() * 6, rnd() * .6, e);
                const float size = .4f * d;
                D3 at;
                for (int i = 0; i < 3; i++) at[i] = e[i] - d * f(0xb0)[i * 4 + 2];
                object(obj, at[0], at[1], at[2], .5f * size);
                float v[12], p[16], v2[12], p2[16];
                std::memcpy(v, f(0), sizeof v), std::memcpy(p, f(0x70), sizeof p);
                assert(stereo_matcap_turn(block, sizeof block, obj, -.06f, 1, 1) != 0.0f);
                std::memcpy(v2, f(0), sizeof v2), std::memcpy(p2, f(0x70), sizeof p2);
                const float margin = stereo_matcap_margin(block, sizeof block, obj);
                auto depth = [](const float* m, const float* q, const float* w) {
                    float s[3];
                    for (int i = 0; i < 3; i++) s[i] = m[i * 4] * w[0] + m[i * 4 + 1] * w[1] + m[i * 4 + 2] * w[2] + m[i * 4 + 3];
                    return (q[8] * s[0] + q[9] * s[1] + q[10] * s[2] + q[11]) / (q[12] * s[0] + q[13] * s[1] + q[14] * s[2] + q[15]);
                };
                for (int i = 0; i < 200; i++) {
                    const float w[3] = {(float)at[0] + size * rnd(), (float)at[1] + size * rnd(), (float)at[2] + size * rnd()};
                    const float off = std::fabs(depth(v, p, w) - depth(v2, p2, w)) * 16777216.0f;
                    assert(off <= margin);
                    worst = std::fmax(worst, off);
                }
                const double mm = margin / 16777216.0 * d * d / .2 * 1000;
                assert(margin >= STEREO_MATCAP_MARGIN && (margin == STEREO_MATCAP_MARGIN || mm < 1.0));
            }
    assert(worst > 4 * STEREO_MATCAP_MARGIN);
    object(obj, NAN, 0, 0, 1);
    assert(stereo_matcap_margin(block, sizeof block, obj) == STEREO_MATCAP_MARGIN && stereo_matcap_margin(block, 0x70, obj) == STEREO_MATCAP_MARGIN);
    // the list: sorted, and what it is asked
    for (size_t i = 1; i < std::size(mkwvk::kStereoMatcapProgs); i++) assert(mkwvk::kStereoMatcapProgs[i - 1] < mkwvk::kStereoMatcapProgs[i]);
    assert(mkwvk::stereo_matcap_prog(0xa835aefc89e86225ull) && mkwvk::stereo_matcap_prog(0x370adba607846832ull) &&
           mkwvk::stereo_matcap_prog(0x8832d35d4c4b6df5ull) &&
           mkwvk::stereo_matcap_prog(0x088727da6943a381ull) && mkwvk::stereo_matcap_prog(0xb5ae7fed6458022full) &&   // (an eye's glint; a wet shell)
           mkwvk::stereo_matcap_prog(0xb078c5b4011d90d2ull) && !mkwvk::stereo_matcap_prog(0x00b60a58dffdadd0ull) &&   // (a wet tentacle; not an iris through its cornea)
           !mkwvk::stereo_matcap_prog(0x3526ebcaded6f42full) && !mkwvk::stereo_matcap_prog(0));
    for (size_t i = 0; i < std::size(mkwvk::kStereoMatcapBlends); i++) {
        const auto& b = mkwvk::kStereoMatcapBlends[i];
        assert(mkwvk::stereo_matcap_prog(b.prog) && mkwvk::stereo_matcap_blend(b.prog) == (int)b.at && b.at < 128 && (!i || mkwvk::kStereoMatcapBlends[i - 1].prog < b.prog));
    }
    assert(mkwvk::stereo_matcap_blend(0x088727da6943a381ull) == 74 && mkwvk::stereo_matcap_blend(0xb5ae7fed6458022full) == -1 && mkwvk::stereo_matcap_blend(0xa835aefc89e86225ull) == -1 &&
           mkwvk::stereo_matcap_blend(0) == -1 && mkwvk::stereo_matcap_blend(~0ull) == -1);
    std::puts("matcap turn: fine");
}
'''


def source_checks():
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    # a block of its own for each draw: never the shared copies, the descriptors made again, the turn after the eye's own patch
    assert "const bool prog_custom_fx = matcap || (" in draw
    assert re.search(r"const bool same_desc = !no_reuse && !early_rebind && !matcap &&", draw)
    assert re.search(r"const bool ubo_delta = !same_desc && desc_delta_on\(\) && !no_reuse && !matcap &&", draw)
    a = draw.index("stereo_eyes_camera(p, nc, u.size, stereo_desc_prog, stereo_slot);\n                    if (!cull_block")
    b = draw.index("if (matcap && patched) stereo_eyes_matcap_turn(p, nc, matcap_obj, st.nvn_stage == 0, matcap_gain);")
    assert a < b < draw.index("if (stage) std::memcpy(mapped, p, nc), cull_stage_stats")
    # the blend's number is the fragment stage's material's, for both stages of the draw alike
    assert "const uint64_t mat = s.ubo[1][2].addr, off = (uint64_t)at * 4;" in draw and "matcap_gain = stereo_eyes_matcap_gain(w);" in draw
    assert draw.index("matcap_gain = stereo_eyes_matcap_gain(w);") < b
    # the depth's margin for those draws alone, never kept for the next draw
    assert "if (matcap && d.dt && (d.dop == VK_COMPARE_OP_EQUAL || d.dop == VK_COMPARE_OP_LESS_OR_EQUAL)) {" in draw
    assert "d.bias[0] = -stereo_eyes_matcap_margin()" in draw
    assert "matcap_margin = stereo_matcap_margin(block, " in eyes
    assert "if (hud_xf.active || matcap) cb.dyn_fast.on = false;" in draw
    assert "if (hud_candidate || menu_copy || matcap || !dynamic_state_gen_hit(" in draw
    # the left eye's plan leaves them to the right eye's own run
    assert "!hud_candidate && !stereo_eyes_matcap(p.key) &&" in draw
    assert draw.count("stereo_eye_right && stereo_eyes_matcap(p.key)") == 1 and "stereo_eye_right && at.depth && stereo_eyes_matcap(p.key)" in draw
    assert 'getenv("HOS_STEREO_MATCAP");\n        return !(e && *e && atoi(e) == 0);' in eyes
    assert "SW(HOS_STEREO_MATCAP, kill, bool," in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="clang++")
    a = ap.parse_args()
    source_checks()
    with tempfile.TemporaryDirectory() as t:
        src, exe = Path(t) / "matcap.cpp", Path(t) / "matcap.exe"
        src.write_text(CPP, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu"), "-I" + str(ROOT / "gpu/render"),
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
