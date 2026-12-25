"""Game-free: the overlays in a split stereo mode (gpu/vk/stereo_overlay.h, the stereo port's): the start-up screen, the
menus and the mods' HUDs drawn once in each eye's place, not cut in two over the whole window.

- side by side and cross-view split the picture's place into a left and a right half, top and bottom into a top and a
  bottom one, each laid out at the size it is seen at (the picture's shape: 1920 x 1080 for a 16:9 game in either half
  of a 1920 x 1080 window); full side by side the same, each eye's half seen as it is;
- with nothing under them (the start-up screen) the whole window is split; the interlaced modes, Leia SR and Off keep
  them whole (n 0);
- a letterboxed picture's place is split, not the window's;
- the pointer over either half lands at the same place of the layout, one over a bar at the nearer half's edge, and with
  no split it is left alone;
- the painter draws through it (vk_paint.cpp's draw takes the places; record_overlays draws each frame at the size UI
  laid it out for, the frame's own: a frame of an earlier size is scaled into the places, never cut),
  the present sets them (vk_replay.cpp), and the pointer is mapped (vk_ui.cpp).

python -I -B tests/test_stereo_overlay.py [--cxx g++]
"""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"

FIXTURE = r"""
#include "stereo_overlay.h"
#include <array>
#include <cstdio>
using namespace mkwvk;
static int bad = 0;
#define CHECK(c, what) do { if (!(c)) { std::printf("FAIL: %s\n", what); bad = 1; } } while (0)
static bool eq(const OverlayRect& r, int x, int y, unsigned w, unsigned h) { return r.x == x && r.y == y && r.w == w && r.h == h; }
int main() {
    const double a = 1920.0 / 1080.0;
    OverlayTargets t = stereo_overlay_targets(1, 0, 0, 1920, 1080, a, 1920, 1080);
    CHECK(t.n == 2 && eq(t.eye[0], 0, 0, 960, 1080) && eq(t.eye[1], 960, 0, 960, 1080), "sbs: left and right halves");
    CHECK(t.layout_w == 1920 && t.layout_h == 1080, "sbs: laid out at the picture's 1920 x 1080");
    t = stereo_overlay_targets(3, 0, 0, 1920, 1080, a, 1920, 1080);
    CHECK(t.n == 2 && eq(t.eye[1], 960, 0, 960, 1080), "cross-view: the same halves");
    t = stereo_overlay_targets(6, 0, 0, 1920, 1080, a, 1920, 1080);
    CHECK(t.n == 2 && eq(t.eye[0], 0, 0, 1920, 540) && eq(t.eye[1], 0, 540, 1920, 540), "tab: top and bottom halves");
    CHECK(t.layout_w == 1920 && t.layout_h == 1080, "tab: laid out at 1920 x 1080");
    t = stereo_overlay_targets(2, 0, 0, 3840, 1080, a, 3840, 1080);
    CHECK(t.n == 2 && eq(t.eye[0], 0, 0, 1920, 1080) && eq(t.eye[1], 1920, 0, 1920, 1080), "full sbs: each eye's 1920");
    CHECK(t.layout_w == 1920 && t.layout_h == 1080, "full sbs: each eye's half seen as it is");
    t = stereo_overlay_targets(2, 0, 0, 1920, 1080, a, 1920, 1080);
    CHECK(t.layout_w == 1920 && t.layout_h == 1080, "full sbs in a 16:9 window: the halves squeezed, laid out at 16:9");
    t = stereo_overlay_targets(1, 0, 0, 0, 0, a, 1920, 1080);
    CHECK(t.n == 2 && eq(t.eye[0], 0, 0, 960, 1080), "nothing under them: the window is split");
    t = stereo_overlay_targets(1, 0, 60, 1920, 960, 2.0, 1920, 1080);
    CHECK(t.n == 2 && eq(t.eye[0], 0, 60, 960, 960) && eq(t.eye[1], 960, 60, 960, 960), "a letterboxed picture's place");
    // HDMI frame packing (8): each eye's own rows of the signal, none in the gap, laid out at the eye's size
    for (const auto& s : {std::array<uint32_t, 4>{1920, 2205, 1080, 1125}, std::array<uint32_t, 4>{1280, 1470, 720, 750}}) {
        const OverlayTargets p = stereo_overlay_targets(8, 0, 0, s[0], s[1], s[0] * 49.0 / 24.0 / s[1], s[0], s[1]);
        CHECK(p.n == 2 && p.eye[0].y == 0 && p.eye[0].h == s[2] && p.eye[1].y == (int32_t)s[3] && p.eye[1].h == s[2], "frame packing: the eyes' rows");
        CHECK(p.eye[0].w == s[0] && p.eye[1].w == s[0] && p.layout_w == s[0] && p.layout_h == s[2], "frame packing: at the eye's size");
    }
    for (int mode : {0, 4, 5, 7, 9})   // (9, the headset: the window shows the left eye alone)
        CHECK(stereo_overlay_targets(mode, 0, 0, 1920, 1080, a, 1920, 1080).n == 0, "interlaced, Leia SR and Off: whole");
    CHECK(stereo_overlay_targets(1, 0, 0, 1920, 1080, a, 0, 0).n == 0, "no window: whole");

    t = stereo_overlay_targets(1, 0, 0, 1920, 1080, a, 1920, 1080);
    int x = 480, y = 540, x2 = 1440, y2 = 540;
    CHECK(stereo_overlay_pointer(t, &x, &y) && x == 960 && y == 540, "the left half's middle: the layout's");
    CHECK(stereo_overlay_pointer(t, &x2, &y2) && x2 == 960 && y2 == 540, "the right half's middle: the same place");
    x = 959, y = 0;
    CHECK(stereo_overlay_pointer(t, &x, &y) && x == 1918 && y == 0, "the left half's last column");
    x = 1919, y = 1079;
    CHECK(stereo_overlay_pointer(t, &x, &y) && x == 1918 && y == 1079, "the right half's corner, inside the layout");
    t = stereo_overlay_targets(1, 0, 60, 1920, 960, 2.0, 1920, 1080);
    x = 100, y = 10;
    CHECK(stereo_overlay_pointer(t, &x, &y) && y == 0, "over the bar above: the half's top edge");
    t = stereo_overlay_targets(6, 0, 0, 1920, 1080, a, 1920, 1080);
    x = 960, y = 810;
    CHECK(stereo_overlay_pointer(t, &x, &y) && x == 960 && y == 540, "tab: the bottom half's middle");
    OverlayTargets none;
    x = 5, y = 7;
    CHECK(!stereo_overlay_pointer(none, &x, &y) && x == 5 && y == 7, "no split: the pointer left alone");
    if (!bad) std::printf("PASS\n");
    return bad;
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default=os.environ.get("CXX", "g++"))
    args = p.parse_args()
    failed = []
    paint = (VK / "vk_paint.cpp").read_text(encoding="utf-8")
    tick = (VK / "settings" / "tick.cpp").read_text(encoding="utf-8")
    replay = (VK / "vk_replay.cpp").read_text(encoding="utf-8")
    ui = (VK / "vk_ui.cpp").read_text(encoding="utf-8")
    if "const OverlayTargets* eyes = nullptr) {" not in paint or "draw(cmd, frame, eyes->layout_w, eyes->layout_h" not in paint:
        failed.append("vk_paint.cpp's draw takes the eyes' places, record_to draws the frame at their layout size")
    if "if (!ui::begin(lw, lh)) return;" not in tick or "eyes.layout_w = lw, eyes.layout_h = lh;" not in tick:
        failed.append("record_overlays draws the frame at the size UI laid it out for")
    if "if (frame && frame->width && frame->height) ui::set_laid_out(frame->width, frame->height);" not in ui:
        failed.append("vk_ui.cpp keeps the size each frame was laid out for (UI lays out on its own thread)")
    if "const bool placed = eyes && (eyes->n == 1 || eyes->n == 2);" not in paint:
        failed.append("the painter draws a frame of another size scaled into one place too")
    at = replay.find("ui::set_overlay_targets(")
    if at < 0 or at > replay.find("record_overlays(f.cmd, index", at):
        failed.append("the present sets the overlays' places before it records them")
    if ui.count("stereo_overlay_pointer(eyes,") != 2:
        failed.append("vk_ui.cpp maps the pointer and the wheel's place")
    with tempfile.TemporaryDirectory(prefix="stereo-overlay-") as tmp:
        tmp = Path(tmp)
        cpp, exe = tmp / "fixture.cpp", tmp / ("fixture.exe" if sys.platform == "win32" else "fixture")
        cpp.write_text(FIXTURE, encoding="utf-8")
        r = subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Werror", "-I" + str(VK), str(cpp), "-o", str(exe)],
                           capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("FAIL: stereo_overlay.h does not compile alone:\n" + r.stdout + r.stderr)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        print(r.stdout, end="")
        if r.returncode:
            failed.append("stereo_overlay.h's places or pointer")
    if failed:
        raise SystemExit("FAIL: " + "; ".join(failed))


if __name__ == "__main__":
    main()
