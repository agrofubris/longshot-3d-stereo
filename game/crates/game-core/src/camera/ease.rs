//! Stereo 3D: the gameplay camera eased in before something comes between either eye and Link, as stereo games do.
//!
//! The game checks its own camera's line to Link alone, the left eye's, and moves it past what is in the way in one frame.
//! The right eye sits a third of a metre to the side: at the Market's fountain it was behind the stone, half its picture
//! covered, before the game's snap (the user's recordings, 2026-12-23). So here rays go from what the camera looks at to both
//! eyes, where they will be over the next [`AHEAD`] (from how the view turns and Link walks now), and the camera's distance
//! moves at the speed that has it clear in time; what the game still snaps is spread over a few frames, and the way out
//! again is slow. Along the camera's own line only: it looks where it looked, and with nothing coming it is the game's to
//! the bit. In play alone, with the camera on Link: no event, no aim, no mod's or free camera.
//!
//! The rays are asked on the main thread ([`step`], the acquire phase) and answered by the next; the view's site ([`view`])
//! moves the camera with the last answers. On unless HOS_STEREO_CLEARANCE_EASE=0
//! (the depth's easing with it) or HOS_STEREO_CAMERA_EASE=0 (the camera alone).

use std::sync::{Mutex, OnceLock};

use game_sites::MainThread;

use crate::rays::{self, Ask, Kind};

type V3 = [f64; 3];

/// When the rays look (seconds from now).
pub const AHEAD: [f64; 6] = [0.0, 0.1, 0.2, 0.35, 0.5, 0.7];
/// ... and no further round than this (radians): in Link's small house every wall was in what a quick turn would see, and the
/// camera stayed at 0.62 of the game's distance.
const ROUND: f64 = 0.55;
/// Kept clear in front of what a ray hits, and beside each eye (metres).
const MARGIN: f64 = 0.2;
const BESIDE: f64 = 0.1;
/// The camera is never brought nearer than this (metres), nor than this share of the game's distance (its framing).
const NEAREST: f64 = 0.9;
const LEAST: f64 = 0.5;
/// Link's own path is followed to this far before what he walks into (metres).
const WALK_MARGIN: f64 = 0.35;
/// What stands between the game's own camera and Link for this many looks (nearer than the camera by [`LET_BY`] metres) is
/// what the game lets stand there (furniture, a flower bed): it holds no eye back for the next [`LET_FOR`] ns.
const LET_AFTER: u32 = 4;
const LET_BY: f64 = 0.15;
const LET_FOR: i64 = 3_000_000_000;
/// The game's distance changing by more than this (log) in a 60th is a snap, not its own following.
const SNAP: f64 = 0.02;
/// The way out: its speed (log a second), and that for each unit still to go.
const OUT: f64 = 0.45;
const OUT_GAIN: f64 = 2.0;
/// How fast the speed itself changes (log a second, a second), and when it is pressing.
const GROW: f64 = 6.0;
const GROW_PRESSED: f64 = 45.0;
/// A snap of the game's is made up for as if this far away (seconds).
const CATCH: f64 = 0.10;

fn sub(a: V3, b: V3) -> V3 {
    core::array::from_fn(|i| a[i] - b[i])
}
fn along(a: V3, d: V3, k: f64) -> V3 {
    core::array::from_fn(|i| a[i] + d[i] * k)
}
fn length(a: V3) -> f64 {
    a.iter().map(|v| v * v).sum::<f64>().sqrt()
}
/// Yaw and pitch of `to - from` (radians).
fn angles(d: V3) -> (f64, f64) {
    (d[0].atan2(d[2]), d[1].atan2(d[0].hypot(d[2])))
}
fn turned(yaw: f64, pitch: f64) -> V3 {
    [yaw.sin() * pitch.cos(), pitch.sin(), yaw.cos() * pitch.cos()]
}
fn wrap(a: f64) -> f64 {
    (a + core::f64::consts::PI).rem_euclid(core::f64::consts::TAU) - core::f64::consts::PI
}

/// How far the camera may be from its pivot at a time from now, as a ray found.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Limit {
    /// Seconds from the view it was asked for.
    pub ahead: f64,
    /// Metres.
    pub reach: f64,
}

/// The camera's distance, eased (no game in it: the tests run it).
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct Ease {
    /// ln of the distance drawn, and of the game's last.
    now: f64,
    game: f64,
    speed: f64,
    on: bool,
    begun: bool,
}

impl Ease {
    /// The distance to draw with, the game's being `game`, `dt` seconds after the last, under `limits` found `age` seconds ago.
    pub fn step(&mut self, game: f64, limits: &[Limit], age: f64, dt: f64) -> f64 {
        let g = game.max(1e-3).ln();
        let was = core::mem::replace(&mut self.game, g);
        if !self.begun {
            *self = Self { now: g, game: g, begun: true, ..Self::default() };
            return game;
        }
        let dt = dt.clamp(1.0 / 480.0, 0.1);
        let snapped = (g - was).abs() > SNAP * dt * 60.0;
        // (what is in the way, nearest in time first: the speed that is clear of it by then)
        let (mut goal, mut need) = (g, 0.0f64);
        for l in limits {
            let r = l.reach.max(NEAREST).max(game * LEAST).min(game).ln();
            goal = goal.min(r);
            if r < self.now {
                need = need.min((r - self.now) / (l.ahead - age).max(CATCH));
            }
        }
        if !self.on {
            if goal > g - 0.01 && !snapped {
                self.now = g;
                return game;
            }
            self.on = true;
            // (from where the last frame was drawn: the game's snap starts here, not after it)
            self.now = was;
            self.speed = 0.0;
        }
        if g < self.now {
            need = need.min((g - self.now) / CATCH);
        }
        let want = if need < 0.0 { need } else { (OUT_GAIN * (goal - self.now)).clamp(0.0, OUT) };
        let grow = GROW + (GROW_PRESSED - GROW) * ((-need - 0.5) / 2.0).clamp(0.0, 1.0);
        self.speed += (want - self.speed).clamp(-grow * dt, grow * dt);
        let to = self.now + self.speed * dt;
        // (never past where it goes)
        self.now = if self.speed > 0.0 { to.min(goal.max(self.now)) } else { to.max(goal.min(self.now)) };
        if (self.now - g).abs() < 0.003 && goal > g - 0.01 {
            *self = Self { now: g, game: g, begun: true, ..Self::default() };
            return game;
        }
        self.now.exp()
    }
}

/// What the camera looks at, eased with it: the game places it over Link by the camera's distance, so it snaps too (at the
/// fountain 5 cm in the frame of the snap, some 5 mm a frame around it: the small jump left, the user, 2026-12-24).
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct Hold {
    was: V3,
    step: V3,
    /// Where it is drawn less where the game has it, and its speed.
    off: V3,
    speed: V3,
    /// The last step was a snap.
    snapped: bool,
    begun: bool,
}

/// A step of it (metres in a 60th) that much unlike the one before is a snap.
const HOLD_SNAP: f64 = 0.010;
/// ... when it was all but still until then, no further than this in a 60th (metres), and the snap is no longer than [`HOLD_MOST`].
/// Anything else is the game moving its view (back from the fishing pond's tank, 8 m/s and slowing: every frame of it was taken for a
/// snap, and the camera went 1.2 m off and stayed there, masterotaku, 2026-12-24).
const HOLD_CALM: f64 = 0.012;
/// What is held is never more than this (metres): the fountain's snap was 0.052.
const HOLD_MOST: f64 = 0.10;
/// How fast what is held is let go (a critical spring's, a second): 5 cm at 4 mm a frame at most.
const HOLD_RATE: f64 = 12.0;

impl Hold {
    /// What to add to `at`, the point's place over Link's feet; `on`: the camera is being eased.
    pub fn step(&mut self, at: V3, on: bool, dt: f64) -> V3 {
        let dt = dt.clamp(1.0 / 480.0, 0.1);
        if !core::mem::replace(&mut self.begun, true) {
            self.was = at;
            return [0.0; 3];
        }
        let step = sub(at, self.was);
        self.was = at;
        let odd = sub(step, self.step);
        let frames = dt * 60.0;
        let calm = length(self.step) <= HOLD_CALM * frames;
        // (one frame alone: a second one in a row is how it moves now)
        self.snapped = on && !self.snapped && calm && (HOLD_SNAP * frames..=HOLD_MOST).contains(&length(odd));
        if self.snapped {
            // (drawn on as it was going; its own step stays what it was)
            self.off = sub(self.off, odd);
        } else {
            self.step = step;
        }
        let far = length(self.off);
        if far > HOLD_MOST {
            self.off = self.off.map(|v| v * HOLD_MOST / far);
        }
        for i in 0..3 {
            let a = -HOLD_RATE * HOLD_RATE * self.off[i] - 2.0 * HOLD_RATE * self.speed[i];
            self.speed[i] += a * dt;
            self.off[i] += self.speed[i] * dt;
        }
        if length(self.off) < 2e-4 && length(self.speed) < 5e-3 {
            (self.off, self.speed) = ([0.0; 3], [0.0; 3]);
        }
        self.off
    }
}

/// The game's view as last built, and how it moves.
#[derive(Debug, Clone, Copy, Default)]
struct Seen {
    pivot: V3,
    yaw: f64,
    pitch: f64,
    distance: f64,
    at: i64,
    yaw_rate: f64,
    pitch_rate: f64,
    walk: V3,
}

/// A ray asked: what for, and the camera's distance and the ray's length it was asked with.
#[derive(Debug, Clone, Copy)]
struct Look {
    slot: usize,
    ahead: f64,
    full: f64,
    length: f64,
    /// The game's own camera, now.
    own: bool,
    /// Link's way, not an eye.
    walk: bool,
}

#[derive(Debug, Default)]
struct State {
    seen: Option<Seen>,
    ease: Ease,
    hold: Hold,
    /// The last view's answer.
    moved: V3,
    asked: Vec<Look>,
    /// How far ahead of Link's walk is free (metres), as the last look found.
    free: f64,
    /// What the game lets stand before its camera: the body, the looks it was there, and until when it counts.
    let_by: Vec<(u64, u32, i64)>,
    asked_for: i64,
    limits: Vec<Limit>,
    limits_for: i64,
}

static STATE: Mutex<State> = Mutex::new(State {
    seen: None,
    ease: Ease { now: 0.0, game: 0.0, speed: 0.0, on: false, begun: false },
    hold: Hold { was: [0.0; 3], step: [0.0; 3], off: [0.0; 3], speed: [0.0; 3], snapped: false, begun: false },
    moved: [0.0; 3],
    asked: Vec::new(),
    free: f64::INFINITY,
    let_by: Vec::new(),
    asked_for: 0,
    limits: Vec::new(),
    limits_for: 0,
});

/// Whether the switches ask for it.
#[must_use]
pub fn wanted() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| {
        let with = host_sys::paths::switch_on_or("HOS_STEREO_CLEARANCE_EASE", true);
        host_sys::paths::switch_on_or("HOS_STEREO_CAMERA_EASE", with)
    })
}

/// (HOS_STEREO_CONV_TRACE=1: each view's line too)
fn tracing() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| host_sys::paths::switch_on("HOS_STEREO_CONV_TRACE"))
}

/// The right eye's place beside the camera, in metres (the renderer's: a tenth more and 2 cm in what it tells the culling).
fn eye_distance() -> f64 {
    let mm = f64::from(host_sys::features::stereo_cull_mm());
    ((mm / 1000.0 - 0.02) / 1.1).clamp(0.0, 1.5)
}

/// Where what the camera looks at is over Link's feet, when it looks at him from outside him: over his feet, and not at his eye.
fn over_link(pivot: V3, distance: f64) -> Option<V3> {
    let d = sub(pivot, super::link_now()?.0);
    (d[0].hypot(d[2]) < 1.2 && (-0.5..3.0).contains(&d[1]) && distance > 1.0).then_some(d)
}

/// The view's site: how far the camera goes from where the game has it (metres), the game's view being `eye` and `target`;
/// `None`: the game's own. It looks the same way.
pub fn view(eye: V3, target: V3) -> Option<V3> {
    if !wanted() || eye_distance() <= 0.0 {
        return None;
    }
    let mut s = crate::lock(&STATE);
    let out = sub(eye, target);
    let distance = length(out);
    let over = over_link(target, distance).filter(|_| crate::state::event() != Some(true));
    let Some(over) = over else {
        s.seen = None;
        s.ease = Ease::default();
        s.hold = Hold::default();
        s.limits.clear();
        return None;
    };
    let now = host_sys::time::now_ns();
    let (yaw, pitch) = angles(out);
    let mut seen = Seen { pivot: target, yaw, pitch, distance, at: now, ..Seen::default() };
    let mut dt = 1.0 / 60.0;
    match s.seen {
        // (a view built twice in a frame: the same again)
        Some(w) if now - w.at < 2_000_000 => return (s.moved != [0.0; 3]).then_some(s.moved),
        Some(w) if now - w.at < 250_000_000 && length(sub(target, w.pivot)) < 2.0 && wrap(yaw - w.yaw).abs() < 0.5 => {
            dt = (now - w.at) as f64 * 1e-9;
            let mix = |was: f64, new: f64| was + (new - was) * 0.35;
            seen.yaw_rate = mix(w.yaw_rate, wrap(yaw - w.yaw) / dt);
            seen.pitch_rate = mix(w.pitch_rate, (pitch - w.pitch) / dt);
            seen.walk = core::array::from_fn(|i| mix(w.walk[i], (target[i] - w.pivot[i]) / dt));
        }
        _ => {
            s.ease = Ease::default();
            s.hold = Hold::default();
            s.limits.clear();
        }
    }
    s.seen = Some(seen);
    let age = (now - s.limits_for) as f64 * 1e-9;
    if age > 0.25 {
        s.limits.clear();
    }
    let State { ease, hold, limits, .. } = &mut *s;
    let drawn = ease.step(distance, limits, age, dt);
    let held = hold.step(over, ease.on, dt);
    if tracing() {
        let near = limits.iter().map(|l| format!("{:.2}@{:.2}", l.reach.min(99.0), l.ahead)).collect::<Vec<_>>().join(" ");
        host_sys::log::info(&format!(
            "stereo: camera ease: game {distance:.3} drawn {drawn:.3} speed {:.2} on {} turn {:.2} rad/s walk {:.2} m/s limits {near} | pivot {:.4} {:.4} {:.4} yaw {:.4} pitch {:.4} held {:.4} {:.4} {:.4}",
            ease.speed, i32::from(ease.on), seen.yaw_rate, length(seen.walk), target[0], target[1], target[2],
            yaw.to_degrees(), pitch.to_degrees(), held[0], held[1], held[2]
        ));
    }
    s.moved = along(held, out, drawn / distance - 1.0);
    (s.moved != [0.0; 3]).then_some(s.moved)
}

/// The acquire phase's step: the answers taken, the next rays asked.
pub fn step(main: &MainThread) {
    if !wanted() {
        return;
    }
    let mut s = crate::lock(&STATE);
    if !s.asked.is_empty() {
        let mut found = Vec::new();
        let mut answers = Vec::new();
        let mut whole = true;
        for look in core::mem::take(&mut s.asked) {
            if let Some(a) = rays::take(main, look.slot) {
                answers.push((look, a));
            } else {
                rays::cancel(main, look.slot);
                whole = false;
            }
        }
        let now = host_sys::time::now_ns();
        s.let_by.retain(|b| b.2 > now);
        // (the game's own camera first: what it lets by holds no eye back)
        for (look, a) in answers.iter().filter(|(l, a)| l.own && a.hit == Some(true) && a.body != 0) {
            if f64::from(a.distance) < look.full - LET_BY {
                match s.let_by.iter_mut().find(|b| b.0 == a.body) {
                    Some(b) => (b.1, b.2) = (b.1 + 1, now + LET_FOR),
                    None => s.let_by.push((a.body, 1, now + LET_FOR)),
                }
            }
        }
        for (look, a) in &answers {
            let hit = a.hit == Some(true) && !a.inside && a.distance.is_finite();
            let at = f64::from(a.distance);
            if look.walk {
                s.free = if hit { (at - WALK_MARGIN).max(0.0) } else { f64::INFINITY };
                continue;
            }
            let passes = s.let_by.iter().any(|b| b.0 == a.body && b.1 >= LET_AFTER);
            // (the eye's own line, the camera's distance in proportion)
            let reach = if hit && !passes { ((at - MARGIN) / look.length * look.full).max(NEAREST) } else { f64::INFINITY };
            found.push(Limit { ahead: look.ahead, reach });
        }
        if whole && !found.is_empty() {
            s.limits = found;
            s.limits_for = s.asked_for;
        }
    }
    let Some(v) = s.seen.filter(|v| host_sys::time::now_ns() - v.at < 100_000_000) else {
        rays::idle(main);
        return;
    };
    let aside = eye_distance();
    if aside <= 0.0 {
        return;
    }
    s.asked_for = v.at;
    #[allow(clippy::cast_possible_truncation, reason = "a place in a map, within 100 km: a float's")]
    let ask = |from: V3, to: V3| {
        let kinds = Kind::Ground.bit() | Kind::Object.bit();
        rays::ask(main, &Ask { kinds, ..Ask::scenery(from.map(|v| v as f32), to.map(|v| v as f32)) })
    };
    let pace = length(v.walk);
    if pace > 0.2 {
        let way = v.walk.map(|w| w / pace);
        if let Some(slot) = ask(v.pivot, along(v.pivot, way, pace * AHEAD[AHEAD.len() - 1] + WALK_MARGIN)) {
            s.asked.push(Look { slot, ahead: 0.0, full: 0.0, length: 1.0, own: false, walk: true });
        }
    } else {
        s.free = f64::INFINITY;
    }
    // (a quick turn: the same looks, closer in time)
    let sooner = (ROUND / (v.yaw_rate.abs() * AHEAD[AHEAD.len() - 1]).max(1e-6)).min(1.0);
    for ahead in AHEAD.map(|t| t * sooner) {
        let gone = if pace > 0.2 { (pace * ahead).min(s.free) / pace } else { 0.0 };
        let pivot = along(v.pivot, v.walk, gone);
        let yaw = v.yaw + v.yaw_rate * ahead;
        let pitch = (v.pitch + v.pitch_rate * ahead).clamp(-1.5, 1.5);
        let eye = along(pivot, turned(yaw, pitch), v.distance);
        // (right of a camera that looks along minus its place: the actors' x is on the left of a view along +z)
        let right = [yaw.cos(), 0.0, -yaw.sin()];
        for by in [if ahead == 0.0 { 0.0 } else { -BESIDE }, aside + BESIDE] {
            let to = along(eye, right, by);
            let line = sub(to, pivot);
            let length = length(line);
            let to = along(to, line, MARGIN / length);
            if let Some(slot) = ask(pivot, to) {
                s.asked.push(Look { slot, ahead, full: v.distance, length, own: ahead == 0.0 && by == 0.0, walk: false });
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const DT: f64 = 1.0 / 60.0;

    /// A turn at the fountain: the game's distance 4.12 m, then `to` at frame 120 in one frame. The fastest change of the
    /// distance drawn (log a frame) and of that change, with what is coming seen or not, and the last distance.
    fn turn(to: f64, seen: bool) -> (f64, f64, f64) {
        let (mut e, mut was, mut fast, mut step, mut jerk) = (Ease::default(), 4.12f64, 0.0f64, 0.0f64, 0.0f64);
        for i in 0..400 {
            let game = if i < 120 { 4.12 } else { to };
            let away = f64::from(120 - i) * DT;
            let limits: Vec<Limit> = AHEAD
                .iter()
                .map(|&ahead| Limit { ahead, reach: if seen && (ahead >= away) { to } else { f64::INFINITY } })
                .collect();
            let d = e.step(game, &limits, 0.0, DT);
            let s = (d / was).ln();
            (fast, jerk) = (fast.max(s.abs()), jerk.max((s - step).abs()));
            (was, step) = (d, s);
        }
        (fast, jerk, was)
    }

    #[test]
    fn a_snap_that_was_seen_coming_is_eased_into() {
        let snap = (4.12f64 / 2.6).ln();
        let (fast, jerk, last) = turn(2.6, true);
        assert!(fast < 0.08 * snap && jerk < 0.013, "{fast} {jerk} of {snap}");
        assert!((last - 2.6).abs() < 1e-9, "the game's own in the end: {last}");
        // (unseen: spread, not in one frame)
        let (fast, _, last) = turn(2.6, false);
        assert!(fast < 0.2 * snap && (last - 2.6).abs() < 1e-9, "{fast} {last}");
    }

    #[test]
    fn with_nothing_coming_it_is_the_games_to_the_bit() {
        let mut e = Ease::default();
        for i in 0..600 {
            let game = 3.6 + 0.6 * (f64::from(i) * 0.02).sin();
            let d = e.step(game, &[Limit { ahead: 0.35, reach: f64::INFINITY }, Limit { ahead: 0.0, reach: 5.0 }], 0.0, DT);
            assert_eq!(d.to_bits(), game.to_bits(), "frame {i}");
        }
    }

    #[test]
    fn what_it_looks_at_never_snaps_with_it() {
        // (the fountain's own steps, metres: 5 mm a frame, 52 in the snap's)
        let run = |on: bool| {
            let (mut h, mut at, mut was, mut fast) = (Hold::default(), 1.2f64, 1.2f64, 0.0f64);
            for i in 0..240 {
                at -= if i == 60 { 0.052 } else if (40..90).contains(&i) { 0.005 } else { 0.0 };
                let drawn = at + h.step([0.0, at, 0.0], on, DT)[1];
                fast = fast.max((drawn - was).abs());
                was = drawn;
            }
            (fast, was - at)
        };
        let (fast, left) = run(true);
        assert!(fast < 0.0105 && left.abs() < 1e-12, "{fast} {left}");
        assert!(run(false).0 > 0.05, "not eased, the game's own");
    }

    #[test]
    fn the_games_own_move_of_its_view_is_not_held() {
        // (the most it is held off, and what is left when it has stood still for a second, the easing on from frame `on`)
        let run = |steps: &[f64], on: usize| {
            let (mut h, mut at, mut most, mut last) = (Hold::default(), 0.0f64, 0.0f64, 0.0f64);
            for i in 0..steps.len() + 60 {
                at += steps.get(i).copied().unwrap_or(0.0);
                last = h.step([at, 1.2, 0.0], i >= on, DT)[0].abs();
                most = most.max(last);
            }
            (most, last)
        };
        // the view's way back from the tank, metres a frame (his save, run fish-2)
        let tank = [0.183, 0.170, 0.155, 0.137, 0.119, 0.099, 0.079, 0.057, 0.034, 0.011, 0.0];
        for on in 0..tank.len() {
            let (most, last) = run(&tank, on);
            assert!(most <= 0.04 && last < 1e-3, "on from {on}: {most} {last}");
        }
        // one long jump, and the easing on in the very next frame: it stayed 9 m off for as long as it was on
        for jump in [0.02, 0.3, 1.0, 1.9] {
            for on in 0..4 {
                let (most, last) = run(&[0.0, jump], on);
                assert!(most <= HOLD_MOST && last < 1e-3, "{jump} on from {on}: {most} {last}");
            }
        }
        // jumps in every frame, any way: never past what a snap may be
        let shaken: Vec<f64> = (0..200).map(|i| 0.09 * f64::from(i * 7919 % 13 - 6) / 6.0).collect();
        assert!(run(&shaken, 0).0 <= HOLD_MOST + 1e-9);
    }

    #[test]
    fn it_goes_out_again_slowly_and_never_past() {
        let mut e = Ease::default();
        let mut was = 4.0;
        for i in 0..900 {
            let near = [Limit { ahead: 0.0, reach: if i < 200 { 2.0 } else { f64::INFINITY } }];
            let d = e.step(4.0, &near, 0.0, DT);
            assert!((0.5..=4.0 + 1e-9).contains(&d) && (d / was).ln() <= OUT * DT + 0.0031, "frame {i}: {was} {d}");
            if i == 199 {
                assert!((d - 2.0).abs() < 0.05, "in by then: {d}");
            }
            was = d;
        }
        assert_eq!(was.to_bits(), 4.0f64.to_bits());
    }
}
