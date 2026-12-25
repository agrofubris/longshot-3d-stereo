// (stereo port) Where the painter's overlays go in a split stereo mode: the start-up screen, the menus, the mods' HUDs and
// windows. Without stereo they are drawn once over the whole window. In side by side, cross-view, full side by side and top
// and bottom each eye has its own place in the window, and a display (or glasses) shows each place to one eye, stretched
// back to the picture's shape in the half modes: an overlay drawn once over the whole window would be cut in two, half in
// each eye. So it is drawn once in each eye's place, the same in both (no depth: at the screen), laid out at the size that
// place is seen at. The interlaced modes keep it whole (both eyes see its rows; the same picture to each), and so does Leia
// SR (two identical views weave back into the same picture).
//
// The pointer, given in the window's pixels, is mapped into the eye's place it is over, so a click lands where it is seen.
// Plain C++, no Vulkan: tests/test_stereo_overlay.py compiles it on its own.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>

namespace mkwvk {

struct OverlayRect {
    int32_t x, y;
    uint32_t w, h;
};

struct OverlayTargets {
    int n = 0;                             // 0: the whole window, as without stereo; 2: once in each eye's place
    OverlayRect eye[2]{};
    uint32_t layout_w = 0, layout_h = 0;   // the size the overlays are laid out at (n == 2): what each eye sees
};

// The overlays' places for stereo mode `mode` (stereo_eyes_mode(): 1 side by side, 2 full side by side, 3 cross-view,
// 6 top and bottom, 8 HDMI frame packing split the window; the others do not) with the picture at (px, py, pw, ph) in a window of W x H
// (the whole window when nothing is shown under them, the start-up screen) and each eye's picture of aspect `aspect`
// (width over height; 0 or less: the place's own). Side by side splits the picture's place into a left and a right half,
// top and bottom into a top and a bottom one, frame packing the same with the signal's gap between; each eye's overlays are laid out at the size its place is seen at: the
// place's height and the picture's aspect beside each other, its width and the aspect above each other.
inline OverlayTargets stereo_overlay_targets(int mode, int32_t px, int32_t py, uint32_t pw, uint32_t ph, double aspect,
                                             uint32_t W, uint32_t H) {
    OverlayTargets t;
    const bool beside = mode == 1 || mode == 2 || mode == 3, above = mode == 6 || mode == 8;
    if ((!beside && !above) || !W || !H) return t;
    if (!pw || !ph) px = 0, py = 0, pw = W, ph = H;
    if (beside && pw < 2) return t;
    if (above && ph < 2) return t;
    if (beside) {
        const uint32_t hw = pw / 2;
        t.eye[0] = {px, py, hw, ph};
        t.eye[1] = {px + (int32_t)hw, py, pw - hw, ph};
    } else {
        const uint32_t hh = mode == 8 ? (uint32_t)(((uint64_t)ph * 24 + 24) / 49) : ph / 2;   // (24 parts of 49 an eye: stereo_pack.h)
        t.eye[0] = {px, py, pw, hh};
        t.eye[1] = mode == 8 ? OverlayRect{px, py + (int32_t)(ph - hh), pw, hh} : OverlayRect{px, py + (int32_t)hh, pw, ph - hh};
    }
    const OverlayRect& e = t.eye[0];
    const double a = aspect > 0 && std::isfinite(aspect) ? aspect : (double)e.w / (double)e.h;
    if (beside) {
        t.layout_h = e.h;
        t.layout_w = (uint32_t)std::max(1.0, std::floor((double)e.h * a + 0.5));
    } else {
        t.layout_w = e.w;
        t.layout_h = (uint32_t)std::max(1.0, std::floor((double)e.w / a + 0.5));
    }
    t.n = 2;
    return t;
}

// The pointer at (x, y) in the window's pixels in the overlays' layout (their n == 2): the eye's place it is over (the
// nearer one when it is over neither: a bar beside the picture), mapped into the layout's size. False (x and y left as
// they are) when the overlays are not split.
inline bool stereo_overlay_pointer(const OverlayTargets& t, int* x, int* y) {
    if (t.n != 2 || !x || !y) return false;
    const auto dist = [&](const OverlayRect& r) {
        const double cx = std::clamp((double)*x, (double)r.x, (double)r.x + r.w - 1);
        const double cy = std::clamp((double)*y, (double)r.y, (double)r.y + r.h - 1);
        return (cx - *x) * (cx - *x) + (cy - *y) * (cy - *y);
    };
    const OverlayRect& r = dist(t.eye[1]) < dist(t.eye[0]) ? t.eye[1] : t.eye[0];
    if (!r.w || !r.h) return false;
    const double fx = std::clamp(((double)*x - r.x) / r.w, 0.0, 1.0), fy = std::clamp(((double)*y - r.y) / r.h, 0.0, 1.0);
    *x = (int)std::min<double>(std::floor(fx * t.layout_w), (double)t.layout_w - 1);
    *y = (int)std::min<double>(std::floor(fy * t.layout_h), (double)t.layout_h - 1);
    return true;
}

}  // namespace mkwvk
