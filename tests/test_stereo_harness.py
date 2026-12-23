"""(stereo) The stereo test harness: the camera jitter's sites (its loads of row 0 of a view's projection) and the Rust
after each (game-core's engine.rs stereo_eye_rows) (lanes 2 and 3 of that register get the eye's terms, nothing else moves, the game's memory is left alone),
and gpu/vk/stereo_math.h's eye: zero parallax at the convergence distance, the eye's half separation at infinity, the left
eye's picture showing nearer things further right, nothing for a shadow map's or the HUD's projection. Built with gcc and
run. No game or GPU needed.

python -I -B tests/test_stereo_harness.py [--cc gcc]
"""
import argparse
import re
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}", "--cxx", "{cxx}"]

CC = "gcc"
CXX = "g++"
RUSTC = "rustc"


def build_and_run(src, name, cxx=False):
    with tempfile.TemporaryDirectory(prefix="stereo-harness-") as tmp:
        c = os.path.join(tmp, name + (".cpp" if cxx else ".c"))
        exe = os.path.join(tmp, name)
        Path(c).write_text(src)
        cmd = [CXX, "-std=c++17"] if cxx else [CC, "-std=c11"]
        subprocess.run(cmd + ["-Wall", "-Wextra", "-Werror", "-Wno-unused-function", c, "-o", exe], check=True)
        return subprocess.run([exe], capture_output=True, text=True)


def rust_fn(source, head):
    """A Rust function's text, from its head to its closing brace at the line's start"""
    start = source.index(head)
    return source[start:source.index("\n}\n", start) + 3]


class SiteTests(unittest.TestCase):
    """(Longshot 4.0) the harness rides the camera jitter's sites (jitter.viewRows, jitter.viewRowX: row 0 of a view's
    projection in a register) in game-core's engine.rs, not a lifter patch: stereo_eye_rows after the mods' lens and before
    the jitter, through host_sys::features::stereo_shift over host/rx_backend.c hos_stereo_shift"""

    def test_wired_at_the_jitter_sites(self):
        engine = (ROOT / "game/crates/game-core/src/engine.rs").read_text(encoding="utf-8")
        rows = rust_fn(engine, "fn jitter_rows(")
        self.assertLess(rows.index("lens_rows(g, rows, projection);"), rows.index("stereo_eye_rows(g, rows.0, projection);"))
        self.assertLess(rows.index("stereo_eye_rows(g, rows.0, projection);"), rows.index("host_sys::features::jitter_clip(projection)"))
        eye = rust_fn(engine, "fn stereo_eye_rows(")
        self.assertNotIn("mem::write", eye)   # (the game's memory is left alone)
        features = (ROOT / "game/crates/host-sys/src/features.rs").read_text(encoding="utf-8")
        self.assertIn("crate::ffi::hos_stereo_shift(projection, out.as_mut_ptr())", features)
        self.assertIn("pub fn hos_stereo_shift(projection: u64, out: *mut f32) -> c_int;",
                      (ROOT / "game/crates/host-sys/src/ffi.rs").read_text(encoding="utf-8"))
        self.assertIn("int hos_stereo_shift(uint64_t projection, float out[2]) {",
                      (ROOT / "host/rx_backend.c").read_text(encoding="utf-8"))

    def test_lanes_2_and_3_get_the_eye(self):
        """stereo_eye_rows, cut from engine.rs and built with rustc: the row-0 register's lanes 2 and 3 move by the eye's two
        terms, every other register and lane stays, and with the harness off (stereo_shift None) nothing moves"""
        engine = (ROOT / "game/crates/game-core/src/engine.rs").read_text(encoding="utf-8")
        src = """#![allow(dead_code)]
use std::cell::Cell;
use std::marker::PhantomData;
thread_local! { static ON: Cell<bool> = Cell::new(false); static ASKED: Cell<u64> = Cell::new(0); }
mod host_sys { pub mod features {
    pub fn stereo_shift(p: u64) -> Option<[f32; 2]> {
        super::super::ASKED.with(|a| a.set(p));
        if super::super::ON.with(|o| o.get()) { Some([-0.25, 8.0]) } else { None }
    }
} }
struct GuestCtx<'a> { v: [[u64; 2]; 32], _p: PhantomData<&'a ()> }
impl GuestCtx<'_> {
    fn vreg(&self, n: usize) -> [u64; 2] { self.v[n] }
    fn set_vreg(&mut self, n: usize, v: [u64; 2]) { self.v[n] = v; }
}
""" + rust_fn(engine, "fn stereo_eye_rows(") + """
fn lanes(r: usize) -> [u64; 2] {
    let l = [r as f32 + 0.5, r as f32 + 1.5, 1.0f32, 2.0f32].map(f32::to_bits);
    [u64::from(l[0]) | (u64::from(l[1]) << 32), u64::from(l[2]) | (u64::from(l[3]) << 32)]
}
fn main() {
    for (on, reg) in [(true, 19usize), (false, 19), (true, 26)] {
        ON.with(|o| o.set(on));
        let mut g = GuestCtx { v: [[0; 2]; 32], _p: PhantomData };
        for r in 0..32 { g.v[r] = lanes(r); }
        let before = g.v;
        stereo_eye_rows(&mut g, Some(reg), 0x1c1a8);
        assert_eq!(ASKED.with(|a| a.get()), 0x1c1a8);
        for r in 0..32 {
            let [lo, hi] = g.v[r];
            let now = [lo as u32, (lo >> 32) as u32, hi as u32, (hi >> 32) as u32].map(f32::from_bits);
            let moved = on && r == reg;
            assert_eq!(lo, before[r][0], "v{r}: lanes 0 and 1 moved");
            assert_eq!(now[2], if moved { 0.75 } else { 1.0 }, "v{r} lane 2");
            assert_eq!(now[3], if moved { 10.0 } else { 2.0 }, "v{r} lane 3");
        }
    }
    let mut g = GuestCtx { v: [[0; 2]; 32], _p: PhantomData };
    ON.with(|o| o.set(true));
    stereo_eye_rows(&mut g, None, 0x1c1a8);   // (a site with no row 0: nothing asked, nothing moved)
    assert!(g.v.iter().all(|v| *v == [0, 0]));
    println!("PASS");
}
"""
        with tempfile.TemporaryDirectory(prefix="stereo-harness-rows-") as tmp:
            rs, exe = os.path.join(tmp, "rows.rs"), os.path.join(tmp, "rows.exe")
            Path(rs).write_text(src, encoding="utf-8")
            subprocess.run([RUSTC, "--edition", "2021", rs, "-o", exe], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class MathTests(unittest.TestCase):
    def test_the_eye(self):
        """stereo_shift on a 16:9 perspective projection (fov 60 degrees, near 1, far 1000): applied to the matrix, a point
        at the convergence distance keeps its place in both eyes, one far away moves by the eye's k, a nearer one the other
        way (the left eye's picture shows it further right); a shadow map's (orthographic) and a wrong ratio's get nothing"""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
static int near_eq(float a, float b) { return fabsf(a - b) < 1e-4f; }
int main(void) {
    const float n = 1.0f, f = 1000.0f, t = 1.0f / tanf(0.5235988f), a = 16.0f / 9.0f;
    const float base[16] = {t / a, 0, 0, 0,   0, t, 0, 0,   0, 0, -(f + n) / (f - n), -2 * f * n / (f - n),   0, 0, -1, 0};
    const float k = 0.015f, conv = 50.0f;
    float eye_x[2][3];   /* (left, right) x (at conv, far, near) */
    for (int i = 0; i < 2; i++) {
        float p[16], s[2];
        memcpy(p, base, sizeof p);
        const int eye = i ? 1 : -1;
        if (!stereo_shift(p, 0.0f, eye, k, conv, s)) { puts("no shift for the picture's projection"); return 1; }
        p[2] += s[0], p[3] += s[1];
        eye_x[i][0] = stereo_ndc_x(p, 3.0f, -conv);
        eye_x[i][1] = stereo_ndc_x(p, 3.0f, -1.0e7f);
        eye_x[i][2] = stereo_ndc_x(p, 3.0f, -10.0f);
        const float mono[3] = {stereo_ndc_x(base, 3.0f, -conv), stereo_ndc_x(base, 3.0f, -1.0e7f), stereo_ndc_x(base, 3.0f, -10.0f)};
        if (!near_eq(eye_x[i][0], mono[0])) { printf("eye %%d: at conv %%g, not %%g\n", eye, eye_x[i][0], mono[0]); return 1; }
        if (!near_eq(eye_x[i][1] - mono[1], eye * k)) { printf("eye %%d: at infinity moved %%g\n", eye, eye_x[i][1] - mono[1]); return 1; }
        if (!near_eq(eye_x[i][2] - mono[2], eye * k * (1.0f - conv / 10.0f))) { printf("eye %%d: near moved %%g\n", eye, eye_x[i][2] - mono[2]); return 1; }
    }
    if (!(eye_x[0][2] > eye_x[1][2])) { puts("the left eye does not show a near point further right"); return 1; }
    if (!(eye_x[0][1] < eye_x[1][1])) { puts("the left eye does not show a far point further left"); return 1; }
    float s[2], ortho[16] = {0.01f, 0, 0, 0,   0, 0.01f, 0, 0,   0, 0, -0.001f, 0,   0, 0, 0, 1};
    if (stereo_shift(ortho, 0.0f, -1, k, conv, s)) { puts("a shadow map's projection got the eye"); return 1; }
    float square[16];
    memcpy(square, base, sizeof square);
    square[0] = t;   /* (1:1: not the picture's ratio) */
    if (stereo_shift(square, 0.0f, 1, k, conv, s)) { puts("a 1:1 projection got the eye"); return 1; }
    if (!stereo_shift(square, 1.0f, 1, k, conv, s)) { puts("a projection of the window's ratio did not get the eye"); return 1; }
    if (stereo_shift(base, 0.0f, 0, k, conv, s) || stereo_shift(base, 0.0f, 1, 0.0f, conv, s) || stereo_shift(base, 0.0f, 1, k, 0.0f, s)) {
        puts("an eye with no eye, separation or convergence"); return 1;
    }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "math")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_right_eye_block(self):
        """stereo_block_patch (milestone 4c) on a made-up view block of the game's layout (V 0x00, VP 0x30, P 0x70, V^-1
        0xb0, the previous frame's V, VP, P, V^-1 at 0x150, 0x180, 0x1c0, 0x200, the culling copy's V, V^-1, P at 0xa10,
        0xa40, 0xa70, P^-1 at 0xab0): the right eye's camera is moved in the view, P and what is derived from it stay the
        game's; V, VP and V^-1 stay one camera (VP = P V, V^-1 V = I), its position moved along its right axis; with the
        packing's move (stereo_pair_shift) a point at infinity is 2k from the game's own camera and one at the convergence
        not moved, and every point lands where the first version's turned projection (stereo_block_patch_projection) put
        it; a block cut short is patched where it reaches; a shadow map's projection is left alone"""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
static void put(unsigned char *b, unsigned off, const float *v, int n) { memcpy(b + off, v, (size_t)n * 4); }
static void get(const unsigned char *b, unsigned off, float *v, int n) { memcpy(v, b + off, (size_t)n * 4); }
static void pv(const float *p, const float *v3, float *out) {   /* P (4x4) times V (3x4, w row 0 0 0 1) */
    float v[16]; memcpy(v, v3, 48); v[12] = v[13] = v[14] = 0; v[15] = 1;
    for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) { float s = 0; for (int k = 0; k < 4; k++) s += p[r * 4 + k] * v[k * 4 + c]; out[r * 4 + c] = s; }
}
static void inv(const float *v, float *o) {   /* a rigid 3x4's inverse: R^T, -R^T t */
    for (int r = 0; r < 3; r++) { for (int c = 0; c < 3; c++) o[r * 4 + c] = v[c * 4 + r]; o[r * 4 + 3] = 0; }
    for (int r = 0; r < 3; r++) for (int c = 0; c < 3; c++) o[r * 4 + 3] -= o[r * 4 + c] * v[c * 4 + 3];
}
static float ident_err(const float *v, const float *vi) {   /* |V^-1 V - I| over the 3x4 */
    float w = 0;
    for (int r = 0; r < 3; r++) for (int c = 0; c < 4; c++) {
        float s = c == 3 ? vi[r * 4 + 3] : 0.0f;
        for (int k = 0; k < 3; k++) s += vi[r * 4 + k] * v[k * 4 + c];
        w = fmaxf(w, fabsf(s - (r == c ? 1.0f : 0.0f)));
    }
    return w;
}
static float worst(const float *a, const float *b, int n) { float w = 0; for (int i = 0; i < n; i++) w = fmaxf(w, fabsf(a[i] - b[i])); return w; }
static float ndc_x(const float *vp, const float *x) {   /* a world point's normalised device x under VP */
    return (vp[0] * x[0] + vp[1] * x[1] + vp[2] * x[2] + vp[3]) / (vp[12] * x[0] + vp[13] * x[1] + vp[14] * x[2] + vp[15]);
}
int main(void) {
    const float n = 0.1f, t = 1.0f / tanf(0.3926991f), a = 16.0f / 9.0f, k = 0.015f, conv = 5.0f;
    const float P[16] = {t / a, 0, 0, 0,   0, t, 0, 0,   0, 0, -1, -2 * n,   0, 0, -1, 0};   /* (infinite far, as the game's) */
    const float Pi[16] = {a / t, 0, 0, 0,   0, 1 / t, 0, 0,   0, 0, 0, -1,   0, 0, -1 / (2 * n), 1 / (2 * n)};
    const float c = 0.8660254f, s = 0.5f;
    const float V[12] = {c, 0, -s, 3,   0, 1, 0, -1,   s, 0, c, 7};   /* (turned 30 degrees, moved) */
    const float Vp[12] = {c, 0, -s, 2.9f,   0, 1, 0, -1,   s, 0, c, 7.1f};
    static unsigned char b[STEREO_BLOCK_BYTES], keep[STEREO_BLOCK_BYTES], tp[STEREO_BLOCK_BYTES];
    float VP[16], VPp[16], Vi[12], Vpi[12];
    pv(P, V, VP), pv(P, Vp, VPp), inv(V, Vi), inv(Vp, Vpi);
    put(b, 0x00, V, 12), put(b, 0x30, VP, 16), put(b, 0x70, P, 16), put(b, 0xb0, Vi, 12);
    put(b, 0x150, Vp, 12), put(b, 0x180, VPp, 16), put(b, 0x1c0, P, 16), put(b, 0x200, Vpi, 12);
    put(b, 0xa10, V, 12), put(b, 0xa40, Vi, 12), put(b, 0xa70, P, 16), put(b, 0xab0, Pi, 16);
    memcpy(keep, b, sizeof b);
    if (!stereo_block_patch(b, STEREO_BLOCK_BYTES, 0.0f, k, conv)) { puts("the picture's camera block not patched"); return 1; }
    /* (P, its copies and what is derived from it: the game's) */
    if (memcmp(b + 0x70, keep + 0x70, 0x40) || memcmp(b + 0x1c0, keep + 0x1c0, 0x40) || memcmp(b + 0xa70, keep + 0xa70, 0x80) ||
        memcmp(b + 0xe0, keep + 0xe0, 0x70)) { puts("P, P^-1 or the scalars changed"); return 1; }
    /* (each V moved along its own x by the same dx, the rest of it the game's; V^-1 its inverse; VP = P V) */
    const unsigned vs[3] = {0x00, 0x150, 0xa10}, vis[3] = {0xb0, 0x200, 0xa40};
    float v2[12], vi2[12], o[12], dx = 0;
    for (int i = 0; i < 3; i++) {
        get(b, vs[i], v2, 12), get(keep, vs[i], o, 12), get(b, vis[i], vi2, 12);
        const float d = v2[3] - o[3];
        if (i == 0) dx = d;
        v2[3] = o[3];
        if (worst(v2, o, 12) != 0.0f || fabsf(d - dx) > 1e-6f) { printf("V at 0x%%x not moved along x alone\n", vs[i]); return 1; }
        v2[3] = o[3] + d;
        if (ident_err(v2, vi2) > 1e-5f) { printf("V^-1 at 0x%%x is not V's inverse\n", vis[i]); return 1; }
    }
    /* (the right eye to the game's camera's right: 2k conv / P00 metres, the harness pair's) */
    if (fabsf(dx - (-2 * k * conv / P[0])) > 1e-6f) { printf("dx %%g\n", dx); return 1; }
    float vp2[16], want[16];
    get(b, 0x00, v2, 12), get(b, 0x30, vp2, 16), pv(P, v2, want);
    if (worst(vp2, want, 16) > 1e-5f) { puts("VP is not P V after the patch"); return 1; }
    float vpp2[16];
    get(b, 0x150, v2, 12), get(b, 0x180, vpp2, 16), pv(P, v2, want);
    if (worst(vpp2, want, 16) > 1e-5f) { puts("the previous VP is not its P V"); return 1; }
    /* (with the packing's move: the harness pair's disparity, and the first version's picture) */
    memcpy(tp, keep, sizeof tp);
    if (!stereo_block_patch_projection(tp, STEREO_BLOCK_BYTES, 0.0f, k, conv)) { puts("the projection patch refused"); return 1; }
    float vpt[16];
    get(tp, 0x30, vpt, 16);
    const float move = stereo_pair_shift(k);
    if (fabsf(move - 2 * k) > 1e-7f || stereo_pair_shift(0.0f) != 0.0f) { puts("the packing's move"); return 1; }
    for (int i = 0; i < 40; i++) {
        const float x[2] = {(float)(i %% 7) - 3.0f, (float)(i %% 3) - 1.0f};
        const float dist = 0.5f + 0.9f * (float)i;   /* (along the view's forward axis, -z) */
        float w[3];
        for (int r = 0; r < 3; r++) w[r] = Vi[r * 4 + 3] + Vi[r * 4 + 0] * x[0] + Vi[r * 4 + 1] * x[1] - Vi[r * 4 + 2] * dist;
        const float right = ndc_x(vp2, w) + move, first = ndc_x(vpt, w);
        if (fabsf(right - first) > 2e-4f) { printf("a point %%g m away: %%g against the first version's %%g\n", dist, right, first); return 1; }
    }
    {
        float w[3], wc[3];
        for (int r = 0; r < 3; r++) w[r] = Vi[r * 4 + 3] - Vi[r * 4 + 2] * 1.0e6f, wc[r] = Vi[r * 4 + 3] - Vi[r * 4 + 2] * conv;
        const float far_d = ndc_x(vp2, w) + move - ndc_x(VP, w), conv_d = ndc_x(vp2, wc) + move - ndc_x(VP, wc);
        if (fabsf(far_d - 2 * k) > 1e-4f || fabsf(conv_d) > 1e-4f) { printf("disparity %%g at infinity, %%g at conv\n", far_d, conv_d); return 1; }
    }
    /* (a program that reads only the block's start: V and VP moved, nothing past what it reads) */
    memcpy(b, keep, sizeof b);
    if (!stereo_block_patch(b, 0xb0, 0.0f, k, conv)) { puts("a block cut at P not patched"); return 1; }
    if (!memcmp(b, keep, 0x70) || memcmp(b + 0x70, keep + 0x70, sizeof b - 0x70)) { puts("a block cut at P: V and VP alone"); return 1; }
    memcpy(b, keep, sizeof b);
    if (stereo_block_patch(b, 0xa0, 0.0f, k, conv) || memcmp(b, keep, sizeof b)) { puts("a block without its P was patched"); return 1; }
    /* (a shadow map's block: orthographic, left alone by both) */
    const float O[16] = {0.01f, 0, 0, 0,   0, 0.01f, 0, 0,   0, 0, -0.001f, 0,   0, 0, 0, 1};
    put(b, 0x70, O, 16);
    memcpy(keep, b, sizeof b);
    if (stereo_block_patch(b, STEREO_BLOCK_BYTES, 0.0f, k, conv) || memcmp(b, keep, sizeof b)) { puts("a shadow map's block was patched"); return 1; }
    if (stereo_block_patch_projection(b, STEREO_BLOCK_BYTES, 0.0f, k, conv) || memcmp(b, keep, sizeof b)) { puts("a shadow map's block was turned"); return 1; }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "block")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_first_versions_block(self):
        """stereo_block_patch_projection (HOS_STEREO_CAMERA=projection, kept to compare): P, the culling copy's and the
        previous one get the harness pair's terms (2k), VP and the previous VP stay P V, V stays the game's"""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
static void put(unsigned char *b, unsigned off, const float *v, int n) { memcpy(b + off, v, (size_t)n * 4); }
static void get(const unsigned char *b, unsigned off, float *v, int n) { memcpy(v, b + off, (size_t)n * 4); }
static void pv(const float *p, const float *v3, float *out) {
    float v[16]; memcpy(v, v3, 48); v[12] = v[13] = v[14] = 0; v[15] = 1;
    for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) { float s = 0; for (int k = 0; k < 4; k++) s += p[r * 4 + k] * v[k * 4 + c]; out[r * 4 + c] = s; }
}
static float worst(const float *a, const float *b, int n) { float w = 0; for (int i = 0; i < n; i++) w = fmaxf(w, fabsf(a[i] - b[i])); return w; }
int main(void) {
    const float n = 0.1f, t = 1.0f / tanf(0.3926991f), a = 16.0f / 9.0f, k = 0.015f, conv = 5.0f;
    const float P[16] = {t / a, 0, 0, 0,   0, t, 0, 0,   0, 0, -1, -2 * n,   0, 0, -1, 0};
    const float V[12] = {0.8660254f, 0, -0.5f, 3,   0, 1, 0, -1,   0.5f, 0, 0.8660254f, 7};
    static unsigned char b[STEREO_BLOCK_BYTES], keep[STEREO_BLOCK_BYTES];
    float VP[16];
    pv(P, V, VP);
    put(b, 0x00, V, 12), put(b, 0x30, VP, 16), put(b, 0x70, P, 16), put(b, 0x150, V, 12), put(b, 0x180, VP, 16);
    put(b, 0x1c0, P, 16), put(b, 0xa70, P, 16);
    memcpy(keep, b, sizeof b);
    if (!stereo_block_patch_projection(b, STEREO_BLOCK_BYTES, 0.0f, k, conv)) { puts("not patched"); return 1; }
    float p2[16], vp2[16], want[16], cp[16];
    get(b, 0x70, p2, 16);
    if (fabsf(p2[2] - (-2 * k)) > 1e-6f || fabsf(p2[3] - (-2 * k * conv)) > 1e-6f) { printf("P row 0: %%g %%g\n", p2[2], p2[3]); return 1; }
    get(b, 0x30, vp2, 16), pv(p2, V, want);
    if (worst(vp2, want, 16) > 1e-5f) { puts("VP is not P V"); return 1; }
    get(b, 0xa70, cp, 16);
    if (worst(cp, p2, 16) != 0.0f) { puts("the culling copy's P"); return 1; }
    if (memcmp(b, keep, 0x30) || memcmp(b + 0x150, keep + 0x150, 0x30)) { puts("V changed"); return 1; }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "first")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_effects_view_block(self):
        """stereo_fx_block_patch on a made-up effects' view block (column major: eye 0x000, direction 0x010, V 0x040, P 0x080,
        VP 0x0c0, V^-1 0x100, P^-1 0x140, VP^-1 0x180, billboard 0x1c0): the same right-eye camera as stereo_block_patch's
        (its V equal to that block's patched V), VP = P V, V^-1 V = I, VP^-1 VP = I and the eye at V^-1's position after it;
        P, P^-1, the direction and the billboard untouched; a block of another layout or a shadow map's left alone"""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
static void cm_put(unsigned char *b, unsigned off, const float *rm) {   /* a row-major 4x4 stored column major */
    for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) memcpy(b + off + (c * 4 + r) * 4, &rm[r * 4 + c], 4);
}
static void cm_get(const unsigned char *b, unsigned off, float *rm) {
    for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) memcpy(&rm[r * 4 + c], b + off + (c * 4 + r) * 4, 4);
}
static void mul(const float *a, const float *b, float *o) {
    for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) { float s = 0; for (int k = 0; k < 4; k++) s += a[r * 4 + k] * b[k * 4 + c]; o[r * 4 + c] = s; }
}
static float ident_err(const float *m) {
    float w = 0;
    for (int i = 0; i < 16; i++) w = fmaxf(w, fabsf(m[i] - (i %% 5 == 0 ? 1.0f : 0.0f)));
    return w;
}
static float worst(const float *a, const float *b, int n) { float w = 0; for (int i = 0; i < n; i++) w = fmaxf(w, fabsf(a[i] - b[i])); return w; }
int main(void) {
    const float n = 0.1f, t = 1.0f / tanf(0.3926991f), a = 16.0f / 9.0f, k = 0.015f, conv = 5.0f;
    const float P[16] = {t / a, 0, 0, 0,   0, t, 0, 0,   0, 0, -1, -2 * n,   0, 0, -1, 0};
    const float Pi[16] = {a / t, 0, 0, 0,   0, 1 / t, 0, 0,   0, 0, 0, -1,   0, 0, -1 / (2 * n), 1 / (2 * n)};
    const float c = 0.8660254f, s = 0.5f;
    const float V[16] = {c, 0, -s, 3,   0, 1, 0, -1,   s, 0, c, 7,   0, 0, 0, 1};
    float Vi[16] = {c, 0, s, 0,   0, 1, 0, 0,   -s, 0, c, 0,   0, 0, 0, 1};
    for (int r = 0; r < 3; r++) { float x = 0; for (int i = 0; i < 3; i++) x -= Vi[r * 4 + i] * V[i * 4 + 3]; Vi[r * 4 + 3] = x; }
    float VP[16], VPi[16], chk[16];
    mul(P, V, VP), mul(Vi, Pi, VPi);
    mul(P, Pi, chk);
    if (ident_err(chk) > 1e-5f) { puts("the test's P^-1"); return 1; }
    static unsigned char b[STEREO_FX_BLOCK_BYTES], keep[STEREO_FX_BLOCK_BYTES], cam[STEREO_BLOCK_BYTES];
    const float eye[4] = {Vi[3], Vi[7], Vi[11], 0}, dir[4] = {-Vi[2], -Vi[6], -Vi[10], 0};
    memcpy(b + 0x000, eye, 16), memcpy(b + 0x010, dir, 16);
    float bb[16]; memcpy(bb, Vi, sizeof bb); bb[3] = bb[7] = bb[11] = 0;
    cm_put(b, 0x40, V), cm_put(b, 0x80, P), cm_put(b, 0xc0, VP), cm_put(b, 0x100, Vi), cm_put(b, 0x140, Pi), cm_put(b, 0x180, VPi);
    cm_put(b, 0x1c0, bb);
    memcpy(keep, b, sizeof b);
    if (!stereo_fx_block_patch(b, STEREO_FX_BLOCK_BYTES, 0.0f, k, conv)) { puts("the effects' view not patched"); return 1; }
    float v2[16], vp2[16], vi2[16], vpi2[16], p2[16];
    cm_get(b, 0x40, v2), cm_get(b, 0xc0, vp2), cm_get(b, 0x100, vi2), cm_get(b, 0x180, vpi2), cm_get(b, 0x80, p2);
    /* (the same camera as the main block's patch: its V, row major 3x4 at 0) */
    memcpy(cam, V, 48), memcpy(cam + 0x30, VP, 64), memcpy(cam + 0x70, P, 64);
    if (!stereo_block_patch(cam, 0xb0, 0.0f, k, conv)) { puts("the camera block not patched"); return 1; }
    float cv[12]; memcpy(cv, cam, 48);
    if (worst(v2, cv, 12) > 1e-6f) { puts("V is not the camera block's right-eye V"); return 1; }
    mul(p2, v2, chk);
    if (worst(chk, vp2, 16) > 1e-5f) { puts("VP is not P V"); return 1; }
    mul(vi2, v2, chk);
    if (ident_err(chk) > 1e-5f) { puts("V^-1 is not V's inverse"); return 1; }
    mul(vpi2, vp2, chk);
    if (ident_err(chk) > 1e-4f) { puts("VP^-1 is not VP's inverse"); return 1; }
    float e2[4]; memcpy(e2, b, 16);
    if (fabsf(e2[0] - vi2[3]) > 1e-6f || fabsf(e2[1] - vi2[7]) > 1e-6f || fabsf(e2[2] - vi2[11]) > 1e-6f) { puts("the eye's position"); return 1; }
    if (memcmp(b + 0x10, keep + 0x10, 0x30) || memcmp(b + 0x80, keep + 0x80, 0x40) || memcmp(b + 0x140, keep + 0x140, 0x40) ||
        memcmp(b + 0x1c0, keep + 0x1c0, 0x50)) { puts("P, P^-1, the direction or the billboard changed"); return 1; }
    /* (not this layout: V^-1 not V's inverse) */
    memcpy(b, keep, sizeof b);
    float bad[16]; memcpy(bad, Vi, sizeof bad); bad[3] += 1.0f;
    cm_put(b, 0x100, bad);
    memcpy(keep, b, sizeof b);
    if (stereo_fx_block_patch(b, STEREO_FX_BLOCK_BYTES, 0.0f, k, conv) || memcmp(b, keep, sizeof b)) { puts("another layout was patched"); return 1; }
    /* (a shadow map's projection, or too short to tell) */
    const float O[16] = {0.01f, 0, 0, 0,   0, 0.01f, 0, 0,   0, 0, -0.001f, 0,   0, 0, 0, 1};
    cm_put(b, 0x100, Vi), cm_put(b, 0x80, O);
    memcpy(keep, b, sizeof b);
    if (stereo_fx_block_patch(b, STEREO_FX_BLOCK_BYTES, 0.0f, k, conv) || memcmp(b, keep, sizeof b)) { puts("a shadow map's view was patched"); return 1; }
    cm_put(b, 0x80, P);
    memcpy(keep, b, sizeof b);
    if (stereo_fx_block_patch(b, 0xb0, 0.0f, k, conv) || memcmp(b, keep, sizeof b)) { puts("a block cut before P's end was patched"); return 1; }
    /* (the particles' vertex stages read V and P alone: V and the eye moved as the whole block's, nothing past P) */
    {
        static unsigned char whole0[STEREO_FX_BLOCK_BYTES];
        memcpy(whole0, keep, sizeof whole0);
        if (!stereo_fx_block_patch(whole0, STEREO_FX_BLOCK_BYTES, 0.0f, k, conv)) { puts("the whole block not patched"); return 1; }
        if (!stereo_fx_block_patch(b, 0xc0, 0.0f, k, conv)) { puts("a block cut at P not patched"); return 1; }
        if (memcmp(b, whole0, 0x80) || memcmp(b + 0x80, keep + 0x80, sizeof b - 0x80)) { puts("a block cut at P: not the whole block's V and eye, or past V changed"); return 1; }
        memcpy(b, keep, sizeof b);
        float vbad[16]; memcpy(vbad, V, sizeof vbad); vbad[0] *= 1.5f;   /* (not a rotation) */
        cm_put(b, 0x40, vbad);
        static unsigned char kb[STEREO_FX_BLOCK_BYTES];
        memcpy(kb, b, sizeof kb);
        if (stereo_fx_block_patch(b, 0xc0, 0.0f, k, conv) || memcmp(b, kb, sizeof b)) { puts("a V that is not a rotation was patched"); return 1; }
        memcpy(b, keep, sizeof b);
    }
    /* (a vertex stage that reads up to VP: told by VP = P V, V, VP and the eye moved as the whole block's, nothing past VP) */
    static unsigned char whole[STEREO_FX_BLOCK_BYTES];
    memcpy(whole, keep, sizeof whole);
    if (!stereo_fx_block_patch(whole, STEREO_FX_BLOCK_BYTES, 0.0f, k, conv)) { puts("the whole block not patched"); return 1; }
    if (!stereo_fx_block_patch(b, 0x100, 0.0f, k, conv)) { puts("a block cut at VP not patched"); return 1; }
    if (memcmp(b, whole, 0x40) || memcmp(b + 0x40, whole + 0x40, 0xc0) || memcmp(b + 0x100, keep + 0x100, sizeof b - 0x100)) {
        puts("a block cut at VP: not the whole block's V, VP and eye, or past VP changed"); return 1;
    }
    memcpy(b, keep, sizeof b);
    float vpbad[16]; memcpy(vpbad, VP, sizeof vpbad); vpbad[3] += 1.0f;
    cm_put(b, 0xc0, vpbad);
    memcpy(keep, b, sizeof b);
    if (stereo_fx_block_patch(b, 0x100, 0.0f, k, conv) || memcmp(b, keep, sizeof b)) { puts("a block whose VP is not P V was patched"); return 1; }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "fx")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_shadows_from_the_right_eye(self):
        """The shadow lookups made from the game's camera, moved to the right eye's view space (x' = x + dx): the camera
        block's three view->shadow cascades (0x3040, 0x3080, 0x30c0) give the same shadow coordinates for a right-eye
        view-space point as the game's for the same world point, and only when the block has their shape (not with
        cascades 0, nor without a sun); the two projected maps' view->map 3x4s (0x230, 0x260, Link's skin) give the same
        map coordinates, each only where the copy reaches it whole, and none with maps 0; a light or shadow box's P V M (slot 0, 0x50) puts the box where the right eye's
        own P V' M would, and its view-space 3x4s (slot 2, 0x00 and 0x90) give the game's numbers for the right eye's point;
        a 4x4 of another shape is left alone"""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
static void mul(const float *a, const float *b, float *o) {
    for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) { float s = 0; for (int k = 0; k < 4; k++) s += a[r * 4 + k] * b[k * 4 + c]; o[r * 4 + c] = s; }
}
static void apply(const float *m, int rows, const float *p, float *o) {   /* m (rows x 4) times (p, 1) */
    for (int r = 0; r < rows; r++) o[r] = m[r * 4] * p[0] + m[r * 4 + 1] * p[1] + m[r * 4 + 2] * p[2] + m[r * 4 + 3];
}
static float worst(const float *a, const float *b, int n) { float w = 0; for (int i = 0; i < n; i++) w = fmaxf(w, fabsf(a[i] - b[i])); return w; }
int main(void) {
    const float n = 0.1f, t = 1.0f / tanf(0.3926991f), a = 16.0f / 9.0f, k = 0.015f, conv = 5.0f;
    const float P[16] = {t / a, 0, 0, 0,   0, t, 0, 0,   0, 0, -1, -2 * n,   0, 0, -1, 0};
    const float c = 0.8660254f, s = 0.5f;
    const float V[12] = {c, 0, -s, 3,   0, 1, 0, -1,   s, 0, c, 7};
    float VP[16], V4[16];
    memcpy(V4, V, 48), V4[12] = V4[13] = V4[14] = 0, V4[15] = 1;
    mul(P, V4, VP);
    /* the three cascades: one orthographic, two perspective with parallel w rows (made-up numbers of the dumps' shape) */
    const float C0[16] = {0.0251f, -0.0645f, 0, 0.5f,   0.0144f, 0.0056f, 0.0880f, 1.0073f,   -0.0504f, -0.0196f, 0.0095f, 0.5930f,   0, 0, 0, 1};
    const float C1[16] = {-0.4615f, 0.9313f, -0.5260f, 9.4515f,   -0.2866f, -0.1116f, -1.7554f, -11.4694f,
                          -0.8372f, -0.3259f, -0.3537f, 16.0018f,   -0.1608f, -0.0626f, -0.9850f, 17.6983f};
    const float C2[16] = {-0.4457f, 0.8901f, -0.5275f, 41.1293f,   -0.2642f, -0.1029f, -1.6182f, -41.2133f,
                          -0.8053f, -0.3135f, -0.3924f, 67.4231f,   -0.1608f, -0.0626f, -0.9850f, 76.8007f};
    static unsigned char b[STEREO_BLOCK_BYTES], keep[STEREO_BLOCK_BYTES];
    memcpy(b, V, 48), memcpy(b + 0x30, VP, 64), memcpy(b + 0x70, P, 64);
    memcpy(b + 0x3040, C0, 64), memcpy(b + 0x3080, C1, 64), memcpy(b + 0x30c0, C2, 64);
    memcpy(keep, b, sizeof b);
    if (!stereo_cascades_shape(b)) { puts("the cascades' shape not seen"); return 1; }
    if (!stereo_block_patch(b, STEREO_BLOCK_BYTES, 0.0f, k, conv)) { puts("not patched"); return 1; }
    float v2[12];
    memcpy(v2, b, 48);
    const float dx = v2[3] - V[3];
    const float pv[3] = {0.7f, -0.3f, -4.0f};                  /* (a point in the game's view space) */
    const float pr[3] = {pv[0] + dx, pv[1], pv[2]};            /* (the same point in the right eye's) */
    const float *was[3] = {C0, C1, C2};
    for (int i = 0; i < 3; i++) {
        float m[16], want[4], got[4];
        memcpy(m, b + 0x3040 + 0x40 * i, 64);
        apply(was[i], 4, pv, want), apply(m, 4, pr, got);
        if (worst(want, got, 4) > 1e-4f) { printf("cascade %%d: the right eye's lookup is not the game's\n", i); return 1; }
    }
    /* the projected maps (0x230, 0x260: view->map 3x4s, the third row the divide): the same map coordinates for the
       right eye's point; a copy that ends inside the second leaves it alone; maps 0 leaves both */
    const float Q0[12] = {0.31f, -0.12f, 0.44f, 8336.0f,   0.05f, 0.62f, -0.21f, -120.5f,   0.012f, 0.004f, -0.03f, 41.0f};
    const float Q1[12] = {-0.52f, 0.08f, 0.17f, 69.6f,   0.11f, -0.47f, 0.36f, 12.25f,   -0.02f, 0.01f, -0.015f, 3.5f};
    memcpy(b, keep, sizeof b), memcpy(b + 0x230, Q0, 48), memcpy(b + 0x260, Q1, 48);
    memcpy(keep, b, sizeof b);
    if (!stereo_block_patch(b, STEREO_BLOCK_BYTES, 0.0f, k, conv)) { puts("not patched (maps)"); return 1; }
    const float *mw[2] = {Q0, Q1};
    for (int i = 0; i < 2; i++) {
        float m[12], want[3], got[3];
        memcpy(m, b + 0x230 + 0x30 * i, 48);
        apply(mw[i], 3, pv, want), apply(m, 3, pr, got);
        const float u = want[0] / want[2], v = want[1] / want[2];   /* (relative: the translations are the dumps' size) */
        if (fabsf(u - got[0] / got[2]) > 1e-5f * (1 + fabsf(u)) || fabsf(v - got[1] / got[2]) > 1e-5f * (1 + fabsf(v))) {
            printf("map %%d: the right eye's lookup is not the game's\n", i); return 1;
        }
    }
    memcpy(b, keep, sizeof b);
    if (!stereo_block_patch(b, 0x280, 0.0f, k, conv) || !memcmp(b + 0x230, keep + 0x230, 0x30) || memcmp(b + 0x260, keep + 0x260, 0x30)) { puts("a copy ending inside the second map"); return 1; }
    memcpy(b, keep, sizeof b);
    if (!stereo_block_patch_ex(b, STEREO_BLOCK_BYTES, 0.0f, k, conv, STEREO_VIEW_CASCADES) || memcmp(b + 0x230, keep + 0x230, 0x60)) { puts("maps 0"); return 1; }
    /* (cascades 0: left alone; no sun (all zeros), or another shape: left alone) */
    memcpy(b, keep, sizeof b);
    if (!stereo_block_patch_ex(b, STEREO_BLOCK_BYTES, 0.0f, k, conv, 0) || memcmp(b + 0x3000, keep + 0x3000, 0x500)) { puts("cascades 0"); return 1; }
    memcpy(b, keep, sizeof b), memset(b + 0x3040, 0, 0xc0);
    if (stereo_cascades_shape(b)) { puts("no sun taken for the cascades"); return 1; }
    memcpy(b, keep, sizeof b), b[0x3070 + 15] ^= 0x40;   /* (the orthographic one's last row broken) */
    if (stereo_cascades_shape(b)) { puts("another shape taken for the cascades"); return 1; }
    memcpy(b, keep, sizeof b), memset(b + 0x30b0, 0, 12), memcpy(b + 0x30b0, (const float[]){0.3f, 0.9f, 0.1f}, 12);
    if (stereo_cascades_shape(b)) { puts("w rows not parallel taken for the cascades"); return 1; }
    /* a box: P V M at slot 0's 0x50, view-space 3x4s at slot 2's 0x00 and 0x90 */
    const float M[16] = {0.3f, 0, 0, 1.5f,   0, 0.3f, 0, 0.2f,   0, 0, 0.3f, -2.0f,   0, 0, 0, 1};
    float VM[16], PVM[16], Vr4[16], VrM[16], PVrM[16];
    mul(V4, M, VM), mul(P, VM, PVM);
    memcpy(Vr4, V4, sizeof Vr4), Vr4[3] += dx;
    mul(Vr4, M, VrM), mul(P, VrM, PVrM);
    static unsigned char s0[0x200], s2[0x140], k2[0x140];
    memcpy(s0 + 0x50, PVM, 64);
    if (!stereo_box_patch(s0, sizeof s0, 0, P[0], 2 * n, dx)) { puts("the box's P V M not taken"); return 1; }
    float got[16];
    memcpy(got, s0 + 0x50, 64);
    if (worst(got, PVrM, 16) > 1e-4f) { puts("the box's P V M is not the right eye's"); return 1; }
    float notp[16]; memcpy(notp, PVM, 64); notp[11] += 0.05f;   /* (row 2's w not 2n off: another matrix) */
    memcpy(s0 + 0x50, notp, 64);
    if (stereo_box_patch(s0, sizeof s0, 0, P[0], 2 * n, dx) || memcmp(s0 + 0x50, notp, 64)) { puts("another 4x4 moved"); return 1; }
    const float W0[12] = {0.2f, 0.1f, -0.4f, 12.0f,   -0.3f, 0.9f, 0.05f, -3.0f,   0.6f, 0.2f, 0.7f, 8.0f};
    const float W1[12] = {1.1f, 0, 0.2f, -0.5f,   0, 1.2f, 0, 0.25f,   -0.2f, 0, 1.1f, 0.75f};
    memcpy(s2, W0, 48), memcpy(s2 + 0x90, W1, 48), memcpy(k2, s2, sizeof s2);
    if (!stereo_box_patch(s2, sizeof s2, 2, P[0], 2 * n, dx)) { puts("the box's view-space 3x4s not taken"); return 1; }
    const float *w[2] = {W0, W1};
    for (int i = 0; i < 2; i++) {
        float m[12], want[3], g[3];
        memcpy(m, s2 + (i ? 0x90 : 0), 48);
        apply(w[i], 3, pv, want), apply(m, 3, pr, g);
        if (worst(want, g, 3) > 1e-4f) { printf("the box's 3x4 %%d: not the game's for the right eye's point\n", i); return 1; }
    }
    if (memcmp(s2 + 0x30, k2 + 0x30, 0x60) || memcmp(s2 + 0xc0, k2 + 0xc0, 0x80)) { puts("the box's other bytes changed"); return 1; }
    if (stereo_box_patch(s2, sizeof s2, 1, P[0], 2 * n, dx)) { puts("another slot taken"); return 1; }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "shadows")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_culling_planes_hold_both_eyes(self):
        """The culling block's world-space frustum planes (0x4c0-0x51f, outward normals) widened so that what either eye
        sees is inside: a point just past the game's right edge that the eye a separation to the right sees (and its
        mirror on the left) inside after, outside before; a point past both eyes' frusta still outside; near and far
        planes and the other bytes left alone; an orthographic view's planes (parallel sides) refused"""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
static float side(const float *q, const float *p) { return q[0] * p[0] + q[1] * p[1] + q[2] * p[2] + q[3]; }
static int inside(const unsigned char *b, const float *p) {
    float pl[6][4];
    memcpy(pl, b + STEREO_CULL_PLANES_AT, sizeof pl);
    for (int i = 0; i < 6; i++) if (side(pl[i], p) > 0.0f) return 0;
    return 1;
}
/* a camera at c looking along f with right axis r and up u (world), P00 = p00, P11 = p11, near n, far fa: its planes */
static void planes(unsigned char *b, const float *c, const float *r, const float *u, const float *f, float p00, float p11, float n, float fa) {
    float pl[6][4];
    const float ax = atanf(1.0f / p00), ay = atanf(1.0f / p11);
    for (int j = 0; j < 3; j++) {
        pl[0][j] = -cosf(ax) * r[j] - sinf(ax) * f[j];   /* left: outward, leaning back */
        pl[1][j] = cosf(ax) * r[j] - sinf(ax) * f[j];
        pl[2][j] = -f[j], pl[3][j] = f[j];
        pl[4][j] = cosf(ay) * u[j] - sinf(ay) * f[j];
        pl[5][j] = -cosf(ay) * u[j] - sinf(ay) * f[j];
    }
    for (int i = 0; i < 6; i++) pl[i][3] = -(pl[i][0] * c[0] + pl[i][1] * c[1] + pl[i][2] * c[2]);
    pl[2][3] += n, pl[3][3] -= fa;
    memcpy(b + STEREO_CULL_PLANES_AT, pl, sizeof pl);
}
int main(void) {
    const float k = 0.03f, conv = 5.0f, p00 = 1.206f, p11 = 2.144f;
    const float cs = 0.8f, sn = 0.6f;
    const float c[3] = {10.0f, 2.0f, -3.0f}, r[3] = {cs, 0, -sn}, u[3] = {0, 1, 0}, f[3] = {-sn, 0, -cs};
    static unsigned char b[STEREO_CULL_BLOCK_BYTES], keep[STEREO_CULL_BLOCK_BYTES];
    for (unsigned i = 0; i < sizeof b; i++) b[i] = (unsigned char)(i * 7);
    planes(b, c, r, u, f, p00, p11, 0.1f, 25000.0f);
    memcpy(keep, b, sizeof b);
    const float sep = 2.0f * k * conv / p00;   /* (the right eye's camera: c + sep r) */
    const float z = 1.0f, edge = z / p00;      /* (1 m ahead: the game's frustum's half width) */
    float right[3], left[3], far_out[3];
    for (int j = 0; j < 3; j++) {
        right[j] = c[j] + z * f[j] + (edge + 0.5f * sep) * r[j];   /* (past the game's edge, inside the right eye's) */
        left[j] = c[j] + z * f[j] - (edge + 0.5f * sep) * r[j];
        far_out[j] = c[j] + z * f[j] + (edge + 1.5f * sep) * r[j];
    }
    if (inside(b, right) || inside(b, left)) { puts("the points were inside before"); return 1; }
    if (!stereo_cull_widen(b, sizeof b, k, conv)) { puts("the culling planes not taken"); return 1; }
    if (!inside(b, right) || !inside(b, left)) { puts("a point one eye sees still culled"); return 1; }
    if (inside(b, far_out)) { puts("a point no eye sees taken in"); return 1; }
    if (memcmp(b + STEREO_CULL_PLANES_AT + 0x20, keep + STEREO_CULL_PLANES_AT + 0x20, 0x20)) { puts("near or far moved"); return 1; }
    if (memcmp(b, keep, STEREO_CULL_PLANES_AT) || memcmp(b + STEREO_CULL_PLANES_AT + 0x60, keep + STEREO_CULL_PLANES_AT + 0x60,
                                                         sizeof b - STEREO_CULL_PLANES_AT - 0x60)) { puts("other bytes changed"); return 1; }
    /* an orthographic view: its side planes parallel */
    memcpy(b, keep, sizeof b);
    float pl[6][4];
    memcpy(pl, b + STEREO_CULL_PLANES_AT, sizeof pl);
    for (int j = 0; j < 3; j++) pl[0][j] = -r[j], pl[1][j] = r[j];
    memcpy(b + STEREO_CULL_PLANES_AT, pl, sizeof pl);
    memcpy(keep, b, sizeof b);
    if (stereo_cull_widen(b, sizeof b, k, conv) || memcmp(b, keep, sizeof b)) { puts("an orthographic view's planes moved"); return 1; }
    if (stereo_cull_widen(b, STEREO_CULL_PLANES_AT + 0x50, k, conv)) { puts("a short copy taken"); return 1; }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "cull")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_clustered_light_grid_patch(self):
        """stereo_light_block_patch shifts the 3x4 view matrix at 0x90 of the 0x4240 light block by dx, rejects non-orthonormal
        or short blocks, and stereo_light_grid_wanted matches only read-only right-eye binds of the exact guest cluster grid."""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
int main(void) {
    unsigned char b[0x100], keep[0x100];
    memset(b, 0x33, sizeof b);
    const float V[12] = {0.8f, 0.0f, -0.6f, 4.0f,   0.0f, 1.0f, 0.0f, -2.0f,   0.6f, 0.0f, 0.8f, 7.5f};
    memcpy(b + 0x90, V, sizeof V);
    memcpy(keep, b, sizeof b);
    const float dx = -0.35f;
    if (!stereo_light_block_patch(b, sizeof b, dx)) { puts("valid light block rejected"); return 1; }
    float got[12];
    memcpy(got, b + 0x90, sizeof got);
    if (fabsf(got[3] - (V[3] + dx)) > 1e-6f) { puts("V[0][3] not shifted by dx"); return 1; }
    for (int i = 0; i < 12; i++)
        if (i != 3 && fabsf(got[i] - V[i]) > 1e-6f) { puts("unexpected V lane changed"); return 1; }
    if (memcmp(b, keep, 0x90) || memcmp(b + 0xc0, keep + 0xc0, sizeof b - 0xc0)) { puts("bytes outside 0x90..0xc0 changed"); return 1; }
    /* short buffer rejected */
    memcpy(b, keep, sizeof b);
    if (stereo_light_block_patch(b, 0xb0, dx) || memcmp(b, keep, sizeof b)) { puts("short block accepted"); return 1; }
    /* non-orthonormal matrix rejected */
    float bad[12] = {2.0f, 0, 0, 1.0f,  0, 1.0f, 0, 0,  0, 0, 1.0f, 0};
    memcpy(b + 0x90, bad, sizeof bad);
    memcpy(keep, b, sizeof b);
    if (stereo_light_block_patch(b, sizeof b, dx) || memcmp(b, keep, sizeof b)) { puts("non-orthonormal matrix accepted"); return 1; }
    /* stereo_light_grid_wanted checks */
    const unsigned long long ga = 0x113a406000ull, gs = 0x980000ull;
    if (!stereo_light_grid_wanted(1, 1, ga, gs, ga, gs, 0)) { puts("valid right-eye read rejected"); return 1; }
    if (stereo_light_grid_wanted(0, 1, ga, gs, ga, gs, 0)) { puts("disabled accepted"); return 1; }
    if (stereo_light_grid_wanted(1, 0, ga, gs, ga, gs, 0)) { puts("left eye accepted"); return 1; }
    if (stereo_light_grid_wanted(1, 1, ga, gs, ga, gs, 1)) { puts("written binding accepted"); return 1; }
    if (stereo_light_grid_wanted(1, 1, ga, gs, ga + 0x10, gs, 0)) { puts("wrong addr accepted"); return 1; }
    if (stereo_light_grid_wanted(1, 1, ga, gs, ga, gs + 0x10, 0)) { puts("wrong size accepted"); return 1; }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "light_grid")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_culling_blocks_camera_for_the_right_eye(self):
        """The culling block's P V (0x00) and camera position (0x40, 0x50) in the right eye's copy: P V' = P T(dx) V for a
        world point, the moved position the right eye's (on its view's x = 0 and y = 0 planes, dx from the game's along the
        right axis); a 0x50 that is another place left; a block whose 0x40 is not the camera's left alone"""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
int main(void) {
    const float p00 = 1.2f, p11 = 2.1f, dx = -0.25f;
    const float R[3] = {0.8f, 0.0f, -0.6f}, U[3] = {0, 1, 0}, B[3] = {0.6f, 0.0f, 0.8f}, C[3] = {-12.0f, 5.0f, 30.0f};
    float V[16] = {0};
    for (int j = 0; j < 3; j++) V[j] = R[j], V[4 + j] = U[j], V[8 + j] = B[j];
    V[3] = -(R[0] * C[0] + R[1] * C[1] + R[2] * C[2]), V[7] = -(U[0] * C[0] + U[1] * C[1] + U[2] * C[2]);
    V[11] = -(B[0] * C[0] + B[1] * C[1] + B[2] * C[2]), V[15] = 1.0f;
    const float P[16] = {p00, 0, 0, 0,   0, p11, 0, 0,   0, 0, -1, -0.2f,   0, 0, -1, 0};
    float PV[16];
    for (int r = 0; r < 4; r++) for (int c = 0; c < 4; c++) { float s = 0; for (int k = 0; k < 4; k++) s += P[r * 4 + k] * V[k * 4 + c]; PV[r * 4 + c] = s; }
    static unsigned char b[STEREO_CULL_BLOCK_BYTES], keep[STEREO_CULL_BLOCK_BYTES];
    memcpy(b, PV, 64);
    const float pos[8] = {C[0], C[1], C[2], 0, C[0] + 0.1f, C[1], C[2], 0};
    memcpy(b + 0x40, pos, 32);
    memcpy(keep, b, sizeof b);
    if (!stereo_cull_camera(b, sizeof b, dx)) { puts("the culling camera not taken"); return 1; }
    float got[16], gp[8];
    memcpy(got, b, 64), memcpy(gp, b + 0x40, 32);
    const float w[3] = {3.0f, 1.0f, 20.0f};   /* (a world point: the right eye's view x is the game's plus dx) */
    float vx = V[3] + dx, want0 = 0, have0 = got[3];
    for (int j = 0; j < 3; j++) vx += V[j] * w[j], have0 += got[j] * w[j];
    want0 = p00 * vx;
    if (fabsf(want0 - have0) > 1e-3f) { printf("row 0: %%g, the right eye's %%g\n", have0, want0); return 1; }
    if (memcmp(got + 4, PV + 4, 48)) { puts("rows 1-3 changed"); return 1; }
    for (int j = 0; j < 3; j++) if (fabsf(gp[j] - (C[j] - dx * R[j])) > 1e-4f || fabsf(gp[4 + j] - (pos[4 + j] - dx * R[j])) > 1e-4f) { puts("the positions not the right eye's"); return 1; }
    float s0 = got[3]; for (int j = 0; j < 3; j++) s0 += got[j] * gp[j];
    if (fabsf(s0) > 1e-3f) { puts("the moved eye not on its own view's x = 0"); return 1; }
    /* (a large move: 0x50, the same place as 0x40, still moves with it) */
    memcpy(b, keep, sizeof b);
    const float same[8] = {C[0], C[1], C[2], 0, C[0], C[1], C[2], 0};
    memcpy(b + 0x40, same, 32);
    if (!stereo_cull_camera(b, sizeof b, -2.0f)) { puts("the large move not taken"); return 1; }
    memcpy(gp, b + 0x40, 32);
    for (int j = 0; j < 3; j++) if (fabsf(gp[j] - gp[4 + j]) > 1e-5f) { puts("0x50 left behind 0x40 on a large move"); return 1; }
    memcpy(b, keep, sizeof b);
    float far_pos[4] = {C[0] + 5.0f, C[1], C[2], 0};
    memcpy(b + 0x50, far_pos, 16);
    stereo_cull_camera(b, sizeof b, dx);
    if (memcmp(b + 0x50, far_pos, 16)) { puts("another place at 0x50 moved"); return 1; }
    memcpy(b, keep, sizeof b);
    float other[4] = {C[0] + 3.0f, C[1] + 2.0f, C[2], 0};
    memcpy(b + 0x40, other, 16), memcpy(keep, b, sizeof b);
    if (stereo_cull_camera(b, sizeof b, dx) || memcmp(b, keep, sizeof b)) { puts("a block without the camera's position moved"); return 1; }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "cullcam")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_occlusion_grid_holds_both_eyes(self):
        """The camera block's occlusion grid (0xc30, 32 x 18 view distances, the far plane's value where empty) for the right
        eye: a near occluder's cells and those within its disparity take the farthest of their row's neighbours (nothing
        culled that one eye sees), a row with nothing near and an empty grid unchanged, far cells never nearer; a grid
        with a value past the far plane or not positive left alone"""
        src = r"""
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "%s"
int main(void) {
    static unsigned char b[STEREO_BLOCK_BYTES], keep[STEREO_BLOCK_BYTES];
    const float far = 25000.0f, p00 = 1.2f, dx = -0.25f;   /* (16 |dx| P00 = 4.8 cells at 1 m) */
    float g[18 * 32];
    for (int i = 0; i < 18 * 32; i++) g[i] = 30.0f;
    for (int x = 10; x < 14; x++) g[5 * 32 + x] = 1.0f;   /* (an occluder 1 m away in row 5, cells 10-13) */
    memcpy(b + STEREO_OCC_FAR_AT, &far, 4), memcpy(b + STEREO_OCC_AT, g, sizeof g);
    memcpy(keep, b, sizeof b);
    if (!stereo_occlusion_widen(b, sizeof b, dx, p00)) { puts("the grid not taken"); return 1; }
    float o[18 * 32];
    memcpy(o, b + STEREO_OCC_AT, sizeof o);
    for (int x = 0; x < 32; x++) if (o[5 * 32 + x] != 30.0f) { printf("row 5 cell %%d: %%g, not its farthest neighbour\n", x, o[5 * 32 + x]); return 1; }
    for (int i = 0; i < 18 * 32; i++) if (i / 32 != 5 && o[i] != g[i]) { puts("a row with nothing near changed"); return 1; }
    for (int i = 0; i < 18 * 32; i++) if (o[i] < g[i]) { puts("a cell made nearer"); return 1; }
    /* (a wide occluder: its middle, past the disparity, stays) */
    for (int x = 0; x < 32; x++) g[7 * 32 + x] = x >= 4 && x < 28 ? 2.0f : 30.0f;
    memcpy(b + STEREO_OCC_AT, g, sizeof g);
    stereo_occlusion_widen(b, sizeof b, dx, p00);
    memcpy(o, b + STEREO_OCC_AT, sizeof o);
    if (o[7 * 32 + 16] != 2.0f || o[7 * 32 + 5] != 30.0f) { printf("a wide occluder: middle %%g, edge %%g\n", o[7 * 32 + 16], o[7 * 32 + 5]); return 1; }
    memcpy(b, keep, sizeof b);
    float bad = far * 2.0f;
    memcpy(b + STEREO_OCC_AT + 4 * 40, &bad, 4), memcpy(keep, b, sizeof b);
    if (stereo_occlusion_widen(b, sizeof b, dx, p00) || memcmp(b, keep, sizeof b)) { puts("a value past far taken"); return 1; }
    if (stereo_occlusion_widen(b, STEREO_OCC_AT + 100, dx, p00)) { puts("a short copy taken"); return 1; }
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "occ")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_eye_read_back(self):
        """The renderer's eye check (vk_temporal.cpp stereo_note_camera): HOS_STEREO_EYE read as the host reads it; the eye
        of a camera block from the P[0][3] that stereo_shift gave it (none for the game's own 0); a frame's eye only when
        all its scene cameras agree; alternating frames told from repeats, and gaps not judged"""
        src = r"""
#include <stdio.h>
#include "%s"
#define NEED(x) do { if (!(x)) { puts("failed: " #x); return 1; } } while (0)
int main(void) {
    NEED(stereo_eye_mode(NULL) == 0 && stereo_eye_mode("") == 0 && stereo_eye_mode("Left") == 0 && stereo_eye_mode("1") == 0);
    NEED(stereo_eye_mode("left") == -1 && stereo_eye_mode("right") == 1 && stereo_eye_mode("alt") == 2);
    const float k = 0.03f, conv = 5.0f;
    float base[16] = {1.358f, 0, 0, 0,   0, 2.4142f, 0, 0,   0, 0, -1.0002f, -0.2f,   0, 0, -1, 0};
    for (int eye = -1; eye <= 1; eye += 2) {
        float s[2];
        NEED(stereo_shift(base, 0.0f, eye, k, conv, s));
        NEED(stereo_block_eye(base[3] + s[1]) == eye);
    }
    NEED(stereo_block_eye(0.0f) == 0 && stereo_block_eye(1e-6f) == 0 && stereo_block_eye(-1e-6f) == 0);
    StereoFrameEyes t = {3, 0, 0};
    NEED(stereo_frame_eye(t) == -1);
    t = (StereoFrameEyes){0, 2, 0};
    NEED(stereo_frame_eye(t) == 1);
    t = (StereoFrameEyes){0, 0, 4};
    NEED(stereo_frame_eye(t) == 0);
    t = (StereoFrameEyes){0, 0, 0};
    NEED(stereo_frame_eye(t) == 0);
    t = (StereoFrameEyes){2, 1, 0};
    NEED(stereo_frame_eye(t) == 3);
    t = (StereoFrameEyes){2, 0, 1};
    NEED(stereo_frame_eye(t) == 3);
    NEED(stereo_alt_follows(10, -1, 11, 1) == 1 && stereo_alt_follows(10, 1, 11, -1) == 1);
    NEED(stereo_alt_follows(10, -1, 11, -1) == 0);
    NEED(stereo_alt_follows(10, -1, 12, 1) == -1);   /* (a frame with no scene camera between: not judged) */
    NEED(stereo_alt_follows(10, 0, 11, 1) == -1 && stereo_alt_follows(10, -1, 11, 3) == -1);
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "eyes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_eyes_cameras(self):
        """Milestone 1's game-free check (gpu/vk/dlss_math.h camera_pose, camera_cut) on the game's own projection (P00 1.358,
        P11 2.4142, near 0.1, far 1000.5) times a look-at view: each eye's view-projection has a camera half the separation
        (k * conv / P00) to its side along the camera's right axis, the right eye to the right, looking the same way as the
        game's camera, with the two eyes' midpoint on it, with and without a jitter. Alternating eyes is no camera cut at the
        harness's defaults (3 %, 5 m: 0.22 m apart), even with play's own motion; at the first default convergence (400 m:
        17.7 m apart) every flip would be one, so camera_cut stays quiet only while 2 k conv / P00 is under its 5 m"""
        src = r"""
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include "%s"
#define CHECK(x) do { if (!(x)) { std::printf("FAIL:%%d %%s\n", __LINE__, #x); std::exit(1); } } while (0)
using namespace mkwvk::dlss_math;
static const double P00 = 1.358, P11 = 2.4142, N = 0.1, F = 1000.5;
static void mul(const float a[16], const double b[16], float out[16]) {
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) {
            double v = 0;
            for (int i = 0; i < 4; i++) v += (double)a[r * 4 + i] * b[i * 4 + c];
            out[r * 4 + c] = (float)v;
        }
}
struct Cam { double eye[3], s[3], u[3], f[3]; double view[16]; };
/* a camera at eye looking toward yaw degrees about y and pitch: its axes and its view matrix (row major) */
static Cam look(const double eye[3], double yaw, double pitch) {
    Cam c;
    const double y = yaw * 3.14159265358979 / 180, p = pitch * 3.14159265358979 / 180;
    const double f[3] = {std::cos(p) * std::sin(y), std::sin(p), -std::cos(p) * std::cos(y)};
    double s[3] = {-f[2], 0, f[0]};   /* f x (0, 1, 0) */
    const double sl = std::sqrt(s[0] * s[0] + s[2] * s[2]);
    s[0] /= sl, s[2] /= sl;
    const double u[3] = {s[1] * f[2] - s[2] * f[1], s[2] * f[0] - s[0] * f[2], s[0] * f[1] - s[1] * f[0]};
    for (int i = 0; i < 3; i++) c.eye[i] = eye[i], c.s[i] = s[i], c.u[i] = u[i], c.f[i] = f[i];
    const double v[16] = {s[0], s[1], s[2], -(s[0] * eye[0] + s[1] * eye[1] + s[2] * eye[2]),
                          u[0], u[1], u[2], -(u[0] * eye[0] + u[1] * eye[1] + u[2] * eye[2]),
                          -f[0], -f[1], -f[2], f[0] * eye[0] + f[1] * eye[1] + f[2] * eye[2],
                          0, 0, 0, 1};
    for (int i = 0; i < 16; i++) c.view[i] = v[i];
    return c;
}
/* the game's projection (as its views' buffers get it), with the eye's terms (eye 0: none) and a jitter on P[0][2], P[1][2] */
static void projection(int eye, float k, float conv, float jx, float jy, float p[16]) {
    const float base[16] = {(float)P00, 0, jx, 0,   0, (float)P11, jy, 0,
                            (float)(-(F + N) / (F - N)), 0, 0, 0,   0, 0, -1, 0};
    for (int i = 0; i < 16; i++) p[i] = base[i];
    p[8] = 0, p[10] = (float)(-(F + N) / (F - N)), p[11] = (float)(-2 * F * N / (F - N));
    float s[2];
    if (eye) {
        CHECK(stereo_shift(p, 0.0f, eye, k, conv, s));
        p[2] += s[0], p[3] += s[1];
    }
}
static void eye_vp(const Cam& c, int eye, float k, float conv, float jx, float jy, float out[16]) {
    float p[16];
    projection(eye, k, conv, jx, jy, p);
    mul(p, c.view, out);
}
int main() {
    const double at[3] = {12.0, 3.0, -40.0};
    const Cam cam = look(at, 30.0, -12.0);
    for (int j = 0; j < 2; j++) {
        const float jx = j ? 0.0004f : 0.0f, jy = j ? -0.0003f : 0.0f;
        const float k = 0.03f, conv = 5.0f;
        const double d = k * conv / P00;
        float mono[16], left[16], right[16];
        eye_vp(cam, 0, k, conv, jx, jy, mono), eye_vp(cam, -1, k, conv, jx, jy, left), eye_vp(cam, 1, k, conv, jx, jy, right);
        double pm[3], fm[3], pl[3], fl[3], pr[3], fr[3];
        CHECK(camera_pose(mono, pm, fm) && camera_pose(left, pl, fl) && camera_pose(right, pr, fr));
        for (int i = 0; i < 3; i++) {
            CHECK(std::fabs(pm[i] - at[i]) < 1e-3);
            CHECK(std::fabs(pr[i] - (at[i] + d * cam.s[i])) < 1e-3);   /* (the right eye to the camera's right) */
            CHECK(std::fabs(pl[i] - (at[i] - d * cam.s[i])) < 1e-3);
            CHECK(std::fabs(0.5 * (pl[i] + pr[i]) - pm[i]) < 1e-3);
            CHECK(std::fabs(fl[i] - fm[i]) < 1e-5 && std::fabs(fr[i] - fm[i]) < 1e-5);   /* (parallel axes) */
            CHECK(std::fabs(fm[i] - cam.f[i]) < 1e-5);
        }
        double move, turn;
        CHECK(!camera_cut(left, right, 1000.0 / 60, &move, &turn));
        CHECK(std::fabs(move - 2 * d) < 1e-3 && turn < 1e-3);
        /* alternating eyes during play: the camera moving 0.05 m and turning 0.08 degrees a frame */
        float prev[16];
        eye_vp(cam, -1, k, conv, jx, jy, prev);
        for (int f = 1; f < 120; f++) {
            const double step[3] = {at[0] + 0.05 * f, at[1], at[2]};
            const Cam moved = look(step, 30.0 + 0.08 * f, -12.0);
            float now[16];
            eye_vp(moved, f & 1 ? 1 : -1, k, conv, jx, jy, now);
            CHECK(!camera_cut(prev, now, 1000.0 / 60, &move, &turn));
            for (int i = 0; i < 16; i++) prev[i] = now[i];
        }
    }
    /* the first default convergence, 400 m: the eyes 17.7 m apart, a cut at every flip */
    float left[16], right[16];
    double move, turn;
    eye_vp(cam, -1, 0.03f, 400.0f, 0, 0, left), eye_vp(cam, 1, 0.03f, 400.0f, 0, 0, right);
    CHECK(camera_cut(left, right, 1000.0 / 60, &move, &turn));
    CHECK(std::fabs(move - 2 * 0.03 * 400 / P00) < 1e-2);
    /* the limit: under 5 m apart is quiet (3 %%, 110 m: 4.86 m), over it a cut (3 %%, 116 m: 5.13 m) */
    eye_vp(cam, -1, 0.03f, 110.0f, 0, 0, left), eye_vp(cam, 1, 0.03f, 110.0f, 0, 0, right);
    CHECK(!camera_cut(left, right, 1000.0 / 60, &move, &turn));
    eye_vp(cam, -1, 0.03f, 116.0f, 0, 0, left), eye_vp(cam, 1, 0.03f, 116.0f, 0, 0, right);
    CHECK(camera_cut(left, right, 1000.0 / 60, &move, &turn));
    std::puts("ok");
    return 0;
}
""" % (ROOT / "gpu" / "vk" / "stereo_math.h").as_posix()
        r = build_and_run(src, "cameras", cxx=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_probe_reads_spirv(self):
        """gpu/vk/stereo_probe_spirv.h on a module shaped like Eden's: c3 (stride 4) read at words 12 to 27 (bytes 0x30-0x70)
        and at 72 (0x120), c4 (stride 16) at element 2 and at a computed index, c7 named but never read, an unnamed buffer
        not counted; the description merges the ranges"""
        def op(code, *args):
            return [(len(args) + 1) << 16 | code] + list(args)

        def name(id_, text):
            b = text.encode() + b"\0"
            b += b"\0" * (-len(b) % 4)
            return op(5, id_, *[int.from_bytes(b[i:i + 4], "little") for i in range(0, len(b), 4)])

        ids = iter(range(1, 1000))
        uint, f32 = next(ids), next(ids)
        words = []
        words += op(21, uint, 32, 0) + op(22, f32, 32)
        consts = {}
        for v in [0, 2, 72, 65536 // 4, 65536 // 16] + list(range(12, 28)):
            consts[v] = next(ids)
            words += op(43, uint, consts[v], v)

        def block(var_name, elem, stride):
            arr, st, ptr, eptr, var = (next(ids) for _ in range(5))
            w = name(var, var_name) if var_name else []
            w += op(71, arr, 6, stride) + op(28, arr, elem, consts[65536 // stride]) + op(30, st, arr)
            w += op(32, ptr, 2, st) + op(32, eptr, 2, elem) + op(59, ptr, var, 2)
            return w, var, eptr

        w3, c3, p3 = block("c3", f32, 4)
        w4, c4, p4 = block("c4", uint, 16)
        w7, _c7, _ = block("c7", f32, 4)
        wn, cn, pn = block(None, f32, 4)
        words += w3 + w4 + w7 + wn
        dyn = next(ids)
        body = []
        for v in range(12, 28):
            body += op(65, p3, next(ids), c3, consts[0], consts[v])
        body += op(65, p3, next(ids), c3, consts[0], consts[72])
        body += op(65, p4, next(ids), c4, consts[0], consts[2])
        body += op(65, p4, next(ids), c4, consts[0], dyn)
        body += op(65, pn, next(ids), cn, consts[0], consts[2])
        # (storage buffers, as Eden's DefineSsbos: a runtime array of u32 (stride 4) named ssbo0, ssbo1; a table ssbo_table0)
        def storage(var_name):
            arr, st, ptr, eptr, var = (next(ids) for _ in range(5))
            w = name(var, var_name) + op(71, arr, 6, 4) + op(29, arr, uint) + op(30, st, arr)
            w += op(32, ptr, 12, st) + op(32, eptr, 12, uint) + op(59, ptr, var, 12)
            return w, var, eptr

        ws0, s0, q0 = storage("ssbo0")
        ws1, s1, q1 = storage("ssbo1")
        wt, st0, qt = storage("ssbo_table0")
        words += ws0 + ws1 + wt
        loads = []
        for v in range(12, 28):   # (ssbo0: words 12-27 loaded, bytes 0x30-0x70)
            loads += op(65, q0, next(ids), s0, consts[0], consts[v])
        stored, atom = next(ids), next(ids)
        loads += op(65, q1, stored, s1, consts[0], consts[2])   # (ssbo1: word 2 stored, 0x8-0xc)
        loads += op(62, stored, consts[0])
        loads += op(65, q1, atom, s1, consts[0], dyn)           # (ssbo1: a dynamic atomic add)
        loads += op(234, uint, next(ids), atom, consts[2], consts[0], consts[2])
        loads += op(65, qt, next(ids), st0, consts[0], consts[2])   # (a table: not one of the numbered buffers)
        body += loads
        module = [0x07230203, 0x10000, 0, 1000, 0] + words + body
        src = r"""
#include <cstdio>
#include <cstring>
#include "%s"
using namespace mkwvk::stereo_probe;
static const uint32_t module[] = {%s};
int main() {
    CbufReads r;
    if (!spirv_cbuf_reads(module, sizeof module / 4, r)) { std::puts("not read"); return 1; }
    const std::string d = describe(r);
    const char* want = "c3 0x30-0x70 0x120-0x124; c4 0x20-0x30 dyn";
    if (d != want || !r.named) { std::printf("got [%%s], wanted [%%s]\n", d.c_str(), want); return 1; }
    /* storage buffers: ssbo0 read at 0x30-0x70, written nowhere; ssbo1 stored at 0x8-0xc and atomically at a computed place */
    if (ranges(r.ssbo_fixed[0]) != "0x30-0x70" || r.ssbo_written.count(0) || r.ssbo_dynamic.count(0)) { std::puts("ssbo0"); return 1; }
    if (ranges(r.ssbo_written[1]) != "0x8-0xc" || !r.ssbo_dynamic.count(1) || !r.ssbo_dynamic_written.count(1)) { std::puts("ssbo1"); return 1; }
    if (r.ssbo_fixed.size() != 2) { std::puts("the table counted as a storage buffer"); return 1; }
    const uint32_t bad[] = {1, 2, 3, 4, 5};
    CbufReads none;
    if (spirv_cbuf_reads(bad, 5, none)) { std::puts("a non-module read"); return 1; }
    return 0;
}
""" % ((ROOT / "gpu" / "vk" / "stereo_probe_spirv.h").as_posix(), ", ".join("%#x" % x for x in module))
        r = build_and_run(src, "probe_spirv", cxx=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_probe_is_hooked(self):
        """The probe sees every stage's SPIR-V where the program cache does (translated, read, completed), and every draw and
        dispatch; none of it in the translator's stamped files (the build's shader stamp), so the shader caches stay valid"""
        vk = ROOT / "gpu" / "vk"
        cache = (vk / "vk_progcache.cpp").read_text(encoding="utf-8")
        self.assertEqual(cache.count("stereo_probe_note_spirv("), 3)
        draw = (vk / "vk_draw.cpp").read_text(encoding="utf-8")
        self.assertIn('stereo_probe_work(s, *cp, d.mesh ? "mesh" : "draw"', draw)
        self.assertIn('stereo_probe_work(s, *cp, indirect ? "indirect" : "dispatch"', draw)
        # (Longshot: the stamp's folders and files, builder/crates/build-compile/src/generated/shader_stamp.rs)
        stamp = (ROOT / "builder/crates/build-compile/src/generated/shader_stamp.rs").read_text(encoding="utf-8")
        dirs = re.search(r"const DIRS: \[&str; \d+\] = \[([^\]]*)\];", stamp).group(1)
        files = re.search(r"const FILES: \[&str; \d+\] = \[([^\]]*)\];", stamp).group(1)
        stamped = set(re.findall(r'"([^"]+)"', files))
        self.assertTrue(stamped and re.findall(r'"([^"]+)"', dirs))
        for f in ("vk_stereo_probe.cpp", "vk_stereo_probe.h", "stereo_probe_spirv.h", "vk_progcache.cpp", "vk_draw.cpp"):
            self.assertNotIn(f, stamped, f)

    def test_the_renderer_holds_temporal_off(self):
        """With the harness on, the Upscaler is held at Off and every frame maker is off: the gates read stereo_harness_on"""
        vk = ROOT / "gpu" / "vk"
        temporal = (vk / "vk_temporal.cpp").read_text(encoding="utf-8")
        # (4.3: the engine is chosen in temporal_active, asked first of all; temporal_mode is its answer)
        self.assertIn("ActiveUpscaler temporal_active() {\n    if (stereo_harness_on()) return {upscaler_spec::Upscaler::Game, false};", temporal)
        self.assertIn("int temporal_mode() { return static_cast<int>(temporal_active().engine); }", temporal)
        self.assertIn("(temporal_row() == ur::OFF || temporal_row() == ur::MAKO || (stereo_harness_on() && !stereo_own_network())) && temporal_mode() == ur::GAME",
                      temporal)
        # (the harness itself, one eye a frame, stays at Off: only simultaneous stereo takes the game's own network)
        own = temporal[temporal.index("bool stereo_own_network() {"):temporal.index("ActiveUpscaler temporal_active() {")]
        self.assertIn("stereo_eye_mode(getenv(\"HOS_STEREO_EYE\")) == 0", own)
        self.assertIn("stereo_eye_mode(getenv(\"HOS_STEREO_EYE\"))", temporal)
        for name, gate in (("vk_framegen.cpp", "bool framegen_on()"), ("vk_fsr3.cpp", "bool fsr3_wanted()"),
                           ("vk_dlss.cpp", "bool fg_chosen()"), ("vk_dlssg.cpp", "PFN_vkGetInstanceProcAddr dlssg_load()"), ("vk_fsr3fi.cpp", "uint32_t frames_wanted()")):
            src = (vk / name).read_text(encoding="utf-8")
            at = src.index(gate)
            self.assertIn("stereo_harness_on()", src[at:at + 400], name)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default="gcc")
    ap.add_argument("--cxx", default="g++")
    ap.add_argument("--rustc", default="rustc")
    args, rest = ap.parse_known_args()
    CC, CXX, RUSTC = args.cc, args.cxx, args.rustc
    unittest.main(argv=[sys.argv[0]] + rest)
