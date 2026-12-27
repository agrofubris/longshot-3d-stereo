"""Game-free checks for stereo milestone 5 (gpu/vk/stereo_conv.h): the depth grid's distances under forward and reversed
projections, the automatic convergence's calm controller (the subject held through near objects, the dead band, the dwell, the
subject's disparity speed cap and no overshoot, a camera pushed in, the grid's fallback, a camera cut's separation at 0
until the new shot is seen and back over 15 frames, the clamps), the grid's place, a
mirrored camera's sign and the HUD's shift. Built and run; no game or GPU needed.

python -I -B tests/test_stereo_conv.py [--cxx c++]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]

TEST = r"""
#include "stereo_conv.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <vector>
using namespace mkwvk;

static bool near_eq(float a, float b, float tol) { return std::fabs(a - b) <= tol * (1.0f + std::fabs(b)); }
// (the depth a distance d gets under p10, p11, as the GPU writes it)
static float depth_of(float d, float p10, float p11) { return (p10 * -d + p11) / d; }

int main() {
    // forward depth (0 at near, 1 at far): near 0.1, far 1000
    const float n = 0.1f, f = 1000.0f;
    const float fw10 = -f / (f - n), fw11 = -n * f / (f - n);
    // reversed depth (1 at near, 0 at far)
    const float rv10 = n / (f - n), rv11 = n * f / (f - n);
    // reversed with the far plane at infinity: depth = near / distance
    const float ri10 = 0.0f, ri11 = n;
    for (float d : {0.5f, 2.0f, 5.0f, 37.0f, 400.0f}) {
        assert(near_eq(stereo_depth_distance(depth_of(d, fw10, fw11), fw10, fw11), d, 2e-3f));
        assert(near_eq(stereo_depth_distance(depth_of(d, rv10, rv11), rv10, rv11), d, 1e-3f));
        assert(near_eq(stereo_depth_distance(n / d, ri10, ri11), d, 1e-4f));
    }
    // the sky and clears: no distance
    assert(stereo_depth_distance(0.0f, rv10, rv11) == 0.0f && stereo_depth_distance(1.0f, fw10, fw11) == 0.0f);
    assert(near_eq(stereo_near_distance(fw10, fw11), n, 1e-3f) && near_eq(stereo_near_distance(rv10, rv11), n, 1e-3f));
    assert(near_eq(stereo_near_distance(ri10, ri11), n, 1e-4f));
    // NVN's default -1..1 depth (OpenGL's projection), written as 0..1 by the vertex stages: depth = (ndc + 1) / 2
    {
        const float gl10 = -(f + n) / (f - n), gl11 = -2.0f * f * n / (f - n);
        for (float d : {0.5f, 2.0f, 5.0f, 37.0f, 400.0f}) {
            const float depth = 0.5f * depth_of(d, gl10, gl11) + 0.5f;
            assert(near_eq(stereo_depth_distance(depth, gl10, gl11, true), d, 5e-3f));
            // (the same terms read as 0..1 give about twice the distance: Hyrule Field's first measurements)
            if (d >= 2.0f && d <= 40.0f) assert(stereo_depth_distance(depth, gl10, gl11, false) > 1.5f * d);
        }
        assert(near_eq(stereo_near_distance(gl10, gl11, true), n, 1e-3f));
    }

    // ---- the calm controller (2026-12-07, longshot4-autoconv-design.md): k 4 % of the width, 60 frames a second ----
    const float k = 0.04f, dt = 1.0f / 60.0f;
    auto rate_cap = [&](float err_ln) {   // (the subject's disparity speed allowed at that error, of the width a second)
        return StereoConv::kRate + StereoConv::kRateGain * std::max(0.0f, std::fabs(err_ln) * k - StereoConv::kRateErr);
    };
    auto settle = [&](StereoConv& c, float subject, int frames) {
        for (int i = 0; i < frames; i++) c.see_subject(subject), c.step(k, dt);
    };
    // the subject: reached without overshoot, its disparity never moving faster than the cap, then within the band
    {
        StereoConv c;   // (from the default, 5 m)
        float last = c.conv;
        for (int f = 0; f < 600; f++) {
            c.see_subject(4.0f), c.step(k, dt);
            assert(c.conv <= last + 1e-6f && c.conv >= 4.0f * 0.9999f);
            const float speed = std::fabs(std::log(c.conv) - std::log(last)) * k / dt;
            assert(speed <= rate_cap(std::log(4.0f) - std::log(last)) + 1e-4f);
            last = c.conv;
        }
        assert(std::fabs(std::log(c.conv / 4.0f)) * k <= StereoConv::kBand);
    }
    // the quirk: with the subject held, a near object in the grid (passing, or staying) moves nothing at all
    {
        StereoConv c;
        std::vector<float> scene(50, 10.0f), close(50, 0.8f);
        for (int i = 0; i < 600; i++) c.measure(scene.data(), 50, n), c.see_subject(4.0f), c.step(k, dt);
        const float before = c.conv;
        for (int i = 0; i < 240; i++) c.measure(close.data(), 50, n), c.see_subject(4.0f), c.step(k, dt);
        for (int i = 0; i < 60; i++) c.measure(scene.data(), 50, n), c.see_subject(4.0f), c.step(k, dt);
        assert(near_eq(c.conv, before, 1e-5f));
    }
    // the dead band: the subject wandering 2 % (0.08 % of the width) moves nothing
    {
        StereoConv c;
        settle(c, 4.0f, 900);
        const float before = c.conv;
        for (int i = 0; i < 600; i++) c.see_subject(4.0f * (1.0f + 0.02f * std::sin((float)i * 0.1f))), c.step(k, dt);
        assert(near_eq(c.conv, before, 1e-5f));
    }
    // the dwell (no subject: the grid's): something near for 0.3 s moves nothing; held, it moves
    {
        StereoConv c;
        std::vector<float> scene(50, 10.0f), close(50, 2.0f);
        for (int i = 0; i < 900; i++) c.measure(scene.data(), 50, n), c.step(k, dt);
        assert(std::fabs(std::log(c.conv / 10.0f)) * k <= StereoConv::kBand);
        const float before = c.conv;
        for (int i = 0; i < 18; i++) c.measure(close.data(), 50, n), c.step(k, dt);
        for (int i = 0; i < 60; i++) c.measure(scene.data(), 50, n), c.step(k, dt);
        assert(near_eq(c.conv, before, 1e-5f));
        for (int i = 0; i < 600; i++) c.measure(close.data(), 50, n), c.step(k, dt);
        assert(std::fabs(std::log(c.conv / 2.0f)) * k <= StereoConv::kBand);
    }
    // a camera pushed in on Link (4 m to 1.5 m at once): followed in under 4 s, never past him, its speed changing
    // at most the acceleration cap a frame (no jolt)
    {
        StereoConv c;
        settle(c, 4.0f, 900);
        int frames = 0;
        float lowest = c.conv, last_v = 0.0f, last = c.conv, jolt = 0.0f;
        const float amax = StereoConv::kAccel * (StereoConv::kRate / k + rate_cap(std::log(4.0f / 1.5f)) / k);
        while (std::fabs(std::log(c.conv / 1.5f)) * k > StereoConv::kBand && frames < 600) {
            c.see_subject(1.5f), c.step(k, dt), frames++;
            const float v = (std::log(c.conv) - std::log(last)) / dt;
            jolt = std::max(jolt, std::fabs(v - last_v)), last_v = v, last = c.conv;
            lowest = std::min(lowest, c.conv);
        }
        assert(frames < 240);
        assert(lowest >= 1.5f * 0.9999f);
        assert(jolt <= amax * dt * 1.01f + 1e-4f);
    }
    // a fairy circling close in a cutscene (no subject: the grid's): near for 1.2 s, twice, moves nothing; a close shot
    // that stays is followed
    {
        StereoConv c;
        std::vector<float> saria(50, 3.0f), fairy(50, 3.0f);
        for (int i = 0; i < 6; i++) fairy[i] = 0.6f;   // (the nearest 10 %: the fairy close to the camera)
        for (int i = 0; i < 900; i++) c.measure(saria.data(), 50, n), c.step(k, dt);
        const float before = c.conv;
        for (int lap = 0; lap < 2; lap++) {
            for (int i = 0; i < 72; i++) c.measure(fairy.data(), 50, n), c.step(k, dt);
            for (int i = 0; i < 60; i++) c.measure(saria.data(), 50, n), c.step(k, dt);
        }
        assert(near_eq(c.conv, before, 1e-5f));
        for (int i = 0; i < 2400; i++) c.measure(fairy.data(), 50, n), c.step(k, dt);
        assert(c.conv < 0.8f * before);
    }
    // a real foreground character or camera pan in a cutscene (no subject: >= 25% of the grid comes nearer, 13.8 m to 3.5 m):
    // short dwell (bulk foreground, unlike a small circling fairy) and near-side catch-up so pop-out settles in ~1 s, no overshoot
    {
        StereoConv c;
        std::vector<float> far_shot(50, 13.8f), near_char(50, 13.8f);
        for (int i = 0; i < 16; i++) near_char[i] = 3.5f;   // (32% of the grid: a real character / foreground)
        for (int i = 0; i < 1200; i++) c.measure(far_shot.data(), 50, n), c.step(k, dt);
        assert(std::fabs(std::log(c.conv / 13.8f)) * k <= StereoConv::kBand);
        int frames = 0;
        float lowest = c.conv;
        while (std::fabs(std::log(c.conv / 3.5f)) * k > StereoConv::kBand && frames < 300) {
            c.measure(near_char.data(), 50, n), c.step(k, dt), frames++;
            lowest = std::min(lowest, c.conv);
        }
        assert(frames < 120);            // (settled in under 2.0 s; old code took > 4.5 s)
        assert(lowest >= 3.5f * 0.9999f);
    }
    // the grid's fallback (a cutscene without Link) never glides faster than kRate, however far its target: Saria's
    // cutscene took the plane from 1.9 m to the forest at 10.8 %/s with the catch-up the subject has
    {
        StereoConv c;
        std::vector<float> close(50, 1.9f), forest(50, 55.0f);
        for (int i = 0; i < 900; i++) c.measure(close.data(), 50, n), c.step(k, dt);
        float last = c.conv, fastest = 0.0f;
        for (int i = 0; i < 1800; i++) {
            c.measure(forest.data(), 50, n), c.step(k, dt);
            fastest = std::max(fastest, std::fabs(std::log(c.conv) - std::log(last)) * k / dt), last = c.conv;
        }
        assert(fastest <= StereoConv::kRate + 1e-4f);
        assert(c.conv > 1.9f);
    }
    // someone small close to the camera as a cutscene's shot opens (Navi in the Deku Tree's intro: 1.6 m, 5 to 11 of the 216
    // samples, the scenery at 23 m, 6.5 % of separation): she stays in the right eye's picture
    {
        const float kn = 0.065f;
        auto shift = [&](const StereoConv& c, float z) { return kn * c.gain * (1.0f - c.conv / z); };   // (of the width)
        auto shot = [](int cells, float z) {
            std::vector<float> g(216, 23.1f);
            for (int i = 0; i < cells; i++) g[(size_t)(i * 7)] = z;
            return g;
        };
        auto open = [&](bool on, bool nobody, const std::vector<float>& first) {
            StereoConv c;
            c.near_on = on, c.nobody = nobody, c.conv = 45.0f;
            c.step(kn, dt), c.cut(), c.step(kn, dt), c.measure(first.data(), 216, n);
            return c;
        };
        for (int cells : {5, 11}) {
            StereoConv c = open(true, true, shot(cells, 1.6f));
            float worst = 0.0f;
            for (int i = 0; i < 360; i++) {   // (6 s: the samples on her come and go, 5 and 11)
                c.step(kn, dt);
                worst = std::max(worst, std::fabs(shift(c, 1.6f)));
                if (c.gain == 1.0f) assert(shift(c, 1.6f) < -0.02f);   // (she comes out a little: at the screen her depth was flat, the user's word)
                c.measure(shot(i % 2 ? 5 : 11, 1.6f).data(), 216, n);
            }
            assert(c.gain == 1.0f && worst < 0.035f && near_eq(c.conv, 1.45f * 1.6f, 0.02f));
            assert(shift(c, 1000.0f) <= kn);   // (the scenery no farther behind than the separation)
            // she comes nearer, and is followed; a blink (0.3 s) is not her leaving
            for (int i = 0; i < 240; i++) c.measure(shot(9, 1.2f).data(), 216, n), c.step(kn, dt);
            assert(near_eq(c.conv, 1.45f * 1.2f, 0.03f));
            const float held = c.conv;
            for (int i = 0; i < 18; i++) c.measure(shot(0, 0.0f).data(), 216, n), c.step(kn, dt);
            assert(near_eq(c.conv, held, 1e-5f) && !c.nears.empty());
            for (int i = 0; i < 30; i++) c.measure(shot(9, 1.2f).data(), 216, n), c.step(kn, dt);
            // she leaves: back to the scenery, at the calm rate
            float last = c.conv, fastest = 0.0f;
            for (int i = 0; i < 3600; i++) {
                c.measure(shot(0, 0.0f).data(), 216, n), c.step(kn, dt);
                fastest = std::max(fastest, std::fabs(std::log(c.conv) - std::log(last)) * kn / dt), last = c.conv;
            }
            assert(c.nears.empty() && fastest <= StereoConv::kRate + 1e-4f && near_eq(c.conv, 23.1f, 0.05f));
        }
        // the switch off: as before, out of the picture
        StereoConv off = open(false, true, shot(9, 1.6f));
        for (int i = 0; i < 20; i++) off.measure(shot(9, 1.6f).data(), 216, n), off.step(kn, dt);
        assert(near_eq(off.conv, 23.1f, 1e-3f) && shift(off, 1.6f) < -0.8f);
        // while Link is there to follow (first person: no subject, but not nobody), and for 3 samples (a speck), and for
        // something near that comes out less than kNearPop: the grid's
        assert(near_eq(open(true, false, shot(9, 1.6f)).conv, 23.1f, 1e-3f));
        assert(near_eq(open(true, true, shot(3, 1.6f)).conv, 23.1f, 1e-3f));
        assert(near_eq(open(true, true, shot(9, 12.0f)).conv, 23.1f, 1e-3f));
        // within a shot, someone who comes close for 1.2 s is let pass (Saria's fairy), no cut having taken them
        StereoConv s = open(true, true, shot(0, 0.0f));
        for (int i = 0; i < 60; i++) s.measure(shot(0, 0.0f).data(), 216, n), s.step(kn, dt);
        const float before = s.conv;
        for (int i = 0; i < 72; i++) s.measure(shot(9, 0.6f).data(), 216, n), s.step(kn, dt);
        assert(near_eq(s.conv, before, 1e-5f) && s.nears.empty());
        // the screen behind her is never past the scenery, and the near clamp holds the screen, not her (near plane 1 m: 2 m)
        {
            StereoConv w = open(true, true, shot(9, 1.6f));
            w.cut(), w.measure(shot(9, 1.6f).data(), 216, 1.0f);
            assert(near_eq(w.conv, 1.45f * 1.6f, 1e-3f));
            w.sep = 0.4f, w.cut(), w.measure(shot(9, 18.0f).data(), 216, n);
            assert(near_eq(w.conv, 23.1f, 1e-3f));
        }
        // someone too small for four samples as a shot opens (the same intro's next: Navi at 4.1 m on one sample at the whole
        // grid's edge, the rest from 24 m, the 10th percentile 36 m): the screen behind her, though the first frame missed her
        auto edge = [](float z) {
            std::vector<float> g(384, 36.0f);
            if (z > 0.0f) g[8 * 24 + 22] = z;
            return g;
        };
        auto small = [&](bool on, bool nobody, float z, int first, int frames) {   // (seen from the frame first on)
            StereoConv c;
            c.near_on = on, c.nobody = nobody, c.conv = 1.7f, c.step(kn, dt), c.cut();
            for (int i = 0; i < frames; i++) {
                const std::vector<float> g = edge(i >= first ? z : 0.0f), mid(216, 36.0f);
                c.step(kn, dt), c.see_lone(g.data(), 384), c.measure(mid.data(), 216, n);
            }
            return c;
        };
        for (int first : {0, 1, 4}) {
            const StereoConv c = small(true, true, 4.1f, first, 40);
            assert(c.gain == 1.0f && near_eq(c.conv, 1.45f * 4.1f, 0.01f) && shift(c, 4.1f) > -0.035f && shift(c, 4.1f) < -0.02f);
        }
        // followed while she is there (4 s: the screen does not drift off to the scenery, bringing her out more and more), then let go
        {
            StereoConv c = small(true, true, 4.1f, 0, 240);
            assert(near_eq(c.conv, 1.45f * 4.1f, 0.01f) && !c.nears.empty());
            const std::vector<float> g = edge(0.0f), mid(216, 36.0f);
            for (int i = 0; i < 40; i++) c.step(kn, dt), c.see_lone(g.data(), 384), c.measure(mid.data(), 216, n);
            assert(c.nears.empty());
        }
        // not once the separation is back (a passer-by), nor with the switch off, nor with Link there, nor when not that much nearer
        // (a vista's nearest corner, 15 m before 45); and a sample seen is not kept for a grid without it
        assert(near_eq(small(true, true, 4.1f, 12, 40).conv, 36.0f, 1e-3f));
        assert(near_eq(small(false, true, 4.1f, 0, 40).conv, 36.0f, 1e-3f) && near_eq(small(true, false, 4.1f, 0, 40).conv, 36.0f, 1e-3f));
        assert(near_eq(small(true, true, 9.0f, 0, 40).conv, 36.0f, 1e-3f) && small(true, true, 4.1f, 0, 1).lone == 0.0f);
        // the next cut forgets her, and Link back is the subject at once
        StereoConv x = open(true, true, shot(9, 1.6f));
        x.cut(), x.step(kn, dt), x.measure(shot(0, 0.0f).data(), 216, n);
        assert(near_eq(x.conv, 23.1f, 1e-3f) && x.nears.empty());
        StereoConv y = open(true, true, shot(9, 1.6f));
        y.nobody = false, y.see_subject(4.0f), y.step(kn, dt);
        assert(y.nears.empty() && near_eq(y.target(), 4.0f, 1e-5f));
    }
    // a close pass within a shot (Navi flying past the camera in the Deku Tree's intro, plane 5.4 m): the separation gives way,
    // the convergence doesn't move
    {
        const float kn = 0.065f;
        // (cells samples at z, side by side from x on; the picture's other samples at the plane)
        struct Pass { std::vector<float> d, x; };
        auto pass = [](int cells, float z, float x) {
            Pass p{std::vector<float>(216, 5.4f), std::vector<float>(216)};
            for (int i = 0; i < 216; i++) p.x[(size_t)i] = 0.2f + 0.6f * (float)(i % 18) / 17.0f;
            for (int i = 0; i < cells; i++) p.d[(size_t)i] = z, p.x[(size_t)i] = x;
            return p;
        };
        auto settled = [&](bool on, bool nobody) {
            StereoConv c;
            c.pass_on = on, c.nobody = nobody, c.conv = 5.4f;
            return c;
        };
        auto frame = [&](StereoConv& c, const Pass& p, float dtf) {
            c.measure(p.d.data(), 216, n), c.see_close(p.d.data(), p.x.data(), 216), c.step(kn, dtf);
        };
        auto out = [&](const StereoConv& c, float z) { return kn * c.gain * c.ease * (c.conv / z - 1.0f); };
        // 0.72 m, out by 42 % of the width, at 0.35 of the picture: gone from the right eye before, in it within 0.1 s now
        {
            assert(!StereoConv().pass_on);   // (off unless asked for)
            StereoConv off = settled(false, true), c = settled(true, true);
            const Pass p = pass(9, 0.72f, 0.35f);
            for (int i = 0; i < 6; i++) frame(off, p, dt), frame(c, p, dt);
            assert(off.ease == 1.0f && 0.35f - out(off, 0.72f) < 0.0f);
            assert(c.ease < 1.0f && out(c, 0.72f) <= 0.2501f && 0.35f - out(c, 0.72f) >= 0.04f);
            assert(c.conv == off.conv && c.passes == 1);
            // gone: the share waits, then comes back slowly and whole
            const float low = c.ease;
            const Pass none = pass(0, 0.0f, 0.0f);
            for (int i = 0; i < 18; i++) frame(c, none, dt);
            assert(c.ease == low);
            float last = c.ease;
            for (int i = 0; i < 90; i++) {
                frame(c, none, dt);
                assert(c.ease >= last && c.ease - last <= StereoConv::kPassOut * dt + 1e-5f), last = c.ease;
            }
            assert(c.ease == 1.0f);
        }
        // the same at 30 and 120 frames a second
        for (float f : {1.0f / 30.0f, 1.0f / 120.0f}) {
            StereoConv c = settled(true, true);
            const Pass p = pass(9, 0.72f, 0.35f);
            for (float s = 0.0f; s < 0.099f; s += f) frame(c, p, f);
            assert(out(c, 0.72f) <= 0.2501f);
        }
        // near the picture's left: out by 21 % at 0.2, kept in by its side; and never below the floor, however near
        {
            StereoConv c = settled(true, true);
            for (int i = 0; i < 12; i++) frame(c, pass(9, 1.28f, 0.2f), dt);
            assert(near_eq(0.2f - out(c, 1.28f), 0.04f, 0.02f));
            for (int i = 0; i < 12; i++) frame(c, pass(9, 0.3f, 0.2f), dt);
            assert(near_eq(c.ease, 0.25f, 1e-4f));
        }
        // scenery there for good keeps its 3D: the side's reason ends after kPassMost; and at the very edge there is none
        {
            StereoConv c = settled(true, true);
            for (int i = 0; i < 60 * 3 - 6; i++) frame(c, pass(9, 1.28f, 0.2f), dt);
            assert(c.ease < 0.85f);
            for (int i = 0; i < 90; i++) frame(c, pass(9, 1.28f, 0.2f), dt);
            assert(c.ease == 1.0f);
            StereoConv e = settled(true, true);
            for (int i = 0; i < 12; i++) frame(e, pass(9, 1.28f, 0.1f), dt);
            assert(e.ease == 1.0f);
        }
        // Saria's fairy (out by 22 %, inside the picture), a speck (3 samples), and play with Link: the separation whole
        {
            StereoConv c = settled(true, true), s = settled(true, true), l = settled(true, false);
            for (int i = 0; i < 90; i++)
                frame(c, pass(9, 1.231f, 0.45f), dt), frame(s, pass(3, 0.72f, 0.35f), dt), frame(l, pass(9, 0.72f, 0.35f), dt);
            assert(out(c, 1.231f) > 0.21f && c.ease == 1.0f && s.ease == 1.0f && l.ease == 1.0f && c.passes == 0);
        }
        // a trimmed plane is the one that counts, a cut forgets the pass, and its own plane is not the last shot's
        {
            StereoConv c = settled(true, true);
            c.plane = 2.0f;
            frame(c, pass(9, 0.72f, 0.35f), dt);
            assert(c.ease == 1.0f);
            c.plane = 5.4f;
            for (int i = 0; i < 6; i++) frame(c, pass(9, 0.72f, 0.35f), dt);
            assert(c.ease < 1.0f);
            c.cut();
            assert(c.ease == 1.0f);
            c.plane = 40.0f, frame(c, pass(9, 2.0f, 0.45f), dt);
            assert(c.ease == 1.0f);
        }
    }
    // fewer than 4 samples and no subject (the sky, a menu): toward the default
    {
        StereoConv c;
        c.conv = 30.0f;
        float three[3] = {2.0f, 2.0f, 2.0f};
        for (int i = 0; i < 900; i++) c.measure(three, 3, n), c.step(k, dt);
        assert(std::fabs(std::log(c.conv / StereoConv::kDefault)) * k <= StereoConv::kBand);
    }
    // clamps: never past 60 m, never nearer than 0.5 m or twice the near plane (the subject's too)
    {
        StereoConv c;
        std::vector<float> far(50, 900.0f), close(50, 0.05f);
        for (int i = 0; i < 1200; i++) c.measure(far.data(), 50, n), c.step(k, dt);
        assert(c.conv <= StereoConv::kMax && std::fabs(std::log(c.conv / StereoConv::kMax)) * k <= StereoConv::kBand);
        for (int i = 0; i < 3600; i++) c.measure(close.data(), 50, n), c.step(k, dt);   // (the grid: the calm rate only)
        assert(c.conv >= 0.5f && std::fabs(std::log(c.conv / 0.5f)) * k <= StereoConv::kBand);
        StereoConv d;
        d.measure(close.data(), 50, 1.0f);
        for (int i = 0; i < 1200; i++) d.see_subject(0.3f), d.step(k, dt);
        assert(d.conv >= 2.0f && std::fabs(std::log(d.conv / 2.0f)) * k <= StereoConv::kBand);
    }
    // a cut: the separation at 0 until the new shot's first sight (the subject, else a measurement), taken at once; then
    // back over 15 frames
    {
        StereoConv c;
        settle(c, 10.0f, 900);
        c.cut();
        assert(c.gain == 0.0f);
        c.see_subject(0.0f), c.step(k, dt);
        c.step(k, dt);
        assert(c.gain == 0.0f && near_eq(c.conv, 10.0f, 0.04f));
        c.see_subject(3.0f);
        assert(near_eq(c.conv, 3.0f, 1e-4f));
        int ramp = 0;
        while (c.gain < 1.0f) c.step(k, dt), ramp++;
        assert(ramp == StereoConv::kRampFrames);
        assert(near_eq(c.conv, 3.0f, 0.01f));
        StereoConv g;   // (no subject: the grid's first measurement)
        std::vector<float> b(50, 6.0f);
        g.cut();
        g.measure(b.data(), 50, n);
        assert(near_eq(g.conv, 6.0f, 1e-4f));
        StereoConv e;   // (nothing seen: the gain comes back after 45 frames anyway)
        e.cut();
        int waited = 0;
        while (e.gain == 0.0f && waited < 100) e.step(k, dt), waited++;
        assert(waited == StereoConv::kWaitMax + 2);
    }
    // a cutscene's cut (nobody to follow, the grid's): the separation back at once, at the new shot's depth, and the screen
    // where it stays from its first frame: the clearance cap, dx P00 / 2k, was reckoned with the fading separation and pulled
    // the screen from 41 to 33 m in the fade's last 3 frames (the Deku Tree's intro, the user's capture, 2026-12-21). Play's
    // cuts, the first person's grid and the switch off keep the fade
    {
        const float kn = 0.065f, p00 = 1.4486f;
        auto scene = [&](bool nobody, bool on, const std::vector<float>& first, int* flat, std::vector<float>* planes) {
            StereoConv c;
            c.instant_on = on, c.nobody = nobody;
            settle(c, 20.0f, 300);
            c.nobody = nobody, c.cut(), c.see_subject(0.0f), c.step(kn, dt);
            *flat = 0;
            const std::vector<float> far(216, 41.07f);
            for (int i = 0; i < 40; i++) {
                c.measure(i == 0 ? first.data() : far.data(), 216, n), c.see_subject(0.0f), c.step(kn, dt);
                if (c.gain == 0.0f) ++*flat;
                else if (planes) planes->push_back(std::min(c.conv, 2.0f * p00 / (2.0f * kn * c.gain)));   // (vk_stereo_eyes: conv_frame)
            }
            return c;
        };
        const std::vector<float> far(216, 41.07f);
        std::vector<float> few(216, 0.0f);
        few[3] = few[90] = few[200] = 30.0f;   // (three samples: a fade's black, the sky)
        int flat = 0;
        std::vector<float> planes;
        StereoConv c = scene(true, true, far, &flat, &planes);
        assert(flat == 0 && c.gain == 1.0f && c.instant && near_eq(c.conv, 41.07f, 1e-3f));
        float most = 0.0f;
        for (size_t i = 1; i < planes.size(); i++) most = std::max(most, std::fabs(planes[i] / planes[0] - 1.0f));
        assert(most < 1e-5f);   // (no step: the screen where it lands, from the first frame with depth)
        // too few samples first: flat for that frame, then the next grid's at once
        planes.clear(), c = scene(true, true, few, &flat, &planes);
        assert(flat == 1 && c.gain == 1.0f && near_eq(c.conv, 41.07f, 1e-3f));
        // play's (Link there; first person: nobody false), and the switch off: the 15 frames' fade, as before
        for (const bool nobody : {false, true}) {
            c = scene(nobody, !nobody, far, &flat, nullptr);
            StereoConv d;
            d.nobody = nobody, d.instant_on = !nobody, d.cut(), d.see_subject(0.0f), d.step(kn, dt);
            d.measure(far.data(), 216, n), d.step(kn, dt);
            assert(!d.instant && d.gain > 0.0f && d.gain < 0.1f);
            int ramp = 1;
            while (d.gain < 1.0f) d.step(kn, dt), ramp++;
            assert(ramp == StereoConv::kRampFrames);
        }
        StereoConv p;   // (Link at a cut: his depth, the fade)
        p.nobody = false, p.cut(), p.see_subject(4.0f), p.step(kn, dt);
        assert(!p.instant && p.gain > 0.0f && p.gain < 0.1f);
    }
    // a cutscene's wide shots (the Wide cutscene shots row, 0 to 1 here): past 10 m the screen goes out by the row's power of the
    // rest (0.5 the square root), at a cut and within a shot; nearer shots, someone close, play (Link followed, or first person)
    // and the row at 100 % are as before, exactly
    {
        const float kw = 0.03f;
        auto run = [&](float wide, bool nobody, float link, float a, float b, float close, std::vector<float>* all) {
            StereoConv c;
            c.wide = wide, c.nobody = nobody;
            c.see_subject(link), c.step(kw, dt);
            c.cut(), c.see_subject(link), c.step(kw, dt);
            for (int i = 0; i < 900; i++) {
                std::vector<float> d(216, i < 60 ? a : b);
                if (close > 0.0f) std::fill(d.begin(), d.begin() + 8, close);
                c.measure(d.data(), 216, n), c.see_subject(link), c.step(kw, dt);
                all->push_back(c.conv);
            }
            return c.conv;
        };
        for (const float shot : {12.0f, 17.0f, 45.0f, 60.0f}) {
            std::vector<float> on, off;
            run(0.5f, true, 0.0f, shot, shot, 0.0f, &on), run(1.0f, true, 0.0f, shot, shot, 0.0f, &off);
            assert(near_eq(off[0], shot, 1e-4f) && near_eq(on[0], std::sqrt(10.0f * shot), 1e-4f));   // (at once, at the cut)
            for (float v : on) assert(near_eq(v, on[0], 2e-3f));   // (and it stays there: no slide after the cut)
            // (within a shot, from a near one: there in the end, never past it)
            on.clear();
            const float end = run(0.5f, true, 0.0f, 5.0f, shot, 0.0f, &on);
            assert(near_eq(end, std::sqrt(10.0f * shot), 0.06f));
            for (float v : on) assert(v <= std::sqrt(10.0f * shot) * 1.0001f);
        }
        auto same = [&](bool nobody, float link, float a, float b, float close) {
            std::vector<float> on, off;
            run(0.5f, nobody, link, a, b, close, &on), run(1.0f, nobody, link, a, b, close, &off);
            return on == off;
        };
        // (the slider's ends and between: 0 % stops at 10 m, each step up goes farther, 100 % is the shot's own distance to the bit,
        // and so is a controller nobody has given the row to)
        {
            StereoConv c;
            c.nobody = true;
            assert(c.shot_plane(45.0f) == 45.0f);
            float was = 0.0f;
            for (int pct = 0; pct <= 100; pct += 10) {
                c.wide = (float)pct / 100.0f;
                const float at = c.shot_plane(45.0f);
                assert(at > was && at >= 10.0f && at <= 45.0f && c.shot_plane(7.3f) == 7.3f && c.shot_plane(10.0f) == 10.0f);
                was = at;
                if (pct == 0) assert(at == 10.0f);
            }
            assert(was == 45.0f);
            for (float d = 10.0f; d < 60.0f; d += 0.137f) assert(c.shot_plane(d) == d);   // (still at 100 %)
            c.nobody = false, c.wide = 0.0f;
            assert(c.shot_plane(45.0f) == 45.0f);   // (play)
        }
        assert(same(true, 0.0f, 2.3f, 9.9f, 0.0f) && same(true, 0.0f, 10.0f, 1.2f, 0.0f));   // (up to 10 m)
        assert(same(true, 0.0f, 41.0f, 41.0f, 3.0f));   // (someone close at a cut to a wide shot: still taken, at their own distance)
        assert(same(false, 4.0f, 45.0f, 45.0f, 0.0f) && same(false, 30.0f, 45.0f, 45.0f, 0.0f));   // (play: Link, far ones too)
        assert(same(true, 30.0f, 45.0f, 45.0f, 0.0f) && same(false, 0.0f, 45.0f, 20.0f, 0.0f));   // (Link seen; first person)
        assert(!same(true, 0.0f, 45.0f, 45.0f, 0.0f));
    }
    // the near-wall clearance. In play: the largest of the last 12 readings and the old steps, exactly (a reading at a time,
    // as it was before 2026-12-21). In a talk: Link close to the camera on the right, coming and going from its samples as he
    // moves (the user's capture at his house: the scene's depth glided out and snapped back 3 times in 75 frames), holds; a
    // fly-by does not close it in; it opens once nothing has been near for 1.5 s, gently
    {
        uint32_t seed = 7;
        auto rnd = [&] { seed = seed * 1664525u + 1013904223u; return (float)(seed >> 8) / 16777216.0f; };
        StereoClearance c;
        float old_ring[12];
        for (float& v : old_ring) v = 1e9f;
        int old_at = 0;
        float dx = 2.0f, old_dx = 2.0f;
        for (int i = 0; i < 5000; i++) {
            if (i % 700 == 0) {   // (a cut)
                c.forget();
                for (float& v : old_ring) v = 1e9f;
            }
            const float z = rnd() < 0.5f ? 0.3f + 2.0f * rnd() : 4.0f + 30.0f * rnd();
            old_ring[old_at] = z, old_at = (old_at + 1) % 12;
            const float want = *std::max_element(old_ring, old_ring + 12), got = c.note(z, false);
            assert(got == want);
            const float t = std::clamp(got * 0.25f, 0.06f, 2.0f);
            const float lc = std::log(old_dx), lt = std::log(t);
            old_dx = std::exp(lc + (lt < lc ? std::max(0.30f * (lt - lc), -0.16f) : std::min(0.03f, 0.08f * (lt - lc))));
            dx = stereo_clearance_step(dx, t, false);
            assert(dx == old_dx);
        }
        // a talk: Link at 1.2 m for 20 readings, out of the samples for 4 (the house behind, 9 m), again and again
        StereoClearance t;
        float most = 0.0f, near_z = 0.0f, cap = 2.0f, fastest = 0.0f;
        for (int i = 0; i < 596; i++) {   // (ending on his last near reading)
            const float z = (i % 24) < 20 ? 1.2f : 9.0f;
            const float got = t.note(z, true);
            if (i >= 40) near_z = std::max(near_z, got);
            const float next = stereo_clearance_step(cap, std::clamp(got * 0.25f, 0.06f, 2.0f), true);
            fastest = std::max(fastest, std::fabs(std::log(next / cap))), cap = next;
        }
        assert(near_z == 1.2f);   // (held: never opened while he comes and goes)
        assert(fastest <= 0.03f + 1e-6f);
        // the same in play: opened at each of his steps out (what the user saw)
        StereoClearance q;
        for (int i = 0; i < 600; i++) most = std::max(most, i >= 40 ? q.note((i % 24) < 20 ? 1.2f : 9.0f, false) : (q.note((i % 24) < 20 ? 1.2f : 9.0f, false), 0.0f));
        assert(most == 9.0f);
        // his distance wobbling over seconds, 1.0 to 1.6 m (the next capture: the cap opened whenever his nearest moment left a
        // 1.5 s window, out over 12 frames, back over 50): never opened while the talk lasts, closed in only once, to his nearest
        {
            StereoClearance w;
            float last = 1e9f, ring[12], nearest = 1e9f;   // (nearest: the nearest 12 readings in a row, all of them)
            bool opened = false;
            for (int i = 0; i < 1200; i++) {
                const float z = 1.3f + 0.3f * std::sin(0.013f * (float)i) * std::sin(0.0047f * (float)i + 1.0f);
                ring[i % 12] = z;
                if (i >= 11) nearest = std::min(nearest, *std::max_element(ring, ring + 12));
                const float got = w.note(z, true);
                opened = opened || got > last, last = got;
            }
            assert(!opened && last == nearest && nearest < 1.2f);
        }
        // he leaves: held while the talk lasts; play's rule opens it after
        for (int i = 0; i < 600; i++) assert(t.note(9.0f, true) == 1.2f);
        int opened = -1;
        for (int i = 0; i < 200 && opened < 0; i++)
            if (t.note(9.0f, false) == 9.0f) opened = i + 1;
        assert(opened == 1);
        // a fly-by (5 readings at 0.5 m) closes in neither in play nor in a talk
        for (const bool talk : {false, true}) {
            StereoClearance f;
            float least = 1e9f;
            for (int i = 0; i < 120; i++) least = std::min(least, f.note(i >= 50 && i < 55 ? 0.5f : 9.0f, talk));
            assert(least == 9.0f);
        }
    }
    // the clearance eased in play (HOS_STEREO_CLEARANCE_EASE): the right camera's offset the screen gives (the least of the
    // cap and the free one), a flower pot passing (run conv-trace1: free 0.43 m, the cap's target 1.24 to 0.353 m for 90
    // frames and out again), a wall closing in, and nothing to ease
    {
        const float dt = 1.0f / 60.0f, free_dx = 0.43f;
        const auto pot = [&](bool eased, float* deepest) {   // (the fastest move of the screen, log a frame; and its change a frame)
            StereoClearanceEase e;
            float cap = 1.24f, shown = free_dx, fastest = 0.0f, was = 0.0f, jerk = 0.0f;
            *deepest = free_dx;
            for (int i = 0; i < 600; i++) {
                const float target = i >= 60 && i < 150 ? 0.353f : 1.24f;
                cap = eased ? e.step(cap, target, free_dx, dt) : stereo_clearance_step(cap, target, false);
                const float next = std::min(free_dx, cap), move = std::log(next / shown);
                fastest = std::max(fastest, std::fabs(move)), jerk = std::max(jerk, std::fabs(move - was));
                was = move, shown = next, *deepest = std::min(*deepest, next);
            }
            assert(near_eq(shown, free_dx, 0.01f));   // (all the way back once it has passed)
            assert(!eased || jerk <= 0.0008f);        // (no jolt as it starts, turns or ends)
            return fastest;
        };
        float hard_deep, soft_deep;
        const float hard = pot(false, &hard_deep), soft = pot(true, &soft_deep);
        assert(hard > 0.025f && soft <= 0.003f + 1e-5f);   // (before: ten times as fast)
        assert(soft_deep < 0.375f && soft_deep >= 0.353f - 1e-4f && near_eq(hard_deep, 0.353f, 0.01f));   // (it still gives way)
        // at half the frame rate: the same path in seconds
        {
            StereoClearanceEase a, b;
            float ca = 1.24f, cb = 1.24f;
            for (int i = 0; i < 40; i++) ca = a.step(a.step(ca, 0.353f, free_dx, dt), 0.353f, free_dx, dt), cb = b.step(cb, 0.353f, free_dx, 2.0f * dt);
            assert(near_eq(ca, cb, 0.02f));
        }
        // a wall beside the camera: from 3 m to 0.5 m in half a second, and at once from 1.1 m to 0.5 m (as in Link's house, run guard-house-1:
        // the first version snapped 16 % in a frame there). The right camera never in it, past half of the way for a few
        // frames only, in the end where the old rule has it, and slower on the way than the old rule
        for (const bool at_once : {false, true}) {
            StereoClearanceEase e;
            float cap = 1.0f, old = 1.0f, fast = 0.0f, was = free_dx, fast_old = 0.0f, was_old = free_dx;
            int late = 0;
            for (int i = 0; i < 300; i++) {
                const float z = at_once ? (i < 20 ? 1.1f : 0.5f) : std::max(0.5f, 3.0f - 2.5f * (float)i / 30.0f);
                const float target = std::clamp(z * 0.25f, 0.06f, 2.0f);
                cap = e.step(cap, target, free_dx, dt), old = stereo_clearance_step(old, target, false);
                const float s = std::min(free_dx, cap), so = std::min(free_dx, old);
                fast = std::max(fast, std::fabs(std::log(s / was))), was = s;
                fast_old = std::max(fast_old, std::fabs(std::log(so / was_old))), was_old = so;
                late += s > 0.5f * z;
                assert(at_once ? s < 0.9f * z : s < 0.7f * z);
            }
            assert(late <= 8 && near_eq(cap, 0.125f, 0.02f));
            assert(fast <= 0.09f + 1e-5f && fast < 0.8f * fast_old);
        }
        // nothing near, or no offset known: the old steps
        {
            StereoClearanceEase e;
            float cap = 2.0f;
            for (int i = 0; i < 300; i++) {
                const float target = 1.0f + 0.5f * std::sin(0.05f * (float)i);
                cap = e.step(cap, target, free_dx, dt);
                assert(std::min(free_dx, cap) == free_dx);
                assert(e.step(cap, target, 0.0f, dt) == stereo_clearance_step(cap, target, false));
            }
        }
    }
    // the game's camera pushed in on Link (StereoPush): his distance from 4.12 m to 3.55 in one frame, then to 2.4 in 40 (the
    // user's recording at the Market's fountain), and let out again. Link's place in depth, of 1920 px
    {
        const float dt = 1.0f / 60.0f, k = 0.075f;
        const auto play = [&](bool push, float* most, float* range) {
            StereoConv c;
            c.see_subject(4.12f), c.take(4.12f);
            float was = 0.0f, lo = 1e9f, hi = -1e9f;
            *most = 0.0f;
            for (int i = 0; i < 400; i++) {
                const float z = i < 100 ? 4.12f : i < 140 ? 3.55f - 1.15f * (float)(i - 100) / 40.0f : i < 260 ? 2.4f : std::min(4.12f, 2.4f + 1.72f * (float)(i - 260) / 40.0f);
                const float last = c.subject;
                c.see_subject(z);
                if (push) c.conv *= std::exp(StereoPush::follow(last, c.subject, k, dt));
                c.step(k, dt);
                const float at = 1920.0f * k * (1.0f - 0.9f * c.conv / z);
                if (i) *most = std::max(*most, std::fabs(at - was));
                was = at, lo = std::min(lo, at), hi = std::max(hi, at);
            }
            *range = hi - lo;
        };
        float still_most, still_range, most, range;
        play(false, &still_most, &still_range), play(true, &most, &range);
        assert(still_most > 15.0f && still_range > 80.0f);   // (as the user saw it)
        assert(most < 1.0f && range < 10.0f);
        // calm play is left alone: Link's distance drifting by under kCalm of depth a second, and standing; nobody before or now
        assert(StereoPush::follow(4.0f, 4.0f * std::exp(-0.9f * StereoPush::kCalm * dt / k), k, dt) == 0.0f);
        assert(StereoPush::follow(4.0f, 4.0f, k, dt) == 0.0f && StereoPush::follow(0.0f, 4.0f, k, dt) == 0.0f && StereoPush::follow(4.0f, 0.0f, k, dt) == 0.0f);
        assert(near_eq(StereoPush::follow(4.0f, 3.0f, k, dt), std::log(0.75f), 1e-4f) && near_eq(StereoPush::follow(3.0f, 4.0f, k, dt), std::log(4.0f / 3.0f), 1e-4f));
        // the clearance cap goes in with it; out, never past what is near allows
        assert(near_eq(StereoPush::cap(0.4f, 1.0f, std::log(0.75f)), 0.3f, 1e-4f) && near_eq(StereoPush::cap(0.4f, 1.0f, std::log(1.5f)), 0.6f, 1e-4f));
        assert(StereoPush::cap(0.4f, 0.45f, std::log(1.5f)) == 0.45f && StereoPush::cap(0.4f, 0.3f, std::log(1.5f)) == 0.4f);
    }
    // the grid: inside the image, over the middle
    {
        uint32_t x, y;
        stereo_conv_grid_at(1920, 1080, 24, 16, 0, 0, &x, &y);
        assert(x >= 499 && x <= 500 && y == 236);
        stereo_conv_grid_at(1920, 1080, 24, 16, 23, 15, &x, &y);
        assert(x >= 1419 && x <= 1420 && y >= 842 && y <= 843);
    }
    // a mirror: a reflection's view has a negative determinant
    {
        const float v[12] = {1, 0, 0, 3, 0, 1, 0, 4, 0, 0, 1, 5};
        const float m[12] = {1, 0, 0, 3, 0, -1, 0, 4, 0, 0, 1, 5};
        assert(near_eq(stereo_view_det(v), 1.0f, 1e-6f) && near_eq(stereo_view_det(m), -1.0f, 1e-6f));
    }
    // the HUD: positive behind the screen, the right eye's picture moved right
    assert(stereo_hud_pixels(1.0f, 1920) == 19 && stereo_hud_pixels(-0.5f, 1280) == -6 && stereo_hud_pixels(0.0f, 1920) == 0);
    // the floating text's nearest (the Dialogue box float row): its most (4.5) or more, or not a number, the float's own
    // -4.5 % stop; otherwise that far in front of the HUD's depth, never past the stop, never behind the HUD
    assert(stereo_text_floor(-1.0f, 4.5f) == -4.5f && stereo_text_floor(0.0f, 9.0f) == -4.5f && stereo_text_floor(2.0f, NAN) == -4.5f);
    assert(near_eq(stereo_text_floor(-1.0f, 1.5f), -2.5f, 1e-6f) && near_eq(stereo_text_floor(0.0f, 0.0f), 0.0f, 1e-6f));
    assert(near_eq(stereo_text_floor(-1.0f, 0.0f), -1.0f, 1e-6f) && near_eq(stereo_text_floor(2.0f, 1.0f), 1.0f, 1e-6f));
    assert(near_eq(stereo_text_floor(-4.0f, 4.0f), -4.5f, 1e-6f) && stereo_text_floor(-1.0f, -1.0f) == -4.5f);
    // which draws after the mark move with it (a 1920 x 1080 picture)
    {
        const uint64_t pic = 1920ull * 1080;
        const HudSample icon[] = {{267 * 107, false}, {341 * 341, false}};          // (the HUD's own textures)
        const HudSample icon3d[] = {{73 * 33, true}, {64 * 62, true}};              // (3D icons the game drew with the camera)
        const HudSample world[] = {{1920 * 1080, true}};                            // (the world's picture copied in)
        const HudSample half[] = {{960 * 540, true}, {64 * 64, false}};             // (a quarter of the picture: the world's)
        assert(stereo_hud_moves(icon, 2, pic) && stereo_hud_moves(icon3d, 2, pic));
        assert(!stereo_hud_moves(world, 1, pic) && !stereo_hud_moves(half, 2, pic));
        assert(!stereo_hud_moves(nullptr, 0, pic));                                 // (a flat overlay: a fade, a bar)
        const HudSample rooms[] = {{2000 * 2000, true}};                            // (the minimap's rooms, an eye image)
        const float corner[4] = {0.82f, 0.68f, 0.98f, 0.96f}, whole[4] = {0.0f, 0.0f, 1.0f, 1.0f};
        const float strip[4] = {0.0f, 0.70f, 1.0f, 0.96f};
        assert(stereo_hud_moves(rooms, 1, pic, corner) && stereo_hud_moves(world, 1, pic, strip));
        assert(!stereo_hud_moves(rooms, 1, pic) && !stereo_hud_moves(world, 1, pic, whole));
        assert(!stereo_hud_moves(nullptr, 0, pic, corner));                         // (nothing sampled: still at the screen)
        // (a larger dungeon's rooms: Jabu-Jabu's pane, more than half the picture each way, run jabu-map-3; one over the
        // whole picture, a map larger still. Their image is no picture's shape: it moves wherever its pane is. The world's
        // copy, the picture's shape, stays by the rule above; with no pane known, and in a menu, both stay)
        const HudSample map_rooms[] = {{2000 * 2000, true, false}, {64 * 64, false}};
        const float jabu[4] = {0.627f, 0.193f, 1.168f, 1.156f}, huge[4] = {-0.3f, -0.6f, 1.3f, 1.6f};
        const float letterbox[4] = {0.0f, 0.1f, 1.0f, 0.9f};
        assert(stereo_hud_moves(map_rooms, 2, pic, jabu) && stereo_hud_moves(map_rooms, 2, pic, huge));
        assert(!stereo_hud_moves(world, 1, pic, jabu) && !stereo_hud_moves(world, 1, pic, letterbox));
        assert(!stereo_hud_moves(map_rooms, 2, pic) && !stereo_hud_moves(map_rooms, 2, pic, huge, true));
        assert(stereo_hud_rooms(map_rooms, 2, pic) && !stereo_hud_rooms(world, 1, pic) && !stereo_hud_rooms(half, 2, pic));
        assert(!stereo_hud_rooms(icon3d, 2, pic) && !stereo_hud_rooms(nullptr, 0, pic));
        assert(stereo_picture_shaped(1920, 1080, 1920, 1080) && stereo_picture_shaped(960, 540, 1920, 1080));
        assert(stereo_picture_shaped(1920, 1088, 1920, 1080) && stereo_picture_shaped(3440, 1440, 2580, 1080));
        assert(!stereo_picture_shaped(2000, 2000, 1920, 1080) && !stereo_picture_shaped(1920, 1080, 2580, 1080));
        // (a menu's frame, no gameplay upscale, run menu-conv-1: every pane short of the whole picture moves, its own 2D
        // pieces drawn into eye images (the Items page's grid, 1120 x 1333) and its fills sampling nothing; a pane over
        // the whole picture and a draw with no pane keep the rule: the blurred picture behind the menu keeps its depth)
        const HudSample grid[] = {{1120 * 1333, true}};
        const float items[4] = {0.0f, 0.10f, 0.53f, 1.0f};
        assert(stereo_hud_moves(grid, 1, pic, items, true) && !stereo_hud_moves(grid, 1, pic, items));
        assert(stereo_hud_moves(nullptr, 0, pic, corner, true) && stereo_hud_moves(world, 1, pic, strip, true));
        assert(!stereo_hud_moves(world, 1, pic, whole, true) && !stereo_hud_moves(world, 1, pic, nullptr, true));
        assert(!stereo_hud_moves(nullptr, 0, pic, whole, true) && !stereo_hud_moves(nullptr, 0, pic, nullptr, true));
    }
    // nn::ui2d pane box: Deku Tree minimap parchment e24015d0c9fbefcc (1800x1800 scaled 0.95 at (1180.32, -867.84)) extends
    // past the bottom edge to v1 = 1.298 (failed the old 1.25 limit), and must still get its box in the minimap corner;
    // completely off-screen or huge boxes are rejected
    {
        float c1[16] = {};
        c1[0] = 2.0f / 3840.0f;
        c1[5] = 2.0f / 2160.0f;
        float pane[30] = {};
        pane[0] = 0.95f; pane[3] = 1180.3201f;
        pane[5] = 0.95f; pane[7] = -867.8400f;
        pane[28] = 1800.0f; pane[29] = 1800.0f;
        float uv[4] = {};
        assert(stereo_ui2d_pane_box(c1, pane, uv));
        assert(near_eq(uv[0], 0.5847f, 2e-3f) && near_eq(uv[1], 0.5059f, 2e-3f));
        assert(near_eq(uv[2], 1.0300f, 2e-3f) && near_eq(uv[3], 1.2976f, 2e-3f));
        // off-screen pane (completely below the picture): rejected
        pane[7] = -2500.0f;
        pane[28] = 200.0f; pane[29] = 200.0f;
        assert(!stereo_ui2d_pane_box(c1, pane, uv));
        // wildly oversized pane: rejected
        pane[7] = 0.0f;
        pane[28] = 10000.0f; pane[29] = 10000.0f;
        assert(!stereo_ui2d_pane_box(c1, pane, uv));
        // a very large dungeon's rooms, Link at one end of it: past the limits, but within the rooms' own; not one off the picture
        pane[0] = pane[5] = 1.0f; pane[3] = 3000.0f; pane[7] = -867.0f;
        pane[28] = 4000.0f; pane[29] = 4000.0f;
        assert(!stereo_ui2d_pane_box(c1, pane, uv) && stereo_ui2d_pane_box(c1, pane, uv, stereo_pane_far));
        assert(near_eq(uv[0], 0.7604f, 2e-3f) && near_eq(uv[2], 1.8021f, 2e-3f));
        pane[3] = 4000.0f;
        assert(!stereo_ui2d_pane_box(c1, pane, uv, stereo_pane_far));
    }
    // HUD background-capture blit source transform (Deku Tree minimap #956 400x400 capture from 1920x1080 #2):
    // partial sub-rectangle maps through the eye's (ox, oy, sx, sy) and clamps; full-screen copies are untouched
    {
        const int32_t W = 1920, H = 1080, shift = 125, vcrop = 35;
        const float sx = (float)(W - shift) / (float)W, sy = (float)(H - 2 * vcrop) / (float)H;
        const float ox_l = (float)shift, ox_r = (float)stereo_hud_pixels(-1.0f, W) * sx;
        int32_t lx0 = 1578, ly0 = 735, lx1 = 1878, ly1 = 1035;
        assert(stereo_hud_blit_src(W, H, ox_l, (float)vcrop, sx, sy, lx0, ly0, lx1, ly1));
        assert(lx0 == (int32_t)std::lround(ox_l + 1578.0 * sx) && lx1 == (int32_t)std::lround(ox_l + 1878.0 * sx));
        assert(ly0 == (int32_t)std::lround((double)vcrop + 735.0 * sy) && ly1 == (int32_t)std::lround((double)vcrop + 1035.0 * sy));
        int32_t rx0 = 1578, ry0 = 735, rx1 = 1878, ry1 = 1035;
        assert(stereo_hud_blit_src(W, H, ox_r, (float)vcrop, sx, sy, rx0, ry0, rx1, ry1));
        assert(rx0 < 1578 && rx1 < 1878 && ry0 == ly0 && ry1 == ly1);
        // full-screen blit: must NOT be HUD-transformed
        int32_t fx0 = 0, fy0 = 0, fx1 = W, fy1 = H;
        assert(!stereo_hud_blit_src(W, H, ox_l, (float)vcrop, sx, sy, fx0, fy0, fx1, fy1));
        assert(fx0 == 0 && fy0 == 0 && fx1 == W && fy1 == H);
    }
    std::puts("ok");
    return 0;
}
"""


def source_checks():
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    # (the Dialogue box float row: the band's float stops at its floor, and a held card or panel is kept behind it)
    assert "settings_now().stereo_text_float / 10.0f" in eyes and "return stereo_text_floor(hud_percent(), lim);" in eyes
    assert "return std::clamp(geom_pct - 0.35f, std::min(text_float_floor(), base_hud), base_hud);" in eyes
    # (reckoned with the plane the next frame is drawn with, after it is set: in conv_read it was still the last shot's)
    assert eyes.index("        conv_frame = plane_now();\n        conv_used = push_looked = false;\n") < eyes.index("        sub_float();\n") < eyes.index("conv_state.plane = conv_frame;")
    assert "if (sub_have) sub_hud_target = text_clear_pct(sub_z);" in eyes and "text_ready = text_depth.n > 0;" in eyes
    assert "sub_have = false, text_depth.n = text_depth.at = 0, text_cuts++;" in eyes   # (a cut)
    # (read back a sample at a time: in memory the CPU caches)
    assert "create_buffer_cached(4u * kConvTotal, VK_BUFFER_USAGE_TRANSFER_DST_BIT, r.conv_buf, r.conv_alloc, &r.conv_map)" in eyes
    # (a subtitle's own samples: read where stereo_text_u and _v put them, noted from there, and its own limit)
    assert "(uint32_t)((float)t->width * stereo_shape_out(shape.su, stereo_text_u(i)))" in eyes and "(uint32_t)((float)t->height * stereo_text_v(j))" in eyes
    assert "const uint32_t idx = (uint32_t)(kConvText0 + j * STEREO_TEXT_COLS + i);" in eyes and "stereo_text_note(&text_depth, dist + kConvText0);" in eyes
    assert "stereo_text_clear(&text_depth, b, k, stereo_packed_k(eye_k_base(), !camera_in_projection()), conv_frame, hud_percent(), line_float_floor());" in eyes
    # (the band's float from the packed separation, as the speech bubbles': stereo_bubbles.h stereo_packed_k)
    assert "const float k = stereo_packed_k(eye_k_base(), !camera_in_projection());" in eyes
    assert "const float geom_pct = 100.0f * k * (1.0f - conv_frame / z);" in eyes
    assert "return std::max(stereo_card_percent(&card, std::min(at, sub_hud_pct)), std::min(text_float_floor(), at));" in eyes
    # (a dialogue box: the scene under its own panes, a subtitle's samples and spring, one stray sample, the subtitle's limit)
    assert "panel_live = text_panel_pct(panel.cluster.u1 > panel.cluster.u0 ? panel.cluster : panel.panel);" in eyes and "            eff_hud = panel_percent(eff_hud);\n" in eyes
    assert "stereo_panel_clear(&text_depth, b, k, stereo_packed_k(eye_k_base(), !camera_in_projection()), conv_frame, hud_percent(), panel_float_floor());" in eyes
    # (a box's own reach, 15 %: the scene holds still in a talk, the box clears it; subtitles keep 8.5)
    assert 'r_env && *r_env ? (float)atof(r_env) : 15.0f);' in eyes and 'getenv("HOS_STEREO_BOX_REACH")' in eyes
    assert "r_env && *r_env ? (float)atof(r_env) : 8.5f);" in eyes
    assert "stereo_line_percent(&panel_line, cur_frame, std::min(hud, panel_live), text_ready, text_cuts, last_frame_s)" in eyes
    assert "panel_near_frames" not in eyes and "std::min(hud, sub_hud_pct)" not in eyes
    assert "-4.5f, base_hud)" not in eyes
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    # (the convergence and the separation's gain fixed for a frame: a change mid-frame gave Star Fox's prepass and colour pass
    # different cameras)
    k_row = block(eyes, "float eye_k_setting() {")   # (on a monitor the row's own; the headset's limit: test_stereo_pack.py)
    assert k_row.index("const float k = pct > 0.0f ? pct / 100.0f : 0.0f;") < k_row.index("if (stereo_eyes_mode() != 9) return k;")
    assert "float eye_k() { return eye_k_base() * gain_frame; }" in eyes
    assert "conv_auto() ? conv_frame :" in eyes
    # (the separation itself fixed for a frame too: read live, the hotkeys' F3 and F4 flashed the right eye at each step.
    # Latched at the frame's end, after its packing, beside the gain)
    assert "float eye_k_base() { return k_frame >= 0.0f ? k_frame : eye_k_setting(); }" in eyes
    end = eyes[eyes.index("void stereo_eyes_frame_end(VkCommandBuffer cmd, uint64_t frame) {"):]
    end = end[:end.index("\n}\n")]
    assert "k_frame = eye_k_setting();" in end and end.index("gain_frame = ") < end.index("k_frame = eye_k_setting();")
    assert eyes.count("eye_k_setting()") == 3   # (its definition, the latch, eye_k_base's first frame: nothing else)
    # (the Auto convergence trim, the hotkeys' nearer and farther at Auto: Auto's distance scaled, 50 to 200 %, 0 none)
    assert "const float base = conv_auto() ? conv_state.conv * conv_trim() : (float)settings_now().stereo_conv / 10.0f;" in eyes
    assert "return pct > 0 ? std::clamp((float)pct, 50.0f, 200.0f) / 100.0f : 1.0f;" in eyes
    # (the calm controller: stepped once a frame with the separation without its gain and the frame's own seconds; the subject,
    # Link, from the host's position under the frame's main view-projection, its clip w his depth along the view)
    assert eyes.count("conv_state.step(") == 1 and "conv_state.step(eye_k_base(), (float)(ms / 1000.0));" in eyes
    assert "conv_state.see_subject(subject_z);" in eyes and "host->stereo_subject(pos)" in eyes
    assert "subject_z = subject_depth(conv_vp, pos, c, &too_near, &off_pic);" in eyes and "return *too_near || *off_pic ? 0.0f : c[3];" in eyes
    # (the close one at a cut: only with no Link to follow, a frame with no view changing nothing; its switch)
    assert "bool nobody = conv_state.nobody;" in eyes and "if (conv_have_vp) nobody = false;" in eyes
    assert "st_subject_nopos++, nobody = true;" in eyes
    assert "conv_state.near_on = near_env, conv_state.nobody = nobody, conv_state.instant_on = instant_env;" in eyes and 'getenv("HOS_STEREO_CONV_NEAR")' in eyes
    assert 'getenv("HOS_STEREO_CONV_INSTANT")' in eyes   # (a cutscene's cut: the separation back at once; 0, the fade)
    assert "SW(HOS_STEREO_CONV_NEAR, kill, bool," in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")
    # (someone small: the whole grid's nearest sample, before the middle's measurement)
    assert eyes.index("conv_state.see_lone(dist, kConvGX * kConvGY);") < eyes.index("conv_state.measure(center_dist, cn, near_plane)")
    # (a close pass: the same samples with their places, conv_sample's; the plane drawn with; the separation's share; its switch)
    assert "conv_state.measure(center_dist, cn, near_plane), conv_state.see_close(center_dist, center_x, cn);" in eyes
    assert "center_x[cn] = 0.05f + 0.90f * ((float)i + 0.5f) / (float)kConvGX" in eyes
    assert "const float fx = stereo_shape_out(shape.su, 0.05f + 0.90f * ((float)i + 0.5f) / (float)kConvGX);" in eyes
    assert "gain_frame = conv_auto() ? conv_state.gain * conv_state.ease : 1.0f;" in eyes
    assert eyes.index("        conv_frame = plane_now();\n        conv_used = push_looked = false;\n") < eyes.index("conv_state.plane = conv_frame;")
    assert "conv_state.pass_on = pass_env;" in eyes and 'getenv("HOS_STEREO_CONV_PASS")' in eyes
    # (off unless asked for: the background's depth jumped with it at Link's house)
    assert 'getenv("HOS_STEREO_CONV_PASS");\n                    return e && *e && atoi(e) != 0;' in eyes
    assert "SW(HOS_STEREO_CONV_PASS, attempt, bool," in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")
    # (a cutscene's wide shots: the Wide cutscene shots row, read each frame so that moving the slider shows, the switch over it;
    # the row in the game's menu and the launcher, half by default, there only while Convergence is Auto)
    wide = block(eyes, "float conv_wide() {")
    assert 'getenv("HOS_STEREO_CONV_WIDE")' in wide and "w_env && *w_env ? atoi(w_env) : settings_now().stereo_wide_shots;" in wide
    assert "return std::clamp((float)pct, 0.0f, 100.0f) / 100.0f;" in wide
    assert eyes.index("conv_state.wide = conv_wide();") < eyes.index("conv_state.step(eye_k_base(), (float)(ms / 1000.0));")
    assert "SW(HOS_STEREO_CONV_WIDE, diag, int," in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")
    rows = (ROOT / "game/mods/graphics/mod.toml").read_text(encoding="utf-8").split("[[settings]]\n")
    mine = [r for r in rows if 'id = "stereo_wide_shots"\n' in r]
    assert len(mine) == 1 and 'type = "slider"\nmin = 0\nmax = 100\nstep = 10\ndefault = 50\n' in mine[0]
    assert 'abi = ["renderer"]' in mine[0] and 'hideWhen = "stereo == 0 || stereo_conv != 0"' in mine[0]
    assert '("graphics", "stereo_wide_shots"),' in (ROOT / "builder/crates/longshot-builder/src/launcher.rs").read_text(encoding="utf-8")
    # (the near-wall clearance: the 10th percentile (a surface, not a fairy or a post) of the grid's right half and the
    # right-edge strip, held for kNearHeld readings, nothing near before the first, forgotten at a cut; down at most 0.16 in
    # log a frame)
    assert "for (int i = kConvGX / 2; i < kConvGX; i++) {" in eyes
    # (its readings and steps: StereoClearance and stereo_clearance_step, play's as before, checked above; a talk while a
    # dialogue box is up and a second after)
    assert "const float z_near = clearance.note(valid[std::min(valid.size() - 1, (size_t)(0.10f * (float)valid.size()))], in_talk());" in eyes
    assert "near_cap_dx = stereo_clearance_step(near_cap_dx, near_cap_target, in_talk());" in eyes
    # (eased in play, never in a talk; HOS_STEREO_CLEARANCE_EASE=0, the line above)
    assert 'getenv("HOS_STEREO_CLEARANCE_EASE");\n        return !(e && *e && atoi(e) == 0);' in eyes
    assert "if (clearance_ease_on() && !in_talk()) {" in eyes
    # (a camera pushed in on Link: never after a cut, and not with the switch at 0; within the frame, before the right eye has drawn
    # anything with the plane, else not in that frame: every camera of the right eye says that it has)
    assert "conv_state.after_cut ? 0.0f : conv_state.subject;" in eyes
    assert "if (clearance_ease_on()) push_follow(subject_was, (float)(ms / 1000.0));" in eyes and eyes.count("push_follow(") == 3
    look = eyes[eyes.index("static void push_look(const float vp[16]) {"):]
    look = look[:look.index("\n}\n")]
    assert "if (push_looked || !clearance_ease_on() || !conv_auto() || conv_state.after_cut || hud_late) return;" in look
    assert look.index("if (conv_used) {") < look.index("conv_state.see_subject(z);") < look.index("conv_frame = plane_now()")
    for name in ("int stereo_pvm_all(", "bool stereo_eyes_view_projection(", "float stereo_eyes_screen_du("):
        body = eyes[eyes.index("\n" + name):]
        assert body.index("conv_used = true;") < body.index("effective_conv("), name
    note = eyes[eyes.index("void stereo_eyes_conv_note("):]
    assert note.index("memcpy(conv_vp, block + 0x30") < note.index("push_look(conv_vp);") < note.index("\n}\n")
    camera = eyes[eyes.index("\nbool stereo_eyes_camera("):]
    assert "if (dlss_picture_projection(p, stereo_eyes_wide()) && stereo_view_det(view) > 0.0f) push_look(vp);" in camera
    assert camera.index("push_look(vp);") < camera.index("= eye_camera_patch(") < camera.index("conv_used |= patched;")
    assert "SW(HOS_STEREO_CLEARANCE_EASE, kill, bool," in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")
    assert "bool in_talk() { return dialogue_seen_frame && cur_frame - dialogue_seen_frame <= 60; }" in eyes
    assert "if (panel_on) dialogue_seen_frame = cur_frame;" in eyes
    assert "static const bool held_ready = (near_held_forget(), true);" in eyes and "near_held_forget();" in eyes
    assert "near_cap_dx = near_cap_target = 2.0f, near_cap_have = false;" in eyes   # (a cut: nothing near, no dip)
    # (the previous frame's matrices with the previous frame's offset; the culling distance the game reads never short)
    assert "kc_prev = eye_k() * conv_frame;" in eyes
    for f in ("stereo_block_patch_prev(block,", "stereo_froxel_block_patch_prev(block,", "stereo_ss_block_patch_prev(block,",
              "stereo_fx_frag_block_patch_prev(block,"):
        assert f in eyes, f
    cull = eyes[eyes.index("void cull_mm_update() {"):]
    cull = cull[:cull.index("\n}\n")]
    assert "const float k = eye_k_base();" in cull and "for (int v : recent) held = std::max(held, v);" in cull
    # (the grid is read once its frame's work is done, with the marker that frees the frame's scratch)
    assert "if (stereo_eyes_shifting()) conv_sample(cmd);" in eyes and "conv_read(r);" in eyes
    assert "kConvSub = 24" in eyes and "if (sub_have && sub_hud_cut_wait) {" in eyes and "sub_hud_pct = sub_hud_target;" in eyes
    # (the HUD's viewport transform: both eyes on the picture the upscale wrote, not for draws with the picture's camera)
    assert "return stereo_eyes_shifting() && color0 && hud_picture" in eyes
    assert "if (!stereo_eyes_hud_candidate(color0) || !width || !height) return xf;" in eyes
    # (the world's copy into the presented picture samples a large eye image, and a flat overlay samples nothing: both stay;
    # the images it samples, not those it writes, by stereo_hud_moves)
    assert "if (m.t && !m.written && n < 32) samples[n++] = {(uint64_t)m.t->width * m.t->height, twin_of(m.t) != nullptr};" in eyes
    # (the rooms of a dungeon's minimap: told by their image's shape, at the HUD's depth, and no pane of the bubbles', the
    # cards' or the dialogue panels' bookkeeping: Jabu-Jabu's is as large as a dialogue box and may be centred as one)
    xform = eyes[eyes.index("StereoHudXform stereo_eyes_hud_xform("):]
    xform = xform[:xform.index("\n}\n")]
    assert "samples[n++] = {(uint64_t)m.t->width * m.t->height, twin_of(m.t) != nullptr,\n                            stereo_picture_shaped(m.t->width, m.t->height, color0->width, color0->height)};" in xform
    assert "const bool rooms = !hud_late && ui_uv && stereo_hud_rooms(samples, n, (uint64_t)color0->width * color0->height);" in xform
    assert xform.index("if (stereo_eye_right && rooms) {") < xform.index("} else if (stereo_eye_right) {") < xform.index("bubble_depth(ui_uv")
    assert "if (ui_uv && !hud_late && !rooms) bubble_note_left(ui_uv);" in xform and "if (ui_uv && !hud_late && !rooms) {" in xform
    assert "if (!stereo_hud_moves(samples, n, (uint64_t)color0->width * color0->height)) {" in eyes
    # (a large eye image placed in a part of the screen, the minimap's rooms, moves: the pane's box decides)
    assert "if (!stereo_hud_moves(samples, n, (uint64_t)color0->width * color0->height, ui_uv, hud_late)) {" in eyes
    # (a frame with no gameplay upscale, the pause menu, run menu-conv-1: its first draw into the last mark's picture marks
    # it, before both places that ask whether a draw is the HUD's; only that picture is then the HUD's; the mark forgotten
    # each frame; an upscale's mark is never a late one)
    late = eyes[eyes.index("void stereo_eyes_hud_late_mark(const Texture* color0) {"):]
    late = late[:late.index("\n}\n")]
    assert "stereo_eye_right || hud_picture || !color0 || !hud_last_mark_id || color0->id != hud_last_mark_id" in late
    assert "hud_picture = color0, hud_picture_id = color0->id, hud_late = true;" in late
    assert "hud_picture = picture, hud_picture_id = picture->id, hud_last_mark_id = picture->id, hud_late = false;" in eyes
    assert "hud_picture = nullptr, conv_depth = nullptr, hud_late = false;" in eyes
    assert "(hud_late ? color0->id == hud_picture_id : color0->width == hud_picture->width && color0->height == hud_picture->height)" in eyes
    for site in ("    if (stereo_eyes_frame() && at.n && stereo_eyes_hud_candidate(at.color[0])) {\n",
                 "    const bool hud_candidate = stereo_eyes_frame() && at.n && stereo_eyes_hud_candidate(at.color[0]);\n"):
        i = draw.index(site)
        assert "stereo_eyes_hud_late_mark(at.color[0]);" in draw[draw.rindex("\n", 0, i - 1):i], site
    assert draw.count("stereo_eyes_hud_late_mark(") == 2
    # (only a frame the gameplay upscale drew cuts, steps the convergence and is the camera the next is compared with: the
    # menu's own 3D views as its pages change were cuts, run menu-gap-1)
    assert "const bool play_frame = hud_picture && !hud_late;\n        if (play_frame) {\n            double move = 0, turn = 0;" in eyes
    assert "if (conv_have_vp && play_frame) memcpy(last_vp, conv_vp, sizeof last_vp), last_have_vp = true;" in eyes
    assert eyes.index("const bool play_frame = hud_picture && !hud_late;") < eyes.index("hud_picture = nullptr, conv_depth = nullptr, hud_late = false;")
    assert "reads_pane |= st.nvn_stage == 0 && (st.info.constant_buffer_mask >> (3 + 1) & 1u);" in draw
    assert "if (reads_pane && u1.addr && u1.size == 0x90 && pane_buffer.addr && pane_buffer.size >= 0x78) {" in draw
    assert "if (okp) have_uv = stereo_ui2d_pane_box(c1, pane, ui_uv);" in draw
    # (a pane past the limits: its box for the minimap's rooms alone)
    assert "if (okp && !have_uv) far_uv = stereo_ui2d_pane_box(c1, pane, ui_uv, stereo_pane_far);" in draw
    assert "have_uv ? ui_uv : nullptr, far_uv ? ui_uv : nullptr);" in draw
    far = "if (!ui_uv && far_uv && !hud_late && stereo_hud_rooms(samples, n, (uint64_t)color0->width * color0->height)) ui_uv = far_uv;"
    assert eyes.count("far_uv") == 6 and "if (far_uv) stereo_shape_box(picture_shape(), far_uv, far_frame), far_uv = far_frame;" in eyes and far in eyes and eyes.index(far) < eyes.index("(uint64_t)color0->width * color0->height, ui_uv, hud_late)) {")
    # (symmetric stereo-window crop + per-eye HUD viewport mapping)
    assert "StereoHudXform stereo_eyes_hud_xform(" in eyes
    assert "if (!dump_on() && !hud_xf.active && " in draw and "if (hud_xf.active || matcap) cb.dyn_fast.on = false;" in draw
    assert "reads_picture_camera(s, p)" in draw
    # (Longshot: every gameplay upscale's picture, the stand-ins', the stub's and the game's own network's, is finished in one
    # place, finish_upscale_picture: the HUD's mark is there, after the picture's own passes)
    assert draw.count("stereo_eyes_hud_mark(") == 1
    finish = draw[draw.index("static void finish_upscale_picture(VkCommandBuffer cmd"):]
    assert "stereo_eyes_hud_mark(" in finish[:finish.index("\n}\n")]
    # (both pointers forgotten with their texture)
    assert "if (conv_depth == t) conv_depth = nullptr;" in eyes and "if (hud_picture == t) hud_picture = nullptr;" in eyes
    xfer = (ROOT / "gpu/vk/vk_xfer.cpp").read_text(encoding="utf-8")
    assert "if (stereo_eyes_frame()) stereo_eyes_blit(cmd, *s.tex, *d.tex, bl, filter);" in xfer
    assert "void stereo_eyes_blit(VkCommandBuffer cmd, const Texture& src, const Texture& dst, VkImageBlit& left_bl, VkFilter filter)" in eyes


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    source_checks()
    with tempfile.TemporaryDirectory(prefix="stereo-conv-") as tmp:
        src, exe = Path(tmp) / "conv.cpp", Path(tmp) / "conv.exe"
        src.write_text(TEST, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"), str(src), "-o",
                        str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("stereo conv: depth distances, automatic convergence, cuts, grid, mirrors and the HUD's shift checked")


if __name__ == "__main__":
    main()
