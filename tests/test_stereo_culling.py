"""Game-free check of stereo 3D's culling widener (the site stereo.cullSnapshot, game/crates/game-core/src/stereo_cull.rs).

The site's row (its function, offset and signature in e0f3ccfa) and owner, its callback registered, the renderer's answer
through the host (MkwVkRenderer.stereo_cull_mm, rx_stereo_cull_mm, host_sys::features::stereo_cull_mm); then the widening
itself, cut from stereo_cull.rs and compiled with rustc against an authored view snapshot: a point only the right eye sees
(the eye distance to the right, near the camera) is culled before and kept after, in the world planes, the view-space side
planes and the box; a point further out stays culled; an orthographic (shadow map) snapshot, or far before near, is left
as it is; a second call writes nothing.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--rustc", "rustc"]

ROOT = Path(__file__).resolve().parents[1]


def source_checks():
    sites = (ROOT / "game/sites/sites.toml").read_text(encoding="utf-8")
    row = sites[sites.index('name = "stereo.cullSnapshot"'):]
    row = row[:row.index("[[site]]")]
    for need in ('engine = "hos_site_stereo_cull"', 'at = "after"', 'args = ["x19:ptr:snapshot"]', "signature_offset = 0xdac",
                 'signature = "bd424a62 1f068040 bd024e60 a9524ff4"', 'builds.e0f3ccfa = { fn = "f_8035a8c0", offset = 0xdb4 }'):
        assert need in row, need
    owners = (ROOT / "builder/crates/sites/tests/site_owners.txt").read_text(encoding="utf-8")
    assert "stereo.cullSnapshot\tcore" in owners
    engine = (ROOT / "game/crates/game-core/src/engine.rs").read_text(encoding="utf-8")
    assert 'rust("stereo.cullSnapshot", crate::stereo_cull::on_snapshot)' in engine
    assert "mod stereo_cull;" in (ROOT / "game/crates/game-core/src/lib.rs").read_text(encoding="utf-8")
    assert "pub fn rx_stereo_cull_mm() -> c_int;" in (ROOT / "game/crates/host-sys/src/ffi.rs").read_text(encoding="utf-8")
    assert "crate::ffi::rx_stereo_cull_mm()" in (ROOT / "game/crates/host-sys/src/features.rs").read_text(encoding="utf-8")
    backend = (ROOT / "host/rx_backend.c").read_text(encoding="utf-8")
    # (Longshot 4.2: MKWVK_API_VERSION is a hash, a renderer of another build refused: no version to compare, the member is there)
    assert "return vk && vk->stereo_cull_mm ? vk->stereo_cull_mm() : 0;" in backend
    assert "int (*stereo_cull_mm)(void);" in (ROOT / "gpu/vk/vk_api.h").read_text(encoding="utf-8")
    assert "t.stereo_cull_mm = stereo_eyes_cull_mm;" in (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    module = (ROOT / "game/crates/game-core/src/stereo_cull.rs").read_text(encoding="utf-8")
    assert "if mm > 0 && mm <= 20000 && snap != 0" in module
    # (the narrower strip in an event alone; its switch's default)
    assert "let in_event = strip > 0.0 && crate::state::event_running();" in module
    assert "if in_event { Some(strip) } else { None })" in module and ".unwrap_or(15.0).clamp(0.0, 100.0) / 100.0" in module
    assert 'SW(HOS_STEREO_EVENT_STRIP, attempt, float, "15",' in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")
    return module[module.index("pub(crate) trait Snap {"):]


MAIN = r'''
use std::collections::HashMap;
struct Mem { f: HashMap<u64, f32>, writes: u32 }
impl Snap for Mem {
    fn rd(&self, off: u64) -> Option<f32> { Some(*self.f.get(&off).unwrap_or(&0.0)) }
    fn wr(&mut self, off: u64, v: f32) { self.writes += 1; self.f.insert(off, v); }
}
const E: [f32; 3] = [12.0, 3.0, -7.0];
const R: [f32; 3] = [0.8, 0.0, -0.6];
const U: [f32; 3] = [0.0, 1.0, 0.0];
const F: [f32; 3] = [-0.6, 0.0, -0.8];
const P00: f32 = 1.2;
const P11: f32 = 2.1;
const ZN: f32 = 0.1;
const ZF: f32 = 500.0;
// a perspective snapshot of the camera at E: world planes inside-negative, view-space side planes, box, camera rows
fn snapshot(ortho: bool) -> Mem {
    let mut m = Mem { f: HashMap::new(), writes: 0 };
    let mut put = |o: u64, v: f32| { m.f.insert(o, v); };
    for r in 0..3u64 {
        put(0xd8 + 16 * r, R[r as usize]); put(0xdc + 16 * r, U[r as usize]); put(0xe0 + 16 * r, -F[r as usize]);
        put(0xe4 + 16 * r, E[r as usize]);
    }
    put(0x1c8, ZN); put(0x1cc, ZF);
    let (ax, ay) = ((1.0f32 / P00).atan(), (1.0f32 / P11).atan());
    let mut n = [[0f32; 3]; 6];
    for j in 0..3 {
        n[0][j] = -ax.cos() * R[j] - ax.sin() * F[j]; n[1][j] = ax.cos() * R[j] - ax.sin() * F[j];
        n[2][j] = ay.cos() * U[j] - ay.sin() * F[j]; n[3][j] = -ay.cos() * U[j] - ay.sin() * F[j];
        n[4][j] = -F[j]; n[5][j] = F[j];
    }
    for k in 0..6 {
        let mut d = -(n[k][0] * E[0] + n[k][1] * E[1] + n[k][2] * E[2]);
        if k == 4 { d += ZN; }
        if k == 5 { d -= ZF; }
        if ortho && k < 4 { d -= 5.0; }   // (an orthographic view: the sides not through the eye)
        for j in 0..3 { put(0x1f0 + 16 * k as u64 + 4 * j as u64, n[k][j]); }
        put(0x1f0 + 16 * k as u64 + 12, d);
    }
    let vn = [[-ax.cos(), 0.0, ax.sin()], [ax.cos(), 0.0, ax.sin()], [0.0, ay.cos(), ay.sin()], [0.0, -ay.cos(), ay.sin()]];
    for k in 0..4 {   // (+0x08: n.v = w, view space looking down -z; inside where n.v - w < 0)
        for j in 0..3 { put(0x08 + 16 * k as u64 + 4 * j as u64, vn[k][j]); }
        put(0x08 + 16 * k as u64 + 12, if ortho { -5.0 } else { 0.0 });
    }
    for j in 0..3u64 { put(0x250 + 4 * j, E[j as usize] - 300.0); put(0x25c + 4 * j, E[j as usize] + 300.0); }
    m
}
// the game's tests: every world plane, the view-space sides, the box
fn kept(m: &Mem, p: [f32; 3]) -> bool { world(m, p) && own(m, p) && boxed(m, p) }
fn world(m: &Mem, p: [f32; 3]) -> bool {
    let g = |o: u64| m.rd(o).unwrap();
    for k in 0..6u64 {
        let mut q = g(0x1f0 + 16 * k + 12);
        for j in 0..3u64 { q += g(0x1f0 + 16 * k + 4 * j) * p[j as usize]; }
        if q > 0.0 { return false; }
    }
    true
}
fn own(m: &Mem, p: [f32; 3]) -> bool {
    let g = |o: u64| m.rd(o).unwrap();
    let mut v = [0f32; 3];
    for j in 0..3 { v[0] += R[j] * (p[j] - E[j]); v[1] += U[j] * (p[j] - E[j]); v[2] -= F[j] * (p[j] - E[j]); }
    for k in 0..4u64 {
        let mut q = -g(0x08 + 16 * k + 12);
        for j in 0..3u64 { q += g(0x08 + 16 * k + 4 * j) * v[j as usize]; }
        if q > 0.0 { return false; }
    }
    true
}
fn boxed(m: &Mem, p: [f32; 3]) -> bool {
    let g = |o: u64| m.rd(o).unwrap();
    (0..3u64).all(|j| p[j as usize] >= g(0x250 + 4 * j) && p[j as usize] <= g(0x25c + 4 * j))
}
fn main() {
    let (sep, z) = (0.25f32, 0.8f32);
    let (mut right, mut out) = ([0f32; 3], [0f32; 3]);
    for j in 0..3 {
        right[j] = E[j] + z * F[j] + (z / P00 + 0.9 * sep) * R[j];   // (past the game's right edge, inside the right eye's)
        out[j] = E[j] + z * F[j] + (z / P00 + 2.0 * sep) * R[j];
    }
    let mut m = snapshot(false);
    assert!(!kept(&m, right) && !kept(&m, out));
    assert!(widen(&mut m, 0.25, None).is_some());
    assert!(kept(&m, right) && !kept(&m, out));
    let once = m.f.clone();
    m.writes = 0;
    widen(&mut m, 0.25, None);
    assert!(m.writes == 0 && m.f == once);   // (a second call: nothing)
    assert!((m.rd(0x1c8).unwrap() - ZN).abs() < 1e-7 && (m.rd(0x1cc).unwrap() - ZF).abs() < 1e-3);
    let mut o = snapshot(true);
    assert!(widen(&mut o, 0.25, None).is_none() && o.writes == 0 && widen(&mut o, 0.25, Some(0.15)).is_none() && o.writes == 0);   // (an orthographic view: left alone)
    let mut f = snapshot(false);
    f.f.insert(0x1cc, 0.05);
    assert!(widen(&mut f, 0.25, None).is_none() && f.writes == 0);   // (far before near)
    // an event: the screen at 20 m and the eyes' pair moved by 6.5 % of the width (the right eye 2.2 m to the right): what it
    // sees within 15 % out of the screen is kept, to its picture's very edge, whatever the distance; nearer and beside the game's picture, not
    let (k, conv) = (0.065f32, 20.0f32);
    let eye = 2.0 * k * conv / P00;
    let at = |x: f32, y: f32, z: f32| { let mut p = [0f32; 3]; for j in 0..3 { p[j] = E[j] + x * R[j] + y * U[j] + z * F[j]; } p };
    let turned = |m: &Mem| {   // (its planes facing the other way)
        let mut q = Mem { f: m.f.clone(), writes: 0 };
        for (from, n) in [(0x1f0u64, 6u64), (0x08, 4)] { for o in (0..4 * n).map(|i| from + 4 * i) { let v = q.rd(o).unwrap(); q.f.insert(o, -v); } }
        q
    };
    for flip in [false, true] {
        let game = if flip { turned(&snapshot(false)) } else { snapshot(false) };
        let mut ev = Mem { f: game.f.clone(), writes: 0 };
        assert!(widen(&mut ev, 1.1 * eye, Some(0.15)).is_some());
        // (the world's planes and the view's each on their own: either would hide the other's mistake)
        let sees = |m: &Mem, p: [f32; 3]| {
            let q = if flip { turned(m) } else { Mem { f: m.f.clone(), writes: 0 } };
            assert!(world(&q, p) == own(&q, p), "the world's planes and the view's differ at {p:?}");
            world(&q, p) && boxed(&q, p)
        };
        let (mut held, mut gone) = (0, 0);
        for i in 0..345 {   // (to 140 m: inside the box above)
            let z = 0.3 * 1.018f32.powi(i); // (the near plane: the world's alone, 0.1 m)
            let out = k * (conv / z - 1.0);   // (out of the screen, of the width)
            let edge = eye + z * (1.0 - 2.0 * k) / P00;   // (the right eye's picture's right edge, as it is shown)
            for y in [0.0, 0.98 * z / P11, -0.98 * z / P11] {
                assert!(sees(&ev, at(0.98 * z / P00, y, z)) && sees(&ev, at(-0.98 * z / P00, y, z)), "the game's own picture at {z}");
                if out <= 0.15 { assert!(sees(&ev, at(edge, y, z)), "the right eye's edge at {z}"); held += 1; }
                if out > 0.16 { assert!(!sees(&ev, at(edge, y, z)), "a branch by the camera at {z}"); gone += 1; }
            }
            assert!(!sees(&ev, at(0.0, 1.05 * z / P11, z)) && !sees(&ev, at(0.0, -1.05 * z / P11, z)) && !sees(&ev, at(-1.05 * z / P00, 0.0, z)), "above, below or left at {z}");
        }
        assert!(held > 300 && gone > 300, "{held} {gone}");
        // (what hung over half the right eye's picture: the ball let it in)
        let mut ball = Mem { f: game.f.clone(), writes: 0 };
        widen(&mut ball, 1.1 * eye, None);
        let branch = at(2.6, 0.5, 2.0);
        assert!(sees(&ball, branch) && !sees(&ev, branch));
    }
    // (no right side to open: the ball)
    let mut odd = snapshot(false);
    for r in 0..3u64 { odd.f.insert(0xd8 + 16 * r, 0.0); }
    assert!(widen(&mut odd, 0.25, Some(0.15)).is_some() && kept(&odd, right));
    println!("PASS: stereo culling widened by the eye distance, perspective snapshots only, once");
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    widening = source_checks()
    with tempfile.TemporaryDirectory(prefix="stereo-cull-") as temporary:
        source = Path(temporary) / "fixture.rs"
        executable = Path(temporary) / "fixture.exe"
        source.write_text("#![allow(dead_code)]\n" + widening.replace("pub(crate) ", "") + MAIN, encoding="utf-8")
        subprocess.run([args.rustc, "--edition", "2021", "-O", str(source), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
