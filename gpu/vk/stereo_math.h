/* (stereo) The eye's terms for the game's picture projection, for the stereo test harness (the jitter sites' stereo_eye_rows, game-core's engine.rs, host/rx_backend.c
   hos_stereo_shift). C, as host/rx_backend.c includes it.

   The projection is row major with clip = M * position and the w row 0 0 -1 0, so clip w = -z (z the view-space depth,
   negative in front). An eye (-1 left, +1 right) is the camera moved by d = eye * k * conv / p[0][0] along its right axis, with
   its frustum turned back so the two eyes' pictures meet at the distance conv (off-axis, parallel view axes):
     - the move: x_view' = x_view - d, so clip x moves by -d * p[0][0] = -eye * k * conv: p[0][3] gets that;
     - the turn: p[0][2] gets -eye * k, which moves clip x by -eye * k * z.
   In normalised device coordinates a point at depth z then moves by eye * k * (1 - conv / -z): 0 at the distance conv, eye * k
   at infinity, and the other way in front of conv. So the left eye's picture shows what is nearer than conv further right
   than the right eye's does (crossed disparity), and what is farther further left. k is each eye's half: the two pictures
   differ by 2k at infinity, k of the picture's width (normalised device x spans 2). */
#ifndef STEREO_MATH_H
#define STEREO_MATH_H

#include <math.h>
#include <string.h>
#include "dlss_math.h"

/* What p[0][2] and p[0][3] get for this eye, into out[0] and out[1]; 0 (nothing) when p is not one of the picture's
   (dlss_picture_projection: a shadow map's and the HUD's stay as they are), or for no eye, no separation or no convergence */
static inline int stereo_shift(const float p[16], float wide, int eye, float k, float conv, float out[2]) {
    if (eye == 0 || !(k > 0.0f) || !(conv > 0.0f)) return 0;
    if (!dlss_picture_projection(p, wide)) return 0;
    out[0] = -(float)eye * k;
    out[1] = -(float)eye * k * conv;
    return 1;
}

/* (milestone 4c) The right eye's copy of a 0x3500 view block (the camera's uniform buffer: hookshot-stereo-plan.md section 6).
   The game's own camera is the left eye. The pair's disparity is the harness pair's (stereo_shift with 2k: d02 = -2k,
   d03 = -2k conv), split in two:
     - d03, the move, goes into the view: the right eye's camera is the game's moved along its right axis, x_view' = x_view +
       dx with dx = d03 / P00. V (0x00), its culling copy (0xa10) and the previous frame's (0x150) gain dx in their row 0's w
       lane; V^-1 (0x0b0, 0xa40, the previous 0x200; its column 3 is the camera's position) loses dx times its column 0; VP
       (0x30, the previous 0x180) gains P's column 0 times dx in its w lane (VP = P V).
     - d02, the turn, a constant 2k in normalised device x (k of the picture's width), is not drawn: the packing moves the
       right eye's picture that far right (stereo_eyes_pack; stereo_pair_shift).
   P stays the game's symmetric projection, and with it everything the block derives from P that the game's passes rebuild
   positions with: P^-1 (0xab0), the view rays' 1/P00 and 1/P11 (0x980, 0xa00, 0xbb0), the near plane's corners (0xaf0)
   and the view-space frustum planes (0xb70). A turned P (the first version, HOS_STEREO_CAMERA=projection) left those at
   the centre camera's: lights and screen-space passes that rebuild a position from depth (a fairy's light on the grass,
   the ice's surface) came out at the screen's depth in the right eye. A program that reads only the block's start gets
   only that much of it (n): each part is patched where it fits. 0: nothing changed (not the picture's camera: a shadow
   map's, a cube face's) */
#define STEREO_BLOCK_BYTES 0x3500u
static inline void stereo_block_add(unsigned char *b, unsigned off, float d02, float d03) {
    float r[2];
    memcpy(r, b + off + 8, 8);
    r[0] += d02, r[1] += d03;
    memcpy(b + off + 8, r, 8);
}
static inline void stereo_block_vp(unsigned char *b, unsigned vp, unsigned v, float d02, float d03) {
    float row[4], z[4];
    memcpy(row, b + vp, 16);
    memcpy(z, b + v + 32, 16);   /* (V's row 2) */
    for (int i = 0; i < 4; i++) row[i] += d02 * z[i];
    row[3] += d03;
    memcpy(b + vp, row, 16);
}
/* The first version (HOS_STEREO_CAMERA=projection, kept to compare): the whole pair's terms in P (0x70), its culling copy
   (0xa70) and the previous P (0x1c0), VP and the previous VP through V (VP = P V, so row 0 gains d02 times V's row 2 and
   d03 in its w lane). V, V^-1 and what the block derives from P stay the centre camera's. No shift at the packing */
static inline int stereo_block_patch_projection(unsigned char *b, unsigned n, float wide, float k, float conv) {
    if (n < 0xb0) return 0;   /* (P itself: what says whether it is the picture's camera) */
    float p[16], d[2];
    memcpy(p, b + 0x70, sizeof p);
    if (!stereo_shift(p, wide, 1, 2.0f * k, conv, d)) return 0;
    stereo_block_vp(b, 0x30, 0x00, d[0], d[1]);
    stereo_block_add(b, 0x70, d[0], d[1]);
    if (n >= 0x1c0) stereo_block_vp(b, 0x180, 0x150, d[0], d[1]);
    if (n >= 0x200) stereo_block_add(b, 0x1c0, d[0], d[1]);
    if (n >= 0xab0) stereo_block_add(b, 0xa70, d[0], d[1]);
    return 1;
}

/* The view's move (the right eye's camera dx along the game's view x): V (3x4) at v gains dx in row 0's w lane */
static inline void stereo_block_view(unsigned char *b, unsigned v, float dx) {
    float w;
    memcpy(&w, b + v + 12, 4);
    w += dx;
    memcpy(b + v + 12, &w, 4);
}
/* V^-1 (3x4) at vi: the camera's position (column 3) moves by -dx times its right axis (column 0) */
static inline void stereo_block_view_inverse(unsigned char *b, unsigned vi, float dx) {
    float m[12];
    memcpy(m, b + vi, sizeof m);
    for (int r = 0; r < 3; r++) m[r * 4 + 3] -= dx * m[r * 4];
    memcpy(b + vi, m, sizeof m);
}
/* VP (4x4) at vp, with its P at p: each row's w lane gains P's column 0 times dx (VP = P V) */
static inline void stereo_block_view_projection(unsigned char *b, unsigned vp, unsigned p, float dx) {
    float m[16], q[16];
    memcpy(m, b + vp, sizeof m);
    memcpy(q, b + p, sizeof q);
    for (int r = 0; r < 4; r++) m[r * 4 + 3] += q[r * 4] * dx;
    memcpy(b + vp, m, sizeof m);
}
/* A view-projection kept apart from its block (row major, with its P): what is drawn over the finished picture with the scene's
   camera, the mods' world layer (their snow, lights and models), takes the right eye's from it. The same move as
   stereo_block_patch: VP gains P's column 0 times dx, dx = -2 k conv / P00. in_p (HOS_STEREO_CAMERA=projection): the turn and
   the move are P's, row 0 gaining d02 times V's row 2, which is VP's row 3 turned round (P's row 3 is 0 0 -1 0). P's own terms
   that such a layer reads (P00, P11, and the depth's) are the same in both. 0: P is not the picture's, nothing changed */
static inline int stereo_view_projection_patch(float vp[16], const float p[16], float wide, float k, float conv, int in_p) {
    float d[2];
    if (!stereo_shift(p, wide, 1, 2.0f * k, conv, d)) return 0;
    if (in_p) {
        for (int i = 0; i < 4; i++) vp[i] -= d[0] * vp[12 + i];
        vp[3] += d[1];
    } else {
        for (int r = 0; r < 4; r++) vp[r * 4 + 3] += p[r * 4] * (d[1] / p[0]);
    }
    return 1;
}
/* Matrices the game applies to a VIEW-space point, made from its camera (a 3x4 or 4x4 at off, row major, `rows` rows): for
   the right eye's view space (x' = x + dx) each becomes M T(-dx), every row's w losing dx times its x */
static inline void stereo_block_view_space(unsigned char *b, unsigned off, int rows, float dx) {
    float m[16];
    memcpy(m, b + off, (size_t)rows * 16);
    for (int r = 0; r < rows; r++) m[r * 4 + 3] -= dx * m[r * 4];
    memcpy(b + off, m, (size_t)rows * 16);
}
static inline float stereo_norm3(const float *v) { return sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }
/* The camera block's shadow cascades (0x3040, 0x3080, 0x30c0: the game's three view->shadow 4x4s, row major; found by
   HookshotVR's STE-33, the same layout in our probe's dumps): one orthographic (its last row 0 0 0 1, its other rows not
   zero), two perspective (w rows not zero and parallel), nothing in the 16 bytes before. 1 when the block has that shape */
#define STEREO_CASCADES_AT 0x3040u
#define STEREO_CASCADES_END 0x3100u
static inline int stereo_cascades_shape(const unsigned char *b) {
    float m[52];
    memcpy(m, b + STEREO_CASCADES_AT - 16, sizeof m);
    const float *c = m + 4;
    float big = 0.0f;
    for (int i = 0; i < 48; i++) big = fmaxf(big, fabsf(c[i]));
    if (!(big > 0.0f)) return 0;   /* (no sun: nothing to move) */
    const float eps = big * 1e-6f;
    for (int i = 0; i < 4; i++)
        if (fabsf(m[i]) > eps) return 0;
    if (fabsf(c[12]) > eps || fabsf(c[13]) > eps || fabsf(c[14]) > eps || fabsf(c[15] - 1.0f) > 1e-4f) return 0;
    for (int r = 0; r < 3; r++)
        if (!(stereo_norm3(c + r * 4) > eps)) return 0;
    const float *wa = c + 16 + 12, *wb = c + 32 + 12;
    const float na = stereo_norm3(wa), nb = stereo_norm3(wb);
    if (!(na > eps && nb > eps)) return 0;
    return fabsf(wa[0] * wb[0] + wa[1] * wb[1] + wa[2] * wb[2]) / (na * nb) >= 0.999f;
}

/* The camera block's two projected maps (0x230 and 0x260: each a view->map 3x4 whose third row is the divide; textures
   1024x1024 and 2048x2048 that Link's skin reads as 1 - x, programs 0842c9c7a2ea271a and 6ef52a0afe08a594, its fragment
   stage applying them to V (0x00) times the point). Left as the game made them, the right eye's lookups landed one eye
   distance aside */
#define STEREO_MAPS_AT 0x230u
#define STEREO_MAPS_END 0x290u
/* what: STEREO_VIEW_CASCADES moves the shadow cascades, STEREO_VIEW_MAPS the projected maps (HOS_STEREO_CASCADES=0,
   HOS_STEREO_MAPS=0 leave them as the game made them, to compare) */
#define STEREO_VIEW_CASCADES 1
#define STEREO_VIEW_MAPS 2
/* The camera block's matrices moved: the view's x gains dx (dxp in the previous frame's), what the block's P and shape are not asked */
static inline void stereo_block_move(unsigned char *b, unsigned n, float dx, float dxp, int what) {
    if ((what & STEREO_VIEW_CASCADES) && n >= STEREO_CASCADES_END && stereo_cascades_shape(b))   /* (the shadow lookups from the right eye's view space) */
        for (unsigned o = STEREO_CASCADES_AT; o < STEREO_CASCADES_END; o += 0x40) stereo_block_view_space(b, o, 4, dx);
    if (what & STEREO_VIEW_MAPS)   /* (each where the copy reaches it whole) */
        for (unsigned o = STEREO_MAPS_AT; o + 0x30 <= STEREO_MAPS_END && o + 0x30 <= n; o += 0x30) stereo_block_view_space(b, o, 3, dx);
    stereo_block_view(b, 0x00, dx);
    stereo_block_view_projection(b, 0x30, 0x70, dx);
    if (n >= 0xe0) stereo_block_view_inverse(b, 0xb0, dx);
    if (n >= 0x180) stereo_block_view(b, 0x150, dxp);
    if (n >= 0x200) stereo_block_view_projection(b, 0x180, 0x1c0, dxp);
    if (n >= 0x230) stereo_block_view_inverse(b, 0x200, dxp);
    if (n >= 0xa40) stereo_block_view(b, 0xa10, dx);
    if (n >= 0xa70) stereo_block_view_inverse(b, 0xa40, dx);
}
/* prev_scale: the previous frame's right-eye offset over this frame's (k conv then over k conv now). The previous frame's
   matrices (0x150, 0x180, 0x200) take dx times it: they were the previous frame's camera, moved by the previous frame's
   offset. With the offset changing (a convergence moving, a cut's separation coming back), this frame's offset in them gave
   the right eye's motion a wrong part (2026-12-07 reviews). 1: the offset as this frame's */
static inline int stereo_block_patch_prev(unsigned char *b, unsigned n, float wide, float k, float conv, int what, float prev_scale) {
    if (n < 0xb0) return 0;   /* (P itself: what says whether it is the picture's camera) */
    float p[16], d[2];
    memcpy(p, b + 0x70, sizeof p);
    if (!stereo_shift(p, wide, 1, 2.0f * k, conv, d)) return 0;
    const float dx = d[1] / p[0];
    stereo_block_move(b, n, dx, dx * prev_scale, what);
    return 1;
}

/* A mirror's picture (the last scene's water, masterotaku 2026-12-24): the game draws the characters again from a camera of its own,
   the picture's mirrored in the water, into a square texture, and the water looks it up through that camera's own matrix, in its object
   block. Drawn once, it was the left eye's in both: in the right eye it lay on the water, slanting away from the feet.
   stereo_mirror_camera: whether a camera block (n >= 0xb0) may be such a one's: a perspective as wide as high, V a camera's.
   stereo_mirror_fits: whether the matrix m at 0xa0 of the block of what is drawn with it is that camera's: its last row the distance
   before it (-V row 2), its first V's x and half that distance. 0.03: some millimetres hundreds of metres out
   stereo_mirror_move: how much that camera's x gains for the right eye. The mirror turns left and right round, and a camera's x goes to
   its right all the same: the game's is turned round with it (V's determinant positive), so it gains what the picture's loses
   stereo_mirror_lookup: m for the camera moved by dx along its x (row0: V's first row) */
#define STEREO_MIRROR_MATRIX_AT 0xa0u
static inline int stereo_mirror_camera(const unsigned char *b, unsigned n) {
    float v[12], p[16];
    if (n < 0xb0) return 0;
    memcpy(v, b, sizeof v), memcpy(p, b + 0x70, sizeof p);
    if (p[12] != 0.0f || p[13] != 0.0f || p[14] != -1.0f || p[15] != 0.0f || !(p[0] > 0.0f) || !(fabsf(p[5] / p[0] - 1.0f) < 0.01f)) return 0;
    for (int r = 0; r < 3; r++)
        if (!(fabsf(v[r * 4] * v[r * 4] + v[r * 4 + 1] * v[r * 4 + 1] + v[r * 4 + 2] * v[r * 4 + 2] - 1.0f) < 0.01f)) return 0;
    return 1;
}
static inline int stereo_mirror_fits(const float m[16], const float v[12], float p00) {
    float x = 0.0f, side = 0.0f;
    for (int i = 0; i < 3; i++)
        if (!(fabsf(m[12 + i] + v[8 + i]) < 1e-3f)) return 0;
    if (!(fabsf(m[15] + v[11]) < 0.03f)) return 0;
    for (int i = 0; i < 3; i++) {
        const float a = m[i] - 0.5f * m[12 + i];
        side += a * v[i], x += a * a;
    }
    x = sqrtf(x);
    return fabsf(x - 0.5f * p00) < 0.01f * p00 && fabsf(fabsf(side) - x) < 0.01f * p00;
}
static inline float stereo_mirror_move(const unsigned char *b, float dx) {
    float v[12];
    memcpy(v, b, sizeof v);
    const float det = v[0] * (v[5] * v[10] - v[6] * v[9]) - v[1] * (v[4] * v[10] - v[6] * v[8]) + v[2] * (v[4] * v[9] - v[5] * v[8]);
    return det > 0.0f ? -dx : dx;
}
static inline void stereo_mirror_lookup(float m[16], const float row0[3], float dx) {
    for (int r = 0; r < 4; r++) m[r * 4 + 3] += dx * (m[r * 4] * row0[0] + m[r * 4 + 1] * row0[1] + m[r * 4 + 2] * row0[2]);
}
static inline int stereo_block_patch_ex(unsigned char *b, unsigned n, float wide, float k, float conv, int what) {
    return stereo_block_patch_prev(b, n, wide, k, conv, what, 1.0f);
}
static inline int stereo_block_patch(unsigned char *b, unsigned n, float wide, float k, float conv) {
    return stereo_block_patch_ex(b, n, wide, k, conv, STEREO_VIEW_CASCADES | STEREO_VIEW_MAPS);
}

/* The effects' view block (0x210 bytes, bound at slot 10 of the particle effects' vertex stages: Navi's glow, sparks, dust;
   probed 2026-11-23). Its matrices are column major (element row r, column c at off + (c * 4 + r) * 4): the eye's position
   (0x000), its direction (0x010), near and far (0x020), V (0x040), P (0x080, the picture's), VP (0x0c0), V^-1 (0x100), P^-1
   (0x140), VP^-1 (0x180), the billboard's rotation (0x1c0). Without its own patch the right eye's effects stayed at the
   game's camera: placed alike in both eyes, then moved with the right eye's picture, Navi's glow a second orb beside her.
   The same move as stereo_block_patch: V gains dx in its row 0's w lane, VP P's column 0 times dx in its column 3, V^-1's
   column 3 and the eye's position lose dx times the right axis, VP^-1 = V^-1 P^-1 gains -dx times V^-1's column 0 times
   P^-1's row 3. P, P^-1, the direction and the billboard stay. 0: not the picture's (its P not one, or V and V^-1 not one
   camera: not this layout) */
#define STEREO_FX_BLOCK_BYTES 0x210u
static inline float stereo_cm(const unsigned char *b, unsigned m, int r, int c) {
    float v;
    memcpy(&v, b + m + (unsigned)(c * 4 + r) * 4, 4);
    return v;
}
static inline void stereo_cm_add(unsigned char *b, unsigned m, int r, int c, float d) {
    float v = stereo_cm(b, m, r, c) + d;
    memcpy(b + m + (unsigned)(c * 4 + r) * 4, &v, 4);
}
static inline int stereo_fx_block_patch(unsigned char *b, unsigned n, float wide, float k, float conv) {
    /* (P and VP at least: a vertex stage that reads up to VP gets a copy that long. The layout told by V^-1 V = I where
       the copy reaches V^-1, else by VP = P V) */
    if (n < 0xc0) return 0;
    float p[16], d[2];
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) p[r * 4 + c] = stereo_cm(b, 0x80, r, c);
    if (!stereo_shift(p, wide, 1, 2.0f * k, conv, d)) return 0;
    if (n < 0x100) {   /* (up to P: the particles' vertex stages read V and P alone. V's rotation orthonormal) */
        for (int i = 0; i < 3; i++)
            for (int j = 0; j < 3; j++) {
                float s = 0.0f;
                for (int c = 0; c < 3; c++) s += stereo_cm(b, 0x40, i, c) * stereo_cm(b, 0x40, j, c);
                if (!(fabsf(s - (i == j ? 1.0f : 0.0f)) <= 1e-3f)) return 0;
            }
    } else if (n >= 0x140) {
        for (int r = 0; r < 3; r++)   /* (V^-1 V = I on the rotation and translation: this layout, one camera) */
            for (int c = 0; c < 4; c++) {
                float s = c == 3 ? stereo_cm(b, 0x100, r, 3) : 0.0f;
                for (int i = 0; i < 3; i++) s += stereo_cm(b, 0x100, r, i) * stereo_cm(b, 0x40, i, c);
                const float want = r == c ? 1.0f : 0.0f, tol = c == 3 ? 1e-3f * (1.0f + fabsf(stereo_cm(b, 0x100, r, 3))) : 1e-3f;
                if (!(fabsf(s - want) <= tol)) return 0;
            }
    } else {
        for (int r = 0; r < 4; r++)   /* (up to VP: VP = P V, V's last row 0 0 0 1) */
            for (int c = 0; c < 4; c++) {
                float s = p[r * 4 + 3] * (c == 3 ? 1.0f : 0.0f);
                for (int i = 0; i < 3; i++) s += p[r * 4 + i] * stereo_cm(b, 0x40, i, c);
                const float vp = stereo_cm(b, 0xc0, r, c);
                if (!(fabsf(s - vp) <= 1e-3f * (1.0f + fabsf(vp)))) return 0;
            }
    }
    const float dx = d[1] / p[0];
    float right[3];   /* (the camera's right axis in the world: V's row 0) */
    for (int r = 0; r < 3; r++) right[r] = stereo_cm(b, 0x40, 0, r);
    for (int r = 0; r < 3; r++) stereo_cm_add(b, 0x000, r, 0, -dx * right[r]);   /* (the eye's position: a vec4 is a column) */
    stereo_cm_add(b, 0x40, 0, 3, dx);
    if (n >= 0x100)
        for (int r = 0; r < 4; r++) stereo_cm_add(b, 0xc0, r, 3, p[r * 4] * dx);
    if (n >= 0x140)
        for (int r = 0; r < 3; r++) stereo_cm_add(b, 0x100, r, 3, -dx * right[r]);
    if (n >= 0x1c0)
        for (int r = 0; r < 3; r++)
            for (int c = 0; c < 4; c++) stereo_cm_add(b, 0x180, r, c, -dx * right[r] * stereo_cm(b, 0x140, 3, c));
    return 1;
}

/* A 4x4 at off (row major) the game made as P V M with the picture's P (infinite far, near n: rows 2 and 3 of P are
   0 0 -1 -2n and 0 0 -1 0): its row 2 is its row 3 but for the w lane, which is 2n less. Its right-eye version
   P T(dx) V M gains P's column 0 times dx (M's last row 0 0 0 1): row 0's w gains p00 dx. 0: not that shape */
static inline int stereo_pvm_patch(unsigned char *b, unsigned off, float p00, float two_near, float dx) {
    float m[16];
    memcpy(m, b + off, sizeof m);
    const float *r2 = m + 8, *r3 = m + 12;
    const float w3 = stereo_norm3(r3);
    if (!(w3 > 0.0f) || !(two_near > 0.0f)) return 0;
    for (int i = 0; i < 3; i++)
        if (fabsf(r2[i] - r3[i]) > 1e-3f * (1.0f + w3)) return 0;
    if (fabsf((r3[3] - r2[3]) - two_near) > 1e-3f * (1.0f + fabsf(r3[3]))) return 0;
    m[3] += p00 * dx;
    memcpy(b + off, m, 16);
    return 1;
}

/* The game's boxes that light or shade the scene by its depth (HookshotVR's STE-34 for the actors' shadows; Navi's light is
   one more, 400207de30ce5e79, 2026-11-24): the box drawn with a P V M at 0x50 of its vertex stage's slot 0, and its
   fragment stage building a view-space position from depth and multiplying it by the 3x4s at 0x00 and 0x90 of slot 2,
   made from the game's camera. In the right eye both from its own view. slot: the block's (0 or 2); p00, two_near: the
   picture's P00 and 2n; dx: the view's move (stereo_block_patch). 1 when something was moved */
static inline int stereo_box_patch(unsigned char *b, unsigned n, int slot, float p00, float two_near, float dx) {
    if (slot == 0) return n >= 0x90 ? stereo_pvm_patch(b, 0x50, p00, two_near, dx) : 0;
    if (slot != 2 || n < 0x30) return 0;
    stereo_block_view_space(b, 0x00, 3, dx);
    if (n >= 0xc0) stereo_block_view_space(b, 0x90, 3, dx);
    return 1;
}

/* Shape-matched actor shadow / light box (0x200 bytes at slot 0 or 2, e.g. 32ea38b24b9ccdfd and any other variant):
   verified by orthonormal 3x3 V^-1 at 0x00..0x2f AND a picture-camera P V M at 0x50..0x8f. */
#define STEREO_BOX_BLOCK_BYTES 0x200u
static inline int stereo_box_shape_patch(unsigned char *b, unsigned n, int slot, float p00, float two_near, float dx) {
    if ((slot != 0 && slot != 2) || n < 0x90 || !(p00 > 0.0f) || !(two_near > 0.0f)) return 0;
    float v[12];
    memcpy(v, b, sizeof v);
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++) {
            const float d = v[i * 4] * v[j * 4] + v[i * 4 + 1] * v[j * 4 + 1] + v[i * 4 + 2] * v[j * 4 + 2];
            if (!(fabsf(d - (i == j ? 1.0f : 0.0f)) <= 1e-3f)) return 0;
        }
    unsigned char probe[64];
    memcpy(probe, b + 0x50, sizeof probe);
    if (!stereo_pvm_patch(probe, 0, p00, two_near, 0.0f)) return 0;
    return stereo_box_patch(b, n, slot, p00, two_near, dx);
}

/* Volumetric mist / fog mesh block (0x2c0 bytes, e.g. da7a7ab28b8e73d9 at s7 c0 and s1 c2):
   row-major VP at 0x1b0 and camera world eye position at 0x210. Verified by stereo_pvm_patch at 0x1b0
   and (VP * (eye, 1)).xy ~ 0 before moving VP and shifting eye by -dx * right. */
#define STEREO_MIST_BLOCK_BYTES 0x2c0u
static inline int stereo_mist_block_patch(unsigned char *b, unsigned n, float p00, float two_near, float dx) {
    if (n < 0x1f0 || !(p00 > 0.0f)) return 0;
    float vp[16];
    memcpy(vp, b + 0x1b0, sizeof vp);
    if (!stereo_pvm_patch(b, 0x1b0, p00, two_near, dx)) return 0;
    if (n >= 0x21c) {
        float eye[3];
        memcpy(eye, b + 0x210, sizeof eye);
        const float ex = vp[0] * eye[0] + vp[1] * eye[1] + vp[2] * eye[2] + vp[3];
        const float ey = vp[4] * eye[0] + vp[5] * eye[1] + vp[6] * eye[2] + vp[7];
        const float scale = 1.0f + fabsf(vp[3]) + fabsf(vp[7]);
        if (fabsf(ex) <= 1e-2f * scale && fabsf(ey) <= 1e-2f * scale) {
            const float inv = 1.0f / p00;
            for (int i = 0; i < 3; i++) eye[i] -= dx * vp[i] * inv;
            memcpy(b + 0x210, eye, sizeof eye);
        }
    }
    return 1;
}

/* Whether a mist block's view-projection is the picture's own camera's: the shape above, and its row 0 as long as the picture's
   P00 (VP = P V, V's rotation orthonormal). The shape alone is not enough: the cube faces' cameras have the picture's near
   plane (2n 0.2, P00 1; Deku Tree, 2026-12-16) */
static inline int stereo_mist_block_picture(const unsigned char *b, unsigned n, float p00, float two_near) {
    if (n < 0x1f0 || !(p00 > 0.0f)) return 0;
    unsigned char m[64];
    memcpy(m, b + 0x1b0, sizeof m);
    if (!stereo_pvm_patch(m, 0, p00, two_near, 0.0f)) return 0;
    float row0[3];
    memcpy(row0, m, sizeof row0);
    return fabsf(stereo_norm3(row0) - p00) <= 1e-3f * (1.0f + p00);
}

/* Particle / mist fragment block (0x200 bytes, bound at slot 4 in particle/mist fragment stages):
   row-major VP at 0x0c0 and previous VP at 0x100. */
#define STEREO_FX_FRAG_BLOCK_BYTES 0x200u
static inline int stereo_fx_frag_block_patch_prev(unsigned char *b, unsigned n, float p00, float two_near, float dx, float dxp) {
    if (n < 0x100 || !(p00 > 0.0f)) return 0;
    int moved = stereo_pvm_patch(b, 0x0c0, p00, two_near, dx);
    if (n >= 0x140) moved |= stereo_pvm_patch(b, 0x100, p00, two_near, dxp);   /* (the previous VP: the previous offset) */
    return moved;
}
static inline int stereo_fx_frag_block_patch(unsigned char *b, unsigned n, float p00, float two_near, float dx) {
    return stereo_fx_frag_block_patch_prev(b, n, p00, two_near, dx, dx);
}

/* Volumetric fog / froxel lighting block (0x3a00 bytes, bound by froxel compute passes at slot 0 / 2):
   row-major V at 0x000, P at 0x040, V^-1 at 0x080, P^-1 at 0x0c0, prev V at 0x100, prev P at 0x140. */
#define STEREO_FROXEL_BLOCK_BYTES 0x3a00u
static inline int stereo_froxel_block_patch_prev(unsigned char *b, unsigned n, float wide, float k, float conv, float prev_scale) {
    if (n < 0x80) return 0;
    float p[16], d[2], v[12];
    memcpy(p, b + 0x40, sizeof p);
    if (!stereo_shift(p, wide, 1, 2.0f * k, conv, d)) return 0;
    memcpy(v, b, sizeof v);
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++) {
            const float s = v[i * 4] * v[j * 4] + v[i * 4 + 1] * v[j * 4 + 1] + v[i * 4 + 2] * v[j * 4 + 2];
            if (!(fabsf(s - (i == j ? 1.0f : 0.0f)) <= 1e-3f)) return 0;
        }
    const float dx = d[1] / p[0];
    stereo_block_view(b, 0x000, dx);
    if (n >= 0x0c0) stereo_block_view_inverse(b, 0x080, dx);
    if (n >= 0x180) {
        float pp[16];
        memcpy(pp, b + 0x140, sizeof pp);
        if (dlss_picture_projection(pp, wide)) stereo_block_view(b, 0x100, dx * prev_scale);   /* (the previous V) */
    }
    return 1;
}
static inline int stereo_froxel_block_patch(unsigned char *b, unsigned n, float wide, float k, float conv) {
    return stereo_froxel_block_patch_prev(b, n, wide, k, conv, 1.0f);
}

/* Screen-space shadow / AO camera block (0x3c0 bytes, or 0x300 bytes without prev V/P as in the equipment menu's shadow
   resolve pass a5a2c0d3758ab2d0 s1 ubo2): row-major V (3x4) at 0x040, V^-1 (3x4) at 0x070, P (4x4) at 0x0a0, P^-1 at 0x0e0,
   and when >= 0x2b0 prev V (3x4) at 0x240, prev P (4x4) at 0x270, prev_V * V^-1 (3x4) at 0x2b0. */
#define STEREO_SS_BLOCK_BYTES 0x3c0u
#define STEREO_SS_BLOCK_SHORT_BYTES 0x300u
static inline int stereo_ss_block_patch_prev(unsigned char *b, unsigned n, float wide, float k, float conv, float prev_scale) {
    if (n < 0xe0) return 0;
    float p[16], d[2], v[12];
    memcpy(p, b + 0xa0, sizeof p);
    if (!stereo_shift(p, wide, 1, 2.0f * k, conv, d)) return 0;
    memcpy(v, b + 0x40, sizeof v);
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++) {
            const float s = v[i * 4] * v[j * 4] + v[i * 4 + 1] * v[j * 4 + 1] + v[i * 4 + 2] * v[j * 4 + 2];
            if (!(fabsf(s - (i == j ? 1.0f : 0.0f)) <= 1e-3f)) return 0;
        }
    const float dx = d[1] / p[0];
    stereo_block_view(b, 0x040, dx);
    stereo_block_view_inverse(b, 0x070, dx);
    if (n >= 0x2b0) {
        float pp[16];
        memcpy(pp, b + 0x270, sizeof pp);
        if (dlss_picture_projection(pp, wide)) {
            stereo_block_view(b, 0x240, dx * prev_scale);   /* (the previous V: the previous offset) */
            if (n >= 0x2e0) {   /* (prev_V * V^-1: the current inverse's move on the right, the previous V's on the left) */
                stereo_block_view_space(b, 0x2b0, 3, dx);
                stereo_block_view(b, 0x2b0, dx * prev_scale);
            }
        }
    }
    return 1;
}
static inline int stereo_ss_block_patch(unsigned char *b, unsigned n, float wide, float k, float conv) {
    return stereo_ss_block_patch_prev(b, n, wide, k, conv, 1.0f);
}

/* Screen-space shadow-resolve block (0x300 bytes at slot 1, e.g. equipment menu pass a5a2c0d3758ab2d0):
   up to three 4x4 row-major view->shadow matrices at 0x00, 0x40, 0x80 (unused cascades are zero), unit view-space light
   direction (w = 0) at 0xc0, and square shadow-map texel size (1/res, 1/res) at 0xe0. The fragment shader reconstructs a
   view-space point from right-eye depth and multiplies it by these matrices, so each active matrix becomes M * T(-dx). */
static inline int stereo_ss_shadow_patch(unsigned char *b, unsigned n, float dx) {
    if (n < 0xf0) return 0;
    float dir[4], texel[2];
    memcpy(dir, b + 0xc0, sizeof dir);
    memcpy(texel, b + 0xe0, sizeof texel);
    if (dir[3] != 0.0f || !(fabsf(stereo_norm3(dir) - 1.0f) <= 1e-3f)) return 0;
    if (!(texel[0] > 0.0f && texel[0] <= 0.01f && fabsf(texel[0] - texel[1]) <= 1e-6f)) return 0;
    int moved = 0;
    for (unsigned off = 0; off < 0xc0; off += 0x40) {
        float m[16];
        memcpy(m, b + off, sizeof m);
        float big = 0.0f;
        for (int i = 0; i < 16; i++) big = fmaxf(big, fabsf(m[i]));
        if (!(big > 0.0f)) continue;
        stereo_block_view_space(b, off, 4, dx);
        moved = 1;
    }
    return moved;
}

/* The culling block (0x700 bytes: the task shaders' binding 1, the culling computes' binding 0, b612216258832b9c and
   102f5b0abb0f1e63): the picture's frustum planes in world space, outward normals (inside
   when n.p + d <= 0) at 0x4c0 and 0x4d0 (left and right), 0x4e0 and 0x4f0 (near and far), 0x500 and 0x510 (top and
   bottom). The computes' draw lists are made in the left eye's run and used by both eyes, so both eyes get planes that hold
   both cameras: each moved out by the eye distance (2k conv / P00) along the camera's right axis, |n.r| of it, on both
   sides (the eyes' order not needed). P00 and the right axis from the side planes themselves (n_l.n_r = sin^2 a - cos^2 a,
   P00 = cot a; r along n_l - n_r). 1 when moved; 0 when the planes are not that shape (an orthographic view's, say) */
#define STEREO_CULL_BLOCK_BYTES 0x700u
/* The culling block's camera, for the right eye's own copy (its planes stay the widened ones both eyes share): P V at 0x00
   (row major, 4 rows: row 0 is P00 times V's row 0) and the camera's world position at 0x40 and 0x50 (the task shaders'
   facing and size tests). P V' = P T(dx) V: row 0's w gains P00 dx; the position moves by -dx along the camera's right
   axis (row 0's xyz over P00). Told by the position at 0x40 lying on V's planes through the eye (rows 0 and 1 of P V
   give 0 there). dx: the view's move (stereo_block_patch). 1 when moved */
static inline int stereo_cull_camera(unsigned char *b, unsigned n, float dx) {
    if (n < 0x60) return 0;
    float pv[16], pos[2][4];
    memcpy(pv, b, sizeof pv), memcpy(pos, b + 0x40, sizeof pos);
    const float p00 = stereo_norm3(pv), p11 = stereo_norm3(pv + 4);
    if (!(p00 > 0.05f && p00 < 100.0f && p11 > 0.05f && p11 < 100.0f)) return 0;
    for (int r = 0; r < 2; r++) {   /* (the eye on the planes x = 0 and y = 0 of the view) */
        const float *q = pv + 4 * r;
        const float s = q[0] * pos[0][0] + q[1] * pos[0][1] + q[2] * pos[0][2] + q[3];
        if (!(fabsf(s) <= 1e-3f * (fabsf(q[3]) + 1.0f) * (r ? p11 : p00))) return 0;
    }
    float r[3] = {pv[0] / p00, pv[1] / p00, pv[2] / p00};
    pv[3] += p00 * dx;
    memcpy(b, pv, 16);
    const float p0[3] = {pos[0][0], pos[0][1], pos[0][2]};   /* (0x40 as the game wrote it: 0x50 is compared with that) */
    for (int i = 0; i < 2; i++) {
        float d2 = 0.0f;
        for (int j = 0; j < 3; j++) d2 += (pos[i][j] - p0[j]) * (pos[i][j] - p0[j]);
        if (i && !(d2 < 1.0f)) continue;   /* (0x50 moved only when it is the same camera's, a frame on) */
        for (int j = 0; j < 3; j++) pos[i][j] -= dx * r[j];
    }
    memcpy(b + 0x40, pos, sizeof pos);
    return 1;
}

/* The camera block's occlusion grid (0xc30: 32 x 18 floats, row major, the view distance of what fills each cell, the far
   plane's value (0x9d4) where nothing does): the task shaders cull what lies behind it.
   It is the game's (the left eye's) view: an occluder near the camera covers other cells in the right eye, so what the
   left eye has hidden behind Link's head was culled where the right eye sees it (a white hole, Link's house). For the right
   eye, each cell takes the farthest of its row's cells within the disparity of the row's nearest distance, both ways: it
   culls only where both views are covered. dx: the view's move (stereo_block_patch), p00: the picture's P00. 1 when moved */
#define STEREO_OCC_AT 0xc30u
#define STEREO_OCC_W 32
#define STEREO_OCC_H 18
#define STEREO_OCC_FAR_AT 0x9d4u
static inline int stereo_occlusion_widen(unsigned char *b, unsigned n, float dx, float p00) {
    if (n < STEREO_OCC_AT + 4u * STEREO_OCC_W * STEREO_OCC_H || !(p00 > 0.0f) || !(fabsf(dx) > 0.0f)) return 0;
    float zfar, g[STEREO_OCC_W * STEREO_OCC_H], o[STEREO_OCC_W * STEREO_OCC_H];
    memcpy(&zfar, b + STEREO_OCC_FAR_AT, 4);
    memcpy(g, b + STEREO_OCC_AT, sizeof g);
    if (!(zfar > 1.0f && zfar < 1e7f)) return 0;
    for (int i = 0; i < STEREO_OCC_W * STEREO_OCC_H; i++)
        if (!(g[i] > 0.0f && g[i] <= zfar * 1.001f)) return 0;   /* (not the grid's shape: left alone) */
    /* (a distance z moves by |dx| P00 / z of the picture's half width between the eyes: 16 |dx| P00 / z cells) */
    const float cells = 16.0f * fabsf(dx) * p00;
    for (int y = 0; y < STEREO_OCC_H; y++) {
        const float *row = g + y * STEREO_OCC_W;
        float zmin = zfar;
        for (int x = 0; x < STEREO_OCC_W; x++) zmin = fminf(zmin, row[x]);
        const float rf = ceilf(cells / zmin) + 1.0f;
        const int r = rf > (float)STEREO_OCC_W ? STEREO_OCC_W : (int)rf;
        for (int x = 0; x < STEREO_OCC_W; x++) {
            float m = row[x];
            for (int j = x - r < 0 ? 0 : x - r; j <= x + r && j < STEREO_OCC_W; j++) m = fmaxf(m, row[j]);
            o[y * STEREO_OCC_W + x] = m;
        }
    }
    memcpy(b + STEREO_OCC_AT, o, sizeof o);
    return 1;
}
/* Disables the coarse 32x18 software occlusion grid by filling valid cells with zfar so neither eye's
   culling drops meshlets revealed around near occluders (Link's head, door cracks, pots) in the other eye. */
static inline int stereo_occlusion_clear(unsigned char *b, unsigned n) {
    if (n < STEREO_OCC_AT + 4u * STEREO_OCC_W * STEREO_OCC_H) return 0;
    float zfar, g[STEREO_OCC_W * STEREO_OCC_H];
    memcpy(&zfar, b + STEREO_OCC_FAR_AT, 4);
    memcpy(g, b + STEREO_OCC_AT, sizeof g);
    if (!(zfar > 1.0f && zfar < 1e7f)) return 0;
    for (int i = 0; i < STEREO_OCC_W * STEREO_OCC_H; i++)
        if (!(g[i] > 0.0f && g[i] <= zfar * 1.001f)) return 0;
    for (int i = 0; i < STEREO_OCC_W * STEREO_OCC_H; i++) g[i] = zfar;
    memcpy(b + STEREO_OCC_AT, g, sizeof g);
    return 1;
}
#define STEREO_CULL_PLANES_AT 0x4c0u
static inline int stereo_cull_widen(unsigned char *b, unsigned n, float k, float conv) {
    if (n < STEREO_CULL_PLANES_AT + 0x60 || !(k > 0.0f) || !(conv > 0.0f)) return 0;
    float pl[6][4];
    memcpy(pl, b + STEREO_CULL_PLANES_AT, sizeof pl);
    for (int i = 0; i < 6; i++)
        if (!(fabsf(stereo_norm3(pl[i]) - 1.0f) <= 1e-3f)) return 0;
    for (int j = 0; j < 3; j++)   /* (near and far: opposite normals) */
        if (!(fabsf(pl[2][j] + pl[3][j]) <= 1e-3f)) return 0;
    const float c = pl[0][0] * pl[1][0] + pl[0][1] * pl[1][1] + pl[0][2] * pl[1][2];
    if (!(c > -0.999f && c < 0.999f)) return 0;
    const float p00 = sqrtf((1.0f - c) / (1.0f + c));
    float r[3] = {pl[0][0] - pl[1][0], pl[0][1] - pl[1][1], pl[0][2] - pl[1][2]};
    const float rn = stereo_norm3(r);
    if (!(rn > 1e-3f)) return 0;
    for (int j = 0; j < 3; j++) r[j] /= rn;
    if (!(fabsf(r[0] * pl[2][0] + r[1] * pl[2][1] + r[2] * pl[2][2]) <= 1e-2f)) return 0;   /* (across the view) */
    const float sep = 2.0f * k * conv / p00;
    static const int sides[4] = {0, 1, 4, 5};
    for (int s = 0; s < 4; s++) {
        float *q = pl[sides[s]];
        q[3] -= sep * fabsf(q[0] * r[0] + q[1] * r[1] + q[2] * r[2]);
    }
    memcpy(b + STEREO_CULL_PLANES_AT, pl, sizeof pl);
    return 1;
}

/* The right eye's picture's move at the packing, in normalised device x (2 is the picture's width): the pair's turn, 2k,
   which stereo_block_patch leaves out of the drawing; 0 with no separation. The pair's disparity, the move's -2k conv / -z
   plus this, is the harness pair's: 0 at the convergence, 2k at infinity */
static inline float stereo_pair_shift(float k) { return k > 0.0f ? 2.0f * k : 0.0f; }

/* The normalised device x a view-space point (x, 0, z) has under the 4x4 row-major projection p: for the tests */
static inline float stereo_ndc_x(const float p[16], float x, float z) {
    return (p[0] * x + p[2] * z + p[3]) / (p[12] * x + p[14] * z + p[15]);
}

/* HOS_STEREO_EYE's value as a mode: 0 off (unset, empty or not one of these), -1 left, 1 right, 2 alternating. The host
   (hos_stereo_shift) and the renderer (vk_temporal.cpp: the Upscaler held at Off, the eye check) read it the same way */
static inline int stereo_eye_mode(const char *e) {
    if (!e || !*e) return 0;
    return !strcmp(e, "left") ? -1 : !strcmp(e, "right") ? 1 : !strcmp(e, "alt") ? 2 : 0;
}

/* The eye a scene camera block was written for, from its projection's P[0][3] (row major; the block's projection is at 0x70,
   so this is the float at 0x7c): stereo_shift gives it -eye * k * conv and the game's own projection has 0 there, so -1
   (left) when it is above +eps, 1 (right) below -eps, 0 (no eye) otherwise */
static inline int stereo_block_eye(float p03) {
    const float eps = 1e-4f;
    return p03 > eps ? -1 : p03 < -eps ? 1 : 0;
}

/* One replayed frame's scene cameras, by the eye each was written for (stereo_block_eye) */
typedef struct StereoFrameEyes {
    int left, right, none;
} StereoFrameEyes;

/* A frame's eye: -1 or 1 when every scene camera in it has that eye, 0 when none has one (or there were none), 3 when they
   are mixed (the eye flipped while the game was still writing the frame's views) */
static inline int stereo_frame_eye(StereoFrameEyes t) {
    if (t.left && !t.right && !t.none) return -1;
    if (t.right && !t.left && !t.none) return 1;
    if (!t.left && !t.right) return 0;
    return 3;
}

/* With alternating eyes, whether frame number `frame` of eye `eye` follows the last eyed frame (`last_frame`, `last_eye`) as
   it should: 1 when the frames are consecutive and the eyes differ, 0 when consecutive and the same (a repeat: a present
   dropped or doubled on one side), -1 when there is nothing to compare (not consecutive, or either has no single eye) */
static inline int stereo_alt_follows(unsigned long long last_frame, int last_eye, unsigned long long frame, int eye) {
    if (frame != last_frame + 1 || (last_eye != -1 && last_eye != 1) || (eye != -1 && eye != 1)) return -1;
    return eye != last_eye;
}

/* (stereo, the doorway's blocky haze) The fog's cell classification
   (program ee7764a6b1ef459c) skips a cell, slice 1 and on, that lies behind its screen tile's farthest depth: the largest of
   5 taps of fma(|tile|, scale, bias), read from the scene storage buffer named at c0+0x50 (bias at +0, scale at +0x18, a
   32-wide table of 8-byte tiles at +0x244). Only left-eye passes fill that table, so the right eye skipped its cells with
   the left eye's depths: holes in its haze beside near things. The eye's copy of the buffer gets scale 0 and bias FLT_MAX:
   every tap reads FLT_MAX (NaN for an infinite or NaN tile, which skips nothing either) whatever the scale's sign, and no
   cell is skipped. A cell well behind the nearest surface adds nothing in front of it, one just behind a wall does: this is
   for a frame in which the right eye has no table of its own (STEREO_FOG_TABLE_PROG, below) */
#define STEREO_FOG_PROG 0xee7764a6b1ef459cull
#define STEREO_FOG_SCENE_SLOT 0x50u            /* (c0 offset of the buffer's address and size) */
#define STEREO_FOG_BIAS_AT 0x0u
#define STEREO_FOG_SCALE_AT 0x18u
#define STEREO_FOG_FAR_BITS 0x7f7fffffu        /* (FLT_MAX) */
#define STEREO_FOG_SCENE_MAX (64u << 10)       /* (the copy's size: the binding is 0x3980 bytes and its alignment) */

/* (HOS_STEREO_FOG_TABLE) The right eye's own table in place of "infinitely far". Skipping no cell is not free where smoke
   stands close to a wall: the cells just behind the wall are lit then, and the smoke blends them in (grey smoke in the right
   eye, brown in the left one). Compute program 3018813b775edcb6 writes the table, 32 x 18 tiles of two floats from +0x240
   (the nearest depth, then the farthest), and runs for the right eye too, over its own depth picture: the farthest is the
   largest depth it samples and takes nothing from the left eye (only the nearest starts from left-eye data, and the fog
   does not read that). The fog reads the tiles by the buffer's address, and only bias, scale and grid through its binding:
   the eye's tiles must lie in the buffer itself while its fog runs, a copy bound in its place does not reach them */
#define STEREO_FOG_TABLE_PROG 0x3018813b775edcb6ull
#define STEREO_FOG_TABLE_AT 0x240u
#define STEREO_FOG_TABLE_BYTES (32u * 18u * 8u)

/* The shader's test (ee7764a6 line 1160, exp2(slice) > max of the taps; its max ignores NaN as fmaxf does): whether a cell
   at view depth z is skipped */
static inline int stereo_fog_cell_skipped(float z, const float taps[5], float scale, float bias) {
    float m = fmaf(fabsf(taps[0]), scale, bias);
    for (int i = 1; i < 5; i++) m = fmaxf(m, fmaf(fabsf(taps[i]), scale, bias));
    return z > m;
}
/* Whether a storage binding gets the copy: HOS_STEREO_FOG_CULL's mode (0 never, 1 the right eye, 2 both eyes: the check
   that skipping nothing leaves the left eye's picture as it was), the fog program's read-only single binding at c0+0x50 */
static inline int stereo_fog_cull_wanted(int mode, int right_eye, unsigned long long prog, unsigned cbuf_index,
                                         unsigned cbuf_offset, unsigned count, int written) {
    if (mode != 1 && mode != 2) return 0;
    if (mode == 1 && !right_eye) return 0;
    return prog == STEREO_FOG_PROG && cbuf_index == 0 && cbuf_offset == STEREO_FOG_SCENE_SLOT && count == 1 && !written;
}

/* (stereo, tiled/clustered dynamic light clipping) Compute program 7984161db3e053b5 bins point/spot lights (Navi, lanterns,
   torches, chest spotlights) into the 9.5 MB cluster grid bound at c0+0x30 using a 3x4 row-major world->view matrix at 0x90
   of its 0x100-byte UBO (c3 / slot 0) and an atomic counter at c0+0x60. Because it writes only storage buffers (no
   eye image), it ran for the left eye alone, leaving every right-eye forward lit draw and froxel lighting pass reading the
   left eye's tile grid (hard staircase light cuts growing with k * conv). */
#define STEREO_LIGHT_CULL_PROG 0x7984161db3e053b5ull
#define STEREO_LIGHT_BLOCK_BYTES 0x100u
#define STEREO_LIGHT_GRID_SLOT 0x30u
#define STEREO_LIGHT_COUNTER_SLOT 0x60u

/* (HOS_STEREO_LIGHT_LISTS) The grid is a head of words for each cell (how many lights, where its list starts), then every
   cell's list, its place handed out by the atomic counter in no fixed order. A shader reads the head through its binding and
   the list by the buffer's address, through the guest page table (mma_layout.h graphics_table_loads): the right eye's froxel
   lighting (27ee9883e2a20323) had its own heads from the twin and the left eye's lists from the game's buffer, and so the
   wrong lights in a quarter of its cells (the light beam at the Deku Tree's entrance). Both eyes' lists lie in the game's
   buffer instead, the right eye's after the left eye's, and the twin is a whole copy of it with the right eye's heads.
   The program's own block (c3) holds the layout, in words. The heads' bytes, 0 for a layout other than this one */
#define STEREO_LIGHT_CELL_WORDS_AT 0x0cu       /* (c3 offsets: the words of a cell's head) */
#define STEREO_LIGHT_LISTS_AT 0x10u            /* (where the lists start) */
#define STEREO_LIGHT_CELLS_AT 0x48u
#define STEREO_LIGHT_LIST_WORDS_AT 0x4cu       /* (the room for them: a list past it is dropped, its count written 0) */
/* The most bytes of heads kept. 46656 cells of 4 words are 0xb6400 bytes at the Deku Tree, but a zoomed camera's grid is finer:
   72576 to 154368 cells in Ruto's scene in Jabu-Jabu, in the same buffer (run jabu-ruto-7). Up to 2026-12-22 this was 1 MB: past
   65536 cells the right eye's lists stayed in the twin, and as the camera moved the light went and came back in that eye. The
   buffer (0x980000) less the lists' room (0x500000) leaves 0x480000 */
#define STEREO_LIGHT_HEADS_MAX (5u << 20)
static inline unsigned long long stereo_light_heads(unsigned cell_words, unsigned lists_at, unsigned cells, unsigned list_words,
                                                    unsigned long long size) {
    const unsigned long long heads = 4ull * lists_at;
    if (!heads || !list_words || heads != 4ull * cells * cell_words || heads > STEREO_LIGHT_HEADS_MAX) return 0;
    return heads + 4ull * list_words <= size ? heads : 0;
}

static inline int stereo_light_block_patch(unsigned char *b, unsigned n, float dx) {
    if (n < 0xc0) return 0;
    float v[12];
    memcpy(v, b + 0x90, sizeof v);
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++) {
            const float s = v[i * 4] * v[j * 4] + v[i * 4 + 1] * v[j * 4 + 1] + v[i * 4 + 2] * v[j * 4 + 2];
            if (!(fabsf(s - (i == j ? 1.0f : 0.0f)) <= 1e-3f)) return 0;
        }
    stereo_block_view(b, 0x90, dx);
    return 1;
}
static inline int stereo_light_grid_wanted(int on, int right_eye, unsigned long long grid_addr, unsigned long long grid_size,
                                           unsigned long long addr, unsigned long long size, int written) {
    return on && right_eye && grid_addr && grid_size && !written && addr == grid_addr && size == grid_size;
}

/* A painted reflection looked up by the surface's direction in the view alone (stereo_matcap_progs.h) is the same in both eyes,
   which look the same way: it stuck to the surface. A real one, far away, is looked up by the ray the eye's own line to the
   surface makes: with the right eye's line turned by d from the left's at the object, that is the picture's place for a surface
   turned back by d / 2. So the right eye's view is turned that much about itself for that draw (b: its block, already the right
   eye's, stereo_block_patch), and everything that goes with it: V' = R V, V^-1' = V^-1 R^T, what is applied to a view-space point
   (the cascades, the maps) M R^T; and in the vertex stage P' = P R^T, so P' V' = P V and the object is drawn where it was. What
   the stages work out in the world (lights, true reflections, shadows) stays; VP and the previous frame's are not touched.
   gain: how much further, for one blended with the surface's own place (stereo_matcap_gain), 1 for the rest.
   obj: the draw's object block (0x100 bytes: its place at 0xd0, its box around it at 0xa0 and 0xb0). dx: the view's move. The
   angle turned (radians), 0: nothing changed */
#define STEREO_OBJECT_BLOCK_BYTES 0x100u
static inline void stereo_turn_columns(unsigned char *b, unsigned off, int rows, double c, double s) {
    float m[16];
    memcpy(m, b + off, (size_t)rows * 16);
    for (int r = 0; r < rows; r++) {
        const double x = m[r * 4], z = m[r * 4 + 2];
        m[r * 4] = (float)(c * x - s * z), m[r * 4 + 2] = (float)(s * x + c * z);
    }
    memcpy(b + off, m, (size_t)rows * 16);
}
/* w: the reflection's part of the lookup, the rest the surface's own place: it goes w as far with the view, so the view is turned 1 / w
   as much (four times at most) */
static inline float stereo_matcap_gain(float w) {
    if (!(w > 0.0f) || !(w < 1.0f)) return 1.0f;
    return w < 0.25f ? 4.0f : 1.0f / w;
}
static inline float stereo_matcap_turn(unsigned char *b, unsigned n, const unsigned char *obj, float dx, int vertex, float gain) {
    if (n < 0xe0 || !(fabsf(dx) > 0.0f)) return 0.0f;
    float v[12], lo[3], hi[3], at[3], p[3];
    memcpy(v, b, sizeof v);
    memcpy(lo, obj + 0xa0, 12), memcpy(hi, obj + 0xb0, 12), memcpy(at, obj + 0xd0, 12);
    for (int i = 0; i < 3; i++) {
        if (!(hi[i] >= lo[i]) || !(hi[i] - lo[i] < 1000.0f) || !(fabsf(at[i]) < 1e6f)) return 0.0f;   /* (not such a block) */
        at[i] += 0.5f * (lo[i] + hi[i]);
    }
    for (int i = 0; i < 3; i++) p[i] = v[i * 4] * at[0] + v[i * 4 + 1] * at[1] + v[i * 4 + 2] * at[2] + v[i * 4 + 3];
    const double depth = -(double)p[2];
    if (!(depth > 0.1)) return 0.0f;   /* (its middle is not before the camera) */
    double turn = 0.5 * (atan2(-(double)p[0], depth) - atan2(-((double)p[0] - dx), depth));
    if (!(fabs(turn) > 1e-5) || !(fabs(turn) < 0.35)) return 0.0f;
    turn *= gain;
    if (fabs(turn) > 0.35) turn = turn > 0 ? 0.35 : -0.35;
    const double c = cos(turn), s = sin(turn);
    float out[12];
    memcpy(out, v, sizeof out);
    for (int i = 0; i < 4; i++) {
        const double x = v[i], z = v[8 + i];
        out[i] = (float)(c * x - s * z), out[8 + i] = (float)(s * x + c * z);
    }
    memcpy(b, out, sizeof out);
    stereo_turn_columns(b, 0xb0, 3, c, s);
    if (vertex) stereo_turn_columns(b, 0x70, 4, c, s);
    for (unsigned o = STEREO_MAPS_AT; o + 0x30 <= STEREO_MAPS_END && o + 0x30 <= n; o += 0x30) stereo_turn_columns(b, o, 3, c, s);
    if (n >= STEREO_CASCADES_END && stereo_cascades_shape(b))
        for (unsigned o = STEREO_CASCADES_AT; o < STEREO_CASCADES_END; o += 0x40) stereo_turn_columns(b, o, 4, c, s);
    return (float)turn;
}
/* How much nearer such a draw's depth is let be than the depth pass's, in a depth buffer's smallest steps (2^-24). The two are the
   same corners through V and through R V: each sum is rounded for itself, and the sums are of the world's size (hundreds of metres
   from its middle), so a corner lands some 0.03 mm nearer or further; in the depth that is P[2][3] / distance^2 as much. A steady 64
   was enough from 2 m on; the fish in its tank, 0.5 m away and 490 m from the world's middle, was off by up to 700, and whole
   triangles of its skin were left out of the right eye (white patches; masterotaku, 2026-12-24). The nearest of the object counts,
   but never nearer than a third of its middle: its far end would be let through what is before it */
#define STEREO_MATCAP_MARGIN 64.0f
static inline float stereo_matcap_margin(const unsigned char *b, unsigned n, const unsigned char *obj) {
    float v[4], p23, lo[3], hi[3], at[3], r = 0.0f, world = 0.0f;
    if (n < 0xb0) return STEREO_MATCAP_MARGIN;
    memcpy(v, b + 0x20, sizeof v), memcpy(&p23, b + 0x9c, 4);
    memcpy(lo, obj + 0xa0, 12), memcpy(hi, obj + 0xb0, 12), memcpy(at, obj + 0xd0, 12);
    for (int i = 0; i < 3; i++) {
        if (!(hi[i] >= lo[i]) || !(hi[i] - lo[i] < 1000.0f) || !(fabsf(at[i]) < 1e6f)) return STEREO_MATCAP_MARGIN;
        at[i] += 0.5f * (lo[i] + hi[i]);
        r += 0.25f * (hi[i] - lo[i]) * (hi[i] - lo[i]);
        world = fmaxf(world, fabsf(at[i]));
    }
    const float middle = -(v[0] * at[0] + v[1] * at[1] + v[2] * at[2] + v[3]);
    if (!(middle > 0.1f)) return STEREO_MATCAP_MARGIN;
    const float near_ = fmaxf(middle - sqrtf(r), middle / 3.0f);
    const float steps = 4.0f * world * fabsf(p23) / (near_ * near_);
    return steps > STEREO_MATCAP_MARGIN ? steps : STEREO_MATCAP_MARGIN;   /* (not a number: the steady one) */
}

#endif
