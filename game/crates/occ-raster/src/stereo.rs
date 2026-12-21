//! Stereo 3D (`HOS_STEREO_OCC_RASTER`): the occlusion test's depths made to hold for both eyes.
//!
//! The rasterizer's grid is not the terrain's: its "heights" are a 32 x 18 table of the last frame's picture, each cell the
//! farthest depth drawn in it (0 the near plane, 1 the far one), which the GPU writes and the CPU reads back. The
//! picture is the left eye's, the game's own camera. What lies behind a cell's depth is never drawn, so what a near post
//! hides from the left eye was missing from the right eye's picture too, where it shows beside the post.
//!
//! The right eye is to the right of the left one, so the line of sight from a hidden point to it moves right in the left
//! eye's picture as it comes nearer: by `reach / z` cells, at most, by view distance `z`. [`both_eyes`] follows it from
//! each cell, cell by cell, until it is in front of what is drawn there, and gives the cell the farthest depth it passed:
//! beside the post, that of what shows there. With no eye distance (stereo off) nothing is made, and the game's bits stand.
//!
//! What it does not know, it leaves hidden: what is behind the farther thing beside the post when that one ends just behind
//! the post, and what is past the picture's right border. A cell that hides nothing there would be exact, and was tried
//! (2026-12-16): 1.5 ms a frame more in the Market and in the tunnel to Hyrule Field, as much as with no culling, against
//! 0.1 and none. Of what only the right eye is shown, the tests' random scenes lose 54, 74 and 81 % without this and 3, 7
//! and 9 % with it, at separations of 3, 6.5 and 10 %.

use crate::kernel::{Args, BOUNDS};

/// The cells the right eye's line of sight moves by at 1 m, for eyes `eye` metres apart: the grid's width in cells over
/// its width in metres there, from the x bounds' far ends. `None` (the game's depths stand) for a grid this does
/// not understand: its far width or its depth range not positive.
fn reach(a: &Args, eye: f32) -> Option<f32> {
    let last = if a.x_cnt > 0 { (a.grid_w as usize).min(a.x_cnt as usize) - 1 } else { 0 };
    let width = a.x_bounds.f32(last * BOUNDS + 12) - a.x_bounds.f32(8);
    let far = a.y_min + a.y_range;
    let r = eye * a.grid_w as f32 * far / width;
    (eye > 0.0 && width > 0.0 && a.y_min > 0.0 && a.y_range > 0.0 && r.is_finite()).then_some(r)
}

/// The depths of `a`'s grid, each cell as far as it must be for both eyes, for eyes `eye` metres apart; `None` when the
/// game's stand (no eye distance, or a grid not understood).
pub(crate) fn both_eyes(a: &Args, eye: f32) -> Option<Vec<f32>> {
    let reach = reach(a, eye)?;
    let (w, h) = (a.grid_w as usize, a.grid_h as usize);
    let own: Vec<f32> = (0..w * h).map(|i| a.heights.f32(i * 4)).collect();
    let distance = |d: f32| a.y_range.mul_add(d, a.y_min);
    let mut out = own.clone();
    for (row, out) in own.chunks_exact(w).zip(out.chunks_exact_mut(w)) {
        for (x, out) in out.iter_mut().enumerate() {
            *out = cell(&row[x..], reach, distance);
        }
    }
    Some(out)
}

/// One cell's depth: `row` is it and the cells to its right.
fn cell(row: &[f32], reach: f32, distance: impl Fn(f32) -> f32) -> f32 {
    let mut farthest = row[0];
    for (k, next) in row[1..].iter().enumerate() {
        // (the far plane, or a NaN, stays as the game has it; a NaN passed is no depth)
        if farthest >= 1.0 || farthest.is_nan() {
            break;
        }
        farthest = farthest.max(*next);
        // (k + 1 cells moved by the time it leaves `next`, from the cell's right edge and the farthest point)
        if reach <= distance(*next) * (k + 1) as f32 {
            break;
        }
    }
    farthest
}
