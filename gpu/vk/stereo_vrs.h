// (stereo, plan section 6 step 10) The shading rate matched to the output, as Star Fox 3D 1.1.2's: the packed picture keeps
// half the columns of each eye (side by side, cross-view) or half its rows (interlaced, top and bottom), so each eye's
// main-view draws are shaded at 2x1 or 1x2 fragments (VK_KHR_fragment_shading_rate, the pipeline's rate as dynamic state);
// depth and coverage stay per pixel. Full side by side keeps every pixel: no change there. Game-free: tests/test_stereo_vrs.py
#pragma once
#include <cstdint>

namespace mkwvk {

/// The rate for RX_VK_STEREO's mode (vk_stereo_eyes.cpp mode_parse: 1 sbs, 2 sbs_full, 3 xview, 4 interlaced,
/// 5 interlaced_reversed, 6 tab, 7 leia): 0 none (1x1; sbs_full and leia, whose pairs are full width), 1 two columns a fragment (2x1), 2 two rows a fragment (1x2)
inline int stereo_vrs_rate(int mode) {
    switch (mode) {
    case 1:
    case 3: return 1;
    case 4:
    case 5:
    case 6: return 2;
    default: return 0;
    }
}

/// A rate's fragment size in pixels
inline void stereo_vrs_size(int rate, uint32_t* width, uint32_t* height) {
    *width = rate == 1 ? 2u : 1u;
    *height = rate == 2 ? 2u : 1u;
}

/// Whether a draw is shaded at the rate: into an eye image (one the right eye has a twin of) of the main view's size, the
/// size of the largest depth target the picture's camera draws into; not into the HUD's picture (the gameplay upscale's).
/// And only while the main view has at least the packed picture's columns (2x1) or rows (1x2) to spare: the packing keeps
/// half the picture's, so a main view rendered below the picture's size (a lower render resolution, upscaled) would lose
/// more to the coarse fragments than the packing does. picture: twice what the packing keeps of each eye, the smaller of
/// the picture's size and the size it is shown at in the window (vk_stereo_eyes.cpp packed_w; 0: not known yet).
/// see_through: a draw blended over the picture that writes no depth (water, glass, fog, sparks). Not those: a river's water had
/// rows of lone white dots at the half rate, light where the water is dark, that 1x1 has not (3D_fanatic's report, 2026-12-25,
/// runs v0, v7, vx). The solid scene, most of the gain, keeps the rate
inline bool stereo_vrs_draw(int rate, bool eye_target, uint32_t width, uint32_t height, uint32_t main_width,
                            uint32_t main_height, bool hud_target, uint32_t picture_width, uint32_t picture_height,
                            bool see_through) {
    if (rate == 0 || !eye_target || hud_target || see_through || main_width == 0 || width != main_width || height != main_height) return false;
    if (picture_width == 0 || picture_height == 0) return false;
    return rate == 1 ? main_width >= picture_width : main_height >= picture_height;
}

}  // namespace mkwvk
