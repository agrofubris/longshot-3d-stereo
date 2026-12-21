// (stereo) Interlacing at the window's size (vk_stereo_eyes.cpp stereo_eyes_pack): each eye scaled into a half-height image,
// then copied into a buffer two rows a row, so its rows land on every other row of the packed picture, and the buffer into
// the picture. The arithmetic, game-free: tests/test_stereo_pack.py
#pragma once
#include <cmath>
#include <cstdint>

namespace mkwvk {

/// The parity of the packed picture's rows the right eye takes. Interlaced (mode 4) puts the right eye on the screen's odd
/// rows, reversed (mode 5) on its even ones; the picture's row r is the screen's row window_row + rect_y + r, so the
/// parity counts from there (window_row: the parity of the window's first row on the screen)
inline uint32_t stereo_interlace_right_parity(int mode, uint32_t window_row, uint32_t rect_y) {
    return ((mode == 4 ? 1u : 0u) + window_row + rect_y) & 1u;
}

/// The height of each eye's half image: the rows of the more numerous parity
inline uint32_t stereo_interlace_half_height(uint32_t height) { return (height + 1) / 2; }

/// One eye's copy from its half image into the buffer (vkCmdCopyImageToBuffer's region): where its first row goes, the
/// buffer's row length in texels (two rows: every other row) and how many rows it gives. eye: 0 left, 1 right
struct InterlaceCopy {
    uint64_t offset;      // (bytes)
    uint32_t row_length;  // (texels)
    uint32_t rows;
};
inline InterlaceCopy stereo_interlace_copy(int eye, uint32_t right_parity, uint32_t width, uint32_t height, uint32_t bpp) {
    const uint32_t parity = eye ? right_parity : 1u - right_parity;
    return {(uint64_t)parity * width * bpp, 2 * width, parity ? height / 2 : stereo_interlace_half_height(height)};
}

/// (the right eye's move at the packing, stereo_math.h stereo_pair_shift) Where the right eye's picture starts in a region dw
/// texels wide that shows the W columns of what the game shows: the move, shift of those columns, scaled to the region. Its
/// source then ends shift columns short of W (they leave at the right edge) and the region's first columns stay black
inline int32_t stereo_move_in(int32_t shift, uint32_t W, int32_t dw) {
    return W ? (int32_t)std::lround((double)shift * (double)dw / (double)W) : 0;
}

/// (the packing's filter, shaders/stereo_scale.comp) Whether an eye's picture, src texels of it shown in dst of the packed one,
/// grows along either side: the window's crop (pair_shift_pixels) is stretched back to the picture's size, 3 to 6 % each way,
/// and the linear filter softened every texel of it. Such a side is made with Catmull-Rom; one that shrinks or keeps its
/// size stays what a linear blit makes
inline bool stereo_pack_grows(int32_t src_w, int32_t src_h, int32_t dst_w, int32_t dst_h) { return dst_w > src_w || dst_h > src_h; }

/// stereo_scale.comp's push constants: the part of the eye's picture shown, and where it goes in the packed one (texels)
struct StereoScale {
    int32_t src_at[2], src_size[2], dst_at[2], dst_size[2];
};

}  // namespace mkwvk
