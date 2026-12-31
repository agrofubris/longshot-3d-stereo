// (stereo) The pause menu's 3D models and the picture behind them (HOS_STEREO_MENU_FIT, vk_stereo_eyes.cpp
// stereo_eyes_menu_xform). The arithmetic and the rule, game-free: tests/test_stereo_menu_fit.py
//
// A frame of the menu, as the game draws it into its picture P:
//   1. the last picture of play, blurred, over the whole of P (640 x 360 at 1920 x 1080), and the paper's pattern over it;
//   2. P copied into another target, the page's model (Link, an item) drawn over that copy with a camera of its own;
//   3. that target put back over the whole of P, and the page's panes over it.
// The packing shows [shift..W] of the left eye's picture and [0..W - shift] of the right's, and the panes are fitted into that
// window. 3 was not: a model at u of the width stood at (u - k) / (1 - k) of the window, left of its frame and 1 / (1 - k)
// times its size (Link 5.7 % of the width, an item 8.6 %, at 10 % of separation). And 1 was, as if it were a pane: each eye's
// picture whole in its window loses the pair's turn, k of the width, and everything in it stood in front of the screen.
//
// So: 1 stays each eye's own picture, as in play. 3 goes into the window, the right eye's with the turn the packing does not
// give a picture fitted there. 2 is the other way round, so what lay under the model comes back where it was and only the
// model is moved.
// With the turn, 3 leaves a strip of the right eye's window empty at the left, shift wide in the model's target. What is under it in
// P is in place but has not had the game's grading, which the target gets with the model: a pale strip. As much of the target is
// past the window's right edge, not seen: 2 and 3 are drawn once more there, one picture's width aside (stereo_menu_again), so
// the strip goes out and comes back with the rest.
#pragma once
#include <cmath>
#include <cstdint>

namespace mkwvk {

/// The distance of the menu's own screen plane, metres. Its models stand 3.5 to 4.9 m from the menu's camera (measured: the
/// seed bag 3.5, the quiver 3.6, the hookshot 3.7, the slingshot 3.8, Link 4.35, adult Link 4.9). Play's convergence, which the
/// menu's camera took before, is the world's: at 15 m and 10 % the right eye's model was behind the side panel, out of sight
constexpr float kStereoMenuConv = 4.0f;

/// What a viewport of a target becomes: x -> ox + x sx, y -> oy + y sy
struct StereoMenuMap {
    float sx, sy, ox, oy;
};

/// Step 3: the whole picture, W x H, into the window an eye sees of it. shift: the packing's (pair_shift_pixels), vcrop: the rows
/// it cuts at the top and at the bottom
inline StereoMenuMap stereo_menu_in(uint32_t W, uint32_t H, int32_t shift, int32_t vcrop, bool right) {
    const float sx = (float)(W - (uint32_t)shift) / (float)W, sy = (float)(H - 2u * (uint32_t)vcrop) / (float)H;
    return {sx, sy, right ? (float)shift * sx : (float)shift, (float)vcrop};
}

/// Step 2: the way back of `in`, on a target w x h (the model's may be of another size than the picture's, W x H)
inline StereoMenuMap stereo_menu_out(const StereoMenuMap& in, uint32_t W, uint32_t H, uint32_t w, uint32_t h) {
    return {1.0f / in.sx, 1.0f / in.sy, -in.ox / in.sx * ((float)w / (float)W), -in.oy / in.sy * ((float)h / (float)H)};
}

/// (the right eye) How far aside the same draw goes again, pixels of its viewport's x: out, at the target's right end, w wide; back,
/// at the window's left. Neither covers any of what the first one drew in the window
inline float stereo_menu_again(const StereoMenuMap& m, uint32_t w, bool copy) { return copy ? (float)w : -(float)w * m.sx; }

/// Whether an image w x h has the shape of the picture, W x H, and is no icon: the picture itself or a reduced copy of it
inline bool stereo_menu_picture_shape(uint32_t w, uint32_t h, uint32_t W, uint32_t H) {
    if (!w || !h || !W || !H || (uint64_t)w * h * 64 < (uint64_t)W * H) return false;
    const double a = (double)w * H, b = (double)h * W;
    return std::fabs(a - b) <= 0.02 * b;
}

/// What a draw of a menu's frame is. NONE: the interface's, by its own rule (stereo_hud_moves). BEHIND: step 1, left as it is.
/// COPY: step 2. BACK: step 3
enum StereoMenuDraw { STEREO_MENU_NONE, STEREO_MENU_BEHIND, STEREO_MENU_COPY, STEREO_MENU_BACK };
/// Where one eye's frame of the menu is: OPEN, no copy yet; COPIED, the model being drawn; DONE, its picture put back, or a pane
/// of the page drawn with no copy before it
enum StereoMenuStage { STEREO_MENU_OPEN, STEREO_MENU_COPIED, STEREO_MENU_DONE };
struct StereoMenuEye {
    uint64_t frame = UINT64_MAX;
    StereoMenuStage stage = STEREO_MENU_OPEN;
};
inline StereoMenuStage stereo_menu_stage(const StereoMenuEye& e, uint64_t frame) { return e.frame == frame ? e.stage : STEREO_MENU_OPEN; }

/// A draw of frame `frame` in the eye e, in order. into: its target is the menu's picture, else another of its shape. only: the
/// picture is all it samples. pictures: the eye images of the picture's shape it samples. box: its pane on the picture, nullptr
/// when it has none.
/// The same program copies the finished menu to the screen's image at the frame's end: no copy counts once a pane of the page is
/// drawn, or a model put back. The map screen copies before its mark, so its put back is left as it is: its parchment covers it
inline StereoMenuDraw stereo_menu_step(StereoMenuEye& e, uint64_t frame, bool into, bool only, int pictures, const float* box) {
    if (e.frame != frame) e = {frame, STEREO_MENU_OPEN};
    if (!into) {
        if (e.stage != STEREO_MENU_OPEN || !only) return STEREO_MENU_NONE;
        e.stage = STEREO_MENU_COPIED;
        return STEREO_MENU_COPY;
    }
    if (box && (box[2] - box[0] < 0.95f || box[3] - box[1] < 0.95f)) {
        if (e.stage == STEREO_MENU_OPEN) e.stage = STEREO_MENU_DONE;
        return STEREO_MENU_NONE;
    }
    if (pictures <= 0) return STEREO_MENU_NONE;
    if (box || e.stage != STEREO_MENU_COPIED) return STEREO_MENU_BEHIND;
    e.stage = STEREO_MENU_DONE;
    return STEREO_MENU_BACK;
}

// The menu as it opens. The game copies the whole picture into one of 640 x 360, blurs that, and draws it behind the menu from that
// very frame on; for the first three (runs pm-t2 and pm-t3, 2026-12-30) it still renders play under it, with its upscale and
// its mark, so they are no menu's frames by their mark. In the third it takes copies of the page's place out of the picture
// (1120 x 1333), and lays one beside a page with no model to show (an empty slot of Items) for as long as the menu is open.
// Taken for a pane in those frames, the blurred picture lost the pair's turn, as in 1 above, and so did the copy of it: on an empty
// slot what is behind the menu stood in front of the screen (the user's report: 95 px of 1920 nearer than in play, at 5 %).
// So from the first copy on the picture behind is known as that, the frame's mark or not
struct StereoMenuBackdrop {
    uint64_t frame = UINT64_MAX;   // (the last it was made or drawn in; every frame of an open menu draws it)
};
inline bool stereo_menu_opened(const StereoMenuBackdrop& b, uint64_t frame) {
    return b.frame != UINT64_MAX && frame >= b.frame && frame - b.frame <= 2;
}
/// Whether a copy out of the picture, src_w x src_h of its W x H into dst_w x dst_h, is the one the blurred picture is made from:
/// all of it, into a smaller one of its shape. (The minimap's, each frame of play, is a square)
inline bool stereo_menu_capture(uint32_t src_w, uint32_t src_h, uint32_t dst_w, uint32_t dst_h, uint32_t W, uint32_t H) {
    return src_w >= W && src_h >= H && dst_w < W && stereo_menu_picture_shape(dst_w, dst_h, W, H);
}
/// A draw on the picture in a frame of play: whether it is the picture behind a menu that opens or closes. pictures and box: as
/// stereo_menu_step's
inline bool stereo_menu_behind_play(const StereoMenuBackdrop& b, uint64_t frame, int pictures, const float* box) {
    return stereo_menu_opened(b, frame) && pictures > 0 && box && box[2] - box[0] >= 0.95f && box[3] - box[1] >= 0.95f;
}

}  // namespace mkwvk
