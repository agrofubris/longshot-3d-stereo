//! The depths made to hold for both eyes ([`crate::stereo`]): against random scenes whose exact answer is known (what the
//! right eye alone is shown is hidden no more, but for the few kinds of point the rule leaves, and the culling stays), on
//! rows made by hand and the game's, and at the hook: which depths the kernel gets with stereo on, off and switched off.

use super::{Case, HEIGHTS, OBJ, Path, TILES, args, case, f32s, guest_call, lifted_writes, put_f32, run};
use crate::kernel::{self, Args};
use crate::stereo::both_eyes;
use crate::{Mode, test_start};
use host_sys::fake;

/// The game's grid in Kakariko (2026-12-16): 32 cells, the near plane at 0.1 m, the far one at 25 km, the picture's half
/// width 0.829 m at 1 m.
const CELLS: usize = 32;
const NEAR: f32 = 0.1;
const DEEP: f32 = 24999.9;
const HALF: f32 = 0.829;

fn depth(z: f32) -> f32 {
    ((z - NEAR) / DEEP).min(1.0)
}

/// `rows` of view distances as a call with the game's frustum.
fn grid(rows: &[Vec<f32>]) -> Case {
    let mut c = case(1, CELLS as i32, rows.len() as i32, CELLS as i32, rows.len() as i32, 1, false);
    c.heights = f32s(&rows.iter().flatten().map(|z| depth(*z)).collect::<Vec<_>>());
    let edge = |i: usize, z: f32| (i as f32 / CELLS as f32 * 2.0 - 1.0) * HALF * z;
    for i in 0..CELLS {
        let b = [edge(i, NEAR), edge(i + 1, NEAR), edge(i, NEAR + DEEP), edge(i + 1, NEAR + DEEP)];
        c.xb[i * kernel::BOUNDS..i * kernel::BOUNDS + 16].copy_from_slice(&f32s(&b));
    }
    c
}

fn game_args(c: &mut Case) -> Args {
    let mut a = args(c);
    (a.y_min, a.y_range) = (NEAR, DEEP);
    a
}

/// One row of view distances as both eyes need it: view distances again, the far plane infinite.
fn row(z: &[f32], eye: f32) -> Vec<f32> {
    let mut c = grid(&[z.to_vec()]);
    let d = both_eyes(&game_args(&mut c), eye).expect("the game's grid");
    d.iter().map(|d| if *d >= 1.0 { f32::INFINITY } else { d * DEEP + NEAR }).collect()
}

fn near_to(a: f32, b: f32) -> bool {
    a == b || (a - b).abs() < 0.01 * b
}

/// A generator of its own, with bits enough for a scene.
struct Rng(u64);

impl Rng {
    fn f(&mut self, lo: f32, hi: f32) -> f32 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        lo + (hi - lo) * ((self.0 >> 40) as f32 / 16_777_216.0)
    }
    /// A distance, as likely in each octave.
    fn z(&mut self, lo: f32, hi: f32) -> f32 {
        self.f(lo.ln(), hi.ln()).exp()
    }
}

/// A flat piece seen from above: its two ends, across and along the view.
type Piece = [[f32; 2]; 2];

fn scene(r: &mut Rng) -> Vec<Piece> {
    let n = r.f(2.0, 8.0) as usize;
    (0..n)
        .map(|_| {
            let z = r.z(1.5, 80.0);
            let (c, half) = (r.f(-HALF, HALF) * z, r.f(0.02, 0.6) * z);
            let t = if r.f(0.0, 1.0) < 0.33 { r.f(-0.8, 0.8) } else { 0.0 };
            [[c - half * t.cos(), z - half * t.sin()], [c + half * t.cos(), z + half * t.sin()]]
        })
        .collect()
}

/// The nearest piece's distance along the line of sight of slope `u` from the eye at `ex`; infinite: none.
fn hit(s: &[Piece], ex: f32, u: f32) -> f32 {
    let mut best = f32::INFINITY;
    for [[x0, z0], [x1, z1]] in s {
        let den = u * (z1 - z0) - (x1 - x0);
        let z = ((x0 - ex) * (z1 - z0) - z0 * (x1 - x0)) / den;
        let t = if (x1 - x0).abs() > (z1 - z0).abs() { (ex + u * z - x0) / (x1 - x0) } else { (z - z0) / (z1 - z0) };
        if z > 0.05 && (0.0..=1.0).contains(&t) {
            best = best.min(z);
        }
    }
    best
}

/// The slope of the line of sight at `cells` from the left eye's picture's left edge.
fn slope(cells: f32) -> f32 {
    (cells / CELLS as f32 * 2.0 - 1.0) * HALF
}

/// The left eye's grid row, each cell's farthest distance, and whether the cell is all about as far.
fn seen(s: &[Piece]) -> (Vec<f32>, Vec<bool>) {
    let lines = 24;
    (0..CELLS)
        .map(|c| {
            let z = (0..lines).map(|k| hit(s, 0.0, slope(c as f32 + (k as f32 + 0.5) / lines as f32)));
            let (near, far) = z.fold((f32::INFINITY, 0.0f32), |(a, b), z| (a.min(z), b.max(z)));
            (far, near > far * 0.97)
        })
        .unzip()
}

/// Whether the rule may miss a point hidden in cell `x` of the row `left`: what the table does not tell, or what the rule
/// leaves (`crate::stereo`'s comment). Any other point missed is its fault.
fn may_miss(left: &[f32], even: &[bool], x: usize, reach: f32) -> bool {
    // (a cell with something near in it that does not fill it: what is farther may end behind that)
    if !even[x] {
        return true;
    }
    for j in 1.. {
        // (past the picture's right border; or a step to something farther, which may end just behind what is near)
        if x + j >= left.len() || !even[x + j] || left[x + j] > left[x + j - 1] * 1.03 {
            return true;
        }
        if reach <= left[x + j] * j as f32 {
            return false;
        }
    }
    false
}

#[test]
fn what_only_the_right_eye_sees_is_mostly_drawn_and_the_culling_stays() {
    let mut r = Rng(0x9e37_79b9_7f4a_7c15);
    // (a sliver the right eye sees, 3 pixels of a cell's 60 to each side at least)
    let sliver = 3.0 / 60.0;
    let cells = CELLS as f32;
    // (the separation, with the screen at 4 m; what the game's own grid hides at least of what the right eye alone is shown,
    // and what is hidden still at most: over 6000 scenes 0.54, 0.74, 0.81 and 0.030, 0.066, 0.09)
    for (strength, before, after) in [(0.03f32, 0.45f32, 0.045f32), (0.065, 0.65, 0.08), (0.10, 0.75, 0.11)] {
        let reach = strength * cells * 4.0;
        let eye = reach * 2.0 * HALF / cells;
        let (mut asked, mut game_hides, mut both_hide) = (0, 0, 0);
        let (mut neither, mut game_saves, mut both_save) = (0, 0, 0);
        for _ in 0..1500 {
            let s = scene(&mut r);
            let (left, even) = seen(&s);
            let both = row(&left, eye);
            for (a, b) in left.iter().zip(&both) {
                assert!(*b >= *a * 0.99, "a cell came nearer: {a} to {b}");
            }
            for _ in 0..400 {
                let (z, at) = (r.z(1.5, 200.0), r.f(sliver, cells - sliver));
                let x = at as usize;
                let in_right = at - reach / z;
                if hit(&s, 0.0, slope(at)) > z || in_right < 0.0 {
                    continue;
                }
                let sees = [at - sliver, at, at + sliver].map(|at| hit(&s, eye, (slope(at) * z - eye) / z) > z);
                let (game, now) = (z > left[x], z > both[x] * 1.01);
                if !sees.contains(&true) {
                    neither += 1;
                    game_saves += usize::from(game);
                    both_save += usize::from(now);
                } else if !sees.contains(&false) && in_right < cells * (1.0 - strength) {
                    // (shown: the packing leaves the right eye's last columns, the separation's width, out)
                    asked += 1;
                    game_hides += usize::from(game);
                    both_hide += usize::from(now);
                    assert!(
                        !now || may_miss(&left, &even, x, reach),
                        "{strength}: a point {z} m away at {at} is hidden; the left eye's cells there {:?}, made {:?}",
                        &left[x..],
                        &both[x..]
                    );
                }
            }
        }
        let part = |a: i32, b: i32| a as f32 / b as f32;
        let (game, both) = (part(game_hides as i32, asked), part(both_hide as i32, asked));
        let (saved, kept) = (part(game_saves as i32, neither), part(both_save as i32, neither));
        eprintln!(
            "separation {strength}: {asked} points shown to the right eye alone, hidden before {game:.3}, now {both:.4}; {neither} \
             neither sees, hidden before {saved:.3}, now {kept:.3}"
        );
        assert!(asked > 1000 && neither > 10_000, "{strength}: too few points: {asked}, {neither}");
        assert!(game > before, "{strength}: the game's grid hides only {game}: not the fault");
        assert!(both < after, "{strength}: {both} of what the right eye is shown is hidden");
        assert!(kept > 0.85, "{strength}: only {kept} of what neither eye sees is hidden ({saved} before)");
    }
}

#[test]
fn beside_a_near_post_what_shows_there_is_drawn_and_the_rest_hides_as_before() {
    // (eyes 0.5 m apart: the line of sight moves by 9.65 cells at 1 m, by 2.4 at the post's 4 m)
    let mut z = vec![40.0; CELLS];
    z[5..15].fill(4.0);
    let w = row(&z, 0.5);
    for (x, w) in w.iter().enumerate() {
        let want = if (5..12).contains(&x) { 4.0 } else { 40.0 };
        assert!(near_to(*w, want), "cell {x}: {w}, not {want}");
    }
    // (nothing is opened to the left of the post: the right eye sees no more there)
    let mut z = vec![4.0; CELLS];
    z[..15].fill(40.0);
    let w = row(&z, 0.5);
    assert!(w[15..].iter().all(|w| near_to(*w, 4.0)), "{w:?}");
}

#[test]
fn the_row_from_kakariko_is_opened_beside_the_post() {
    // (the place of the fault, 2026-12-16: the post and the house to 6 m, the cliff beyond; the eyes about 1 m apart)
    let mut z = vec![2.2, 2.3, 4.1, 4.3, 4.5, 4.6, 5.1, 5.5, 5.6, 6.0, 67.9, 63.1, 59.7, 53.0, 41.3, 49.8];
    z.extend([37.6, 37.1, 38.5, 41.2, 54.3, 32.0, 30.7, 29.6, 28.6, 27.6, 26.7, 26.1, 25.3, 24.5, 23.8, 22.9]);
    let w = row(&z, 1.0);
    assert!(w[6..10].iter().all(|w| near_to(*w, 67.9)), "the post's cells: {:?}", &w[..10]);
    // (the cliff hides as it did, but for its own neighbour's depth; the border's cell as the game has it)
    for x in 10..31 {
        assert!(near_to(w[x], z[x].max(z[x + 1])), "cell {x}: {} from {}", w[x], z[x]);
    }
    assert!(near_to(w[31], 22.9), "the border: {}", w[31]);
}

#[test]
fn nothing_is_made_without_an_eye_distance_or_for_a_grid_it_does_not_know() {
    let mut c = grid(&[vec![5.0; CELLS]]);
    assert!(both_eyes(&game_args(&mut c), 0.0).is_none(), "stereo off");
    assert!(both_eyes(&game_args(&mut c), f32::NAN).is_none(), "no number");
    let mut a = game_args(&mut c);
    a.y_min = -1.0;
    assert!(both_eyes(&a, 0.45).is_none(), "a near plane behind the eye");
    c.xb.fill(0);
    assert!(both_eyes(&game_args(&mut c), 0.45).is_none(), "no width");
    // (a NaN or the far plane stays what it is; a NaN beside a cell is passed)
    let mut c = grid(&[vec![5.0; CELLS]]);
    c.heights[4 * 4..5 * 4].copy_from_slice(&f32::NAN.to_le_bytes());
    c.heights[9 * 4..10 * 4].copy_from_slice(&1.25f32.to_le_bytes());
    let d = both_eyes(&game_args(&mut c), 0.45).unwrap();
    assert!(d[4].is_nan() && d[9] == 1.25 && d[8] == 1.25 && d[3] == depth(5.0), "{d:?}");
}

/// The hook's call with the near plane in front of the eye, and `c`'s answer on depths `d` (`None`: its own).
fn hook_case() -> Case {
    case(211, 16, 12, 32, 18, 4, true)
}

const HOOK_NEAR: f32 = 0.5;
const HOOK_DEEP: f32 = 100.0;

fn answer(c: &Case, eye: f32) -> (u32, Vec<u8>, Vec<u8>) {
    let mut c = c.clone();
    let mut a = args(&mut c);
    (a.y_min, a.y_range) = (HOOK_NEAR, HOOK_DEEP);
    let mut d = both_eyes(&a, eye);
    if let Some(d) = &mut d {
        // SAFETY: the vector lives until the kernel is done.
        a.heights = unsafe { kernel::Mem::new(d.as_mut_ptr().cast(), d.len() * 4) };
    }
    let out = kernel::run(&a, Path::detect()).expect("the kernel's");
    (out.pixel_count, c.tiles, c.mips)
}

fn hook(c: &Case) -> (u32, Vec<u8>, Vec<u8>) {
    let mut x = guest_call(c);
    put_f32(OBJ + 0x1d8, HOOK_NEAR);
    put_f32(OBJ + 0x1dc, HOOK_NEAR + HOOK_DEEP);
    assert_eq!(run("occ.raster", &mut x), 1);
    assert_eq!(fake::read(HEIGHTS, c.heights.len()), c.heights, "the game's own depths are not written");
    (x.x[8] as u32, fake::read(TILES, c.tiles.len()), fake::read(super::MIPS, c.mips.len()))
}

#[test]
fn the_hook_takes_the_renderers_eye_distance_and_its_switch() {
    let c = hook_case();
    let (game, both) = (answer(&c, 0.0), answer(&c, 2.5));
    assert!(game != both, "the case shows no difference");
    {
        let _g = test_start(Mode::On);
        assert!(hook(&c) == game, "stereo off: the game's bits");
        assert!(!fake::log_lines().iter().any(|l| l.1.contains("occ_raster: stereo")));
    }
    // (the switch, HOS_AB's side, and whose depths the kernel gets)
    for (switch, side, want, why) in [
        (None, None, &both, "stereo: both eyes'"),
        (Some("1"), None, &both, "=1"),
        (Some("0"), None, &game, "=0"),
        (Some("off"), None, &game, "=off"),
        (Some("0"), Some(1), &both, "HOS_AB's side 1 over =0"),
        (None, Some(0), &game, "HOS_AB's side 0"),
    ] {
        let _g = test_start(Mode::On);
        fake::set_stereo_cull_mm(2500);
        if let Some(v) = switch {
            fake::set_switch("HOS_STEREO_OCC_RASTER", v);
        }
        fake::set_ab("HOS_STEREO_OCC_RASTER", side);
        assert!(hook(&c) == *want, "{why}");
    }
}

#[test]
fn check_mode_compares_the_games_own_depths_in_stereo_too() {
    let c = hook_case();
    let want = super::reference_on(&c);
    let _g = test_start(Mode::Check);
    fake::set_stereo_cull_mm(2500);
    let mut x = guest_call(&c);
    assert_eq!(run("occ.raster", &mut x), 0);
    lifted_writes(&c, &want, &mut x);
    assert_eq!(run("occ.rasterEnd", &mut x), 0);
    assert_eq!(crate::CHECKED.load(core::sync::atomic::Ordering::Relaxed), 1);
    assert_eq!(crate::MISMATCHES.load(core::sync::atomic::Ordering::Relaxed), 0);
}
