# SPDX-License-Identifier: GPL-3.0-or-later
"""The speech bubbles' depth in stereo (gpu/vk/stereo_bubbles.h, vk_stereo_eyes.cpp stereo_eyes_hud_xform, game-core
stereo_anchors, MkwVkHost.stereo_ui_anchors).

The fault (longshot4-stereo-port.md, run bubble1): each pane of a bubble (its frame, inner, tail, text) took the nearest
depth below its own box, every frame. Saria's "Hello, Link!", about 18 m away: three panes sampled the foliage in front
at 3.85 m (-1.34 %), the smallest flipped to 17.98 m (+2.74 %) and back, ~78 px at 1920; her name card's two pane pairs
sat 7 px apart and jumped together to a near sample. The game pins each world-anchored element to a point it projects
(f_8022b900 through f_80235ec0, the site ui.anchorProjected): for that bubble one point, at 17.65-17.71 m, the tip of its
tail, at its frame's lower left (run bubble2).

Until 2026-12-10 that point was read as 1920 x 1080 from the top; it is from the centre of a 3840 x 2160 canvas, y up. Her
bubble, its bottom at 0.31 of the height, was found all the same; a shop girl's "Time to shop!", its bottom at 0.56, and
any other outside 0.28-0.37, stayed at the HUD's depth. Then bubbles were still looked for off the picture's edges only: the
girl on the shop's roof, hers at 0.03-0.08 of the height (the user's capture, 2026-12-10), jumped 48 px to the HUD's depth.

Here, compiled, the points through the game side's own conversion: the bubble's four panes, as traced, are in the frame
that anchor is the tail tip of, the bob included, as are the shop's, and a bubble's anywhere on the picture; every pane
gets one shift, the world's own at the anchor's depth, a hair in front; only a bubble's, the run of draws from its frame: a
name card, a prompt beside or touching a bubble, one half over it, a bar it stands in, the hearts or a map's mark it covers
take none (the HUD's depth), while it is open and as it closes; two
bubbles apart each take their own; an anchor above a bubble or far beside it is not taken; k 0 (a cut's flat
frames) gives 0; a near speaker's bubble is not held behind the old +-4.5 % clamp. And the source: the right eye's
panes take bubble_depth (the frame's left-eye boxes, the anchors once a frame, a held depth for a closing
bubble, forgotten at a cut) before any rule of the HUD's, the left eye notes every pane, the depth grid sampling is gone, the anchors come
through the host. No game or GPU is needed.

python -I -B tests/test_stereo_bubbles.py [--cxx g++]
"""
import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "gpu" / "vk" / "stereo_bubbles.h"
EYES = ROOT / "gpu" / "vk" / "vk_stereo_eyes.cpp"
API = ROOT / "gpu" / "vk" / "vk_api.h"
BACKEND = ROOT / "host" / "rx_backend.c"
ANCHORS = ROOT / "game" / "crates" / "game-core" / "src" / "stereo_anchors.rs"
SITES = ROOT / "game" / "sites" / "sites.toml"


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def check_source():
    eyes = EYES.read_text(encoding="utf-8")
    if "sample_npc_depth" in eyes or "full_depth_grid" in eyes:
        raise SystemExit("the old depth-grid sampling for bubbles is still there")
    xform = section(eyes, "StereoHudXform stereo_eyes_hud_xform(", "float stereo_eyes_convergence()")
    for need in ("const float z = ui_uv && !hud_late ? bubble_depth(ui_uv, &group) : 0.0f;",
                 "const StereoBox* const hud_pane = ui_uv && !hud_late && !(z > 0.0f) ? &pane_box : nullptr;",
                 "const bool card_on = stereo_card_note(&card, cur_frame, hud_pane) != 0;",
                 "            eff_hud = 0.0f;\n            bubble_kind = 'P';\n        } else if (z > 0.0f) {",
                 "} else if (z > 0.0f) {\n            eff_hud = stereo_bubble_percent(stereo_packed_k(eye_k(), !camera_in_projection()), conv_frame, z);",
                 "} else if (card_on && !(ui_uv && 0.5f * (ui_uv[1] + ui_uv[3]) < 0.72f && hud_pane_compact(ui_uv))) {",
                 "xf.ox = (float)shift;\n        if (ui_uv && !hud_late && !rooms) bubble_note_left(ui_uv);",
                 "const bool panel_on = stereo_panel_note(&panel, cur_frame, hud_pane) != 0;",
                 "if (!hud_late && (panel_seed_frame != cur_frame || panel_seed_n != n)) {",
                 "stereo_panel_seed(&panel, cur_frame, bubbles.boxes, n);",
                 "} else if (panel_on && (!ui_uv || stereo_panel_member(&panel, pane_box))) {",
                 "} else if (line_on && ui_uv && stereo_line_pane(pane_box) && !stereo_prompt_member(&prompts, pane_box)) {",
                 "stereo_prompt_seed(&prompts, cur_frame, bubbles.boxes, n);\n            line_on = text_hold_on() && stereo_line_seed_of(&line, cur_frame, bubbles.boxes, n, &prompts) != 0;",
                 "const bool of_line = !of_card && line_on && stereo_line_pane(box) && !stereo_prompt_member(&prompts, box);",
                 # (a title card's every pane moved by half in the left eye, by the right eye's own rule and depth: its frame whole)
                 "const bool of_card = !bubble && stereo_card_note(&card, cur_frame, &box) &&\n                                 !(0.5f * (box.v0 + box.v1) < 0.72f && hud_pane_compact(ui_uv));",
                 "const bool of_panel = !of_card && !of_line && !stereo_guide_pane(box) && shown() && (on_it || on(panel.cluster));",
                 # (the talk's button guide, bottom right: the HUD's depth, before the panel's branch, in the left eye no half either)
                 "} else if (panel_on && ui_uv && stereo_guide_pane(pane_box)) {\n            bubble_kind = 'G';",
                 "if ((of_card || of_line || of_panel) && halves.n < 64) {",
                 "-stereo_hud_pixels(of_card ? card_percent(hud_percent()) : of_line ?",
                 "            eff_hud = card_percent(eff_hud);\n            bubble_kind = 'C';",
                 "return std::max(stereo_line_percent(&line, cur_frame, std::min(hud, line_live), text_ready, text_cuts, last_frame_s), std::min(line_float_floor(), hud));",
                 "line_live = text_live_pct(line.box);", "            eff_hud = line_percent(eff_hud);\n",
                 "panel_live = text_panel_pct(panel.cluster.u1 > panel.cluster.u0 ? panel.cluster : panel.panel);",
                 "panel.pct = std::max(stereo_line_percent(&panel_line, cur_frame, std::min(hud, panel_live), text_ready, text_cuts, last_frame_s),\n                             std::min(panel_float_floor(), hud));",
                 "if (panel_on) dialogue_seen_frame = cur_frame;",
                 "if (line.held && !panel.held) panel.pct = line.pct, panel_line = line;",
                 "const float pct = panel.pct;", "            eff_hud = panel_percent(eff_hud);\n"):
        if need not in xform:
            raise SystemExit("stereo_eyes_hud_xform lacks: " + need)
    if xform.index("} else if (line_on && ui_uv") > xform.index("} else if (panel_on && (!ui_uv"):
        raise SystemExit("stereo_eyes_hud_xform: a subtitle of two lines is the panel's before it is a line's")
    if xform.index("stereo_guide_pane(pane_box)) {") > xform.index("} else if (panel_on && (!ui_uv"):
        raise SystemExit("stereo_eyes_hud_xform: the talk's button guide must be told before the panel's branch takes the band")
    # (the minimap's corner at the HUD's depth, not the band's float; after the panel's branch, so a showing dialogue
    # panel's hints in that corner keep the panel's depth)
    minimap = "if (vc >= 0.72f && stereo_minimap_pane(pane_box)) {"
    if minimap not in xform or xform.index(minimap) < xform.index("} else if (panel_on && (!ui_uv"):
        raise SystemExit("stereo_eyes_hud_xform: the minimap's corner not kept out of the band's float after the panel's branch")
    depth = section(eyes, "static float bubble_depth(const float* ui_uv, StereoBox* group_out) {", "StereoHudXform stereo_eyes_hud_xform(")
    for need in ("const int n = bubbles.frame == cur_frame ? bubbles.n : 0;",
                 "if (bubbles.anchors_frame != cur_frame) {", "host->stereo_ui_anchors(&bubbles.anchors[0][0], 16)",
                 "stereo_bubble_anchor(bubbles.boxes, n, pane, bubbles.anchors, bubbles.anchors_n, &g)",
                 "cur_frame - h.frame <= kBubbleHoldFrames && stereo_bubble_closing(bubbles.boxes, n, pane, h.box) &&",
                 "!stereo_bubble_open(bubbles.boxes, n, bubbles.anchors, bubbles.anchors_n, h.box))"):
        if need not in depth:
            raise SystemExit("bubble_depth lacks: " + need)
    if "for (BubbleFrame::Held& h : bubbles.held) h.frame = 0;" not in section(eyes, "conv_cut_frame = cur_frame;", "if (conv_auto())"):
        raise SystemExit("a camera cut does not forget the held bubble depths")
    api = API.read_text(encoding="utf-8")
    # (Longshot 4.2: MKWVK_API_VERSION is the header's hash, given by the builder, never ordered: a new member is a new
    # version by itself)
    if "int (*stereo_ui_anchors)(float *out, int max);" not in api:
        raise SystemExit("vk_api.h: no stereo_ui_anchors")
    if ".stereo_ui_anchors = game_stereo_ui_anchors," not in BACKEND.read_text(encoding="utf-8"):
        raise SystemExit("rx_backend.c does not hand the renderer the anchors")
    anchors = ANCHORS.read_text(encoding="utf-8")
    for need in ('SiteId::by_name("ui.anchorProjected")', "mem::read_bytes(sp + 112, 0, &mut scr)",
                 "mem::read_bytes(fp.wrapping_sub(68), 0, &mut dep)", "(0.5 + x / CANVAS_W, 0.5 - y / CANVAS_H)",
                 "const CANVAS_W: f32 = 3840.0;", "const CANVAS_H: f32 = 2160.0;"):
        if need not in anchors:
            raise SystemExit("stereo_anchors.rs lacks: " + need)
    site = section(SITES.read_text(encoding="utf-8"), 'name = "ui.anchorProjected"', "[[site]]")
    if 'builds.e0f3ccfa = { fn = "f_8022b900", offset = 0x270 }' not in site:
        raise SystemExit("the site ui.anchorProjected is not after the projection in f_8022b900")


FIXTURE = r'''
#include <cmath>
#include <cstdio>
#include "stereo_bubbles.h"

static int fails = 0;
#define CHECK(c, ...) do { if (!(c)) { fails++; std::printf("FAIL %s:%d: ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

// (game-core stereo_anchors.rs layout_to_uv, its text checked by check_source)
static float U(float x) { return 0.5f + x / 3840.0f; }
static float V(float y) { return 0.5f - y / 2160.0f; }

int main() {
    // (run bubble2, frame 4204: "Hello, Link!"'s four panes; run bubble1: its name card's two pairs. The anchor as the game
    // gives it, x and y on its canvas, through the game side's conversion)
    const StereoBox panes[4] = {{0.515f, 0.241f, 0.625f, 0.315f}, {0.515f, 0.241f, 0.625f, 0.315f}, {0.528f, 0.252f, 0.612f, 0.304f},
                                {0.535f, 0.265f, 0.605f, 0.290f}};
    const StereoBox card[4] = {{0.184f, 0.397f, 0.337f, 0.554f}, {0.189f, 0.407f, 0.332f, 0.545f}, {0.119f, 0.517f, 0.401f, 0.594f},
                               {0.125f, 0.526f, 0.396f, 0.585f}};
    StereoBox frame[8], found;
    for (int i = 0; i < 4; i++) frame[i] = panes[i], frame[4 + i] = card[i];
    const float k = 0.04f, conv = 5.0f;
    const float want = 100.0f * k * (1.0f - conv / 17.65f) - STEREO_BUBBLE_FRONT;
    CHECK(want > 2.6f && want < 2.8f, "Saria's bubble at %f %%: not behind the screen with her", want);
    // (the point's own range while it showed, x 54.4-68.4 and y 397.2-398.8, the frame bobbing up to 0.011 below it)
    const float at[3][2] = {{60.5f, 398.2f}, {54.4f, 397.2f}, {68.4f, 398.8f}};
    for (int p = 0; p < 3; p++)
        for (int bob = 0; bob < 2; bob++) {
            const float anchors[1][3] = {{U(at[p][0]), V(at[p][1]) - 0.011f * (float)bob, 17.65f}};
            for (int i = 0; i < 4; i++) {
                const int a = stereo_bubble_anchor(frame, 8, panes[i], anchors, 1, &found);
                CHECK(a == 0, "pane %d not pinned to Saria's anchor %d", i, p);
                CHECK(found.u0 == panes[0].u0 && found.v1 == panes[0].v1, "pane %d's frame is not the bubble's", i);
                CHECK(stereo_bubble_anchor(frame, 8, card[i], anchors, 1, &found) == -1, "the name card pane %d took the bubble's anchor", i);
            }
        }
    const float saria[1][3] = {{U(60.5f), V(398.2f), 17.65f}};
    CHECK(fabsf(stereo_bubble_percent(k, conv, saria[0][2]) - want) < 1e-5f, "her bubble's depth not the world's own there");
    // (the shop's "Time to shop!", the user's capture of 2026-12-10: its tail's tip at the frame's lower left, the point
    // below the picture's middle, so y negative)
    const StereoBox shop[3] = {{0.362f, 0.503f, 0.530f, 0.558f}, {0.370f, 0.506f, 0.522f, 0.548f}, {0.378f, 0.516f, 0.502f, 0.546f}};
    const float girl[1][3] = {{U(-512.0f), V(-123.0f), 12.0f}};
    for (int i = 0; i < 3; i++) CHECK(stereo_bubble_anchor(shop, 3, shop[i], girl, 1, &found) == 0, "the shop's bubble, pane %d, pinned to nothing", i);
    // (a bubble anywhere on the picture, half out of it too, its tail at either end: no edge at which its depth jumps)
    for (float u = -0.06f; u < 0.95f; u += 0.05f)
        for (float v = 0.03f; v < 1.04f; v += 0.03f) {
            const StereoBox b[2] = {{u, v - 0.07f, u + 0.12f, v}, {u + 0.02f, v - 0.05f, u + 0.10f, v - 0.02f}};
            const float l[1][3] = {{U((u - 0.5f) * 3840.0f), V((0.5f - v) * 2160.0f), 9.0f}},
                        r[1][3] = {{U((u + 0.12f - 0.5f) * 3840.0f), V((0.5f - v) * 2160.0f), 9.0f}};
            for (int i = 0; i < 2; i++)
                CHECK(stereo_bubble_anchor(b, 2, b[i], l, 1, &found) == 0 && stereo_bubble_anchor(b, 2, b[i], r, 1, &found) == 0,
                      "a bubble with its bottom left at %f, %f pinned to nothing", u, v);
        }
    // (only a bubble's panes: the HUD's keep their own depth. A prompt touching the bubble's side or its tail, one half over
    // it, a wide bar behind it, all listed with it; and the bubble still whole)
    const StereoBox hud[4] = {{0.627f, 0.26f, 0.70f, 0.30f}, {0.50f, 0.317f, 0.56f, 0.40f}, {0.60f, 0.27f, 0.68f, 0.30f},
                              {0.40f, 0.20f, 0.80f, 0.40f}};
    StereoBox all[8];
    for (int i = 0; i < 4; i++) all[i] = hud[i], all[4 + i] = panes[i];
    for (int i = 0; i < 4; i++) {
        CHECK(stereo_bubble_anchor(all, 8, hud[i], saria, 1, &found) == -1, "HUD pane %d by a bubble taken as its own", i);
        CHECK(stereo_bubble_anchor(all, 8, panes[i], saria, 1, &found) == 0, "the bubble's pane %d lost by a HUD pane", i);
    }
    CHECK(stereo_bubble_anchor(hud, 4, hud[0], nullptr, 0, &found) == -1, "no bubble, a HUD pane taken");
    // (the roof girl's "There you are!" in the picture's top, its boxes from the capture; then a bubble over the hearts, over
    // the minimap's marks, in the bottom band: its own panes alone, the HUD's drawn after it not, the hearts with none
    // of the bubble's panes there not)
    const StereoBox heart = {0.055f, 0.038f, 0.093f, 0.105f}, heart2 = {0.076f, 0.038f, 0.113f, 0.105f},
                    mark = {0.87f, 0.91f, 0.90f, 0.97f}, hint = {0.47f, 0.90f, 0.50f, 0.94f};
    const struct { StereoBox f; StereoBox under; } edge[4] = {{{0.494f, 0.022f, 0.625f, 0.082f}, heart}, {{0.03f, 0.02f, 0.16f, 0.12f}, heart},
                                                              {{0.80f, 0.88f, 0.95f, 0.98f}, mark}, {{0.40f, 0.87f, 0.55f, 0.95f}, hint}};
    for (int e = 0; e < 4; e++) {
        const StereoBox f = edge[e].f, in = {f.u0 + 0.012f, f.v0 + 0.011f, f.u1 - 0.012f, f.v1 - 0.011f},
                        tx = {f.u0 + 0.02f, f.v0 + 0.02f, f.u1 - 0.02f, f.v1 - 0.02f}, u = edge[e].under;
        const StereoBox list[9] = {f, f, in, tx, u, u, u, u, heart2};   /* (the HUD straight after the bubble) */
        const float tip[1][3] = {{f.u0, f.v1, 12.0f}};
        for (int i = 0; i < 4; i++) CHECK(stereo_bubble_anchor(list, 9, list[i], tip, 1, &found) == 0, "edge bubble %d's pane %d pinned to nothing", e, i);
        for (int i = 4; i < 9; i++) {
            CHECK(stereo_bubble_anchor(list, 9, list[i], tip, 1, &found) == -1, "a HUD pane under edge bubble %d taken as its own", e);
            CHECK(!stereo_bubble_closing(list, 9, list[i], f), "a HUD pane under closing edge bubble %d taken as its own", e);
        }
        CHECK(stereo_bubble_closing(list, 9, tx, f), "closing edge bubble %d's text lost its depth", e);
    }
    const StereoBox hearts[8] = {heart, heart, heart, heart, heart2, heart2, heart2, heart2};
    const float on_heart[1][3] = {{0.06f, 0.105f, 12.0f}};
    CHECK(stereo_bubble_anchor(hearts, 8, heart, on_heart, 1, &found) == -1, "a heart taken as a bubble's frame");
    // (as it closes, its anchor gone: its shrinking panes, the camera turning a little; not a larger pane, nor one off it. A
    // HUD pane over a bubble still open never gets here)
    CHECK(stereo_bubble_open(all, 8, saria, 1, panes[0]) && !stereo_bubble_open(all, 8, saria, 0, panes[0]), "open with its anchor, not without");
    CHECK(!stereo_bubble_open(all, 8, girl, 1, panes[0]), "another bubble's anchor kept this one open");
    StereoBox shrunk[8];
    for (int i = 0; i < 4; i++) {
        const StereoBox p = panes[i];   // (to 0.6 of its size, 0.02 to the right)
        shrunk[i] = {0.59f + 0.6f * (p.u0 - 0.57f), 0.278f + 0.6f * (p.v0 - 0.278f), 0.59f + 0.6f * (p.u1 - 0.57f), 0.278f + 0.6f * (p.v1 - 0.278f)};
        shrunk[4 + i] = hud[i];
    }
    for (int i = 0; i < 4; i++) {
        CHECK(stereo_bubble_closing(shrunk, 8, shrunk[i], panes[0]) && stereo_bubble_closing(all, 8, panes[i], panes[0]), "a closing bubble's pane %d lost its depth", i);
        CHECK(!stereo_bubble_closing(shrunk, 8, hud[i], panes[0]) && !stereo_bubble_closing(frame, 8, card[i], panes[0]), "HUD pane %d taken as a closing bubble's", i);
    }
    // (two bubbles apart, each its own anchor; the nearer one first in the list does not take the other)
    const StereoBox both[4] = {{0.20f, 0.30f, 0.30f, 0.36f}, {0.21f, 0.31f, 0.29f, 0.35f}, {0.70f, 0.30f, 0.80f, 0.36f}, {0.71f, 0.31f, 0.79f, 0.35f}};
    const float two[2][3] = {{0.70f, 0.36f, 3.0f}, {0.20f, 0.36f, 25.0f}};
    CHECK(stereo_bubble_anchor(both, 4, both[1], two, 2, &found) == 1 && stereo_bubble_anchor(both, 4, both[3], two, 2, &found) == 0,
          "two bubbles swapped their anchors");
    // (an anchor well above the bubble, or far beside it, is not its speaker)
    const float above[1][3] = {{0.56f, 0.15f, 10.0f}}, beside[1][3] = {{0.80f, 0.315f, 10.0f}}, behind[1][3] = {{0.516f, 0.315f, -1.0f}};
    CHECK(stereo_bubble_anchor(panes, 4, panes[0], above, 1, &found) == -1, "an anchor above the bubble was taken");
    CHECK(stereo_bubble_anchor(panes, 4, panes[0], beside, 1, &found) == -1, "an anchor far beside the bubble was taken");
    CHECK(stereo_bubble_anchor(panes, 4, panes[0], behind, 1, &found) == -1, "an anchor with no depth was taken");
    // (k 0, a cut's flat frames: as the world; a near speaker: in front, past the old -4.5 % clamp; the clamps)
    CHECK(stereo_bubble_percent(0.0f, conv, 17.65f) == 0.0f, "k 0 did not give 0");
    const float near = stereo_bubble_percent(k, conv, 1.5f);
    CHECK(near < -9.0f && near > -9.7f, "a speaker at 1.5 m: %f %%, not about -9.5", near);
    CHECK(stereo_bubble_percent(k, conv, 0.05f) == STEREO_BUBBLE_PCT_MIN, "not clamped in front");
    CHECK(stereo_bubble_percent(0.2f, conv, 1e6f) == STEREO_BUBBLE_PCT_MAX, "not clamped behind");
    CHECK(stereo_bubble_percent(k, conv, conv) == -STEREO_BUBBLE_FRONT, "at the screen plane, not a hair in front");
    // (a title card, run bubble1 frames 2489-2946: its frame's four quarters of 0.5 x 0.5, its name in the bottom band.
    // Its panes take the depth chosen as it appears, held while it shows, whatever the band's float does meanwhile;
    // after it, the next card chooses again; a bubble's name card (small) is no card's frame)
    const StereoBox quarter = {0.0f, 0.5f, 0.5f, 1.0f}, title = {0.17f, 0.80f, 0.30f, 0.87f};
    CHECK(stereo_card_pane(quarter) && !stereo_card_pane(title) && !stereo_card_pane(card[2]) && !stereo_card_pane(panes[0]),
          "a card's frame pane told apart from its name, a name card and a bubble");
    StereoCardLock lock = {0, 0, 0.0f, {}};
    CHECK(!stereo_card_note(&lock, 100, &title), "a name in the bottom band alone is no card");
    CHECK(stereo_card_note(&lock, 101, &quarter), "a frame pane shows a card");
    const float held = stereo_card_percent(&lock, -1.25f);
    for (unsigned long long f = 102; f < 160; f++) {
        CHECK(stereo_card_note(&lock, f, &quarter) && stereo_card_note(&lock, f, &title), "the card on at frame %llu", f);
        const float now = -1.25f - 0.05f * (float)(f % 7);   /* (the band's float jumping as leaves come near) */
        CHECK(stereo_card_percent(&lock, now) == held, "the card's depth moved at frame %llu", f);
    }
    CHECK(stereo_card_note(&lock, 161, &title), "held on a frame after its frame's last pane (a pane drawn before it)");
    CHECK(!stereo_card_note(&lock, 170, &title), "gone once its frame is no longer drawn");
    CHECK(stereo_card_note(&lock, 171, &quarter) && stereo_card_percent(&lock, -0.5f) == -0.5f, "the next card chooses again");
    // (on a wider picture the frame reaches the picture's sides: each quarter in three strips, 0.1 of the frame, the line between,
    // 0.04375 (game/mods/widescreen title.rs CUTS); the line is the card's pane, past the 16:9 frame's side. On a narrower one a quarter is
    // 0.5 of the 16:9 frame's height. The whole picture stays no card)
    const float wider[3] = {21.0f / 9, 32.0f / 9, 48.0f / 9};
    for (const float r : wider) {
        const float past = 0.5f * (r / (16.0f / 9) - 1);
        const StereoBox left = {0.1f - past, 0.5f, 0.45625f, 1.0f}, right = {0.54375f, 0.5f, 0.9f + past, 1.0f}, all = {-past, 0, 1 + past, 1};
        StereoCardLock wide = {0, 0, 0.0f, stereo_shape(r)}, old = {0, 0, 0.0f, stereo_shape(0)};
        CHECK(!stereo_card_note(&wide, 10, &all) && !stereo_card_note(&wide, 11, &title), "%g: a menu's pane, or a name, taken for a card's frame", r);
        CHECK(stereo_card_note(&wide, 12, &left), "%g: the card's frame not known by its left line", r);
        CHECK(stereo_card_note(&wide, 20, &right), "%g: the card's frame not known by its right line", r);
        CHECK(!stereo_card_note(&old, 12, &left), "%g: the test's strip is inside the 16:9 frame", r);
    }
    {
        const StereoBox low = {0.0f, 0.5f, 0.5f, 0.875f};   /* (4:3) */
        StereoCardLock narrow = {0, 0, 0.0f, stereo_shape(4.0f / 3)}, old = {0, 0, 0.0f, stereo_shape(0)};
        CHECK(stereo_card_note(&narrow, 12, &low) && !stereo_card_note(&old, 12, &low), "4:3: the card's frame not known");
    }
    // (the pause menu's pane over the whole picture as it opens, run menu-conv-1 frames 1123-1125: no card's frame, so the
    // menu's panes there keep their own rules; a card still shows by its quarters, a whole-picture pane drawn with it or not)
    const StereoBox whole = {0.0f, 0.0f, 1.0f, 1.0f}, whole_edge = {-0.01f, -0.01f, 1.01f, 1.01f};
    CHECK(!stereo_card_pane(whole) && !stereo_card_pane(whole_edge), "a pane over the whole picture taken for a card's frame");
    StereoCardLock menu_lock = {0, 0, 0.0f, {}};
    CHECK(!stereo_card_note(&menu_lock, 300, &whole) && !stereo_card_note(&menu_lock, 301, &whole), "the menu's whole pane showed a card");
    CHECK(stereo_card_note(&menu_lock, 302, &quarter) && stereo_card_note(&menu_lock, 302, &whole), "a card with a whole pane drawn too");
    // (a dialogue panel, capture dialog_conv: Saria's "Aha! I knew it!", the panel, its name tab on its top edge, the
    // button hints' row. Navi crossing the band pulled the band's float to -4.5 % and let it drift back; the panel's
    // panes, the band's and the tab take the depth chosen as it appears, held while it shows)
    const StereoBox panel = {0.23f, 0.71f, 0.78f, 0.94f}, panel_mid = {0.26f, 0.73f, 0.75f, 0.92f},
                    tab = {0.29f, 0.70f, 0.365f, 0.74f}, hints = {0.76f, 0.955f, 0.98f, 0.985f};
    CHECK(stereo_panel_pane(panel) && stereo_panel_pane(panel_mid), "the dialogue panel is no panel");
    CHECK(!stereo_panel_pane(hints) && !stereo_panel_pane(tab) && !stereo_panel_pane(title) && !stereo_panel_pane(quarter) &&
          !stereo_panel_pane(card[2]) && !stereo_panel_pane(panes[0]),
          "a panel told apart from the hints, its tab, a card's name and frame, a name card and a bubble");
    StereoPanelLock dlg = {0, 0, 0.0f, {0, 0, 0, 0}};
    CHECK(!stereo_panel_note(&dlg, 300, &hints) && !stereo_panel_note(&dlg, 300, nullptr), "the hints alone are no panel");
    CHECK(stereo_panel_note(&dlg, 301, &panel) && stereo_panel_note(&dlg, 301, &panel_mid), "a panel pane shows a panel");
    CHECK(dlg.panel.u0 == panel.u0 && dlg.panel.v1 == panel.v1, "the frame's panel panes not together");
    const float chosen = stereo_panel_percent(&dlg, 0.0f);
    for (unsigned long long f = 302; f < 520; f++) {
        CHECK(stereo_panel_note(&dlg, f, &tab) && stereo_panel_note(&dlg, f, &panel), "the panel on at frame %llu", f);
        const float now = -4.5f * std::pow(0.94f, (float)(f % 90));   /* (the band's float: Navi in, then drifting back) */
        CHECK(stereo_panel_percent(&dlg, now) == chosen, "the panel's depth moved at frame %llu", f);
    }
    CHECK(stereo_panel_member(&dlg, tab) && stereo_panel_member(&dlg, hints) && stereo_panel_member(&dlg, panel),
          "the tab, the hints or the panel not one of the panel's");
    CHECK(!stereo_panel_member(&dlg, panes[0]) && !stereo_panel_member(&dlg, card[0]), "a bubble above taken as the panel's");
    // (the talk's button guide, bottom right: "Hide", "Conversation Log". It is the HUD's depth, not the panel's float, which put its
    // small letters far apart between the eyes: the hints' row, the minimap's corner; never the panel, its tab, a subtitle or a choice)
    const StereoBox guide_word = {0.80f, 0.945f, 0.86f, 0.985f}, guide_icon = {0.89f, 0.940f, 0.915f, 0.985f},
                    choice = {0.52f, 0.62f, 0.76f, 0.68f};
    CHECK(stereo_guide_pane(hints) && stereo_guide_pane(guide_word) && stereo_guide_pane(guide_icon),
          "the talk's button guide not told");
    CHECK(!stereo_guide_pane(panel) && !stereo_guide_pane(panel_mid) && !stereo_guide_pane(tab) && !stereo_guide_pane({0.30f, 0.80f, 0.70f, 0.86f}) &&
          !stereo_guide_pane(choice) && !stereo_guide_pane(panes[0]) && !stereo_guide_pane(card[0]),
          "the panel, its tab, a subtitle, a choice, a bubble or a card taken as the button guide");
    CHECK(!stereo_guide_pane({0.80f, 0.20f, 0.95f, 0.30f}), "the top right's HUD taken as the button guide");
    // (the minimap's own panes, as traced: its frame, a label and a mark, the parchment papers: none is the guide, so they keep the
    // depth they had while a talk shows; the dungeon maps' papers 0.8 to 1.3 tall)
    CHECK(!stereo_guide_pane({0.76f, 0.59f, 1.01f, 1.04f}) && !stereo_guide_pane({0.87f, 0.71f, 0.89f, 0.74f}) &&
          !stereo_guide_pane({0.85f, 0.85f, 0.92f, 0.96f}) && !stereo_guide_pane({0.585f, 0.506f, 1.030f, 1.298f}) &&
          !stereo_guide_pane({0.560f, 0.480f, 1.030f, 1.320f}) && !stereo_guide_pane({0.522f, 0.007f, 1.272f, 1.341f}),
          "a pane of the minimap or a dungeon map's paper taken as the button guide");
    CHECK(stereo_panel_note(&dlg, 521, &tab), "held on a frame after the panel's last pane (a pane drawn before it)");
    CHECK(!stereo_panel_note(&dlg, 530, &hints), "gone once the panel is no longer drawn");
    CHECK(stereo_panel_note(&dlg, 531, &panel) && stereo_panel_percent(&dlg, -2.0f) == -2.0f, "the next panel chooses again");
    // (the minimap's corner, run diag3-trace: the map's frame, a mark, a label at the band's top; not the dialogue panel,
    // its tab or a subtitle in the band's middle)
    const StereoBox map_frame = {0.76f, 0.59f, 1.01f, 1.04f}, map_mark = {0.85f, 0.85f, 0.92f, 0.96f},
                    map_label = {0.87f, 0.71f, 0.89f, 0.74f}, subtitle = {0.30f, 0.80f, 0.70f, 0.86f};
    CHECK(stereo_minimap_pane(map_frame) && stereo_minimap_pane(map_mark) && stereo_minimap_pane(map_label),
          "a pane of the minimap's corner not told");
    CHECK(!stereo_minimap_pane(panel) && !stereo_minimap_pane(panel_mid) && !stereo_minimap_pane(tab) &&
          !stereo_minimap_pane(subtitle) && !stereo_minimap_pane(panes[0]),
          "the dialogue panel, its tab, a subtitle or a bubble taken as the minimap's");
    // (Deku Tree area banner "GREAT DEKU TREE" bottom left, run deku-map-fix-2: off-centre, must NOT trigger dialogue panel lock)
    const StereoBox banner_text = {0.046f, 0.796f, 0.383f, 0.907f}, banner_line = {0.036f, 0.874f, 0.415f, 0.919f};
    CHECK(!stereo_panel_pane(banner_text) && !stereo_panel_pane(banner_line),
          "the bottom-left area banner was taken for a dialogue panel");
    StereoPanelLock banner_chk = {0, 0, 0.0f, {0, 0, 0, 0}};
    CHECK(!stereo_panel_note(&banner_chk, 640, &banner_text) && !stereo_panel_note(&banner_chk, 640, &banner_line),
          "the area banner activated panel_on");
    // (Deku Tree minimap parchment fill e24015d0c9fbefcc, run neon-deku-stats-1: oversized clipped quad in bottom-right corner;
    // must be classified as minimap, never as a dialogue panel or title card even if scaled to 1.0)
    const StereoBox map_paper = {0.585f, 0.506f, 1.030f, 1.298f}, map_paper_1x = {0.560f, 0.480f, 1.030f, 1.320f};
    CHECK(stereo_minimap_pane(map_paper) && stereo_minimap_pane(map_paper_1x),
          "the minimap's parchment paper was not recognised as a minimap pane");
    CHECK(!stereo_panel_pane(map_paper) && !stereo_panel_pane(map_paper_1x),
          "the minimap's parchment paper was taken for a dialogue panel");
    // (a larger dungeon's paper, Jabu-Jabu's 1.33 of the picture's height, run jabu-map-1, and moved to the panel's place)
    const StereoBox jabu_paper = {0.522f, 0.007f, 1.272f, 1.341f}, jabu_moved = {0.130f, 0.120f, 0.880f, 1.454f};
    CHECK(!stereo_panel_pane(jabu_paper) && !stereo_panel_pane(jabu_moved), "a large map's paper was taken for a dialogue panel");
    CHECK(!stereo_card_pane(map_paper) && !stereo_card_pane(map_paper_1x),
          "the minimap's parchment paper was taken for a title card");
    // (dialogue choices stacked above the grey panel: Choice 1 sits above Choice 2, above STEREO_BAND_TOP and not directly
    // touching the panel; seeding from all left-eye boxes puts all choices — regardless of draw order — in the panel's
    // cluster at the same depth, while top-of-screen HUD and distant bubbles stay out)
    {
        const StereoBox c1 = {0.52f, 0.54f, 0.76f, 0.60f}, c2 = {0.52f, 0.62f, 0.76f, 0.68f},
                        c1_txt = {0.54f, 0.55f, 0.72f, 0.59f}, c0 = {0.52f, 0.46f, 0.76f, 0.52f};
        const StereoBox frame_top_first[7] = {heart, heart2, c0, c1, c1_txt, c2, panel};
        StereoPanelLock cl = {0, 0, 0.0f, {0, 0, 0, 0}, {0, 0, 0, 0}};
        stereo_panel_seed(&cl, 700, frame_top_first, 7);
        CHECK(stereo_panel_note(&cl, 700, &c0), "panel not active when seeded before choice draw");
        CHECK(stereo_panel_member(&cl, c0) && stereo_panel_member(&cl, c1) &&
              stereo_panel_member(&cl, c1_txt) && stereo_panel_member(&cl, c2) && stereo_panel_member(&cl, panel),
              "dialogue choices (including top choice) did not all join the panel's depth cluster");
        CHECK(!stereo_panel_member(&cl, heart) && !stereo_panel_member(&cl, heart2) && !stereo_panel_member(&cl, panes[0]),
              "top-of-screen HUD or distant bubble leaked into the dialogue choice cluster");
    }
    // (Market Guard 3-choice dialogue, run neon-market-dialog-1 frames 1214-1244: the first HUD segment draws only the
    // bottom hints, then a later segment in the same frame appends the panel, three choice frames to its right, and the
    // choice texts; re-seeding when bubbles.n grows must put the sliding-in Choice 1 text and a short centred "Yes" text
    // inside Choice 1 onto the panel's held depth)
    {
        const StereoBox g_hint = {0.759f, 0.944f, 0.805f, 0.996f};
        const StereoBox g_panel = {0.214f, 0.687f, 0.786f, 0.965f};
        const StereoBox g_c1_slide = {0.789f, 0.639f, 0.997f, 0.731f};
        const StereoBox g_c1_txt_slide = {0.813f, 0.675f, 0.944f, 0.703f};
        const StereoBox g_c1_rest = {0.776f, 0.639f, 0.984f, 0.731f};
        const StereoBox g_c1_yes = {0.850f, 0.675f, 0.910f, 0.703f};
        const StereoBox g_c2 = {0.776f, 0.711f, 0.984f, 0.804f};
        const StereoBox g_c3 = {0.776f, 0.783f, 0.984f, 0.876f};
        StereoPanelLock guard = {0, 0, 0.0f, {0, 0, 0, 0}, {0, 0, 0, 0}};
        // Segment 1: only hints have arrived; first seed sees no panel yet
        const StereoBox seg1[1] = {g_hint};
        stereo_panel_seed(&guard, 1214, seg1, 1);
        CHECK(!stereo_panel_note(&guard, 1214, &g_hint), "hints alone should not activate panel");
        // Segment 2 (same frame 1214): panel and sliding-in choices arrive; re-seed catches all of them
        const StereoBox seg2[6] = {g_hint, g_panel, g_c1_slide, g_c1_txt_slide, g_c2, g_c3};
        stereo_panel_seed(&guard, 1214, seg2, 6);
        CHECK(stereo_panel_note(&guard, 1214, &g_c1_txt_slide), "panel not active after second seed in same frame");
        CHECK(stereo_panel_member(&guard, g_panel) && stereo_panel_member(&guard, g_c1_slide) &&
              stereo_panel_member(&guard, g_c1_txt_slide) && stereo_panel_member(&guard, g_c2) &&
              stereo_panel_member(&guard, g_c3),
              "Market Guard sliding-in Choice 1 text or choice frames missed the panel cluster");
        // Settled frame with short centred "Yes" text inside Choice 1 (farther than 0.02 from panel.u1)
        const StereoBox settled[6] = {g_hint, g_panel, g_c1_rest, g_c1_yes, g_c2, g_c3};
        stereo_panel_seed(&guard, 1244, settled, 6);
        CHECK(stereo_panel_member(&guard, g_c1_rest) && stereo_panel_member(&guard, g_c1_yes),
              "short centred Yes text inside Choice 1 missed the panel cluster");
        CHECK(!stereo_panel_member(&guard, heart) && !stereo_panel_member(&guard, panes[0]),
              "unrelated HUD or bubble leaked into Market Guard panel cluster");
    }
    // (Aiming reticle + attached ammo counter, run neon-slingshot-probe-1 frame 887: ammo digits drawn BEFORE the
    // 3 prongs and centre dot at (0.500, 0.500); all join one cluster, while hearts, item box, minimap and bottom
    // prompt stay out)
    {
        const StereoBox ammo_out = {0.502f, 0.460f, 0.544f, 0.533f};
        const StereoBox ammo_txt = {0.514f, 0.480f, 0.533f, 0.512f};
        const StereoBox prong_top = {0.494f, 0.450f, 0.506f, 0.494f};
        const StereoBox prong_bl = {0.473f, 0.493f, 0.500f, 0.535f};
        const StereoBox prong_br = {0.500f, 0.493f, 0.527f, 0.535f};
        const StereoBox dot = {0.494f, 0.489f, 0.506f, 0.511f};
        const StereoBox shoot_prompt = {0.40f, 0.90f, 0.60f, 0.97f};
        const StereoBox item_box = {0.88f, 0.04f, 0.97f, 0.19f};
        const StereoBox aim_frame[10] = {ammo_out, ammo_txt, prong_top, prong_bl, prong_br, dot,
                                         shoot_prompt, heart, item_box, map_frame};
        const StereoReticleCluster r = stereo_reticle_seed(aim_frame, 10);
        CHECK(r.active, "Slingshot reticle cluster was not detected");
        CHECK(stereo_reticle_member(&r, ammo_out) && stereo_reticle_member(&r, ammo_txt) &&
              stereo_reticle_member(&r, prong_top) && stereo_reticle_member(&r, prong_bl) &&
              stereo_reticle_member(&r, prong_br) && stereo_reticle_member(&r, dot),
              "Slingshot reticle or attached ammo counter missed the reticle cluster");
        CHECK(!stereo_reticle_member(&r, shoot_prompt) && !stereo_reticle_member(&r, heart) &&
              !stereo_reticle_member(&r, item_box) && !stereo_reticle_member(&r, map_frame),
              "non-reticle HUD leaked into the Slingshot reticle cluster");
        // Split-prong reticle (no centre dot, e.g. Bow/Hookshot) + adjacent ammo
        const StereoBox sp_l = {0.465f, 0.494f, 0.492f, 0.506f};
        const StereoBox sp_r = {0.508f, 0.494f, 0.535f, 0.506f};
        const StereoBox sp_t = {0.494f, 0.455f, 0.506f, 0.488f};
        const StereoBox sp_b = {0.494f, 0.512f, 0.506f, 0.545f};
        const StereoBox sp_ammo = {0.540f, 0.480f, 0.565f, 0.515f};
        const StereoBox split_frame[6] = {sp_ammo, sp_l, sp_r, sp_t, sp_b, heart};
        const StereoReticleCluster sr = stereo_reticle_seed(split_frame, 6);
        CHECK(sr.active && stereo_reticle_member(&sr, sp_l) && stereo_reticle_member(&sr, sp_r) &&
              stereo_reticle_member(&sr, sp_t) && stereo_reticle_member(&sr, sp_b) &&
              stereo_reticle_member(&sr, sp_ammo) && !stereo_reticle_member(&sr, heart),
              "split-prong reticle or its ammo counter failed");
        // The Boomerang's: four arms round an empty middle, further out than the prongs above, drawn twice (a shadow, the
        // arm), run jabu-boom-2: as it opens, and settled
        const StereoBox boom[2][4] = {{{0.403f, 0.489f, 0.428f, 0.511f}, {0.572f, 0.489f, 0.597f, 0.511f}, {0.494f, 0.328f, 0.506f, 0.372f}, {0.494f, 0.628f, 0.506f, 0.672f}},
                                      {{0.409f, 0.489f, 0.434f, 0.511f}, {0.566f, 0.489f, 0.591f, 0.511f}, {0.494f, 0.338f, 0.506f, 0.383f}, {0.494f, 0.617f, 0.506f, 0.662f}}};
        const StereoBox name_card = {0.45f, 0.42f, 0.55f, 0.46f};   // (a pane inside the cross, not of it)
        for (const auto &a : boom) {
            const StereoBox boom_frame[12] = {heart, a[0], a[0], a[2], a[2], map_frame, a[3], a[3], a[1], a[1], name_card, shoot_prompt};
            const StereoReticleCluster br = stereo_reticle_seed(boom_frame, 12);
            CHECK(br.active, "the Boomerang's crosshair was not detected");
            for (const StereoBox &arm : a) CHECK(stereo_reticle_member(&br, arm), "an arm of the Boomerang's crosshair left out");
            CHECK(!stereo_reticle_member(&br, heart) && !stereo_reticle_member(&br, shoot_prompt) && !stereo_reticle_member(&br, map_frame) &&
                  !stereo_reticle_member(&br, name_card), "a pane not of the Boomerang's crosshair taken with it");
            // (the frame before's crosshair answers for this one's arms, opening or closing: aim_pane)
            for (int i = 0; i < 4; i++)
                CHECK(stereo_reticle_member(&br, boom[0][i]) && stereo_reticle_member(&br, boom[1][i]), "an arm lost as the crosshair opens or closes");
            // three arms, or one off its mirrored place: no crosshair
            for (int out = 0; out < 4; out++) {
                StereoBox some[4] = {a[0], a[1], a[2], a[3]};
                some[out] = heart;
                CHECK(!stereo_reticle_seed(some, 4).active, "three arms taken as a crosshair");
                some[out] = {a[out].u0 + 0.02f, a[out].v0 + 0.02f, a[out].u1 + 0.02f, a[out].v1 + 0.02f};
                CHECK(!stereo_reticle_seed(some, 4).active, "an arm off its place taken as a crosshair's");
                // (further out along its own axis: an arm still, but not the one across from its fellow)
                const float du = out == 0 ? -1.0f : out == 1 ? 1.0f : 0.0f, dv = out == 2 ? -1.0f : out == 3 ? 1.0f : 0.0f;
                auto outward = [&](float u, float v) { return StereoBox{a[out].u0 + du * u, a[out].v0 + dv * v, a[out].u1 + du * u, a[out].v1 + dv * v}; };
                some[out] = outward(0.02f, 0.02f);
                CHECK(stereo_cross_arm(some[out]) == out && !stereo_reticle_seed(some, 4).active, "arms not mirrored taken as a crosshair");
                // (a jump of a little more than its own length in one frame is still the crosshair's; a larger one is not)
                CHECK(stereo_reticle_member(&br, outward(0.030f, 0.050f)), "an arm lost in a quick opening");
                CHECK(stereo_cross_arm(outward(0.045f, 0.070f)) == out && !stereo_reticle_member(&br, outward(0.045f, 0.070f)), "a pane far from every arm taken with them");
            }
            // with a dot in the middle too: all of it one crosshair
            const StereoBox dotted[5] = {dot, a[0], a[1], a[2], a[3]};
            const StereoReticleCluster dr = stereo_reticle_seed(dotted, 5);
            CHECK(stereo_reticle_member(&dr, dot), "the dot in the cross left out");
            for (const StereoBox &arm : a) CHECK(stereo_reticle_member(&dr, arm), "an arm round a dot left out");
        }
        // Idle gameplay frame (no centre reticle) must not trigger
        const StereoBox stray = {0.41f, 0.44f, 0.45f, 0.48f};
        const StereoBox idle_frame[4] = {heart, item_box, map_frame, stray};
        const StereoReticleCluster ir = stereo_reticle_seed(idle_frame, 4);
        CHECK(!ir.active, "idle HUD falsely triggered reticle cluster");
        // Reticle disparity math (view mode 1/(1-k) compensation + sky infinity + cut)
        CHECK(stereo_reticle_percent(0.0f, 4.0f, 20.0f, 1) == 0.0f, "cut (k=0) must give 0");
        const float at_conv = stereo_reticle_percent(0.065f, 4.0f, 4.0f, 1);
        CHECK(std::fabs(at_conv - (-STEREO_RETICLE_FRONT)) < 1e-4f, "at conv: %f", at_conv);
        const float far_p = stereo_reticle_percent(0.065f, 4.0f, 20.0f, 1);
        const float expect_far = 100.0f * (0.065f / 0.935f) * 0.8f - STEREO_RETICLE_FRONT;
        CHECK(std::fabs(far_p - expect_far) < 1e-3f, "far target: %f vs %f", far_p, expect_far);
        const float near_p = stereo_reticle_percent(0.065f, 4.0f, 2.0f, 1);
        const float expect_near = -100.0f * (0.065f / 0.935f) - STEREO_RETICLE_FRONT;
        CHECK(std::fabs(near_p - expect_near) < 1e-3f, "near target: %f vs %f", near_p, expect_near);
        const float sky_p = stereo_reticle_percent(0.065f, 4.0f, 0.0f, 1);
        const float expect_sky = 100.0f * (0.065f / 0.935f) - STEREO_RETICLE_FRONT;
        CHECK(std::fabs(sky_p - expect_sky) < 1e-3f, "sky infinity: %f vs %f", sky_p, expect_sky);
    }
    // (the packed separation the bubbles, the band and the reticle share: k / (1 - k) in view mode, k in projection mode,
    // k 0 kept; a speech bubble at the same depth as the reticle's target takes the reticle's shift, less the fronts)
    CHECK(std::fabs(stereo_packed_k(0.065f, 1) - 0.065f / 0.935f) < 1e-7f, "packed k in view mode");
    CHECK(stereo_packed_k(0.065f, 0) == 0.065f && stereo_packed_k(0.0f, 1) == 0.0f, "packed k in projection mode or k 0");
    {
        const float b = stereo_bubble_percent(stereo_packed_k(0.065f, 1), 4.0f, 20.0f) + STEREO_BUBBLE_FRONT;
        const float r = stereo_reticle_percent(0.065f, 4.0f, 20.0f, 1) + STEREO_RETICLE_FRONT;
        CHECK(std::fabs(b - r) < 1e-4f, "a bubble and the reticle at one depth disagree: %f vs %f", b, r);
    }
    // (a subtitle, run scene-3's boxes: one depth a line, the dialogue box, the prompts, a banner and a card's name no line)
    {
        const StereoBox two = {0.25f, 0.80f, 0.75f, 0.92f}, two_b = {0.34f, 0.80f, 0.66f, 0.92f}, one = {0.42f, 0.83f, 0.58f, 0.89f};
        const StereoBox dialog = {0.21f, 0.69f, 0.79f, 0.96f}, inside = {0.26f, 0.75f, 0.74f, 0.85f}, back = {0.0f, 0.57f, 1.0f, 1.12f};
        const StereoBox prompt = {0.759f, 0.944f, 0.805f, 0.996f}, low = {0.45f, 0.945f, 0.55f, 0.995f}, banner = {0.05f, 0.80f, 0.40f, 0.91f};
        const StereoBox quarter = {0.0f, 0.5f, 0.5f, 1.0f}, heart1 = {0.03f, 0.04f, 0.07f, 0.10f};
        CHECK(stereo_line_pane(two) && stereo_line_pane(two_b) && stereo_line_pane(one), "a subtitle is no line");
        CHECK(!stereo_line_pane(dialog) && !stereo_line_pane(back) && !stereo_line_pane(prompt) && !stereo_line_pane(low) &&
              !stereo_line_pane(banner) && !stereo_line_pane(quarter) && !stereo_line_pane(heart1), "something else taken for a subtitle");
        float dt = 1.0f / 60.0f;
        auto show = [&](StereoLineLock &c, unsigned long long f, const StereoBox &b, float live, int ready = 1, unsigned long long cuts = 0) {
            const StereoBox all[3] = {heart1, prompt, b};
            CHECK(stereo_line_seed(&c, f, all, 3), "no line at frame %llu", f);
            return stereo_line_percent(&c, f, live, ready, cuts, dt);
        };
        const StereoBox both[2] = {two, one};
        for (const StereoBox &b : both) {   // the pumping: the scene asks for -4.5 and -1 by turns, under 0.2 s each; farther for good
            StereoLineLock c{};
            for (unsigned long long f = 100; f < 400; f++)
                CHECK(show(c, f, b, (f - 100) % 22 < 11 ? -2.0f : -4.5f) == -2.0f, "the line moved at frame %llu", f);
            for (unsigned long long f = 400; f < 700; f++) CHECK(show(c, f, b, -1.0f) == -2.0f, "eased back at frame %llu", f);
        }
        {   // another line: its own depth, with a gap of no frame, of 1 (held on) and of 4; the same box after a gap too
            StereoLineLock c{};
            for (unsigned long long f = 1; f <= 60; f++) show(c, f, two, -2.0f);
            CHECK(show(c, 61, two_b, -1.2f) == -1.2f, "the next line kept the last one's depth");
            for (unsigned long long f = 62; f <= 90; f++) show(c, f, two_b, -1.2f);
            CHECK(show(c, 92, two_b, -1.0f) == -1.2f, "one frame without it is a new line");
            CHECK(show(c, 97, two_b, -1.0f) == -1.0f, "the same box after a gap is no new line");
            StereoLineLock q{};   // (a short one, under STEREO_LINE_STILL frames)
            for (unsigned long long f = 1; f <= 5; f++) show(q, f, one, -3.0f);
            CHECK(show(q, 12, one, -1.0f) == -1.0f, "a short line's depth kept over a gap");
        }
        {   // a box that grows as it appears is one line; and only then
            StereoLineLock c{};
            StereoBox g = {0.46f, 0.83f, 0.54f, 0.89f};
            const float first = show(c, 1, g, -3.0f);
            for (int i = 1; i <= 9; i++) {
                g.u0 -= 0.02f, g.u1 += 0.02f;
                CHECK(show(c, 1 + (unsigned)i, g, -1.0f) == first, "a growing line chose again");
            }
        }
        const float rates[2] = {60.0f, 120.0f};
        for (const float rate : rates) {   // the scene 2 % nearer at once: out to it, slowly, gently at both ends, the same at any frame rate
            dt = 1.0f / rate;
            StereoLineLock c{};
            float p = show(c, 1, one, -1.0f), last = p, speed = 0.0f, fastest = 0.0f;
            for (unsigned long long f = 2; f < 13; f++) CHECK(show(c, f, one, -3.0f) == -1.0f, "moved too soon, frame %llu", f);
            const unsigned long long s = (unsigned long long)rate;
            for (unsigned long long f = 13; f < 13 + 5 * s; f++) {
                p = show(c, f, one, f < 13 + s ? -3.0f : -1.0f);
                const float v = (last - p) * rate;
                CHECK(v >= 0.0f && v <= 1.51f, "the drift's speed at %llu: %f", f, v);
                CHECK(std::fabs(v - speed) * rate <= 13.0f, "a jerk at %llu: %f after %f", f, v, speed);
                last = p, speed = v, fastest = std::fmax(fastest, v);
                CHECK(show(c, f, one, -4.5f) == p, "a second pane of the frame moved it");
                if (f == 13 + s / 4) CHECK(p > -1.5f, "a quarter second in: %f", p);
                if (f == 13 + 3 * s) CHECK(p < -2.9f, "three seconds in: %f", p);
            }
            CHECK(p <= -3.0f && p >= -3.8f && fastest > 0.5f, "the drift ended at %f", p);
        }
        dt = 1.0f / 60.0f;
        {   // the scene coming steadily nearer, in the rule's steps: on its way before they meet (the gap spent), as far, never back
            StereoLineLock c{};
            float worst = -9.0f, last = show(c, 1, one, -1.0f);
            for (unsigned long long f = 2; f < 400; f++) {
                const float scene = f < 60 ? -1.0f : std::fmax(-3.0f, -1.0f - 0.7f * (float)(f - 60) / 60.0f);   // (what would just clear it, the gap in it)
                const float p = show(c, f, one, 0.05f * std::floor(scene / 0.05f));
                CHECK(p <= last, "back at frame %llu", f);
                worst = std::fmax(worst, p - scene - STEREO_TEXT_GAP), last = p;
            }
            CHECK(worst < 0.0f, "the scene went through the text by %f", worst);
            CHECK(last <= -2.8f && last >= -3.8f, "it ended at %f", last);
        }
        {   // what sways there and back: out by its nearest and a little, no farther; what comes fast: no farther than a percent ahead
            StereoLineLock c{};
            float p = show(c, 1, one, -1.0f);
            for (unsigned long long f = 2; f < 900; f++) p = show(c, f, one, -1.25f + 0.25f * std::cos((float)f * 2.0f * 3.14159f / 90.0f));
            CHECK(p >= -1.75f, "a sway walked it to %f", p);
            StereoLineLock g{};   // (one step, and it stays: that far, for it is heading nowhere)
            for (unsigned long long f = 1; f < 500; f++) p = show(g, f, one, f < 60 ? -1.0f : -1.4f);
            CHECK(p <= -1.39f && p >= -1.45f, "one step sent it to %f", p);
            StereoLineLock e{};
            p = show(e, 1, one, -1.0f);
            for (unsigned long long f = 2; f < 900; f++) p = show(e, f, one, std::fmax(-4.0f, -1.0f - 4.0f * (float)f / 60.0f));
            CHECK(p >= -5.01f, "a fast one sent it to %f", p);
        }
        {   // a cut within a line: as it was until the new shot is read, then that shot's; nothing held before the first reading
            StereoLineLock c{};
            for (unsigned long long f = 1; f < 40; f++) show(c, f, two, -2.0f);
            CHECK(show(c, 40, two, -1.0f, 0, 1) == -2.0f && show(c, 41, two, -3.5f, 1, 1) == -3.5f && show(c, 42, two, -1.0f, 1, 1) == -3.5f, "a cut within a line");
            StereoLineLock e{};
            CHECK(show(e, 1, two, -1.0f, 0, 1) == -1.0f && show(e, 2, two, -2.5f, 1, 1) == -2.5f, "held before the shot was read");
        }
        {   // its text in a dialogue box is the box's; a backdrop is no box
            StereoLineLock c{};
            const StereoBox box[2] = {inside, dialog}, veil[2] = {back, one};
            CHECK(!stereo_line_seed(&c, 5, box, 2) && stereo_line_seed(&c, 6, veil, 2), "the dialogue box's text a line, or the backdrop's none");
            CHECK(!stereo_line_seed(&c, 20, &heart1, 1) && !c.held, "a line with nothing drawn");
        }
    }
    // (a button prompt is no line: "LT Target" from the user's capture, 2026-12-21, its word took the line's depth and its icon
    // the band's; Saria's "B Talk", run prompt42-3, its icon taken for a line. A subtitle, runs center-1 and rel80-deku, still is)
    {
        const StereoBox lt = {0.419f, 0.919f, 0.438f, 0.951f}, target = {0.447f, 0.921f, 0.492f, 0.949f};
        const StereoBox b_plate = {0.52f, 0.73f, 0.60f, 0.88f}, b_icon = {0.517f, 0.777f, 0.550f, 0.835f};
        const StereoBox talk_plate = {0.56f, 0.77f, 0.70f, 0.84f}, talk = {0.57f, 0.78f, 0.63f, 0.83f};
        const StereoBox sub_plate = {0.282f, 0.825f, 0.719f, 0.884f}, sub_text = {0.289f, 0.838f, 0.711f, 0.870f};
        const StereoBox hm_plate = {0.46f, 0.825f, 0.54f, 0.884f}, hm = {0.49f, 0.836f, 0.51f, 0.872f};   // (a short one, square)
        const StereoBox heart1 = {0.03f, 0.04f, 0.07f, 0.10f};
        CHECK(stereo_line_pane(target) && stereo_line_pane(b_icon) && !stereo_line_pane(lt), "the case is not the capture's");
        CHECK(stereo_icon_pane(lt) && stereo_icon_pane(b_icon) && !stereo_icon_pane(sub_text) && !stereo_icon_pane(target),
              "a button's icon not told from text");
        {
            StereoPromptRows p{};
            StereoLineLock c{};
            const StereoBox all[3] = {heart1, lt, target};
            stereo_prompt_seed(&p, 10, all, 3);
            CHECK(stereo_prompt_member(&p, target) && stereo_prompt_member(&p, lt) && !stereo_prompt_member(&p, heart1), "LT Target is no prompt");
            CHECK(!stereo_line_seed_of(&c, 10, all, 3, &p), "LT Target's word taken for a subtitle");
        }
        {
            StereoPromptRows p{};
            StereoLineLock c{};
            const StereoBox all[4] = {b_plate, b_icon, talk_plate, talk};
            stereo_prompt_seed(&p, 10, all, 4);
            for (const StereoBox &b : all) CHECK(stereo_prompt_member(&p, b), "a pane of B Talk is no prompt's");
            CHECK(!stereo_line_seed_of(&c, 10, all, 4, &p), "B Talk's icon taken for a subtitle");
        }
        {   // a subtitle, and a short square one on its plate: lines, no prompts; with a prompt below it, the subtitle the line
            StereoPromptRows p{};
            StereoLineLock c{}, h{}, w{};
            const StereoBox sub[2] = {sub_plate, sub_text}, short_one[2] = {hm_plate, hm}, with[4] = {sub_plate, sub_text, lt, target};
            stereo_prompt_seed(&p, 10, sub, 2);
            CHECK(!stereo_prompt_member(&p, sub_plate) && !stereo_prompt_member(&p, sub_text) && stereo_line_seed_of(&c, 10, sub, 2, &p),
                  "a subtitle taken for a prompt");
            stereo_prompt_seed(&p, 11, short_one, 2);
            CHECK(p.n == 0 && stereo_line_seed_of(&h, 11, short_one, 2, &p), "a short subtitle taken for a prompt");
            stereo_prompt_seed(&p, 12, with, 4);
            CHECK(stereo_line_seed_of(&w, 12, with, 4, &p) && stereo_box_same(w.box, sub_plate), "a subtitle lost to a prompt");
        }
        {   // the left eye's word before its icon: the frame before's rows; two frames on, forgotten
            StereoPromptRows p{};
            const StereoBox all[2] = {lt, target};
            stereo_prompt_seed(&p, 20, all, 2);
            stereo_prompt_seed(&p, 21, &target, 1);
            CHECK(stereo_prompt_member(&p, target), "a word drawn before its icon taken for a subtitle");
            stereo_prompt_seed(&p, 23, &target, 1);
            CHECK(!stereo_prompt_member(&p, target), "a prompt kept after it went");
        }
    }
    // (what a subtitle comes out to so that nothing covers it, in either eye: a separation of 6.5 % as the window shows it, the
    // screen at 10 m, the HUD at -1 %, 8.5 % at most. near_at(o): the distance of what comes out by o %)
    {
        static float g[STEREO_TEXT_ROWS * STEREO_TEXT_COLS];
        const float crop = 0.065f, k = stereo_packed_k(crop, 1), conv = 10.0f;
        const StereoBox two = {0.25f, 0.80f, 0.75f, 0.92f}, one = {0.42f, 0.83f, 0.58f, 0.89f};
        auto near_at = [&](float o) { return conv / (1.0f - 0.01f * o / k); };
        auto fill = [&](float z) { for (float &v : g) v = z; };
        auto put = [&](float u0, float u1, float v0, float v1, float o) {   // (a rectangle of the left eye's picture, as the window shows it)
            for (int j = 0; j < STEREO_TEXT_ROWS; j++)
                for (int i = 0; i < STEREO_TEXT_COLS; i++) {
                    const float u = (stereo_text_u(i) - crop) / (1.0f - crop), v = (stereo_text_v(j) - 0.5f * crop) / (1.0f - crop);
                    if (u >= u0 && u <= u1 && v >= v0 && v <= v1) g[j * STEREO_TEXT_COLS + i] = near_at(o);
                }
        };
        StereoTextDepth t{};
        auto read = [&](int n) { for (int i = 0; i < n; i++) stereo_text_note(&t, g); };
        auto ask = [&](const StereoBox &b, float floor = -8.5f) { return stereo_text_clear(&t, b, crop, k, conv, -1.0f, floor); };
        auto in = [](float v, float a, float b) { return v >= a && v <= b; };
        CHECK(ask(two) == -1.0f, "a depth before any reading");
        // (the samples reach under every subtitle's box, at no separation and at the most)
        const float crops[2] = {0.0f, 0.1f};
        for (const float c : crops) {
            CHECK((stereo_text_v(0) - 0.5f * c) / (1.0f - c) <= 0.80f && (stereo_text_v(STEREO_TEXT_LOW_ROWS - 1) - 0.5f * c) / (1.0f - c) >= 0.90f, "rows short of the text at %g", c);
            CHECK((stereo_text_u(0) - c) / (1.0f - c) <= 0.25f && (stereo_text_u(STEREO_TEXT_COLS - 1) - c) / (1.0f - c) >= 0.75f + 0.085f, "columns short of the text at %g", c);
        }
        fill(50.0f), read(STEREO_TEXT_KEPT);
        CHECK(ask(two) == -1.0f && ask(one) == -1.0f, "nothing near and it moved");
        // (the leaves of the Deku Tree's line: 8 % out, the right end of its second row)
        put(0.69f, 1.0f, 0.86f, 1.0f, -7.9f), read(STEREO_TEXT_KEPT);
        CHECK(in(ask(two), -8.5f, -8.0f), "the leaves on its end: %f", ask(two));
        CHECK(ask(one) == -1.0f, "a short line moved for leaves it does not touch: %f", ask(one));
        CHECK(ask(two, -4.5f) == -4.5f && ask(two, -4.4f) == -4.4f, "past its floor: %f", ask(two, -4.4f));
        // (no farther out than clears it, to a twentieth of a percent: its gap in front, not under)
        const float outs[4] = {-2.03f, -3.11f, -4.48f, -6.27f};
        for (const float o : outs) {
            fill(50.0f), put(0.0f, 1.0f, 0.0f, 1.0f, o), read(STEREO_TEXT_KEPT);
            CHECK(in(ask(two), o - STEREO_TEXT_GAP - 0.051f, o - STEREO_TEXT_GAP + 0.001f), "%f out asks %f", o, ask(two));
        }
        // (the moss: the bottom of the second row alone)
        fill(50.0f), put(0.0f, 1.0f, 0.885f, 1.0f, -5.2f), read(STEREO_TEXT_KEPT);
        CHECK(in(ask(two), -5.9f, -5.4f), "the moss under it: %f", ask(two));
        // (beside it in the left eye, on it in the right: out by what uncovers it, no more)
        fill(50.0f), put(0.82f, 0.95f, 0.0f, 1.0f, -7.0f), read(STEREO_TEXT_KEPT);
        CHECK(in(ask(two), -6.9f, -3.5f), "beside it in one eye alone: %f", ask(two));
        fill(50.0f), put(0.05f, 0.23f, 0.0f, 1.0f, -7.0f), read(STEREO_TEXT_KEPT);
        CHECK(ask(two) == -1.0f, "at its left, farther left in the right eye: %f", ask(two));
        // (above and below it; farther than the text; a blade on it)
        fill(50.0f), put(0.0f, 1.0f, 0.0f, 0.785f, -7.0f), read(STEREO_TEXT_KEPT);
        CHECK(ask(one) == -1.0f, "above it: %f", ask(one));
        fill(near_at(-0.5f)), read(STEREO_TEXT_KEPT);
        CHECK(ask(two) == -1.0f, "behind it: %f", ask(two));
        fill(50.0f), g[4 * STEREO_TEXT_COLS + 16] = near_at(-8.0f), read(STEREO_TEXT_KEPT);
        CHECK(ask(one) == -1.0f && ask(two) == -1.0f, "one blade moved it: %f", ask(one));
        // (something flying by: under half the readings)
        fill(50.0f), read(STEREO_TEXT_KEPT), put(0.4f, 0.6f, 0.0f, 1.0f, -8.0f), read(STEREO_TEXT_KEPT / 2 - 1);
        CHECK(ask(two) == -1.0f, "a fairy flying by moved it: %f", ask(two));
        read(3);
        CHECK(ask(two) < -7.5f, "what stays there does not: %f", ask(two));
        fill(0.0f), read(STEREO_TEXT_KEPT);
        CHECK(ask(two) == -1.0f, "the sky has a depth: %f", ask(two));
        // (a 21:9 picture, the 16:9 frame its middle three quarters: the text's box and the samples are both of the frame, what covers
        // the text and what comes back of the picture. Under its right end; at its left, where the box would be of the whole picture)
        {
            t.su = 0.75f;
            auto put_wide = [&](float u0, float u1, float o) {
                for (int i = 0; i < STEREO_TEXT_ROWS * STEREO_TEXT_COLS; i++) {
                    const float u = (0.5f + (stereo_text_u(i % STEREO_TEXT_COLS) - 0.5f) * 0.75f - crop) / (1.0f - crop);
                    if (u >= u0 && u <= u1) g[i] = near_at(o);
                }
            };
            fill(50.0f), put_wide(0.6425f, 1.0f, -7.9f), read(STEREO_TEXT_KEPT);
            CHECK(in(ask(two), -8.5f, -8.0f), "21:9, the leaves on its end: %f", ask(two));
            fill(50.0f), put_wide(0.0f, 0.27f, -7.0f), read(STEREO_TEXT_KEPT);
            CHECK(ask(two) == -1.0f, "21:9, what is at its left moved it: %f", ask(two));
            // (32:9, on its left end, just inside: a sample taken where a 16:9 picture has it would be beside the text)
            t.su = 0.5f;
            fill(50.0f);
            for (int i = 0; i < STEREO_TEXT_ROWS * STEREO_TEXT_COLS; i++) {
                const float u = (0.5f + (stereo_text_u(i % STEREO_TEXT_COLS) - 0.5f) * 0.5f - crop) / (1.0f - crop);
                if (u >= 0.375f && u <= 0.42f) g[i] = near_at(-5.0f);
            }
            read(STEREO_TEXT_KEPT);
            CHECK(ask(two) < -3.0f, "32:9, what is on its left end: %f", ask(two));
            t.su = 0.0f;
        }
        // (a dialogue box, as the Deku Tree's: [0.24..0.80, 0.70..0.92] with its name tab. 2026-12-21, the user's capture: ferns on
        // its bottom edge stood in front of it. What a box clears: the subtitle's rule, one stray sample whatever its size)
        {
            const StereoBox dlg = {0.24f, 0.70f, 0.80f, 0.92f};
            auto askp = [&](const StereoBox &b, float floor = -8.5f) { return stereo_panel_clear(&t, b, crop, k, conv, -1.0f, floor); };
            // (the rows: a line's eight where they were, the four more above any line, up the box)
            for (int j = 0; j < STEREO_TEXT_LOW_ROWS; j++)
                CHECK(fabsf(stereo_text_v(j) - (0.75f + 0.20f * ((float)j + 0.5f) / 8.0f)) < 1e-6f, "a line's row %d moved: %f", j, stereo_text_v(j));
            for (int j = STEREO_TEXT_LOW_ROWS; j < STEREO_TEXT_ROWS; j++)
                CHECK(stereo_text_v(j) > 0.64f && stereo_text_v(j) < 0.75f, "a box's row %d: %f", j, stereo_text_v(j));
            fill(50.0f), read(STEREO_TEXT_KEPT);
            CHECK(askp(dlg) == -1.0f, "a box moved for nothing near: %f", askp(dlg));
            // (ferns on its bottom edge: a few samples, under the share a subtitle's rule lets stand in front of a box this big)
            put(0.60f, 0.70f, 0.90f, 1.0f, -5.0f), read(STEREO_TEXT_KEPT);
            CHECK(ask(dlg) == -1.0f, "the test's ferns are no test: a subtitle's rule clears them too: %f", ask(dlg));
            CHECK(in(askp(dlg), -5.6f, -5.45f), "the ferns on the box's edge stand in front of it: %f", askp(dlg));
            // (Link's head across its top: only the rows above a line's see it)
            fill(50.0f), put(0.30f, 0.42f, 0.69f, 0.735f, -4.0f), read(STEREO_TEXT_KEPT);
            CHECK(in(askp(dlg), -4.6f, -4.45f), "what covers the box's top stands in front of it: %f", askp(dlg));
            CHECK(ask(two) == -1.0f, "a subtitle moved for what is above it: %f", ask(two));
            // (as a subtitle: one blade, something flying by, its floor, and the sky)
            fill(50.0f), g[4 * STEREO_TEXT_COLS + 16] = near_at(-8.0f), read(STEREO_TEXT_KEPT);
            CHECK(askp(dlg) == -1.0f, "one blade moved a box: %f", askp(dlg));
            fill(50.0f), read(STEREO_TEXT_KEPT), put(0.4f, 0.6f, 0.0f, 1.0f, -8.0f), read(STEREO_TEXT_KEPT / 2 - 1);
            CHECK(askp(dlg) == -1.0f, "Navi flying by moved a box: %f", askp(dlg));
            read(3);
            CHECK(askp(dlg) < -7.5f && askp(dlg, -4.5f) == -4.5f, "what stays there, or the floor: %f", askp(dlg));
            fill(0.0f), read(STEREO_TEXT_KEPT);
            CHECK(askp(dlg) == -1.0f, "the sky has a depth: %f", askp(dlg));
        }
        // (its limit: its own, the row's below the row's most)
        CHECK(stereo_line_floor(-1.0f, 4.5f, 8.5f) == -8.5f && stereo_line_floor(-1.0f, 2.0f, 8.5f) == -3.0f && stereo_line_floor(-1.0f, 0.0f, 8.5f) == -1.0f &&
              stereo_line_floor(-1.0f, 4.4f, 4.5f) == -4.5f && stereo_line_floor(-1.0f, 4.5f, 4.5f) == -4.5f && stereo_line_floor(-1.0f, NAN, 8.5f) == -8.5f, "a subtitle's limit");
    }
    {   // (the prompts' float: still within its dead zone, nearer faster than back)
        int mv = 0;
        float p = -1.0f;
        for (int i = 0; i < 100; i++) p = stereo_float_step(p, i % 2 ? -1.3f : -0.7f, &mv);
        CHECK(p == -1.0f, "the float hunts: %f", p);
        const float out = stereo_float_step(p, -3.0f, &mv) - p;
        mv = 0;
        const float in = stereo_float_step(-3.0f, -1.0f, &mv) + 3.0f;
        CHECK(out < 0.0f && in > 0.0f && -out > 4.0f * in, "nearer %f, back %f", out, in);
        for (int i = 0; i < 300; i++) p = stereo_float_step(p, -3.0f, &mv);
        CHECK(std::fabs(p + 3.0f) < 0.06f, "the float stops at %f", p);
    }
    if (!fails) std::printf("bubbles ok\n");
    return fails ? 1 : 0;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    args = p.parse_args()
    check_source()
    with tempfile.TemporaryDirectory(prefix="stereo-bubbles-") as tmp:
        src = Path(tmp) / "fixture.cpp"
        src.write_text(FIXTURE, encoding="utf-8")
        exe = Path(tmp) / "fixture.exe"
        subprocess.run([args.cxx, "-std=c++17", "-O1", "-I", str(HEADER.parent), str(src), "-o", str(exe)], check=True, timeout=180)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
        print(r.stdout.strip())
        if r.returncode:
            raise SystemExit("the bubbles' fixture failed")
    print("ok")


if __name__ == "__main__":
    main()
