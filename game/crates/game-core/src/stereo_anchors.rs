//! (stereo) The world-anchored UI's anchors, for the stereo renderer: where the game itself pins a speech bubble (and
//! any other element of a world-anchored screen) and how far that point is from the camera.
//!
//! Every world-anchored screen's update (f_8022b900, slot 0x300 of the bubble screen's vtable) loops over its elements:
//! each one's world point is projected by the game's world-to-screen (f_80235ec0: false behind the camera; the screen
//! point at sp+112 on the UI's 3840 x 2160 canvas, both from the screen's centre, x right and y up; its depth at x29-68),
//! and the element is placed there. The site `ui.anchorProjected` is right after that call. Measured on Saria's "Hello,
//! Link!" bubble (longshot4-stereo-port.md, runs `anchor1` and `bubble2`): one element, only while the bubble shows, at
//! 17.65-17.71 m, its point the tip of the bubble's tail, on its frame's bottom edge (within 0.011 of the picture over 189
//! frames: the bubble's idle bob). Read as 1920 x 1080 from the top until 2026-12-10: only a bubble whose bottom lay at
//! 0.28-0.37 of the height, as hers, was then found by the renderer, every other at the HUD's depth.
//!
//! The handler keeps each element's last projection with the time it was made ([`SLOTS`] of them, by element); the
//! renderer takes those made within [`FRESH_NS`] ([`anchors`], `game_stereo_ui_anchors`), on its own thread. With
//! `HOS_TEXT_SITE_LOG=1` each projection is logged too (diagnostics).

use core::sync::atomic::{AtomicU32, Ordering};
use std::sync::Mutex;

use game_sites::chain::{self, Handler};
use game_sites::{SiteCx, SiteId};

use crate::mem;

/// Elements kept at once.
pub const SLOTS: usize = 16;
/// How old a projection may be and still be handed out: a few frames at 30 fps. An element its screen no longer
/// projects (the bubble gone) drops out after it.
pub const FRESH_NS: i64 = 150_000_000;
/// The UI's canvas, which the screen points are on: f_80235ec0 multiplies the projected point, -1 to 1 from the
/// centre, by half of it (its constants 0x44F00000 and 0x44870000, 1920 and 1080).
const CANVAS_W: f32 = 3840.0;
const CANVAS_H: f32 = 2160.0;

#[derive(Clone, Copy, Default)]
struct Slot {
    element: u64,
    u: f32,
    v: f32,
    depth: f32,
    at: i64,
}

static TABLE: Mutex<[Slot; SLOTS]> = Mutex::new([Slot { element: 0, u: 0.0, v: 0.0, depth: 0.0, at: 0 }; SLOTS]);

/// The screen point (canvas units from the centre: x right, y up) as a fraction of the picture, u right, v down.
#[must_use]
pub fn layout_to_uv(x: f32, y: f32) -> (f32, f32) {
    (0.5 + x / CANVAS_W, 0.5 - y / CANVAS_H)
}

/// Kept: the element's slot, else a free one, else the oldest.
fn record(table: &mut [Slot; SLOTS], element: u64, u: f32, v: f32, depth: f32, at: i64) {
    let i = table
        .iter()
        .position(|s| s.element == element)
        .or_else(|| table.iter().position(|s| s.element == 0))
        .unwrap_or_else(|| table.iter().enumerate().min_by_key(|(_, s)| s.at).map_or(0, |(i, _)| i));
    table[i] = Slot { element, u, v, depth, at };
}

/// The fresh anchors as (u, v, depth in metres) into `out`; how many.
pub fn anchors(out: &mut [[f32; 3]]) -> usize {
    anchors_at(out, host_sys::time::now_ns())
}

fn anchors_at(out: &mut [[f32; 3]], now: i64) -> usize {
    let Ok(table) = TABLE.lock() else { return 0 };
    let mut n = 0;
    for s in table.iter() {
        if n < out.len() && s.element != 0 && now - s.at <= FRESH_NS && now >= s.at {
            out[n] = [s.u, s.v, s.depth];
            n += 1;
        }
    }
    n
}

/// Adds the handler where this build has the site. Once, at start ([`crate::engine::install`]).
pub(crate) fn install() {
    let Some(site) = SiteId::by_name("ui.anchorProjected") else { return };
    if let Err(e) = chain::add(site, i32::MIN + 2, Handler::Fn(on_projected)) {
        host_sys::log::warn(&format!("stereo: the UI's anchors: {e}"));
    }
}

fn on_projected(cx: &mut SiteCx<'_, '_>) -> i32 {
    static LINES: AtomicU32 = AtomicU32::new(0);
    {
        let g = cx.guest();
        if g.w(0) & 1 != 0 {
            let (sp, fp, element) = (g.sp(), g.x(29), g.x(20));
            let mut scr = [0u8; 8];
            let mut dep = [0u8; 4];
            if element != 0 && mem::read_bytes(sp + 112, 0, &mut scr) && mem::read_bytes(fp.wrapping_sub(68), 0, &mut dep) {
                let x = f32::from_le_bytes([scr[0], scr[1], scr[2], scr[3]]);
                let y = f32::from_le_bytes([scr[4], scr[5], scr[6], scr[7]]);
                let depth = f32::from_le_bytes(dep);
                if x.is_finite() && y.is_finite() && depth.is_finite() && depth > 0.0 {
                    let (u, v) = layout_to_uv(x, y);
                    if let Ok(mut t) = TABLE.lock() {
                        record(&mut t, element, u, v, depth, host_sys::time::now_ns());
                    }
                    if crate::texts::site_log() && LINES.fetch_add(1, Ordering::Relaxed) < 12000 {
                        host_sys::log::info(&format!(
                            "stereo: ui anchor: element {element:#x} screen {:#x} at {x:.1} {y:.1} (u {u:.3} v {v:.3}) depth {depth:.3}",
                            g.x(21)
                        ));
                    }
                }
            }
        }
    }
    cx.next()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_layout_point_is_a_fraction_of_the_picture() {
        // (run bubble2: x 60.5, y 398.2 with the bubble's frame at [0.515..0.625, 0.241..0.315]: its tail's tip, lower left)
        let (u, v) = layout_to_uv(60.5, 398.2);
        assert!((u - 0.5158).abs() < 1e-3 && (v - 0.3156).abs() < 1e-3, "{u} {v}");
        assert_eq!(layout_to_uv(0.0, 0.0), (0.5, 0.5), "the centre");
        assert_eq!(layout_to_uv(-1920.0, 1080.0), (0.0, 0.0), "the top left: y goes up");
        assert_eq!(layout_to_uv(1920.0, -1080.0), (1.0, 1.0), "the bottom right");
    }

    #[test]
    fn an_element_keeps_one_slot_and_old_ones_drop_out() {
        let mut t = [Slot::default(); SLOTS];
        record(&mut t, 0x10, 0.5, 0.3, 17.6, 1_000);
        record(&mut t, 0x10, 0.51, 0.3, 17.7, 2_000);
        assert_eq!(t.iter().filter(|s| s.element == 0x10).count(), 1);
        assert_eq!(t.iter().find(|s| s.element == 0x10).unwrap().depth, 17.7);
        for e in 0..SLOTS as u64 + 4 {
            record(&mut t, 0x100 + e, 0.1, 0.1, 5.0, 3_000 + e as i64);
        }
        assert_eq!(t.iter().filter(|s| s.element != 0).count(), SLOTS, "full: the oldest made room");
        assert!(t.iter().all(|s| s.element != 0x10), "the oldest went first");
    }

    #[test]
    fn only_fresh_anchors_are_handed_out() {
        if let Ok(mut t) = TABLE.lock() {
            *t = [Slot::default(); SLOTS];
            record(&mut t, 0x20, 0.6, 0.3, 18.0, 10_000_000_000);
            record(&mut t, 0x30, 0.2, 0.4, 4.0, 10_000_000_000 - FRESH_NS - 1);
        }
        let mut out = [[0.0f32; 3]; 4];
        let n = anchors_at(&mut out, 10_000_000_000 + 1_000);
        assert_eq!(n, 1);
        assert_eq!(out[0], [0.6, 0.3, 18.0]);
        assert_eq!(anchors_at(&mut out[..0], 10_000_000_000), 0, "no room, none");
    }
}
