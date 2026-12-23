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
#include <vector>
using namespace mkwvk;

// (a texel: 4 bytes holding the eye (1 left, 2 right) and its row in the half image)
static uint32_t texel(int eye, uint32_t row) { return (uint32_t)(eye + 1) << 24 | row; }

int main() {
    const uint32_t bpp = 4;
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
