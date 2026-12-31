/* (stereo) The speech bubbles' depth: a bubble's panes grouped into one, matched to the anchor the game pins it to, and
   that anchor's depth made the right eye's shift (gpu/vk/vk_stereo_eyes.cpp stereo_eyes_hud_xform; the anchors from
   game-core stereo_anchors, MkwVkHost.stereo_ui_anchors; longshot4-stereo-port.md "The fog blocks and the speech
   bubbles"). Pure: tests/test_stereo_bubbles.py compiles it alone.

   Before: each pane (the bubble's frame, inner, tail, text) took the nearest depth below its own box, each frame: the
   panes apart and jumping (Saria's "Hello, Link!": three panes at the foliage's 3.85 m, one flipping to her 18 m). Now
   all the panes of a bubble take its anchor's depth, the game's own (17.65-17.71 m there, smooth). Only a bubble's: the
   anchors are the bubble screen's alone (UIBalloonMessageScreen), and a pane is a bubble's only as one of its run of
   draws: the frame whose bottom edge an anchor lies on, then the panes inside it, one after the other. Any other pane,
   one touching a bubble or under it too, keeps the HUD's depth. Anywhere on the picture: looked for off its edges and
   corners alone until 2026-12-10, a bubble jumped to the HUD's depth as it came near the top. */
#ifndef STEREO_BUBBLES_H
#define STEREO_BUBBLES_H

#include <math.h>
#include "stereo_shape.h"

typedef struct StereoBox {
    float u0, v0, u1, v1;   /* (fractions of the picture: u right, v down; across, of the 16:9 frame in it: stereo_shape.h) */
} StereoBox;

/* Boxes this close (a fraction of the picture) are one bubble's, from a frame to the next (its held depth) */
#define STEREO_BUBBLE_TOUCH 0.012f
/* Where a bubble's anchor lies: the tip of its tail, on its frame's bottom edge, at the lower left or along it (run
   bubble2: within 0.005 of the frame's left and 0.011 of its bottom, the bubble's idle bob) */
#define STEREO_BUBBLE_TIP_SIDE 0.02f
#define STEREO_BUBBLE_TIP_V 0.03f
/* How far out of the bubble's frame a pane of it may reach */
#define STEREO_BUBBLE_INSIDE 0.004f
/* How far a pane of it may be off the frame's centre and still count as centred on it (run bubble2: 0.001) */
#define STEREO_BUBBLE_CENTRE 0.006f
/* A bubble's frame is smaller than this (the picture's own panes, a dialogue's panel, a title card are not) */
#define STEREO_BUBBLE_MAX_W 0.45f
#define STEREO_BUBBLE_MAX_H 0.30f
/* The shift's range, % of the width: wider than the HUD's own so that a near speaker's bubble is not pushed behind
   their face (1.5 m at a 5 m plane and k 0.04 wants -9.3 %) */
#define STEREO_BUBBLE_PCT_MIN (-12.0f)
#define STEREO_BUBBLE_PCT_MAX 6.0f
/* A hair in front of the speaker's point, so the bubble never sits inside their head */
#define STEREO_BUBBLE_FRONT 0.15f

static inline int stereo_box_touch(StereoBox a, StereoBox b, float gap) {
    return a.u0 <= b.u1 + gap && b.u0 <= a.u1 + gap && a.v0 <= b.v1 + gap && b.v0 <= a.v1 + gap;
}

static inline StereoBox stereo_box_union(StereoBox a, StereoBox b) {
    StereoBox r = {fminf(a.u0, b.u0), fminf(a.v0, b.v0), fmaxf(a.u1, b.u1), fmaxf(a.v1, b.v1)};
    return r;
}

static inline int stereo_box_inside(StereoBox in, StereoBox out, float gap) {
    return in.u0 >= out.u0 - gap && in.v0 >= out.v0 - gap && in.u1 <= out.u1 + gap && in.v1 <= out.v1 + gap;
}

static inline int stereo_box_same(StereoBox a, StereoBox b) {
    return fabsf(a.u0 - b.u0) < 1e-4f && fabsf(a.v0 - b.v0) < 1e-4f && fabsf(a.u1 - b.u1) < 1e-4f && fabsf(a.v1 - b.v1) < 1e-4f;
}

static inline float stereo_box_area(StereoBox b) { return (b.u1 - b.u0) * (b.v1 - b.v0); }

/* The end of the run of draws a bubble makes from its frame, pane i of the frame's n in the order they are drawn (in
   `boxes`): the panes after it that are inside it, each in the one before it or centred on the frame. A bubble is drawn
   whole before anything else is (run bubble2, all its 215 frames: the frame twice, the inner pane, the text, all of one
   centre, then the hearts, the first of which a bubble over it must not take). 0 when pane i is no bubble's frame: too
   large, or with no smaller pane after it inside it (a heart: one box six times) */
static inline int stereo_bubble_run(const StereoBox *boxes, int n, int i) {
    const StereoBox f = boxes[i];
    if (f.u1 - f.u0 >= STEREO_BUBBLE_MAX_W || f.v1 - f.v0 >= STEREO_BUBBLE_MAX_H) return 0;
    int end = i + 1, inner = 0;
    for (; end < n && stereo_box_inside(boxes[end], f, STEREO_BUBBLE_INSIDE); end++) {
        const StereoBox b = boxes[end];
        const int centred = fabsf(b.u0 + b.u1 - f.u0 - f.u1) < 2.0f * STEREO_BUBBLE_CENTRE &&
                            fabsf(b.v0 + b.v1 - f.v0 - f.v1) < 2.0f * STEREO_BUBBLE_CENTRE;
        if (!centred && !stereo_box_inside(b, boxes[end - 1], STEREO_BUBBLE_INSIDE)) break;
        inner |= stereo_box_area(b) < 0.95f * stereo_box_area(f);
    }
    return inner ? end : 0;
}

/* Whether a pane is one of the run [i, end) */
static inline int stereo_bubble_in_run(const StereoBox *boxes, int i, int end, StereoBox pane) {
    for (; i < end; i++)
        if (stereo_box_same(boxes[i], pane)) return 1;
    return 0;
}

/* The bubble's frame an anchor at (u, v) is the tail tip of, among the frame's panes: the largest with the point on its
   bottom edge (its inner pane's edge may be as near); -1 when none */
static inline int stereo_bubble_frame(const StereoBox *boxes, int n, float u, float v) {
    int best = -1;
    for (int i = 0; i < n; i++) {
        const StereoBox b = boxes[i];
        if (u < b.u0 - STEREO_BUBBLE_TIP_SIDE || u > b.u1 + STEREO_BUBBLE_TIP_SIDE || fabsf(v - b.v1) > STEREO_BUBBLE_TIP_V) continue;
        if (best >= 0 && stereo_box_area(b) <= stereo_box_area(boxes[best])) continue;
        if (stereo_bubble_run(boxes, n, i)) best = i;
    }
    return best;
}

/* The anchor (u, v, depth triples, an of them) of the bubble a pane belongs to, one of the run of its frame, that frame
   in `frame`; -1 when none (a name card, a menu, a heart or a prompt by a bubble: not a bubble's) */
static inline int stereo_bubble_anchor(const StereoBox *boxes, int n, StereoBox pane, const float (*anchors)[3], int an,
                                       StereoBox *frame) {
    for (int i = 0; i < an; i++) {
        const float u = anchors[i][0], v = anchors[i][1], z = anchors[i][2];
        if (!(z > 0.0f) || !isfinite(u) || !isfinite(v)) continue;
        const int f = stereo_bubble_frame(boxes, n, u, v);
        if (f < 0 || !stereo_bubble_in_run(boxes, f, stereo_bubble_run(boxes, n, f), pane)) continue;
        *frame = boxes[f];
        return i;
    }
    return -1;
}

/* Whether the bubble last seen at `was` still has its anchor: its frame found this frame, not closing */
static inline int stereo_bubble_open(const StereoBox *boxes, int n, const float (*anchors)[3], int an, StereoBox was) {
    for (int i = 0; i < an; i++) {
        if (!(anchors[i][2] > 0.0f)) continue;
        const int f = stereo_bubble_frame(boxes, n, anchors[i][0], anchors[i][1]);
        if (f >= 0 && stereo_box_touch(boxes[f], was, STEREO_BUBBLE_TOUCH)) return 1;
    }
    return 0;
}

/* Whether a pane is a closing bubble's, its anchor gone: of a bubble's run, its frame no larger than it was at `was` and
   its middle still there (the camera may turn meanwhile) */
static inline int stereo_bubble_closing(const StereoBox *boxes, int n, StereoBox pane, StereoBox was) {
    for (int i = 0; i < n; i++) {
        const StereoBox f = boxes[i];
        const float uc = 0.5f * (f.u0 + f.u1), vc = 0.5f * (f.v0 + f.v1);
        if (uc < was.u0 || uc > was.u1 || vc < was.v0 || vc > was.v1 ||
            f.u1 - f.u0 > was.u1 - was.u0 + 2.0f * STEREO_BUBBLE_INSIDE || f.v1 - f.v0 > was.v1 - was.v0 + 2.0f * STEREO_BUBBLE_INSIDE)
            continue;
        const int end = stereo_bubble_run(boxes, n, i);
        if (end && stereo_bubble_in_run(boxes, i, end, pane)) return 1;
    }
    return 0;
}

/* The separation as the packed picture shows it, a fraction of its width. In view mode (HOS_STEREO_CAMERA unset) each eye
   is cropped by k of the width at the packing (pair_shift_pixels: [k W..W] and [0..W - k W]) and scaled back up to W, so a
   point at depth z lands at k / (1 - k) (1 - C/z) of the width, infinity at k / (1 - k): at k 0.065, 44 px of 640 for the
   distant scenery, as measured (run neon-reticle-verify-1's sky). The projection mode moves nothing at the packing: k.
   Without it, the speech bubbles and the bottom band's float sat k of their own depth too near (7 % at 6.5 %, 2026-12-14) */
static inline float stereo_packed_k(float k, int view_mode) {
    return view_mode && k > 0.0f && k < 0.5f ? k / (1.0f - k) : k;
}

/* The right eye's shift for a pane at depth z (metres), % of the width, as the world's own at that depth (disparity
   k(1 - C/z), k the packed separation (stereo_packed_k) as a fraction of the width, C the screen plane), a hair in front.
   k 0 (just after a cut in automatic convergence, the world flat): 0, as the world */
static inline float stereo_bubble_percent(float k, float conv, float z) {
    if (!(k > 0.0f) || !(conv > 0.0f) || !(z > 0.0f)) return 0.0f;
    const float pct = 100.0f * k * (1.0f - conv / z) - STEREO_BUBBLE_FRONT;
    return pct < STEREO_BUBBLE_PCT_MIN ? STEREO_BUBBLE_PCT_MIN : (pct > STEREO_BUBBLE_PCT_MAX ? STEREO_BUBBLE_PCT_MAX : pct);
}

/* (stereo) A title card: the area's name in its ornate frame ("Kokiri Forest" as Saria's cutscene starts). Its frame is
   drawn as panes of a quarter of the picture or more each (run bubble1, frames 2489-2946: four of 0.5 x 0.5), its name in
   the bottom band. The bottom band floats in front of popping-out geometry (vk_stereo_eyes.cpp sub_hud_pct), so the
   frame's lower half and the name moved with every leaf that came near, and the upper half did not. While a card shows,
   its panes off the speech bubbles take one depth, chosen as it appears (the nearer of the HUD's and the band's then)
   and held until it is gone: locked. */
#define STEREO_CARD_SIDE 0.45f
/* Frames a card is held on after its frame's panes were last drawn (a pane drawn before the frame's in a frame) */
#define STEREO_CARD_HOLD 2

/* (a pane over the whole picture is no card's frame: the pause menu's as it opens, over the last frames of play, took the
   card's depth, the band's nearer one, -1.79 % against the HUD's -1.00 %, before the menu's own frames take the HUD's: a step
   as it opened, run menu-conv-1 frames 1123-1125, 2026-12-13) */
#define STEREO_CARD_WHOLE 0.95f

/* (s: the picture's shape. On a wider picture the frame reaches the picture's sides, past the 16:9 frame b is placed in, each
   quarter in three strips (game/mods/widescreen title.rs), the long one between the ornaments still over the side a card's has; on a
   narrower one a quarter is as much less of the height) */
static inline int stereo_card_pane_in(StereoBox b, StereoShape s) {
    const float past = 0.05f + 0.5f * (1.0f / s.su - 1.0f);
    return b.u1 - b.u0 >= STEREO_CARD_SIDE && b.v1 - b.v0 >= STEREO_CARD_SIDE * s.sv &&
           !(b.u1 - b.u0 >= STEREO_CARD_WHOLE && b.v1 - b.v0 >= STEREO_CARD_WHOLE) &&
           b.u0 >= -past && b.u1 <= 1.0f + past && b.v0 >= -0.05f && b.v1 <= 1.05f;
}
static inline int stereo_card_pane(StereoBox b) { return stereo_card_pane_in(b, stereo_shape(0.0f)); }

typedef struct StereoCardLock {
    unsigned long long seen;   /* (the last frame a card's frame pane was drawn; 0: never) */
    int held;
    float pct;
    StereoShape shape;   /* (the picture's, stereo_shape.h; zeros: 16:9) */
} StereoCardLock;

/* A pane of frame `frame` (box `b`, or none) noted; whether a card shows now */
static inline int stereo_card_note(StereoCardLock *c, unsigned long long frame, const StereoBox *b) {
    if (b && stereo_card_pane_in(*b, c->shape.su > 0.0f ? c->shape : stereo_shape(0.0f))) c->seen = frame;
    const int on = c->seen != 0 && frame >= c->seen && frame - c->seen <= STEREO_CARD_HOLD;
    if (!on) c->held = 0;
    return on;
}

/* The depth of a showing card's pane, % of the width: the first asked's `now`, held */
static inline float stereo_card_percent(StereoCardLock *c, float now) {
    if (!c->held) c->held = 1, c->pct = now;
    return c->pct;
}

/* (stereo) The dialogue panel: the grey box at the bottom with the speaker's name on a tab above it (Saria's "Aha! I knew
   it!", capture dialog_conv, 2026-12-09: the panel about [0.23..0.78, 0.71..0.94]). The bottom band floats in front of
   popping-out geometry (sub_hud_pct): each time Navi crossed the band the panel and the button hints went 86 px in front
   at 1920 (the band's -4.5 % stop) within a few frames, then drifted back to the HUD's depth over 1.5 s; the name tab,
   above the band, stayed at the HUD's. While a panel shows, the band's panes, and any pane touching the panel (its name
   tab), take one depth, chosen as it appears (the nearer of the HUD's and the band's then) and held until it is gone:
   locked, as a title card is. A panel: a pane centred in the band, wide and tall (the hints' row and a card's name are
   flat), not a card's frame quarter */
#define STEREO_BAND_TOP 0.72f
#define STEREO_PANEL_W 0.30f
#define STEREO_PANEL_H 0.08f
#define STEREO_PANEL_MAX_H 0.50f   /* (a large dungeon's map paper is 1.33 tall, the panel 0.23) */
/* A dialogue panel is horizontally centred in the bottom band (e.g. [0.23..0.78], uc ~ 0.50); an off-centre area banner
   ("GREAT DEKU TREE" at [0.046..0.383], uc ~ 0.21) or the minimap's scrolling parchment (uc ~ 0.81) is not a panel */
#define STEREO_PANEL_CENTER 0.15f
/* How near a pane may be to the panel to be one of it (its name tab sits on the panel's top edge) */
#define STEREO_PANEL_TOUCH 0.02f
/* Vertical stack gap for dialogue choices above the panel (e.g. a 2- or 3-choice stack: the first choice sits above
   the lower choice(s) and doesn't touch the panel directly, so we grow the panel's connected cluster upward across
   short horizontally-aligned panes while staying below top-of-screen HUD) */
#define STEREO_PANEL_CHOICE_GAP 0.055f
#define STEREO_PANEL_CHOICE_MAX_H 0.22f
#define STEREO_PANEL_CHOICE_MAX_W 0.70f
#define STEREO_PANEL_CHOICE_TOP 0.25f

/* (stereo) The minimap's corner, bottom right: the map's frame about [0.76..1.01, 0.59..1.04] and its marks and labels
   inside it (run diag3-trace's HUD trace). Its panes sit in the bottom band, which floats in front of popping-out geometry
   (sub_hud_pct: from the band's nearest depth against the convergence, so it moves with Auto's distance and with what passes
   at the bottom), and the map went back and forth in depth with them (the user's play, 2026-12-09). The other corners'
   HUD stays at the HUD's depth; this one now too. The same corner hud_pane_compact leaves out of the speech bubbles. Not
   while a dialogue panel shows: the band's panes, its hints in this corner among them, keep the panel's held depth */
static inline int stereo_minimap_pane(StereoBox b) {
    return 0.5f * (b.u0 + b.u1) > 0.70f && 0.5f * (b.v0 + b.v1) > 0.62f;
}

static inline int stereo_panel_pane(StereoBox b) {
    return 0.5f * (b.v0 + b.v1) >= STEREO_BAND_TOP &&
           fabsf(0.5f * (b.u0 + b.u1) - 0.5f) <= STEREO_PANEL_CENTER &&
           b.u1 - b.u0 >= STEREO_PANEL_W && b.v1 - b.v0 >= STEREO_PANEL_H && b.v1 - b.v0 <= STEREO_PANEL_MAX_H &&
           !stereo_card_pane(b);
}

/* The button guide at the bottom right while a talk shows ("Hide", "Conversation Log" on the text box; the hints' row under a
   guard's choices, run box-1): small text and icons in the picture's bottom corner, on the last tenth of its height, under the
   panel's own panes and the choices' column. It keeps the HUD's depth, as that corner does with no talk: taking the panel's float
   (up to 15 % in front of the HUD) put its small letters far enough apart between the eyes to read as doubled (the user's
   report, 2026-12-30) */
/* Small panes only (the hints' are 0.03 to 0.07 tall): the minimap's own, its parchment 0.8 tall and its marks 0.11 (run diag3-trace,
   neon-deku-stats-1), keep what they had while a talk shows */
#define STEREO_GUIDE_TOP 0.90f
#define STEREO_GUIDE_H 0.10f
static inline int stereo_guide_pane(StereoBox b) {
    return 0.5f * (b.v0 + b.v1) >= STEREO_GUIDE_TOP && 0.5f * (b.u0 + b.u1) > 0.70f && b.v1 - b.v0 <= STEREO_GUIDE_H &&
           !stereo_panel_pane(b);
}

typedef struct StereoPanelLock {
    unsigned long long seen;   /* (the last frame a panel pane was drawn; 0: never) */
    int held;
    float pct;
    StereoBox panel;           /* (the panel's panes of that frame, together) */
    StereoBox cluster;         /* (the panel plus its connected choice stack / name tab above it) */
} StereoPanelLock;

/* A pane of frame `frame` (box `b`, or none) noted; whether a panel shows now */
static inline int stereo_panel_note(StereoPanelLock *c, unsigned long long frame, const StereoBox *b) {
    if (b && stereo_panel_pane(*b)) {
        if (c->seen != frame) c->panel = c->cluster = *b;
        else c->panel = stereo_box_union(c->panel, *b), c->cluster = stereo_box_union(c->cluster, *b);
        c->seen = frame;
    }
    const int on = c->seen != 0 && frame >= c->seen && frame - c->seen <= STEREO_CARD_HOLD;
    if (!on) c->held = 0;
    return on;
}

/* Seed the panel and its upward-connected choice stack from all left-eye UI panes of `frame` (order-independent, so
   a choice or name tab drawn before the panel, or a top choice stacked above lower choices, joins the panel's depth) */
static inline void stereo_panel_seed(StereoPanelLock *c, unsigned long long frame, const StereoBox *boxes, int n) {
    int found = 0;
    for (int i = 0; i < n; i++)
        if (stereo_panel_pane(boxes[i])) {
            stereo_panel_note(c, frame, &boxes[i]);
            found = 1;
        }
    if (!found) return;
    StereoBox cl = c->panel;
    for (int pass = 0; pass < 8; pass++) {
        int grew = 0;
        for (int i = 0; i < n; i++) {
            const StereoBox b = boxes[i];
            const float bw = b.u1 - b.u0, bh = b.v1 - b.v0;
            if (bw <= 0.0f || bh <= 0.0f || bh > STEREO_PANEL_CHOICE_MAX_H || bw > STEREO_PANEL_CHOICE_MAX_W) continue;
            if (b.v0 < STEREO_PANEL_CHOICE_TOP || stereo_card_pane(b)) continue;
            if (b.u0 > cl.u1 + STEREO_PANEL_TOUCH || cl.u0 > b.u1 + STEREO_PANEL_TOUCH) continue;
            if (b.v0 > cl.v1 + STEREO_PANEL_TOUCH || cl.v0 > b.v1 + STEREO_PANEL_CHOICE_GAP) continue;
            const StereoBox u = stereo_box_union(cl, b);
            if (u.u0 < cl.u0 - 1e-4f || u.v0 < cl.v0 - 1e-4f || u.u1 > cl.u1 + 1e-4f || u.v1 > cl.v1 + 1e-4f) {
                cl = u;
                grew = 1;
            }
        }
        if (!grew) break;
    }
    c->cluster = cl;
}

/* Whether pane `b` is one of the showing panel's: in the band, or on/touching the panel or its choice stack */
static inline int stereo_panel_member(const StereoPanelLock *c, StereoBox b) {
    const StereoBox ref = c->cluster.u1 > c->cluster.u0 ? c->cluster : c->panel;
    return 0.5f * (b.v0 + b.v1) >= STEREO_BAND_TOP || stereo_box_touch(b, ref, STEREO_PANEL_TOUCH);
}

/* The depth of a showing panel's pane, % of the width: the first asked's `now`, held */
static inline float stereo_panel_percent(StereoPanelLock *c, float now) {
    if (!c->held) c->held = 1, c->pct = now;
    return c->pct;
}

/* (stereo) A subtitle: text with no box behind it, centred in the bottom band (run scene-3: two lines [0.25..0.75, 0.80..0.92],
   its pane as wide as its text). Its depth followed the band's float every frame: the 2nd nearest of 24 samples against the
   screen plane, so a leaf or a move of Auto's moved the text, back and forth up to 14 times a shot (the user's report,
   2026-12-19; two lines counted as a dialogue panel and were held, one was not). Now a line takes one depth as it appears and keeps it:
     - a new line: none shown for STEREO_CARD_HOLD frames, or another box than the one held, if that stood STEREO_LINE_STILL
       frames (a box that grows or fades in stays one line); a camera cut chooses again, once the new shot is read;
     - as the scene comes nearer (STEREO_LINE_NEAR for STEREO_LINE_WAIT frames: under the gap it keeps, so before they meet) it
       drifts out with it, toward where the scene will be STEREO_LINE_AHEAD later, started and ended gently (a critically
       damped spring, STEREO_LINE_SPRING), and never back. Until 2026-12-20 it waited for 0.6 % and went there in a third of a
       second, once: a visible jump (the user's report);
     - not while a dialogue box shows (STEREO_LINE_H: taller than any subtitle): its text is the panel's, below one depth with it */
#define STEREO_LINE_H 0.16f
#define STEREO_LINE_WIDE 0.90f    /* (a pane across the whole picture is a backdrop, no dialogue box: [0.00..1.00, 0.57..1.12]) */
#define STEREO_LINE_W 0.03f
#define STEREO_LINE_CENTER 0.06f
#define STEREO_LINE_LOW 0.94f
#define STEREO_LINE_SAME 0.015f
#define STEREO_LINE_STILL 10
#define STEREO_LINE_NEAR 0.2f
#define STEREO_LINE_WAIT 12
#define STEREO_LINE_GLIDE 1.5f     /* (% of the width a second, at most) */
#define STEREO_LINE_SPRING 2.4f    /* (a second: a move is nine tenths done in 1.6 s) */
#define STEREO_LINE_PAST 36        /* (the asks kept, frames: where the scene is heading) */
#define STEREO_LINE_AHEAD 1.1f     /* (seconds: the spring's own lag and a little; by STEREO_LINE_LEAD % at most) */
#define STEREO_LINE_LEAD 1.0f

static inline int stereo_line_pane(StereoBox b) {
    const float vc = 0.5f * (b.v0 + b.v1);
    return vc >= STEREO_BAND_TOP && vc <= STEREO_LINE_LOW && fabsf(0.5f * (b.u0 + b.u1) - 0.5f) <= STEREO_LINE_CENTER &&
           b.u1 - b.u0 >= STEREO_LINE_W && b.v1 - b.v0 < STEREO_LINE_H;
}

typedef struct StereoLineLock {
    unsigned long long seen, stepped;   /* (the last frame a line was drawn, 0: never; the last its depth was asked) */
    unsigned long long cuts;            /* (the camera cuts as its depth was chosen) */
    int held, still, near_for, asks;
    float pct, goal, speed;             /* (speed: % a second, 0 at rest, less is nearer) */
    float ask[STEREO_LINE_PAST], secs[STEREO_LINE_PAST];
    StereoBox box;
} StereoLineLock;

/* (stereo) A button prompt in the bottom band, "LT Target", "B Talk": a button's icon, about square, its word beside it on
   the same row, and the plate under them. A short word near the middle passed for a subtitle: it took the line's depth,
   held clear of the scene and split half to each eye, while its icon kept the band's, 83 px apart from it at 1920 (the
   user's capture, 2026-12-21: the icon [0.419..0.438, 0.919..0.951], its word [0.447..0.492, 0.921..0.949]; Saria's "B
   Talk", its icon [0.517..0.550, 0.777..0.835] taken for a line as it appeared, run prompt42-2). A pane of such a row is
   never a line: the whole prompt keeps one depth. A subtitle is a plate and one run of text across it (runs center-1,
   rel80-deku: [0.282..0.719, 0.825..0.884] and [0.289..0.711, 0.838..0.870]): nothing beside a square on its row.
   The rows of the frame so far and of the frame before: the left eye may draw a word before its icon */
#define STEREO_ICON_H_MIN 0.025f   /* (27 px at 1080) */
#define STEREO_ICON_H_MAX 0.085f
#define STEREO_ICON_SQUARE 1.25f   /* (its width over its height in pixels, 16:9, within 1/1.25..1.25) */
#define STEREO_PROMPT_GAP 0.02f
#define STEREO_PROMPT_ROWS 8

typedef struct StereoPromptRows {
    unsigned long long frame;   /* (the frame `row` is of) */
    int n, last_n;
    StereoBox row[STEREO_PROMPT_ROWS], last[STEREO_PROMPT_ROWS];
} StereoPromptRows;

static inline int stereo_icon_pane(StereoBox b) {
    const float h = b.v1 - b.v0, w = (b.u1 - b.u0) * (16.0f / 9.0f);
    return 0.5f * (b.v0 + b.v1) >= STEREO_BAND_TOP && h >= STEREO_ICON_H_MIN && h <= STEREO_ICON_H_MAX &&
           w <= h * STEREO_ICON_SQUARE && w * STEREO_ICON_SQUARE >= h;
}

/* (on one row: they share half the height of the lower one at least) */
static inline int stereo_same_row(StereoBox a, StereoBox b) {
    return fminf(a.v1, b.v1) - fmaxf(a.v0, b.v0) >= 0.5f * fminf(a.v1 - a.v0, b.v1 - b.v0);
}

/* (beside it on its row, a small gap apart at most, neither inside the other: a word by its icon, not the plate under it) */
static inline int stereo_pane_beside(StereoBox a, StereoBox b) {
    return stereo_same_row(a, b) && !stereo_box_inside(a, b, 0.0f) && !stereo_box_inside(b, a, 0.0f) &&
           a.u0 <= b.u1 + STEREO_PROMPT_GAP && b.u0 <= a.u1 + STEREO_PROMPT_GAP;
}

/* The left eye's panes of `frame` so far: its prompts' rows, each an icon and the panes beside it */
static inline void stereo_prompt_seed(StereoPromptRows *p, unsigned long long frame, const StereoBox *boxes, int n) {
    if (p->frame != frame) {
        for (int i = 0; i < p->n; i++) p->last[i] = p->row[i];
        p->last_n = p->frame + 1 == frame ? p->n : 0;
        p->frame = frame;
    }
    p->n = 0;
    for (int i = 0; i < n && p->n < STEREO_PROMPT_ROWS; i++) {
        if (!stereo_icon_pane(boxes[i])) continue;
        StereoBox row = boxes[i];
        int beside = 0;
        for (int j = 0; j < n; j++)
            if (j != i && stereo_pane_beside(boxes[i], boxes[j])) row = stereo_box_union(row, boxes[j]), beside = 1;
        if (beside) p->row[p->n++] = row;
    }
}

/* A pane of a prompt's row (its icon, its word, its plate), this frame's or the last one's */
static inline int stereo_prompt_member(const StereoPromptRows *p, StereoBox b) {
    for (int i = 0; i < p->n; i++)
        if (stereo_same_row(b, p->row[i]) && stereo_box_touch(b, p->row[i], 0.0f)) return 1;
    for (int i = 0; i < p->last_n; i++)
        if (stereo_same_row(b, p->last[i]) && stereo_box_touch(b, p->last[i], 0.0f)) return 1;
    return 0;
}

/* The left eye's panes of `frame`; whether a subtitle shows now. Called again as the list grows. `prompts`: the frame's
   prompt rows (stereo_prompt_seed), whose panes are no line; none: every pane may be */
static inline int stereo_line_seed_of(StereoLineLock *c, unsigned long long frame, const StereoBox *boxes, int n,
                                      const StereoPromptRows *prompts) {
    int best = -1;
    for (int i = 0; i < n; i++) {
        if (stereo_panel_pane(boxes[i]) && boxes[i].v1 - boxes[i].v0 >= STEREO_LINE_H && boxes[i].u1 - boxes[i].u0 < STEREO_LINE_WIDE) return c->seen = 0, c->held = 0;
        if (stereo_line_pane(boxes[i]) && !(prompts && stereo_prompt_member(prompts, boxes[i])) &&
            (best < 0 || boxes[i].u1 - boxes[i].u0 > boxes[best].u1 - boxes[best].u0)) best = i;
    }
    const int on = c->seen != 0 && frame >= c->seen && frame - c->seen <= STEREO_CARD_HOLD;
    if (!on) c->held = 0;
    if (best < 0) return on;
    const StereoBox b = boxes[best], w = c->box;
    const int same = on && fabsf(b.u0 - w.u0) <= STEREO_LINE_SAME && fabsf(b.u1 - w.u1) <= STEREO_LINE_SAME &&
                     fabsf(b.v0 - w.v0) <= STEREO_LINE_SAME && fabsf(b.v1 - w.v1) <= STEREO_LINE_SAME;
    if (!same) {
        if (c->still >= STEREO_LINE_STILL) c->held = 0;
        c->box = b, c->still = 0;
    } else if (frame != c->seen) {
        c->still++;
    }
    c->seen = frame;
    return 1;
}

static inline int stereo_line_seed(StereoLineLock *c, unsigned long long frame, const StereoBox *boxes, int n) {
    return stereo_line_seed_of(c, frame, boxes, n, 0);
}

/* A showing line's depth, % of the width. live: what the scene behind it asks now; ready: that is this shot's; cuts: the
   camera cuts so far; dt: the last frame's seconds. Nearer is less */
static inline float stereo_line_percent(StereoLineLock *c, unsigned long long frame, float live, int ready, unsigned long long cuts, float dt) {
    if (!ready) return c->held ? c->pct : live;
    if (c->held && c->cuts != cuts) c->held = 0;
    if (!c->held) {
        c->held = 1, c->pct = live, c->cuts = cuts, c->near_for = c->asks = 0, c->stepped = frame;
        c->goal = live, c->speed = 0.0f;
        return c->pct;
    }
    if (frame == c->stepped) return c->pct;
    c->stepped = frame;
    dt = dt > 0.004f ? (dt < 0.05f ? dt : 0.05f) : 0.004f;
    /* (where the scene is heading: its asks of a moment ago and now, a third of them each) */
    const int at = c->asks++ % STEREO_LINE_PAST, third = STEREO_LINE_PAST / 3;
    c->ask[at] = live, c->secs[at] = dt;
    float lead = 0.0f;
    if (c->asks >= STEREO_LINE_PAST) {
        float part[3] = {0.0f, 0.0f, 0.0f}, secs = 0.0f;
        for (int i = 0; i < STEREO_LINE_PAST; i++) {   /* (i: 0 the oldest) */
            const int k = (c->asks + i) % STEREO_LINE_PAST;
            part[i / third] += c->ask[k] / (float)third;
            secs += c->secs[k];
        }
        /* (nearer in both halves: what sways there and back is heading nowhere) */
        const float first = part[1] - part[0], then = part[2] - part[1], steady = first > then ? first : then;
        lead = steady / (secs / 3.0f) * STEREO_LINE_AHEAD;
        lead = lead < 0.0f ? (lead > -STEREO_LINE_LEAD ? lead : -STEREO_LINE_LEAD) : 0.0f;
    }
    c->near_for = live < c->goal - STEREO_LINE_NEAR ? c->near_for + 1 : 0;
    if (c->near_for >= STEREO_LINE_WAIT) c->goal = live + lead;
    if (c->pct > c->goal) {
        const float w = STEREO_LINE_SPRING;
        c->speed += (w * w * (c->goal - c->pct) - 2.0f * w * c->speed) * dt;
        if (c->speed < -STEREO_LINE_GLIDE) c->speed = -STEREO_LINE_GLIDE;
        if (c->speed > 0.0f) c->speed = 0.0f;
        c->pct += c->speed * dt;
        if (c->pct <= c->goal + 0.0005f) c->pct = c->goal, c->speed = 0.0f;
    }
    return c->pct;
}

/* The scene behind a line: samples of its own across the bottom of the left eye's picture (STEREO_TEXT_COLS x STEREO_TEXT_ROWS,
   read every frame, so a line has them as it appears), the last STEREO_TEXT_KEPT readings. Until 2026-12-20 it was the depth
   grid's rows 12 to 14 and their 20 % nearest: the leaves and the moss the Deku Tree's lines stand on came out by 5 to 8 % of
   the width, and the text stayed behind them (the user's report). Rows 8 to 11 (2026-12-21) reach up the dialogue boxes, their
   name tabs and choices: [0.64..0.75], where no subtitle reaches, so a line's samples are the same */
#define STEREO_TEXT_COLS 32
#define STEREO_TEXT_ROWS 12
#define STEREO_TEXT_LOW_ROWS 8
#define STEREO_TEXT_KEPT 12
#define STEREO_TEXT_SHARE 0.04f   /* (what may stand in front of the text: this share of the samples under it, or one) */
#define STEREO_TEXT_GAP 0.5f      /* (% of the width in front of what it clears: the drift starts inside it) */
#define STEREO_TEXT_STEP 0.25f
#define STEREO_TEXT_FINE 5         /* (the last step in as many: a coarse reading looks like a scene on the move) */
#define STEREO_TEXT_EDGE 0.03f    /* (round the text's box: what sways beside it counts before it is on it; half of it above and below) */
static inline float stereo_text_u(int i) { return 0.12f + 0.84f * ((float)i + 0.5f) / (float)STEREO_TEXT_COLS; }
static inline float stereo_text_v(int j) {
    return j < STEREO_TEXT_LOW_ROWS ? 0.75f + 0.20f * ((float)j + 0.5f) / (float)STEREO_TEXT_LOW_ROWS
                                    : 0.64f + 0.11f * ((float)(j - STEREO_TEXT_LOW_ROWS) + 0.5f) / (float)(STEREO_TEXT_ROWS - STEREO_TEXT_LOW_ROWS);
}
typedef struct StereoTextDepth {
    int n, at;
    float su;   /* (the share of the picture's width the 16:9 frame takes, stereo_shape.h; 0: all of it) */
    float d[STEREO_TEXT_KEPT][STEREO_TEXT_ROWS * STEREO_TEXT_COLS];   /* (metres; 0: the sky) */
} StereoTextDepth;

static inline void stereo_text_note(StereoTextDepth *t, const float *rows) {
    for (int i = 0; i < STEREO_TEXT_ROWS * STEREO_TEXT_COLS; i++) t->d[t->at][i] = rows[i];
    t->at = (t->at + 1) % STEREO_TEXT_KEPT;
    if (t->n < STEREO_TEXT_KEPT) t->n++;
}

static inline float stereo_nth(float *v, int n, int k) {   /* (the k-th smallest: v is put in order up to it) */
    for (int i = 0; i <= k; i++)
        for (int j = i + 1; j < n; j++)
            if (v[j] < v[i]) {
                const float x = v[i];
                v[i] = v[j], v[j] = x;
            }
    return v[k];
}

/* How many of the n samples (at: across the left eye's picture; out: how far out, %) cover the text between u0 and u1, the text
   at p: half of p in each eye, to the right in the left one and to the left in the right one, so that it stays centred */
static inline int stereo_text_cover(const float *at, const float *out, int n, float u0, float u1, float edge, float p) {
    int cover = 0;
    for (int i = 0; i < n; i++) {
        if (out[i] >= p + STEREO_TEXT_GAP) continue;
        const float half = 0.005f * p, left = at[i] + half, right = at[i] + 0.01f * out[i] - half;   /* (beside the text at its place) */
        cover += (left >= u0 - edge && left <= u1 + edge) || (right >= u0 - edge && right <= u1 + edge);
    }
    return cover;
}

/* The depth, % of the width, at which nothing to speak of covers the text in box b: the one nearest hud, floor at the nearest.
   crop: what the window leaves out of the picture (its left, half of it above and below); k: the separation as the window
   shows it; conv: the screen plane, metres. Something near stands further left in the right eye, by more than the text does:
   it may cover the text there and stand beside it in the left eye, and no longer once the text has come out too. For each
   reading, then the middle one of them: a fairy or a leaf flying by does not move the text. most: how many samples may cover
   it, -1: STEREO_TEXT_SHARE of those under it, or one (a line's). b and the samples are placed in the 16:9 frame; crop, k and what
   comes back are of the picture's width, so on a wider picture they are met there (StereoTextDepth su) */
static inline float stereo_text_clear_most(const StereoTextDepth *t, StereoBox b, float crop, float k, float conv, float hud, float floor,
                                           int most_of) {
    if (!t->n || !(k > 0.0f) || !(conv > 0.0f) || !(floor < hud)) return hud;
    const float su = t->su > 0.0f ? t->su : 1.0f, edge = STEREO_TEXT_EDGE * su;
    b.u0 = stereo_shape_out(su, b.u0), b.u1 = stereo_shape_out(su, b.u1);
    float one[STEREO_TEXT_KEPT];
    for (int r = 0; r < t->n; r++) {
        float at[STEREO_TEXT_ROWS * STEREO_TEXT_COLS], out[STEREO_TEXT_ROWS * STEREO_TEXT_COLS];   /* (those in front of hud) */
        int n = 0, all = 0;
        for (int j = 0; j < STEREO_TEXT_ROWS; j++) {
            const float v = (stereo_text_v(j) - 0.5f * crop) / (1.0f - crop);
            if (v < b.v0 - 0.5f * STEREO_TEXT_EDGE || v > b.v1 + 0.5f * STEREO_TEXT_EDGE) continue;
            for (int i = 0; i < STEREO_TEXT_COLS; i++) {
                const float u = (stereo_shape_out(su, stereo_text_u(i)) - crop) / (1.0f - crop), z = t->d[r][j * STEREO_TEXT_COLS + i];
                all += u >= b.u0 && u <= b.u1;
                if (!(z > 0.0f)) continue;
                const float o = 100.0f * k * (1.0f - conv / z);
                if (o < hud + STEREO_TEXT_GAP) at[n] = u, out[n++] = o;
            }
        }
        const int most = most_of >= 0 ? most_of : (int)(STEREO_TEXT_SHARE * (float)all) > 1 ? (int)(STEREO_TEXT_SHARE * (float)all) : 1;
        float p = hud;
        int clear = 0;
        for (;; p -= STEREO_TEXT_STEP) {
            if (p < floor) p = floor;
            clear = stereo_text_cover(at, out, n, b.u0, b.u1, edge, p) <= most;
            if (clear || p <= floor) break;
        }
        for (int i = STEREO_TEXT_FINE - 1; clear && i > 0; i--) {   /* (and back as far as it stays clear, within that step) */
            const float q = p + STEREO_TEXT_STEP * (float)i / (float)STEREO_TEXT_FINE;
            if (q < hud && stereo_text_cover(at, out, n, b.u0, b.u1, edge, q) <= most) {
                p = q;
                break;
            }
        }
        one[r] = p;
    }
    return stereo_nth(one, t->n, t->n / 2);
}

/* A subtitle's: what may cover it scales with it, STEREO_TEXT_SHARE of the samples under it, or one */
static inline float stereo_text_clear(const StereoTextDepth *t, StereoBox b, float crop, float k, float conv, float hud, float floor) {
    return stereo_text_clear_most(t, b, crop, k, conv, hud, floor, -1);
}

/* A dialogue box's (its panel, name tab and choices): the subtitle's rule, but one stray sample at most whatever its size. A box
   is three or four lines' area, and the share let a fern on its edge stand in front of it (the user's capture, the Deku Tree,
   2026-12-21: the box at the HUD's depth, the ferns under its bottom edge 0.6 to 2 % of the width nearer) */
#define STEREO_PANEL_STRAY 1
static inline float stereo_panel_clear(const StereoTextDepth *t, StereoBox b, float crop, float k, float conv, float hud, float floor) {
    return stereo_text_clear_most(t, b, crop, k, conv, hud, floor, STEREO_PANEL_STRAY);
}

/* How near a subtitle may come, % of the width: reach, or the Dialogue box float row's limit below its most (4.5) */
static inline float stereo_line_floor(float hud, float row, float reach) {
    const float far_stop = reach >= 0.0f ? -reach : -4.5f;
    return row >= 0.0f && row < 4.5f && hud - row > far_stop ? hud - row : far_stop;
}

/* The bottom band's other panes (the prompts): the float's step toward its target, %. Nearer quickly, back slowly, and not at
   all for less than STEREO_FLOAT_DEAD */
#define STEREO_FLOAT_DEAD 0.4f
static inline float stereo_float_step(float pct, float target, int *moving) {
    const float diff = target - pct, off = fabsf(diff);
    if (off > STEREO_FLOAT_DEAD) *moving = 1;
    else if (off < 0.05f) *moving = 0;
    return *moving ? pct + (diff < 0.0f ? 0.35f : 0.06f) * diff : pct;
}

/* (stereo) Dynamic aiming reticle + attached ammo counter (Slingshot, Bow, Hookshot): a small pane centred on
   (0.5, 0.5) (e.g. Slingshot centre dot [0.494..0.506, 0.489..0.511]) or split prongs straddling (0.5, 0.5), plus
   the compact connected cluster of prongs and adjacent ammo digits around it (Slingshot union [0.473..0.544,
   0.450..0.535], run neon-slingshot-probe-1). All panes in the cluster take the world depth sampled right under the
   crosshair, a hair in front so the reticle never clips into the target surface. */
#define STEREO_RETICLE_CENTRE_U 0.008f
#define STEREO_RETICLE_CENTRE_V 0.010f
#define STEREO_RETICLE_PANE_W 0.14f
#define STEREO_RETICLE_PANE_H 0.20f
#define STEREO_RETICLE_TOUCH 0.025f
#define STEREO_RETICLE_MAX_W 0.22f
#define STEREO_RETICLE_MAX_H 0.26f
#define STEREO_RETICLE_ZONE_U0 0.38f
#define STEREO_RETICLE_ZONE_U1 0.62f
#define STEREO_RETICLE_ZONE_V0 0.34f
#define STEREO_RETICLE_ZONE_V1 0.66f
#define STEREO_RETICLE_FRONT 0.12f
#define STEREO_RETICLE_PCT_MIN (-12.0f)
#define STEREO_RETICLE_PCT_MAX 12.0f

/* The Boomerang's crosshair: four thin arms on the axes round an empty middle, each mirrored by the one across, 0.08 of the
   width and 0.14 of the height from it (run jabu-boom-2: [0.409..0.434, 0.489..0.511] and the like; they open and close by
   0.01). Too far out for the prongs above, and too far apart to touch: told by the four together, and they alone are of it
   (masterotaku, 2026-12-22: it stayed at the screen) */
#define STEREO_CROSS_LONG_U 0.040f
#define STEREO_CROSS_LONG_V 0.070f
#define STEREO_CROSS_NEAR_U 0.015f
#define STEREO_CROSS_NEAR_V 0.025f
#define STEREO_CROSS_FAR_U 0.140f
#define STEREO_CROSS_FAR_V 0.240f
#define STEREO_CROSS_MIRROR 0.004f
#define STEREO_CROSS_STEP 0.010f   /* (how far an arm may be from where the cluster has it) */

typedef struct StereoReticleCluster {
    int active;
    StereoBox box;
    int cross;          /* (the four arms found) */
    StereoBox arm[4];   /* (left, right, top, bottom) */
} StereoReticleCluster;

static inline int stereo_reticle_small(StereoBox b) {
    const float bw = b.u1 - b.u0, bh = b.v1 - b.v0;
    return bw > 0.002f && bw <= STEREO_RETICLE_PANE_W && bh > 0.002f && bh <= STEREO_RETICLE_PANE_H &&
           b.u0 >= STEREO_RETICLE_ZONE_U0 && b.u1 <= STEREO_RETICLE_ZONE_U1 &&
           b.v0 >= STEREO_RETICLE_ZONE_V0 && b.v1 <= STEREO_RETICLE_ZONE_V1;
}

/* A small pane centred directly on (0.5, 0.5): centre dot or circular reticle */
static inline int stereo_reticle_centre_pane(StereoBox b) {
    return stereo_reticle_small(b) &&
           fabsf(0.5f * (b.u0 + b.u1) - 0.5f) <= STEREO_RETICLE_CENTRE_U &&
           fabsf(0.5f * (b.v0 + b.v1) - 0.5f) <= STEREO_RETICLE_CENTRE_V;
}

/* Which arm of a cross a pane may be: 0 left, 1 right, 2 top, 3 bottom; -1 none */
static inline int stereo_cross_arm(StereoBox b) {
    const float du = 0.5f * (b.u0 + b.u1) - 0.5f, dv = 0.5f * (b.v0 + b.v1) - 0.5f;
    if (b.u1 - b.u0 <= 0.002f || b.u1 - b.u0 > STEREO_CROSS_LONG_U || b.v1 - b.v0 <= 0.002f || b.v1 - b.v0 > STEREO_CROSS_LONG_V) return -1;
    if (fabsf(dv) <= STEREO_CROSS_MIRROR && fabsf(du) >= STEREO_CROSS_NEAR_U && fabsf(du) <= STEREO_CROSS_FAR_U) return du < 0.0f ? 0 : 1;
    if (fabsf(du) <= STEREO_CROSS_MIRROR && fabsf(dv) >= STEREO_CROSS_NEAR_V && fabsf(dv) <= STEREO_CROSS_FAR_V) return dv < 0.0f ? 2 : 3;
    return -1;
}

static inline int stereo_cross_mirrored(StereoBox a, StereoBox b) {   /* (through the picture's middle) */
    return fabsf(a.u0 + b.u1 - 1.0f) <= STEREO_CROSS_MIRROR && fabsf(a.u1 + b.u0 - 1.0f) <= STEREO_CROSS_MIRROR &&
           fabsf(a.v0 + b.v1 - 1.0f) <= STEREO_CROSS_MIRROR && fabsf(a.v1 + b.v0 - 1.0f) <= STEREO_CROSS_MIRROR;
}

/* The four arms among a frame's panes (each may be drawn more than once), 0 when one is missing */
static inline int stereo_cross_find(const StereoBox *boxes, int n, StereoBox arm[4]) {
    for (int axis = 0; axis < 4; axis += 2) {
        int found = 0;
        for (int i = 0; i < n && !found; i++) {
            if (stereo_cross_arm(boxes[i]) != axis) continue;
            for (int j = 0; j < n && !found; j++)
                if (stereo_cross_arm(boxes[j]) == axis + 1 && stereo_cross_mirrored(boxes[i], boxes[j]))
                    arm[axis] = boxes[i], arm[axis + 1] = boxes[j], found = 1;
        }
        if (!found) return 0;
    }
    return 1;
}

/* Seed the reticle cluster from all left-eye UI panes of the frame (order-independent, so ammo counters drawn before
   the prongs and centre dot join the same depth). Handles both a centre-dot/ring reticle and a split-prong reticle
   with an empty centre. */
static inline StereoReticleCluster stereo_reticle_seed(const StereoBox *boxes, int n) {
    StereoReticleCluster r = {0, {0, 0, 0, 0}, 0, {{0, 0, 0, 0}, {0, 0, 0, 0}, {0, 0, 0, 0}, {0, 0, 0, 0}}};
    r.cross = stereo_cross_find(boxes, n, r.arm);
    for (int i = 0; i < n; i++) {
        if (stereo_reticle_centre_pane(boxes[i])) {
            r.box = r.active ? stereo_box_union(r.box, boxes[i]) : boxes[i];
            r.active = 1;
        }
    }
    if (!r.active) {
        /* Split-prong fallback: small panes tightly straddling (0.5, 0.5) on opposite sides */
        int left = 0, right = 0, top = 0, bot = 0;
        StereoBox u = {1.0f, 1.0f, 0.0f, 0.0f};
        for (int i = 0; i < n; i++) {
            const StereoBox b = boxes[i];
            if (!stereo_reticle_small(b)) continue;
            if (b.u0 < 0.43f || b.u1 > 0.57f || b.v0 < 0.40f || b.v1 > 0.60f) continue;
            const float uc = 0.5f * (b.u0 + b.u1), vc = 0.5f * (b.v0 + b.v1);
            if (uc < 0.498f && b.u1 <= 0.506f) left = 1;
            if (uc > 0.502f && b.u0 >= 0.494f) right = 1;
            if (vc < 0.498f && b.v1 <= 0.506f) top = 1;
            if (vc > 0.502f && b.v0 >= 0.494f) bot = 1;
            u = stereo_box_union(u, b);
        }
        if (((left && right) || (top && bot)) &&
            u.u1 > u.u0 && fabsf(0.5f * (u.u0 + u.u1) - 0.5f) <= 0.025f &&
            fabsf(0.5f * (u.v0 + u.v1) - 0.5f) <= 0.025f) {
            r.active = 1;
            r.box = u;
        }
    }
    if (!r.active) return r.active = r.cross, r;   /* (a cross alone: no cluster to grow, its box empty) */
    for (int pass = 0; pass < 6; pass++) {
        int grew = 0;
        for (int i = 0; i < n; i++) {
            const StereoBox b = boxes[i];
            if (!stereo_reticle_small(b)) continue;
            if (!stereo_box_touch(b, r.box, STEREO_RETICLE_TOUCH)) continue;
            const StereoBox u = stereo_box_union(r.box, b);
            if (u.u1 - u.u0 > STEREO_RETICLE_MAX_W || u.v1 - u.v0 > STEREO_RETICLE_MAX_H) continue;
            if (u.u0 < r.box.u0 - 1e-4f || u.v0 < r.box.v0 - 1e-4f ||
                u.u1 > r.box.u1 + 1e-4f || u.v1 > r.box.v1 + 1e-4f) {
                r.box = u;
                grew = 1;
            }
        }
        if (!grew) break;
    }
    return r;
}

static inline int stereo_reticle_member(const StereoReticleCluster *r, StereoBox b) {
    if (!r || !r->active) return 0;
    const int arm = r->cross ? stereo_cross_arm(b) : -1;   /* (not where it was to the hair: the arms move, and the frame before's are asked too) */
    if (arm >= 0 && stereo_box_touch(b, r->arm[arm], STEREO_CROSS_STEP)) return 1;
    if (!(r->box.u1 > r->box.u0) || !stereo_reticle_small(b)) return 0;
    return stereo_box_inside(b, r->box, 1e-4f) || stereo_box_touch(b, r->box, STEREO_RETICLE_TOUCH);
}

/* The right eye's shift (% of the packed picture's width) for an aiming reticle over world depth z (metres; 0 = sky /
   infinity): the packed separation, stereo_packed_k. */
static inline float stereo_reticle_percent(float k, float conv, float z, int view_mode) {
    if (!(k > 0.0f) || !(conv > 0.0f)) return 0.0f;
    const float ke = stereo_packed_k(k, view_mode);
    const float raw = z > 0.0f ? 100.0f * ke * (1.0f - conv / z) : 100.0f * ke;
    const float pct = raw - STEREO_RETICLE_FRONT;
    return pct < STEREO_RETICLE_PCT_MIN ? STEREO_RETICLE_PCT_MIN
                                        : (pct > STEREO_RETICLE_PCT_MAX ? STEREO_RETICLE_PCT_MAX : pct);
}

/* The depth under the crosshair, held: the farthest of the last STEREO_AIM_HELD readings (one a frame; 0, the sky, the
   farthest of all). An arrow just fired passes under it close to the camera, for one reading (4.64 m against 25 m, then
   15.50 m in a later one: run feas-bowtrace-k10, 2026-12-17), and the crosshair jumped 141 px of 1920 towards the viewer
   and back in the right eye at 10 %. A target that stays near is taken after STEREO_AIM_HELD readings, about 0.07 s at 60
   a second; one further away at once. A cut forgets them: the new shot's first reading stands alone */
#define STEREO_AIM_HELD 4
typedef struct StereoAimHold {
    float z[STEREO_AIM_HELD];
    int n, at;
} StereoAimHold;

static inline void stereo_aim_forget(StereoAimHold *h) { h->n = h->at = 0; }

static inline float stereo_aim_hold(StereoAimHold *h, float z) {
    h->z[h->at] = z;
    h->at = (h->at + 1) % STEREO_AIM_HELD;
    if (h->n < STEREO_AIM_HELD) h->n++;
    float far_z = 0.0f;
    for (int i = 0; i < h->n; i++) {
        if (!(h->z[i] > 0.0f)) return 0.0f;
        if (h->z[i] > far_z) far_z = h->z[i];
    }
    return far_z;
}

#endif
