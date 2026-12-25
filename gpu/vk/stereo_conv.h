// (stereo, milestone 5; the calm controller, 2026-12-07) Automatic convergence: the
// distance the screen sits at. In this camera model (view mode) the right camera moves 2k conv / P00 and the packing adds a
// constant 2k: a point at depth z has a disparity of about k (1 - conv / z) of the picture's width. Infinity stays at +k
// whatever conv is; conv moves the near things, the subject first. So conv moves rarely, slowly and never for a passer-by:
//   - the subject: Link's depth along the view (vk_stereo_eyes.cpp: his position from the host while no event plays, the
//     frame's own view matrix), each frame; while there is none (a cutscene, first person, before play) the depth grid's: the
//     10th percentile of its centre's distances (fewer than 4 samples, the sky or a menu: the fixed default), the median of
//     the last 5. Clamped to [max(2 near, 0.5), 60];
//   - a dead band: nothing moves while the subject's disparity is within kBand of the width (0.15 %);
//   - a dwell: the target outside the band, on one side, for kDwellSubject (0.25 s; the grid's kDwellGrid, 0.5 s, and 1.5 s
//     to come nearer) before it moves: something crossing the view does not move it, nor a fairy circling close to the
//     camera in a cutscene (Saria's); a cut still takes the new shot at once;
//   - the motion: in log distance, its speed capped so that the subject's disparity changes at most kRate of the width a
//     second (0.8 %), more while Link's error is large (a camera pushed in on him; never on the grid's), its acceleration
//     capped and braking so as never to overshoot; it stops once within kRelease of the band;
//   - a camera cut: the separation drops to 0 (gain) until the new shot's first subject or measurement (45 frames at most),
//     which the convergence takes at once; then the gain comes back over 15 frames. In a cutscene (nobody to follow, the
//     grid's measurement taken) it comes back at once, and a measurement with too few samples is not taken: the user saw the
//     right eye's picture slide after every cutscene cut, the fade, then the screen pulled 41 to 33 m in its last 3 frames by
//     the clearance cap as the separation grew (the Deku Tree's intro, 2026-12-21; "gameplay must stay as it is": play's
//     cuts keep the fade). HOS_STEREO_CONV_INSTANT=0: the fade there too, as before;
//   - someone small close to the camera as the shot opens (a cutscene's: no Link to follow). The grid's 10th percentile is
//     the scenery behind: in the Deku Tree's intro it was 23 m with Navi at 1.6 m on 5 to 11 of the 216 samples, and as the
//     separation came back she slid 87 % of the width out of the right eye's picture (2026-12-19). When the 4th nearest
//     sample would come out of the screen by more than kNearPop, the cut takes its distance and follows it until it has been
//     gone for kNearLost. At a cut only: something that comes close within a shot (Saria's fairy) stays a passer-by. The
//     screen sits kNearOut behind them, not at them, so that they still come out a little (about 3 % of the width at 6.5 %);
//   - someone too small for that (as the same intro's next shot opens, Navi at 4 m on one sample of the whole grid's 384, the
//     rest from 24 m on: the screen went to 35 m, she came out by half the width, and it swung to 8 m in 2 s): the nearest
//     sample alone, if the grid's distance is kLoneTimes its own, taken the same way while the separation is still small
//     after the cut (kLoneGain; an instant cut's first kLoneFrames frames), and followed the same way;
//   - a wide shot of a cutscene (nobody to follow): past kWide the screen goes out by a power of the rest, the Wide cutscene
//     shots row's share (50 %, the default, the square root: 45 m gives 21; 100 % all the way; 0 % stops at kWide), so the eyes
//     are not drawn over a metre apart and far scenery keeps its size. The Deku Tree's shots in the intro sat at 14 to 46 m, the
//     eyes 0.66 to 1.24 m apart at 3 % (oneup03's report, 2026-12-25). What the rules above decide goes by the true distances;
//     only where the screen goes changes;
//   - a close pass within a shot (nobody to follow), off unless HOS_STEREO_CONV_PASS=1: the background's depth jumped with it,
//     6.5 to 1.6 % in 12 frames at Link's house, seen as a switch of the convergence (the user, 2026-12-19), and a share slow
//     enough not to show comes too late for her. The convergence stays calm, the separation gives way (ease). Navi flying
//     past the camera in the Deku Tree's intro came out by 30 to 76 % of the width and left the right eye's picture
//     (2026-12-19). While the 4th nearest sample would come out by more than kPassPop, or those as near as it would leave the
//     right eye's picture by its left side, the separation is scaled so that they don't, by kPassFloor at most; it comes back
//     slowly. What sits at the screen does not move. The second reason for kPassMost a pass only: scenery at the picture's
//     left would keep the shot flat. Saria's fairy comes out by 22 % at most, inside the picture: nothing is done
// No feedback loop: the left eye is the game's own camera, so neither the subject nor the grid moves with the convergence.
// Rules only, no Vulkan: tests/test_stereo_conv.py runs them.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace mkwvk {

/// A window depth value to a distance in front of the camera under a row-major projection p whose w row is 0 0 -1 0 (clip
/// w = -z): ndc = (p[10] z + p[11]) / -z, so -z = p[11] / (ndc + p[10]). minus_w: NVN's default depth mode, ndc -1 at the
/// near plane, which the vertex stages turn into Vulkan's 0..1 (vk_shader.cpp convert_depth_mode): ndc = 2 depth - 1. Its
/// projection's terms fit the other mode too (-1.0002, -0.2 is a near plane of 0.1 here or 0.2 there), so the mode must
/// be the host's: read as 0..1, Hyrule Field's distances came out twice the ones the eyes' disparities give. Forward and
/// reversed depth alike. 0: no distance (the sky's or a clear's depth, at 0 or 1, or a value the projection cannot give)
inline float stereo_depth_distance(float depth, float p10, float p11, bool minus_w = false) {
    if (!(depth > 1e-7f) || !(depth < 0.99999f)) return 0.0f;
    const float ndc = minus_w ? 2.0f * depth - 1.0f : depth;
    const float d = p11 / (ndc + p10);
    return std::isfinite(d) && d > 0.0f ? d : 0.0f;
}
/// The near plane's distance under that projection: where the depth is 0 (forward) or 1 (reversed); 0 if neither is in front
inline float stereo_near_distance(float p10, float p11, bool minus_w = false) {
    const float n0 = minus_w ? -1.0f : 0.0f;   // (the ndc at depth 0)
    float a = std::fabs(n0 + p10) > 1e-12f ? p11 / (n0 + p10) : 0.0f;   // (depth 0)
    float b = std::fabs(1.0f + p10) > 1e-12f ? p11 / (1.0f + p10) : 0.0f;   // (depth 1)
    if (!(a > 0.0f) || !std::isfinite(a)) a = 0.0f;
    if (!(b > 0.0f) || !std::isfinite(b)) b = 0.0f;
    return a && b ? std::min(a, b) : a ? a : b;
}

struct StereoConv {
    static constexpr float kDefault = 5.0f, kMax = 60.0f, kPercentile = 0.1f, kBulkPercentile = 0.25f;
    static constexpr float kWide = 10.0f;       // (metres: a cutscene's shot farther than this is a wide one; the close shots measured sit at 1 to 7.3)
    static constexpr int kMinSamples = 4, kMedian = 5, kRampFrames = 15, kWaitMax = 45;
    static constexpr float kBand = 0.0015f;       // (the dead band: the subject's disparity error, of the width)
    static constexpr float kRelease = 0.3f;       // (moving stops within this share of the band)
    static constexpr float kDwellSubject = 0.25f, kDwellGrid = 0.5f;   // (seconds outside the band before it moves)
    static constexpr float kDwellGridNear = 1.5f;   // (the grid's, to come nearer for a small passer-by: a fairy circling close is let pass)
    static constexpr float kDwellGridNearBulk = 0.35f;   // (the grid's, to come nearer when bulk foreground >= 25% of the frame is closer)
    static constexpr float kRate = 0.008f;        // (the subject's disparity change, of the width a second, at most...)
    static constexpr float kRateErr = 0.01f, kRateGain = 1.0f;   // (...plus this per second for each unit of error past 1 %)
    static constexpr float kRateGridNearErr = 0.004f, kRateGridNearGain = 2.5f;   // (cutscene near-side catch-up so foreground pop-out settles fast)
    static constexpr int kNearCells = 4;           // (the close one at a cut: at least this many samples as near as it)
    static constexpr float kNearPop = 0.10f;      // (...which the grid's distance would bring out by more than this, of the width)
    static constexpr float kNearLost = 0.5f;      // (seconds without it before the grid is followed again)
    static constexpr float kNearOut = 1.45f;      // (...the screen this many times as far as they are: out by 0.45 of the separation)
    static constexpr float kLoneTimes = 5.0f, kLoneGain = 0.5f;   // (one sample alone: the grid's distance at least this many times its own; until the gain is this)
    static constexpr int kLoneFrames = 8;   // (...or, after an instant cut, for this many frames: the fade's kLoneGain)
    static constexpr float kPassPop = 0.25f;      // (a close pass: nothing comes out by more than this, of the width)
    static constexpr float kPassEdge = 0.04f;     // (...nor, from kPassInside of the left eye's picture on, nearer than this to the right one's left side)
    static constexpr float kPassInside = 0.12f;
    static constexpr float kPassFloor = 0.25f, kPassMost = 3.0f;   // (the separation's least share; seconds the side is kept)
    static constexpr float kPassIn = 7.5f, kPassHold = 0.33f, kPassOut = 1.0f;   // (the share's speed down, a second; its wait; its speed back)
    static constexpr float kGain = 3.0f;          // (the wanted speed: the log error times this, a second)
    static constexpr float kAccel = 4.0f;         // (the speed reaches its cap in a quarter of a second)
    float conv = kDefault;      // (what the right eye's camera uses this frame)
    float gain = 1.0f;          // (times the separation: 0 after a cut, back over kRampFrames)
    float pop_out = 1.0f;
    std::vector<float> targets;      // (the grid's last kMedian 10th-percentile measurements)
    std::vector<float> bulk_targets; // (the grid's last kMedian 25th-percentile measurements: real foreground vs small passer-by)
    float subject = 0.0f;       // (the subject's depth this frame, clamped; 0: none)
    bool near_on = true;        // (HOS_STEREO_CONV_NEAR: 0, the close one at a cut is not looked for, as before)
    bool nobody = false;        // (no Link to follow this frame: a cutscene)
    std::vector<float> nears;   // (the close one's last kMedian distances while it is followed; empty: none)
    float near_gone = 0.0f;     // (seconds since a measurement last saw it)
    float lone = 0.0f;          // (the whole grid's nearest sample, for the next measurement; 0: none)
    float sep = 0.04f;          // (the separation k of the last step)
    uint64_t near_cuts = 0;     // (for the log: the cuts that took one)
    bool pass_on = false;       // (HOS_STEREO_CONV_PASS=1: the separation gives way to a close pass)
    float wide = 1.0f;          // (the Wide cutscene shots row, 0 to 1: how much of the way past kWide a cutscene's screen goes; 1: all of it)
    float plane = 0.0f;         // (the distance this frame's screen sits at, trimmed and capped; 0: conv, until the next frame)
    float ease = 1.0f;          // (times the separation, with gain: a close pass)
    float pass_want = 1.0f, pass_hold = 0.0f, side_for = 0.0f;   // (the share asked for; seconds left before it comes back; seconds the side has asked)
    bool side_asks = false;
    uint64_t passes = 0;        // (for the log)
    float lo = 0.5f;            // (the near clamp: max(2 near, 0.5) from the last measurement)
    float vel = 0.0f;           // (d ln(conv) / dt, a second)
    float outside = 0.0f;       // (seconds the target has stayed outside the band on one side)
    int side = 0;
    bool moving = false;
    bool after_cut = false;     // (waiting for the new shot's first subject or measurement)
    int waited = 0;
    bool instant_on = true;     // (HOS_STEREO_CONV_INSTANT: 0, a cutscene's cut fades in as play's does)
    bool instant = false;       // (this shot was taken at a cutscene's cut: its separation back at once)
    int opened = 0;             // (frames since the shot was taken)
    uint64_t measurements = 0, cuts = 0, subject_frames = 0;
    float last_measure = 0.0f;  // (for the log: the latest raw measurement, 0 for none)

    /// A cut: the separation off until the new shot is seen
    void cut() {
        gain = 0.0f, after_cut = true, waited = 0, cuts++, instant = false;
        targets.clear(), bulk_targets.clear(), vel = 0.0f, outside = 0.0f, side = 0, moving = false;
        nears.clear(), near_gone = 0.0f;
        ease = pass_want = 1.0f, pass_hold = side_for = 0.0f, side_asks = false;
    }
    void take(float t) {   // (a cut's first sight: at once)
        conv = t, plane = 0.0f, after_cut = false, vel = 0.0f, outside = 0.0f, side = 0, moving = false, opened = 0;
    }
    /// Where a cutscene's shot at distance d puts the screen: d itself up to kWide, the row's power of the rest past it
    float shot_plane(float d) const {
        return wide < 1.0f && nobody && d > kWide ? kWide * std::pow(d / kWide, wide) : d;
    }
    /// The whole grid, its edges too, before the measurement of its middle: the nearest sample
    void see_lone(const float* dist, int n) {
        lone = 0.0f;
        for (int i = 0; i < n; i++)
            if (dist[i] > 0.0f && std::isfinite(dist[i]) && (!(lone > 0.0f) || dist[i] < lone)) lone = dist[i];
    }
    /// A grid read back: its distances (0s left out); near: the projection's near plane
    void measure(const float* dist, int n, float near_plane) {
        std::vector<float> d;
        d.reserve((size_t)std::max(n, 0));
        for (int i = 0; i < n; i++)
            if (dist[i] > 0.0f && std::isfinite(dist[i])) d.push_back(dist[i]);
        measurements++;
        lo = std::max(2.0f * near_plane, 0.5f);
        float t, tb, tn = 0.0f;
        if ((int)d.size() < kMinSamples) {
            t = tb = kDefault;
            last_measure = 0.0f;
        } else {
            std::sort(d.begin(), d.end());
            t = d[std::min(d.size() - 1, (size_t)(kPercentile * (float)d.size()))] * pop_out;
            tb = d[std::min(d.size() - 1, (size_t)(kBulkPercentile * (float)d.size()))] * pop_out;
            last_measure = t;
            tn = d[kNearCells - 1] * pop_out;
        }
        t = std::clamp(t, lo, kMax);
        tb = std::clamp(tb, lo, kMax);
        targets.push_back(t);
        if ((int)targets.size() > kMedian) targets.erase(targets.begin());
        bulk_targets.push_back(tb);
        if ((int)bulk_targets.size() > kMedian) bulk_targets.erase(bulk_targets.begin());
        auto comes_out = [&](float z) { return near_on && nobody && z > 0.0f && sep * (t / std::clamp(z, lo, kMax) - 1.0f) > kNearPop; };
        bool close = comes_out(tn);
        if (!close && tn > 0.0f && comes_out(lone * pop_out) && t > kLoneTimes * lone * pop_out) close = true, tn = lone * pop_out;
        const bool opening = after_cut || (close && nears.empty() && (instant ? opened < kLoneFrames : gain < kLoneGain));   // (the shot's first frames: what comes close is taken at once)
        // (a cutscene's cut: a grid with too few samples (black, the sky, a fade) is not the shot; flat until one is)
        const bool scene_cut = after_cut && instant_on && nobody && !(subject > 0.0f);
        if (scene_cut && (int)d.size() < kMinSamples) return;
        lone = 0.0f;
        tn = std::min(std::clamp(tn * kNearOut, lo, kMax), t);
        if (opening && !(subject > 0.0f)) {
            take(shot_plane(close ? tn : t)), targets.assign(1, t), bulk_targets.assign(1, tb);
            if (scene_cut) instant = true;
            if (close) nears.assign(1, tn), near_gone = 0.0f, near_cuts++;
        } else if (close && !nears.empty()) {
            nears.push_back(tn), near_gone = 0.0f;
            if ((int)nears.size() > kMedian) nears.erase(nears.begin());
        }
    }
    /// The same grid for a close pass: its distances (0s left out) and where each sample is across the left eye's picture (0..1)
    void see_close(const float* dist, const float* across, int n) {
        pass_want = 1.0f, side_asks = false;
        if (after_cut) return;   // (the switch, and Link to follow: step's, with this frame's word on them)
        std::vector<float> d;
        for (int i = 0; i < n; i++)
            if (dist[i] > 0.0f && std::isfinite(dist[i])) d.push_back(dist[i]);
        if ((int)d.size() < kNearCells) return;
        std::nth_element(d.begin(), d.begin() + (kNearCells - 1), d.end());
        const float z = d[kNearCells - 1];
        const float out = sep * ((plane > 0.0f ? plane : conv) / z - 1.0f);
        if (!(out > kNearPop)) return;
        float x = 0.0f;
        int m = 0;
        for (int i = 0; i < n; i++)
            if (dist[i] > 0.0f && dist[i] <= 1.15f * z) x += across[i], m++;
        x /= (float)m;
        pass_want = std::min(1.0f, kPassPop / out);
        const float side_want = (x - kPassEdge) / out;
        if (x >= kPassInside && side_want < 1.0f) {
            side_asks = true;
            if (side_for < kPassMost) pass_want = std::min(pass_want, side_want);
        }
        pass_want = std::max(pass_want, kPassFloor);
    }
    /// This frame's subject: its depth along the view in metres, 0 for none
    void see_subject(float z) {
        subject = z > 0.0f && std::isfinite(z) ? std::clamp(z * pop_out, lo, kMax) : 0.0f;
        if (subject > 0.0f) {
            subject_frames++;
            if (after_cut) take(subject);
        }
    }
    /// What the convergence goes toward: the subject, else the close one a cut took, else the grid's median; 0 for nothing yet
    float target() const {
        if (subject > 0.0f) return subject;
        if (nears.empty() && targets.empty()) return 0.0f;
        std::vector<float> m = nears.empty() ? targets : nears;
        std::sort(m.begin(), m.end());
        return shot_plane(m[m.size() / 2]);
    }
    /// The grid's bulk-foreground (25th-percentile) median; 0 if none yet
    float bulk_target() const {
        if (bulk_targets.empty()) return 0.0f;
        std::vector<float> m = bulk_targets;
        std::sort(m.begin(), m.end());
        return shot_plane(m[m.size() / 2]);
    }
    /// Once a frame, before the right eye's camera blocks are made: k the separation (of the width at infinity, the
    /// Separation row's, without the gain), dt the frame's seconds
    void step(float k, float dt = 1.0f / 60.0f) {
        sep = k;
        if (!nears.empty() && (!nobody || subject > 0.0f || (near_gone += std::clamp(dt, 0.0f, 0.1f)) > kNearLost)) nears.clear();
        if (after_cut) {
            if (++waited > kWaitMax) after_cut = false;   // (nothing came: the convergence as it was)
        } else {
            if (gain < 1.0f) gain = instant ? 1.0f : std::min(1.0f, gain + 1.0f / (float)kRampFrames);
            if (opened < kLoneFrames) opened++;
        }
        dt = std::clamp(dt, 1.0f / 480.0f, 0.1f);
        if (!pass_on || !nobody || subject > 0.0f) pass_want = 1.0f, side_asks = false;
        side_for = side_asks ? side_for + dt : std::max(0.0f, side_for - dt);
        if (pass_want < ease) {
            if (ease == 1.0f) passes++;
            ease = std::max(pass_want, ease - kPassIn * dt), pass_hold = kPassHold;
        } else if (pass_hold > 0.0f) {
            pass_hold -= dt;
        } else {
            ease = std::min(pass_want, ease + kPassOut * dt);
        }
        const float t = target();
        if (!(t > 0.0f) || after_cut) return;
        const float kk = std::max(k, 0.002f);   // (the subject's disparity per unit of ln conv)
        const float err = std::log(t) - std::log(conv);
        const float err_w = std::fabs(err) * kk;
        if (!moving) {
            const int s = err > 0.0f ? 1 : -1;
            if (err_w > kBand) {
                outside = s == side ? outside + dt : dt, side = s;
                float dwell = kDwellSubject;
                if (!(subject > 0.0f)) {
                    if (s < 0) {
                        const float bt = bulk_target();
                        const bool bulk_near = bt > 0.0f && (std::log(conv) - std::log(bt)) * kk > kBand;
                        dwell = bulk_near ? kDwellGridNearBulk : kDwellGridNear;
                    } else {
                        dwell = kDwellGrid;
                    }
                }
                if (outside >= dwell) moving = true;
            } else {
                outside = 0.0f, side = 0;
            }
        } else if (err_w < kBand * kRelease) {
            moving = false, outside = 0.0f, side = 0;
        }
        float want = 0.0f;
        if (moving) {
            // (the faster catch-up: for the subject in either direction, and for the grid when coming nearer so foreground
            // characters/scenery in cutscenes don't pop out for seconds; going farther on the grid stays at kRate so a
            // pullback into the forest never whips away)
            const float boost = subject > 0.0f ? kRateGain * std::max(0.0f, err_w - kRateErr)
                                : err < 0.0f ? kRateGridNearGain * std::max(0.0f, err_w - kRateGridNearErr)
                                : 0.0f;
            const float vmax = (kRate + boost) / kk;
            want = std::clamp(kGain * err, -vmax, vmax);
        }
        const float amax = kAccel * (kRate / kk + std::fabs(want));
        vel += std::clamp(want - vel, -amax * dt, amax * dt);
        // (braking: never faster than what stops within the error left, so it never overshoots)
        const float vstop = std::sqrt(2.0f * amax * std::fabs(err));
        if (vel * err < 0.0f) vel = 0.0f;
        else if (std::fabs(vel) > vstop) vel = std::copysign(vstop, vel);
        conv = std::clamp(std::exp(std::log(conv) + vel * dt), lo, kMax);
    }
};

/// The near-wall clearance's readings (vk_stereo_eyes.cpp conv_read: the 10th percentile of the grid's right half and the right
/// edge, metres): what the cap keeps clear of. In play, the largest of the last kHeld (0.2 s): the cap closes in only while
/// all of them are near, and opens as soon as one is not. In a talk (a dialogue box up, or a second since one was) it closes in
/// the same way and never opens: Link standing close to the camera on the right, at Link's house, came and went from those
/// samples as he moved, and the cap closed in and opened 3 times in 75 frames, the scene's depth gliding out and snapping back
/// (the user's capture, 2026-12-21: "a stable scene"). Opened only as far as 1.5 s of readings allowed, it still stepped out
/// whenever his nearest moment left that window (the next capture: out over 12 frames, back over 50). Once the talk is over,
/// play's rule opens it
struct StereoClearance {
    static constexpr int kHeld = 12;
    float held[kHeld];
    int at = 0;
    float z = 1e9f;   // (what it keeps clear of now)
    StereoClearance() { forget(); }
    void forget() {
        for (float& v : held) v = 1e9f;
        z = 1e9f;
    }
    float note(float reading, bool talk) {
        held[at] = reading, at = (at + 1) % kHeld;
        const float most = *std::max_element(held, held + kHeld);
        z = talk ? std::min(z, most) : most;
        return z;
    }
};
/// The clearance's cap (dx, metres) a frame's step toward its target: in play nearer by 30 % of the way (at most 0.16 in log), back by
/// 8 % (0.03); in a talk 6 % (0.03) and 3 % (0.01) both ways: no snap of the scene's depth while a box is read
inline float stereo_clearance_step(float dx, float target, bool talk) {
    constexpr float kPlayIn = 0.30f, kPlayInMost = 0.16f, kPlayOut = 0.08f;   // (share of the way a frame; its most, in log)
    constexpr float kPlayOutMost = 0.03f;
    constexpr float kTalkIn = 0.06f, kTalkInMost = 0.03f;
    constexpr float kTalkOut = 0.03f, kTalkOutMost = 0.01f;
    const float lc = std::log(dx), lt = std::log(target);
    const float step = talk ? (lt < lc ? std::max(kTalkIn * (lt - lc), -kTalkInMost) : std::min(kTalkOutMost, kTalkOut * (lt - lc)))
                            : (lt < lc ? std::max(kPlayIn * (lt - lc), -kPlayInMost) : std::min(kPlayOutMost, kPlayOut * (lt - lc)));
    return std::exp(lc + step);
}
/// The same in play, eased where the screen plane shows it (HOS_STEREO_CLEARANCE_EASE=0: not). A flower pot passing beside the camera
/// at the Market's fountain, 1.4 m away, closed the cap in and the plane went from 3.74 to 3.14 m in 8 frames: Link 22 px of
/// 1920 further back in depth, a hard step (the user's report, 2026-12-23; run conv-trace1). The right camera was 0.43 m to the
/// side, nowhere near the pot. So: the cap starts from where the plane would be without it (one further out holds nothing
/// back), and moves toward its target at kMost of log distance a frame at 60, its speed built up and braked, both ways. The
/// further the right camera is on its way to the near thing (kSafe of its distance to kClose), the faster it may close in, up to
/// kFast: beside a wall it gives way in time, without a snap (switched to the old steps there, it moved 16 % in a frame where
/// they had 11: runs guard-house-0 and -1). free_dx: the right camera's offset if nothing were near (metres)
struct StereoClearanceEase {
    static constexpr float kMost = 0.003f, kGrow = 0.0002f, kShare = 0.08f, kThere = 0.0005f;
    static constexpr float kSafe = 0.30f, kClose = 0.60f, kFast = 0.09f, kFastGrow = 0.0315f, kFastShare = 0.30f;
    float speed = 0.0f;   // (log a frame at 60; positive: opening)
    float step(float dx, float target, float free_dx, float dt) {
        const bool closing = target < dx;
        const float from = closing ? std::min(dx, std::max(free_dx, target)) : dx;
        const float goal = closing ? target : std::min(target, std::max(free_dx, dx));
        const float way = std::log(goal / from);
        if (!(free_dx > 0.0f) || std::fabs(way) < kThere) {
            speed = 0.0f;
            return stereo_clearance_step(dx, target, false);
        }
        // (target: a quarter of the near thing's distance)
        const float u = closing ? std::clamp((from / (4.0f * target) - kSafe) / (kClose - kSafe), 0.0f, 1.0f) : 0.0f;
        const float near_it = u * u * (3.0f - 2.0f * u);
        const auto by = [&](float calm, float fast) { return calm + (fast - calm) * near_it; };
        const float f = 60.0f * std::clamp(dt, 1.0f / 480.0f, 0.1f), sign = way < 0.0f ? -1.0f : 1.0f;
        const float was = speed * sign > 0.0f ? speed * sign : 0.0f;
        const float now = std::min({was + by(kGrow, kFastGrow) * f, by(kMost, kFast), by(kShare, kFastShare) * std::fabs(way)});
        speed = sign * now;
        return from * std::exp(sign * std::min(now * f, std::fabs(way)));
    }
};

/// The game's camera pushed in on Link, or let out again (HOS_STEREO_CLEARANCE_EASE=0: not): how far the screen plane goes with it this
/// frame, as a log factor for the plane; 0: not at all. At the Market's fountain the game moves its camera past the flowers in
/// one frame, then in on Link: the plane stayed where it was, and he went from 36 px of 1920 behind the screen to 42 in front in
/// 40 frames, 18 of them in the first (the user's recording, 2026-12-23). What the plane does as his distance does leaves his
/// depth as it was, and infinity's too. Only a push: below kCalm (his depth's change were the plane still, of the width a
/// second) nothing is done, as before; from kPush on all of it. was, now: his distance last frame and this one (0: none)
struct StereoPush {
    static constexpr float kCalm = 0.02f, kPush = 0.05f;
    static float follow(float was, float now, float k, float dt) {
        if (!(was > 0.0f) || !(now > 0.0f) || !(k > 0.0f)) return 0.0f;
        const float way = std::log(now / was);
        const float u = std::clamp((std::fabs(way) * k / std::clamp(dt, 1.0f / 480.0f, 0.1f) - kCalm) / (kPush - kCalm), 0.0f, 1.0f);
        return way * u * u * (3.0f - 2.0f * u);
    }
    /// The clearance cap with it: in, the same way (nearer is always clear); out, no further than what is near allows
    static float cap(float dx, float target, float way) {
        if (way <= 0.0f) return dx * std::exp(way);
        return dx < target ? std::min(target, dx * std::exp(way)) : dx;
    }
};

/// The grid's place in a w x h depth image: gx x gy samples over the middle half of the width and the middle 60 % of the height
inline void stereo_conv_grid_at(uint32_t w, uint32_t h, int gx, int gy, int i, int j, uint32_t* x, uint32_t* y) {
    *x = std::min<uint32_t>(w ? w - 1 : 0, (uint32_t)((float)w * (0.25f + 0.5f * ((float)i + 0.5f) / (float)gx)));
    *y = std::min<uint32_t>(h ? h - 1 : 0, (uint32_t)((float)h * (0.2f + 0.6f * ((float)j + 0.5f) / (float)gy)));
}

/// The 3x3 rotation part's determinant of a row-major 3x4 view matrix: negative for a mirrored camera (a planar reflection's)
inline float stereo_view_det(const float v[12]) {
    return v[0] * (v[5] * v[10] - v[6] * v[9]) - v[1] * (v[4] * v[10] - v[6] * v[8]) + v[2] * (v[4] * v[9] - v[5] * v[8]);
}

/// The right eye's HUD shift in pixels for a picture w wide: hud in percent of the width, positive behind the screen (the
/// right eye's picture further right: uncrossed), negative in front
inline int stereo_hud_pixels(float hud_percent, uint32_t w) {
    return (int)std::lround((double)hud_percent / 100.0 * (double)w);
}

/// The nearest the floating text may come (% of the width, negative in front): the bottom band's float in front of
/// popping-out geometry, the dialogue panel and title card locked from it. The Dialogue box float row's limit lim (% of the
/// width) in front of the HUD's depth hud; lim at the row's most (4.5) or more, or not a number, none beyond the float's
/// own -4.5 % stop. Never behind the HUD's depth (lim 0: at it)
inline float stereo_text_floor(float hud, float lim) {
    constexpr float kStop = -4.5f;
    if (!(lim >= 0.0f) || lim >= 4.5f) return kStop;
    return std::max(kStop, hud - lim);
}

/// An image a draw samples, for stereo_hud_moves: its area in texels, whether it is an eye image (one with a right-eye twin),
/// whether it has the picture's shape (stereo_picture_shaped)
struct HudSample {
    uint64_t area;
    bool eye;
    bool picture = true;
};
/// Whether a w x h image has the shape of the pw x ph picture (within 2 %: a height rounded up to 8 or 16)
inline bool stereo_picture_shaped(uint32_t w, uint32_t h, uint32_t pw, uint32_t ph) {
    const double a = (double)w * ph, b = (double)h * pw;
    return std::fabs(a - b) <= 0.02 * std::max(a, b);
}
/// Whether a draw samples the rooms of a dungeon's minimap: a large eye image that is not a picture of the world, by its shape
/// (2000 x 2000 in every dungeon seen). Its pane is as large as the dungeon and follows Link, so its box says nothing: under
/// half the picture in the Deku Tree, 0.541 x 0.963 in Jabu-Jabu (run jabu-map-3), where the rooms stayed at the screen, off
/// the map's paper in the right eye (masterotaku, 2026-12-22)
inline bool stereo_hud_rooms(const HudSample* samples, int n, uint64_t picture_area) {
    bool rooms = false;
    for (int i = 0; i < n; i++) {
        if (!samples[i].eye || samples[i].area * 4 < picture_area) continue;
        if (samples[i].picture) return false;
        rooms = true;
    }
    return rooms;
}
/// Whether a draw after the HUD's mark, into a target of the picture's size, moves with the HUD depth. Not when it samples
/// nothing: a flat colour overlay (a fade, a flash, a bar) across the picture, moved, leaves a strip of the shift's width
/// at one edge in the right eye; at the screen it does not. Not when it samples an eye image of a quarter of the picture's
/// area or more: the world's picture copied in (it carries the eyes' own depth). An eye image smaller than that is an
/// interface piece the game drew with the camera into a texture of its own (an item's or a button's 3D icon): the draw
/// placing it on the screen is the HUD's, and moves with it. So is a large one placed in a part of the screen: box, the
/// draw's pane on the picture (u0, v0, u1, v1; nullptr when not known), less than half its width or height. The world's
/// copy covers the picture; the minimap's rooms, a 2000 x 2000 eye image inside the Deku Tree, sit in its corner, and
/// left at the screen they stood 133 px off the map's frame in the right eye at 1920 (run deku-map-2, 2026-12-13). A larger
/// dungeon's rooms are told by their image (stereo_hud_rooms), wherever their pane is
/// menu: a frame the game drew with no gameplay upscale (the pause menu: stereo_eyes_hud_late_mark). Every pane of it short
/// of the whole picture is the interface's and moves, whatever it samples: its own 2D pieces are drawn into textures in
/// segments the right eye replays, so they are eye images too (the Items page's grid, 1120 x 1333, run menu-conv-1), and its
/// fills sample nothing. A pane over the whole picture, and a draw with no pane, keep the rule above: the menu's background
/// is the game's own picture blurred (eye images of the picture's size), which carries the eyes' depth
inline bool stereo_hud_moves(const HudSample* samples, int n, uint64_t picture_area, const float* box = nullptr,
                             bool menu = false) {
    if (menu && box && (box[2] - box[0] < 0.95f || box[3] - box[1] < 0.95f)) return true;
    if (n <= 0) return false;
    if (box && (box[2] - box[0] < 0.5f || box[3] - box[1] < 0.5f)) return true;
    if (box && !menu && stereo_hud_rooms(samples, n, picture_area)) return true;
    for (int i = 0; i < n; i++)
        if (samples[i].eye && samples[i].area * 4 >= picture_area) return false;
    return true;
}

/// An nn::ui2d pane's screen-space box [u0, v0, u1, v1] from its ortho block c1 (row-major 4x4; c1[0] = 2/W, c1[5] = 2/H)
/// and its ssbo0 pane buffer (row0 at +0x00, row1 at +0x10, pane size (w,h) at +0x70). Allows clipped/scrolling panes that
/// extend past the screen edge (e.g. the Deku Tree minimap's 1800x1800 parchment paper e24015d0c9fbefcc at v1 = 1.298)
/// while still requiring the pane to intersect [0..1, 0..1] and stay within reach of it: [-0.75..1.75]; stereo_pane_far for the
/// minimap's rooms alone, whose pane is as large as the dungeon and slides with Link
inline constexpr float stereo_pane_reach = 0.75f, stereo_pane_far = 6.0f;
inline bool stereo_ui2d_pane_box(const float c1[16], const float pane[30], float ui_uv[4], float reach = stereo_pane_reach) {
    if (!(c1[0] > 1e-5f && c1[0] < 0.01f && c1[5] > 1e-5f && c1[5] < 0.01f)) return false;
    const float pw = std::fabs(pane[28]), ph = std::fabs(pane[29]);
    const float tx = pane[3], ty = pane[7];
    const float hx = 0.5f * (std::fabs(pane[0]) * pw + std::fabs(pane[1]) * ph);
    const float hy = 0.5f * (std::fabs(pane[4]) * pw + std::fabs(pane[5]) * ph);
    const float sx_ndc = c1[0], sy_ndc = c1[5];
    const float cx_ndc = tx * sx_ndc + c1[12], cy_ndc = ty * sy_ndc + c1[13];
    const float rx_ndc = hx * sx_ndc, ry_ndc = hy * sy_ndc;
    const float u0 = 0.5f * (cx_ndc - rx_ndc + 1.0f), u1v = 0.5f * (cx_ndc + rx_ndc + 1.0f);
    const float v0 = 0.5f * (1.0f - (cy_ndc + ry_ndc)), v1v = 0.5f * (1.0f - (cy_ndc - ry_ndc));
    if (!std::isfinite(u0) || !std::isfinite(u1v) || !std::isfinite(v0) || !std::isfinite(v1v)) return false;
    if (u1v - u0 < 0.002f || v1v - v0 < 0.002f) return false;
    if (u1v <= 0.0f || u0 >= 1.0f || v1v <= 0.0f || v0 >= 1.0f) return false;
    if (u0 <= -reach || u1v >= 1.0f + reach || v0 <= -reach || v1v >= 1.0f + reach) return false;
    ui_uv[0] = u0, ui_uv[1] = v0, ui_uv[2] = u1v, ui_uv[3] = v1v;
    return true;
}

/// Transform a HUD background-capture blit's source rectangle [x0, y0, x1, y1] on a (w x h) eye picture
/// into the eye's cropped/shifted HUD coordinates (ox, oy, sx, sy), clamped to [0..w, 0..h].
/// Only applies to partial sub-rectangle captures (e.g. the Deku Tree minimap's #956 capture for torn-edge masking);
/// full-screen copies are left untouched because stereo_hud_moves does not shift full-screen copies.
inline bool stereo_hud_blit_src(int32_t w, int32_t h, float ox, float oy, float sx, float sy,
                                int32_t& x0, int32_t& y0, int32_t& x1, int32_t& y1) {
    if (w <= 0 || h <= 0) return false;
    const int32_t sw = std::abs(x1 - x0), sh = std::abs(y1 - y0);
    if (sw >= w && sh >= h) return false;
    x0 = std::clamp((int32_t)std::lround((double)ox + (double)x0 * (double)sx), 0, w);
    x1 = std::clamp((int32_t)std::lround((double)ox + (double)x1 * (double)sx), 0, w);
    y0 = std::clamp((int32_t)std::lround((double)oy + (double)y0 * (double)sy), 0, h);
    y1 = std::clamp((int32_t)std::lround((double)oy + (double)y1 * (double)sy), 0, h);
    return true;
}

}  // namespace mkwvk
