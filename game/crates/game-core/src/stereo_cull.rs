//! Stereo 3D: the game's CPU culling widened to hold both eyes (the site `stereo.cullSnapshot`).
//!
//! The game culls each model against a view snapshot made from its own camera, the left eye's. The right eye sits the
//! eye distance to its right, so near the camera it sees a strip the left eye does not (its picture's right edge):
//! models only there were never drawn, and the outdoors showed through in white (Link's house). While stereo runs,
//! every plane of a perspective snapshot is moved out until a ball of the eye distance around the eye is inside it, and
//! the world box grows to hold the same ball: a frustum moved by up to that distance in any direction stays inside. The
//! picture's projection, near and far values, detail and lighting are untouched; far from the eye the frustum is only
//! that much wider.
//!
//! After HookshotVR's first-person culling (<https://github.com/SqueezyLemonade/HookshotVR>, GPL-3.0,
//! vr/camera/culling_host.c `hos_vr_cull_snapshot`): the snapshot's layout and the ball are theirs. The snapshot keeps
//! (+0x08) four view-space side planes n.v = w, (+0x1f0) six world planes n.p + d = 0, (+0x250) the world box's min and
//! (+0x25c) max, (+0xd8) camera-to-world rows (the eye at +0xe4, +0xf4, +0x104; the view's -forward at +0xe0, +0xf0,
//! +0x100), (+0x1c8) near and (+0x1cc) far.
//!
//! In an event (a cutscene, a conversation) the ball let in what stands beside the camera: at the Deku Tree the right eye is
//! metres to the right, and a branch the game never shows there hung over half its picture, in that eye alone (the user's
//! report, 2026-12-20). The player cannot turn that camera away, so there the right side alone is opened, by an angle: what
//! the eyes' pair shifts by X of the picture's width stands at most X beside the game's picture, so a right side opened by
//! X (15 %) holds all the right eye sees but what comes out of the screen farther than that. A model partly in the game's
//! picture is kept whole, as the game would.
//!
//! The eye distance is the renderer's (gpu/vk/vk_stereo_eyes.cpp `stereo_eyes_cull_mm`: millimetres, 0 when stereo is
//! off, `HOS_STEREO_CULL=0` or the camera's first version), asked through the host (`rx_stereo_cull_mm`). An
//! orthographic snapshot (a shadow map's: side planes not through the eye) is left as the game made it. Ported from
//! Hookshot's host culling hook (its C) with its exact maths (f32).

use std::sync::OnceLock;
use std::sync::atomic::{AtomicBool, Ordering};

use game_sites::SiteCx;

use crate::mem;

/// The register that holds the snapshot at the site (`str s0, [x19, #0x24c]`: its last world plane stored).
const SNAPSHOT_REG: usize = 19;

/// The site's callback: the snapshot in x19 widened by the renderer's eye distance.
pub(crate) fn on_snapshot(cx: &mut SiteCx<'_, '_>) -> i32 {
    let snap = cx.guest().x(SNAPSHOT_REG);
    let mm = host_sys::features::stereo_cull_mm();
    let strip = event_strip();
    let in_event = strip > 0.0 && crate::state::event_running();
    if mm > 0 && mm <= 20000 && snap != 0 && widen(&mut Guest(snap), mm as f32 / 1000.0, if in_event { Some(strip) } else { None }).is_some() {
        static TOLD: AtomicBool = AtomicBool::new(false);
        if !TOLD.swap(true, Ordering::Relaxed) {
            host_sys::log::info(&format!("stereo: the game's culling holds both eyes: {:.2} m around the eye", mm as f32 / 1000.0));
        }
    }
    0
}

/// How far beside the game's own picture the right eye is given things in an event, a share of the picture's width
/// (`HOS_STEREO_EVENT_STRIP`, %): 0 leaves events the ball, as play.
fn event_strip() -> f32 {
    static STRIP: OnceLock<f32> = OnceLock::new();
    *STRIP.get_or_init(|| strip_of(host_sys::paths::switch("HOS_STEREO_EVENT_STRIP").as_deref()))
}

/// The switch's value as a share: 15 % unset or not a number, 0 to 100 %.
fn strip_of(value: Option<&str>) -> f32 {
    value.and_then(|v| v.trim().parse::<f32>().ok()).filter(|v| v.is_finite()).unwrap_or(15.0).clamp(0.0, 100.0) / 100.0
}

/// A snapshot's guest memory.
struct Guest(u64);

impl Snap for Guest {
    fn rd(&self, off: u64) -> Option<f32> {
        mem::read::<f32>(self.0, off)
    }
    fn wr(&mut self, off: u64, v: f32) {
        let _ = mem::write::<f32>(self.0, off, v);
    }
}

// ---- the widening (tests/test_stereo_culling.py cuts it from here, up to the file's end, and runs it on an array) ----

/// The snapshot's numbers as the widening reads and writes them: guest memory in the game, an array in the check.
pub(crate) trait Snap {
    /// The f32 at `off`, `None` when it may not be read.
    fn rd(&self, off: u64) -> Option<f32>;
    /// The f32 at `off` written.
    fn wr(&mut self, off: u64, v: f32);
}

fn norm3(v: &[f32]) -> f32 {
    (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).sqrt()
}

/// The snapshot widened by `margin` (metres) around the eye; `None` (left as it is) for a snapshot this does not
/// understand. A plane, side or box already holding the ball is not written: a second call writes nothing. With `strip`
/// (an event) the planes stay the game's but the right side, opened by that share of the picture's width.
pub(crate) fn widen(snap: &mut impl Snap, margin: f32, strip: Option<f32>) -> Option<()> {
    let mut e = [0f32; 3];
    let mut f = [0f32; 3];
    for k in 0..3 {
        e[k] = snap.rd(0xe4 + 16 * k as u64)?;
        f[k] = -snap.rd(0xe0 + 16 * k as u64)?;
    }
    let fl = norm3(&f);
    if !(fl > 0.5 && fl < 2.0) || !(e[0] + e[1] + e[2]).is_finite() {
        return None;
    }
    let (zn, zf) = (snap.rd(0x1c8)?, snap.rd(0x1cc)?);
    if !(zn > 0.0 && zf > zn && zf.is_finite()) {
        return None;
    }
    let mid = 0.5 * (zn + zf.min(zn + 20.0)); // (a point surely inside, to tell each plane's inside)
    let mut plane = [[0f32; 4]; 6];
    let mut side = [0f32; 6];
    for k in 0..6 {
        for j in 0..4 {
            plane[k][j] = snap.rd(0x1f0 + 16 * k as u64 + 4 * j as u64)?;
        }
        let mut q = 0.0f32;
        for j in 0..3 {
            q += plane[k][j] * (e[j] + mid * f[j] / fl);
        }
        q += plane[k][3];
        if !q.is_finite() || q.abs() < 1e-4 {
            return None;
        }
        side[k] = if q > 0.0 { 1.0 } else { -1.0 };
        if side[k] != side[0] {
            return None; // (not a frustum this understands: left as the game made it)
        }
    }
    let mut view = [[0f32; 4]; 4];
    let mut vside = [0f32; 4];
    for k in 0..4 {
        for j in 0..4 {
            view[k][j] = snap.rd(0x08 + 16 * k as u64 + 4 * j as u64)?;
        }
        let n = norm3(&view[k]);
        // (a perspective view's side planes pass through the eye, w = 0; an orthographic one's do not: a shadow map's)
        if !(n > 1e-6) || !(view[k][3].abs() <= 1e-3 * n + 1e-6) {
            return None;
        }
        let q = -mid * view[k][2] - view[k][3]; // (view space: the eye at 0, looking down -z)
        if !q.is_finite() || q.abs() < 1e-6 {
            return None;
        }
        vside[k] = if q > 0.0 { 1.0 } else { -1.0 };
    }
    // (an event's: the right side alone; a snapshot with no such side takes the ball, as in play)
    let opened = strip.is_some_and(|by| open_right(snap, &plane, &side, &view, &vside, &e, &f, by).is_some());
    for k in 0..if opened { 0 } else { 6 } {
        // (the eye at least the margin inside each plane, as a unit normal measures it)
        let n = norm3(&plane[k]);
        if !(n > 1e-6) {
            continue;
        }
        let inside = side[k] * (plane[k][0] * e[0] + plane[k][1] * e[1] + plane[k][2] * e[2] + plane[k][3]);
        if inside < margin * n {
            snap.wr(0x1f0 + 16 * k as u64 + 12, plane[k][3] + side[k] * (margin * n - inside));
        }
    }
    for k in 0..if opened { 0 } else { 4 } {
        let n = norm3(&view[k]);
        let inside = -vside[k] * view[k][3];
        if inside < margin * n {
            snap.wr(0x08 + 16 * k as u64 + 12, view[k][3] - vside[k] * (margin * n - inside));
        }
    }
    for k in 0..3 {
        let (lo, hi) = (snap.rd(0x250 + 4 * k as u64)?, snap.rd(0x25c + 4 * k as u64)?);
        if e[k] - margin < lo {
            snap.wr(0x250 + 4 * k as u64, e[k] - margin);
        }
        if e[k] + margin > hi {
            snap.wr(0x25c + 4 * k as u64, e[k] + margin);
        }
    }
    Some(())
}

/// The right side of a snapshot opened by `strip` of the picture's width, as the world and as the view has it: turned about
/// the eye, so that what was at the picture's right edge is `strip` inside it. `None`, with nothing written, when either has no right side.
#[allow(clippy::too_many_arguments)]
fn open_right(snap: &mut impl Snap, plane: &[[f32; 4]; 6], side: &[f32; 6], view: &[[f32; 4]; 4], vside: &[f32; 4], e: &[f32; 3], f: &[f32; 3], strip: f32) -> Option<()> {
    let mut r = [0f32; 3];
    for k in 0..3 {
        r[k] = snap.rd(0xd8 + 16 * k as u64)?;
    }
    let (rl, fl) = (norm3(&r), norm3(f));
    if !(rl > 0.5 && rl < 2.0) {
        return None;
    }
    let dot = |a: &[f32], b: &[f32; 3]| a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    // (a side's outward normal is (c, -c t) along right and forward, t the half width over the distance: the right one's c > 0)
    let world = (0..6).find(|&k| -side[k] * dot(&plane[k], &r) / rl > 0.1 * norm3(&plane[k]) && side[k] * dot(&plane[k], f) / fl > 0.01 * norm3(&plane[k]))?;
    let own = (0..4).find(|&k| -vside[k] * view[k][0] > 0.1 * norm3(&view[k]) && -vside[k] * view[k][2] > 0.01 * norm3(&view[k]))?;
    let (wr, wf) = (dot(&plane[world], &r) / rl, dot(&plane[world], f) / fl);
    let (t, tv) = (-wf / wr, view[own][2] / view[own][0]);
    let open = 1.0 + 2.0 * strip;
    let scale = norm3(&plane[world]) / (1.0 + t * t * open * open).sqrt() * -side[world];
    let apart = dot(&plane[world], e) + plane[world][3]; // (how far off the eye the game had it: kept)
    let mut n = [0f32; 3];
    for j in 0..3 {
        n[j] = scale * (r[j] / rl - t * open * f[j] / fl);
    }
    let vscale = norm3(&view[own]) / (1.0 + tv * tv * open * open).sqrt() * -vside[own];
    for j in 0..3 {
        snap.wr(0x1f0 + 16 * world as u64 + 4 * j as u64, n[j]);
    }
    snap.wr(0x1f0 + 16 * world as u64 + 12, apart - dot(&n, e));
    snap.wr(0x08 + 16 * own as u64, vscale);
    snap.wr(0x08 + 16 * own as u64 + 4, 0.0);
    snap.wr(0x08 + 16 * own as u64 + 8, vscale * tv * open);
    Some(())
}
