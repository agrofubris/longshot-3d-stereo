"""Game-free checks for stereo's shading rate matched to the output (gpu/vk/stereo_vrs.h): the rate each packing mode takes
(2x1 where the picture keeps half the columns, 1x2 where it keeps half the rows, none for full side by side), which draws
take it (an eye image of the main view's size, not the HUD's picture), and the places the renderer sets it: the extension
asked for only for such a mode, the rate dynamic state on the game's pipelines, set before a draw whenever it changes and
again after another pipeline's commands, carried by the recorder thread.

python -I -B tests/test_stereo_vrs.py [--cxx c++]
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
#include "stereo_vrs.h"
#include <cassert>
#include <cstdio>
using namespace mkwvk;

int main() {
    // the modes (vk_stereo_eyes.cpp mode_parse): off, sbs, sbs_full, xview, interlaced, interlaced_reversed, tab
    const int want[7] = {0, 1, 0, 1, 2, 2, 2};
    for (int m = 0; m <= 6; m++) assert(stereo_vrs_rate(m) == want[m]);
    assert(stereo_vrs_rate(7) == 0 && stereo_vrs_rate(8) == 0 && stereo_vrs_rate(9) == 0 && stereo_vrs_rate(-1) == 0);   // (Leia SR, HDMI frame packing, the headset: whole eyes)
    uint32_t w, h;
    stereo_vrs_size(0, &w, &h), assert(w == 1 && h == 1);
    stereo_vrs_size(1, &w, &h), assert(w == 2 && h == 1);   // (side by side: two columns a fragment)
    stereo_vrs_size(2, &w, &h), assert(w == 1 && h == 2);   // (interlaced, top and bottom: two rows)
    // which draws: an eye image of the main view's size, not the HUD's picture (picture 1280x720 here)
    assert(stereo_vrs_draw(1, true, 1280, 720, 1280, 720, false, 1280, 720, false));
    assert(!stereo_vrs_draw(0, true, 1280, 720, 1280, 720, false, 1280, 720, false));      // (no rate)
    assert(!stereo_vrs_draw(1, false, 1280, 720, 1280, 720, false, 1280, 720, false));     // (not an eye image: a mono target)
    assert(!stereo_vrs_draw(1, true, 640, 360, 1280, 720, false, 1280, 720, false));       // (a smaller buffer: bloom's)
    assert(!stereo_vrs_draw(1, true, 2200, 2200, 1280, 720, false, 1280, 720, false));     // (the shadow map's size)
    assert(!stereo_vrs_draw(1, true, 1280, 720, 1280, 720, true, 1280, 720, false));       // (the HUD's picture)
    assert(!stereo_vrs_draw(2, true, 1280, 720, 0, 0, false, 1280, 720, false));           // (no main view known yet: the first frame)
    assert(!stereo_vrs_draw(1, true, 1280, 720, 1280, 720, false, 0, 0, false));           // (no picture packed yet)
    // (the main view below the picture's size, upscaled: the packing keeps half the picture's columns, 960 of 1920 here,
    // which 2x1 over 1280 would cut to 640; at 1920 and over, 2x1 gives every column the packing keeps)
    assert(!stereo_vrs_draw(1, true, 1280, 720, 1280, 720, false, 1920, 1080, false));
    assert(stereo_vrs_draw(1, true, 1920, 1080, 1920, 1080, false, 1920, 1080, false));
    assert(stereo_vrs_draw(1, true, 2560, 1440, 2560, 1440, false, 1920, 1080, false));
    // (1x2: the rows, the same way; a main view as tall as the picture but narrower still takes 1x2)
    assert(!stereo_vrs_draw(2, true, 1920, 720, 1920, 720, false, 1920, 1080, false));
    assert(stereo_vrs_draw(2, true, 1280, 1080, 1280, 1080, false, 1920, 1080, false));
    // (what is seen through, water, glass, fog: every pixel, whatever else holds; the rows of white dots on a river's water)
    assert(!stereo_vrs_draw(1, true, 1920, 1080, 1920, 1080, false, 1920, 1080, true));
    assert(!stereo_vrs_draw(2, true, 1920, 1080, 1920, 1080, false, 1920, 1080, true));
    std::puts("ok");
    return 0;
}
"""


def source_checks():
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    main_src = (ROOT / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8")
    rec = (ROOT / "gpu/vk/vk_recorder.h").read_text(encoding="utf-8")
    work = (ROOT / "gpu/vk/vk_work.h").read_text(encoding="utf-8")
    loader = (ROOT / "gpu/vk/vk_loader.h").read_text(encoding="utf-8")
    # (the extension only for a mode that halves each eye's picture, and only the pipeline's rate)
    assert "if (stereo_eyes_vrs_wanted()) optional(VK_KHR_FRAGMENT_SHADING_RATE_EXTENSION_NAME, fsr_ext);" in main_src
    assert "fsr.primitiveFragmentShadingRate = fsr.attachmentFragmentShadingRate = VK_FALSE;" in main_src
    assert "stereo_eyes_vrs_device(fsr_ext && fsr.pipelineFragmentShadingRate);" in main_src
    # (the game's pipelines take the rate as dynamic state, only when the run sets it: mono's pipelines are unchanged)
    assert "if (stereo_eyes_vrs_rate()) dyn.push_back(VK_DYNAMIC_STATE_FRAGMENT_SHADING_RATE_KHR);" in draw
    # (set before every draw that needs another rate, and again after another pipeline's commands: the reset forgets it)
    reset = block(draw, "void reset_keeping_index() {")
    assert "vrs = -1" in reset
    d = block(draw, "void draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {")
    at = d.index("dynamic_state(cmd, s, at, topo, d.mesh && !p.fallback, p);")
    rate = d.index("const int rate = stereo_eyes_draw_rate(", at)
    assert rate < d.index("if (rate != cb.vrs) {", rate) < d.index("vkCmdSetFragmentShadingRateKHR(cmd, &size, keep);", rate)
    # (seen through: blended and writing no depth. Both: a solid thing drawn after a depth pass writes none either, and is most of
    # the scene; and the right eye's replay sets the rate noted with the draw)
    assert "const bool see_through = s.color.blend_en && !depth_writes_enabled(s, at);" in d[at:rate]
    assert "at.depth, at.width, at.height, see_through);" in d[rate:rate + 200]
    assert "rec.vrs = cb.vrs;" in draw and "if (stereo_eyes_vrs_rate() && rec.vrs >= 0 && rec.vrs != cb.vrs) {" in draw
    # (every frame's main view, not only with automatic convergence; the HUD's picture left at 1x1)
    assert "if (camera && at.depth) stereo_eyes_conv_note(at.depth, b, sizeof b);" in draw
    note = block(eyes, "void stereo_eyes_conv_note(const Texture* depth, const uint8_t* block, uint64_t n) {")
    assert "conv_auto()" not in note
    assert note.index("frame_main_w = depth->width") < note.index("if (!stereo_eyes_shifting()) return;")
    rate_fn = block(eyes, "int stereo_eyes_draw_rate(const Texture* color0, const Texture* depth, uint32_t width, uint32_t height, bool see_through) {")
    assert "packed_h, see_through))" in rate_fn
    assert "color0 && color0 == hud_picture" in rate_fn and "twin_of(t)" in rate_fn and "packed_w" in rate_fn
    pack = block(eyes, "VkImage stereo_eyes_pack(VkCommandBuffer cmd, const Texture* tex, const int crop[4], uint32_t* width,")
    # (what each eye keeps: the smaller of the picture and the window, per mode)
    assert "packed_w = std::min(W, rect.w), packed_h = il ? std::min(2 * H, rect.h) : std::min(H, rect.h);" in pack
    # (pipelines with the rate as dynamic state are other pipelines: the prepared libraries' stamp tells them apart; mono's
    # stamp unchanged. Only whether the rate is dynamic, never which rate: the modes' 2x1 and 1x2 share one preparation)
    stamp = block(draw, "uint64_t warmed_stamp(bool libraries) {")
    assert "if (stereo_eyes_vrs_rate()) {" in stamp and "const uint32_t vrs = 1;" in stamp
    assert "add(&vrs, sizeof vrs)" in stamp and "(uint32_t)stereo_eyes_vrs_rate()" not in stamp
    # (RX_VK_STEREO_VRS=0 turns it off)
    assert 'getenv("RX_VK_STEREO_VRS")' in eyes
    # (the recorder thread carries it: its call list, its packer, the work macro, the loaded function)
    assert "A(vkCmdSetFragmentShadingRateKHR)" in rec and "pk_vkCmdSetFragmentShadingRateKHR" in rec
    assert "#define vkCmdSetFragmentShadingRateKHR(...)" in work
    assert "X(vkCmdSetFragmentShadingRateKHR)" in loader


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    source_checks()
    with tempfile.TemporaryDirectory(prefix="stereo-vrs-") as tmp:
        src, exe = Path(tmp) / "vrs.cpp", Path(tmp) / "vrs.exe"
        src.write_text(TEST, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"), str(src), "-o",
                        str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("stereo shading rate: the modes' rates, the draws that take it, and where the renderer sets it checked")


if __name__ == "__main__":
    main()
