/* (stereo) The picture's shape, for the 3D: which cameras are the picture's, and where the 16:9 frame the game was made for lies in
   a picture of another shape.

   The 3D knows the picture's camera by its projection's shape (dlss_math.h dlss_picture_projection). Until 2026-12-27 it asked for
   16:9 alone, whatever the picture was: at 21:9, 16:10 or 32:9 no camera was the picture's, no convergence was ever measured and
   both eyes got the same picture (inTECHiTRUST's report, AR glasses at 3840x1080). The ratio asked for is the host's
   (MkwVkHost::aspect_ratio), 0 for 16:9.

   A wider picture shows the 16:9 frame in its middle and more at its sides, a narrower one shows it across and more above and below
   (game/mods/widescreen). What the 3D looks for by its place (a subtitle, a dialogue box, a button prompt: stereo_bubbles.h) and
   where it reads the scene's depth (the convergence's grid) were both measured on a 16:9 picture: they are asked in that frame's
   places, so a wider picture takes the depth the 16:9 one would, and only sees more of it.

   Plain C, no Vulkan: tests/test_stereo_shape.py compiles it on its own. */
#ifndef STEREO_SHAPE_H
#define STEREO_SHAPE_H

/* The share of the picture's width and of its height the 16:9 frame takes (one of them 1; both at 16:9) */
typedef struct StereoShape {
    float su, sv;
} StereoShape;

/* ratio: the picture's width over its height, 0 (or none a picture has) for 16:9 */
static inline StereoShape stereo_shape(float ratio) {
    const float game = 16.0f / 9.0f;
    StereoShape s = {1.0f, 1.0f};
    if (!(ratio > 0.5f && ratio < 8.0f)) return s;
    if (ratio > game * 1.01f) s.su = game / ratio;
    else if (ratio < game * 0.99f) s.sv = ratio / game;
    return s;
}

/* A place across (or down) the 16:9 frame, 0 to 1, as the place across the picture; and back. share: su (or sv). At 1 the place itself,
   to the bit: the sum alone rounds, and a 16:9 picture is read and placed exactly as it was */
static inline float stereo_shape_out(float share, float at) { return share == 1.0f ? at : 0.5f + (at - 0.5f) * share; }
static inline float stereo_shape_in(float share, float at) { return share == 1.0f || !(share > 0.0f) ? at : 0.5f + (at - 0.5f) / share; }

/* An interface pane's box [u0, v0, u1, v1] on the picture, in the 16:9 frame's places across it. Its height is left as it is: on a
   narrower picture the HUD keeps to the picture's top and bottom edges (game/mods/widescreen's hud_layout), not to the frame's */
static inline void stereo_shape_box(StereoShape s, const float uv[4], float out[4]) {
    out[0] = stereo_shape_in(s.su, uv[0]), out[1] = uv[1];
    out[2] = stereo_shape_in(s.su, uv[2]), out[3] = uv[3];
}

#endif
