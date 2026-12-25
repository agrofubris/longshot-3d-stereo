"""Game-free checks for stereo's interlacing at the window's size (gpu/vk/stereo_pack.h): the copies that put each eye's
half image into a buffer two rows a row are simulated byte by byte for window heights even and odd, windows starting on an
odd or even screen row and pictures offset in the window, and every row of the result is checked to come from the right
eye and row; plus where the renderer uses them (vk_stereo_eyes.cpp stereo_eyes_pack: five transfers, packed at the size
shown in the window).

python -I -B tests/test_stereo_pack.py [--cxx c++]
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
#include "stereo_pack.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <utility>
#include <vector>
using namespace mkwvk;

// (a texel: 4 bytes holding the eye (1 left, 2 right) and its row in the half image)
static uint32_t texel(int eye, uint32_t row) { return (uint32_t)(eye + 1) << 24 | row; }

int main() {
    const uint32_t bpp = 4;
    // HDMI 1.4's frame packing: 1080p's 1920x2205 (45 rows between) and 720p's 1280x1470 (30), to the row
    {
        const FramePacking a = stereo_frame_packing(1920, 1080, 1920, 2205), b = stereo_frame_packing(1920, 1080, 1280, 1470);
        assert(a.w == 1920 && a.eye_h == 1080 && a.gap == 45 && a.right_y() == 1125 && a.height() == 2205);
        assert(b.w == 1280 && b.eye_h == 720 && b.gap == 30 && b.right_y() == 750 && b.height() == 1470);
        // (a picture of another size still fills the signal's own rows)
        const FramePacking c = stereo_frame_packing(2560, 1440, 1920, 2205);
        assert(c.w == 1920 && c.eye_h == 1080 && c.height() == 2205);
        // (another window: the picture's size, the same proportions)
        const FramePacking d = stereo_frame_packing(1920, 1080, 1920, 1080), e = stereo_frame_packing(1280, 720, 0, 0);
        assert(d.w == 1920 && d.eye_h == 1080 && d.gap == 45 && e.eye_h == 720 && e.gap == 30);
        assert(stereo_frame_packed_window(1920, 2205) && stereo_frame_packed_window(1280, 1470));
        for (const auto& s : {std::pair<uint32_t, uint32_t>{1920, 1080}, {3840, 2160}, {3840, 1080}, {1920, 2160}, {1920, 2204}, {1920, 2206},
                              {1919, 2205}, {1280, 2205}, {1920, 1470}, {0, 0}, {0, 2205}, {1920, 0}})
            assert(!stereo_frame_packed_window(s.first, s.second));
    }
    for (uint32_t h : {720u, 721u, 1u, 2u, 3u, 1080u})
        for (int mode : {4, 5})
            for (uint32_t window_row : {0u, 1u})
                for (uint32_t rect_y : {0u, 1u, 60u, 61u}) {
                    const uint32_t w = 5, hh = stereo_interlace_half_height(h);
                    const uint32_t right = stereo_interlace_right_parity(mode, window_row, rect_y);
                    // (the eyes' half images, and the buffer the copies fill: vkCmdCopyImageToBuffer's rules)
                    std::vector<uint32_t> half[2], buf((size_t)w * h, 0);
                    for (int e = 0; e < 2; e++)
                        for (uint32_t r = 0; r < hh; r++)
                            for (uint32_t x = 0; x < w; x++) half[e].push_back(texel(e, r));
                    for (int e = 0; e < 2; e++) {
                        const InterlaceCopy c = stereo_interlace_copy(e, right, w, h, bpp);
                        assert(c.offset % bpp == 0 && c.row_length >= w && c.rows <= hh);
                        for (uint32_t r = 0; r < c.rows; r++) {
                            const uint64_t at = c.offset / bpp + (uint64_t)r * c.row_length;
                            assert(at + w <= buf.size());   // (within the buffer: the region's last texel too)
                            std::memcpy(&buf[at], &half[e][(size_t)r * w], w * bpp);
                        }
                    }
                    // (every row: the right eye's on its parity, the left's on the other, each the half's row r / 2; the
                    // screen row of the right eye's rows is odd for interlaced, even for reversed)
                    for (uint32_t r = 0; r < h; r++) {
                        const int eye = (r & 1u) == right ? 1 : 0;
                        for (uint32_t x = 0; x < w; x++) assert(buf[(size_t)r * w + x] == texel(eye, r / 2));
                        if (eye == 1) assert(((window_row + rect_y + r) & 1u) == (mode == 4 ? 1u : 0u));
                    }
                }
    // (the right eye's move at the packing: shift of the W columns shown, scaled to the region the eye fills; nothing with no
    // move or no picture. Side by side at 1280: a 38-column move is 19 in the half; interlaced into a 1920-wide window, 57)
    assert(stereo_move_in(0, 1280, 640) == 0 && stereo_move_in(38, 0, 640) == 0);
    assert(stereo_move_in(38, 1280, 640) == 19 && stereo_move_in(38, 1280, 1920) == 57 && stereo_move_in(38, 1280, 1280) == 38);
    // (a column c of the right eye's picture (c < W - shift) lands where c + shift would without the move, to within a texel)
    for (uint32_t W : {1280u, 1920u, 1281u})
        for (int32_t shift : {1, 38, 58})
            for (int32_t dw : {640, 960, 1920, 2560}) {
                const int32_t off = stereo_move_in(shift, W, dw);
                for (uint32_t c = 0; c + (uint32_t)shift < W; c += 97) {
                    const double moved = off + (double)c * (dw - off) / (double)(W - (uint32_t)shift);
                    const double want = (double)(c + (uint32_t)shift) * dw / W;
                    assert(moved - want < 1.0 && want - moved < 1.0);
                }
            }
    std::puts("ok");
    return 0;
}
"""


def source_checks():
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    pack = block(eyes, "VkImage stereo_eyes_pack(VkCommandBuffer cmd, const Texture* tex, const int crop[4], uint32_t* width,")
    # (packed at the size the present shows it, worked out as the present does)
    assert "rect = present_rect(W, H, whole, dev.swap_extent.width, dev.swap_extent.height, aspect);" in pack
    assert "if (bpp && rect.w && rect.h) PW = rect.w, PH = rect.h;" in pack
    assert "if (height) *height = PH;" in pack
    # (the rows' arithmetic from stereo_pack.h, the parity counted from the window's first row and the picture's offset)
    assert "stereo_interlace_right_parity(mode, (uint32_t)stereo_window_row_parity(), rect.y)" in pack
    assert "const InterlaceCopy ic = stereo_interlace_copy(e, first, rw, rh, bpp);" in pack
    assert "if (!ic.rows) continue;" in pack   # (Vulkan: no copy of zero rows)
    # (five transfers: two scalings into the halves, two copies into the buffer, one into the picture; no copy region a row)
    il = pack[pack.index("if (il && bpp) {"):pack.index("} else if (il) {")]
    # (the halves scaled by pack_eye: the filter, or that one linear blit: tests/test_stereo_scale.py)
    assert il.count("pack_eye(cmd, tex, e && w, e ? right_img : left_img, il_half[e], b);") == 1
    assert il.count("vkCmdBlitImage(") == 0 and il.count("vkCmdCopyImageToBuffer(cmd, il_half[e].image") == 1
    assert il.count("vkCmdCopyBufferToImage(") == 1 and "rows.push_back" not in il
    # (symmetric stereo-window crop: left eye [shift..W], right eye [0..W-shift], vertical crop vcrop, zero black margin;
    # 2D mono screens packed identically into both eyes with shift = 0)
    # (a movie frame whose sidecar carries both eyes is not shifted either: its disparity is the encoded one)
    assert "const bool movie = movie_st.frame_on;" in pack
    assert "const int32_t shift = stereo_pack_whole(movie, mono_pair, hud_windowed) ? 0 : std::clamp(window_shift_pixels(W), 0, (int32_t)W - 1);" in pack
    assert "b.srcOffsets[0] = e ? r_src0 : l_src0;" in il
    assert "b.srcOffsets[1] = e ? r_src1 : l_src1;" in il
    assert "lb.srcOffsets[0] = l_src0, lb.srcOffsets[1] = l_src1;" in pack
    assert "rb.srcOffsets[0] = r_src0, rb.srcOffsets[1] = r_src1;" in pack
    assert "a.srcOffsets[0] = swap ? r_src0 : l_src0;" in pack and "c.srcOffsets[0] = swap ? l_src0 : r_src0;" in pack
    # (HDMI frame packing, mode 8: the packed picture is the layout's, the gap black, each eye's shared window whole into its own rows,
    # the left on top; shown at its own shape, never the game's)
    eyes_src = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    pack_fn = block(eyes_src, "VkImage stereo_eyes_pack(VkCommandBuffer cmd, const Texture* tex, const int crop[4], uint32_t* width,")
    assert "stereo_frame_packing(W, H, dev.swap_extent.width, dev.swap_extent.height);" in pack_fn
    assert "PW = fp.w, PH = fp.height();" in pack_fn
    fp = pack_fn[pack_fn.index("} else if (mode == 8) {"):]
    fp = fp[:fp.index("} else {")]
    assert fp.index("black(pack_image.image);") < fp.index("full_barrier(") < fp.index("pack_eye(")
    assert "b.srcOffsets[0] = e ? r_src0 : l_src0, b.srcOffsets[1] = e ? r_src1 : l_src1;" in fp
    assert "const int32_t y = e ? (int32_t)fp.right_y() : 0;" in fp
    assert "b.dstOffsets[0] = {0, y, 0}, b.dstOffsets[1] = {(int32_t)fp.w, y + (int32_t)fp.eye_h, 1};" in fp
    assert "pack_eye(cmd, tex, e && w, e ? right_img : left_img, pack_image, b);" in fp
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    assert "!leia::fills_window(src) && stereo_eyes_mode() != 8 && host" in replay
    # (the VR Headset, mode 9: the pair at full size; the headset gets all of it as a pair, the window its left half; the VR Headset row
    # beside a monitor's mode is this mode; the separation held to the eyes' own distance on the screen the rows give, in this mode alone)
    assert "const bool full_pair = mode == 2 || mode == 7 || mode == 9;" in pack_fn
    assert "if (stereo_eyes_mode() == 9) packed_crop[2] /= 2;" in replay
    assert "headset::present(r.cmd, {src, sw, sh, 1, crop, packed && stereo_eyes_mode() == 9}, value);" in replay
    mode_fn = block(eyes_src, "int stereo_eyes_mode() {")
    assert "if (!asked || asked == 9 || !settings_start().headset) return asked;" in mode_fn and "return 9;" in mode_fn
    k_fn = block(eyes_src, "float eye_k_setting() {")
    assert k_fn.index("if (stereo_eyes_mode() != 9) return k;") < k_fn.index("headset_rules::depth_held(k, headset_limit());")
    assert "headset_rules::screen_width(now.stereo_headset_size, headset_rules::screen_metres(now.stereo_headset_distance));" in block(eyes_src, "float headset_width() {")
    assert "float headset_limit() { return headset_rules::depth_limit(headset::eyes_apart(), headset_width()); }" in eyes_src
    assert "return stereo_eyes_mode() == 9 ? std::min(pct, headset_limit() * 100.0f) : pct;" in eyes_src   # (the HUD behind the screen)
    assert "if (mode == 9 && movie && !mono_pair) {" in pack_fn and "l_src1.x -= in, r_src0.x += in;" in pack_fn
    pad = (ROOT / "host/headset_pad.c").read_text(encoding="utf-8")
    assert "HOS_SETTING_START(headset, 0) != 0 || HOS_SETTING_START(stereo, 0) == 9" in pad
    xr = (ROOT / "gpu/vk/vk_headset.cpp").read_text(encoding="utf-8")
    assert "return settings_start().headset != 0 || stereo_eyes_mode() == 9;" in xr
    frame = block(xr, "bool frame() {")
    assert "XR_EYE_VISIBILITY_LEFT, right.eyeVisibility = XR_EYE_VISIBILITY_RIGHT, right.subImage.imageArrayIndex = 1;" in frame
    assert "ei.layerCount = shown;" in frame and "const uint32_t shown = s.screen.layers == 2 ? 2 : 1;" in frame
    rows = (ROOT / "game/mods/graphics/mod.toml").read_text(encoding="utf-8")
    assert '"Leia SR (eye tracking)", "HDMI frame packing", "VR Headset"]' in rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    source_checks()
    with tempfile.TemporaryDirectory(prefix="stereo-pack-") as tmp:
        src, exe = Path(tmp) / "pack.cpp", Path(tmp) / "pack.exe"
        src.write_text(TEST, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"), str(src), "-o",
                        str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("stereo pack: interlacing's rows, parities and buffer copies, and the right eye's move, checked")


if __name__ == "__main__":
    main()
