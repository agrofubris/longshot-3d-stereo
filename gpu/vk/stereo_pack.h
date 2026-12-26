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

/// Whether what is drawn on the picture now stays where the game draws it, out of the window the eyes share: no 3D camera has
/// run in this frame nor in the last one (last_flat), or a movie's sidecar gives the eyes (movie). Such a frame is packed
/// whole, alike in both eyes. The pause menu's frames are told from it by the cameras of its 3D models, this frame's or the
/// last's: they may be drawn after its first pane. (Once a game had been played, a movie with no sidecar, the title and the
/// loading screens were drawn as a menu's panes, in the window, and packed whole: smaller, the more the wider the separation,
/// and to the right in both eyes: masterotaku's report, 2026-12-22)
inline bool stereo_flat_frame(bool last_flat, uint64_t cameras, bool movie) { return movie || (last_flat && !cameras); }

/// Whether a picture is packed whole, both eyes' windows all of it: a movie's sidecar, and a picture with no right eye (mono)
/// none of whose panes were put in the window (windowed). Some are in the first frame after the last camera's
inline bool stereo_pack_whole(bool movie, bool mono, bool windowed) { return movie || (mono && !windowed); }

/// (the packing's filter, shaders/stereo_scale.comp) Whether an eye's picture, src texels of it shown in dst of the packed one,
/// grows along either side: the window's crop (pair_shift_pixels) is stretched back to the picture's size, 3 to 6 % each way,
/// and the linear filter softened every texel of it. Such a side is made with Catmull-Rom
inline bool stereo_pack_grows(int32_t src_w, int32_t src_h, int32_t dst_w, int32_t dst_h) { return dst_w > src_w || dst_h > src_h; }

/// stereo_scale.comp's push constants: the part of the eye's picture shown, and where it goes in the packed one (texels)
struct StereoScale {
    int32_t src_at[2], src_size[2], dst_at[2], dst_size[2];
};
/// Whether a side shrinks by no whole number: made with Lanczos-3 as wide as the step, as the linear filter's two texels left bands on
/// the screen (the crop's 1048 rows into 540). A side that keeps its size or shrinks by a whole number (no crop: a movie, a flat frame)
/// stays what a linear blit makes. The shader's own rule: `uneven`
inline bool stereo_pack_uneven(int32_t src, int32_t dst) { return dst > 0 && dst < src && src % dst != 0; }
/// The dispatches an eye's scaling takes: one, or two through a picture between, the uneven side first, when the other side changes too
inline int stereo_pack_steps(const StereoScale& p, StereoScale step[2]) {
    const bool x = stereo_pack_uneven(p.src_size[0], p.dst_size[0]), y = stereo_pack_uneven(p.src_size[1], p.dst_size[1]);
    step[0] = p;
    if ((!x && !y) || (y ? p.src_size[0] == p.dst_size[0] : p.src_size[1] == p.dst_size[1])) return 1;
    const int32_t w = y ? p.src_size[0] : p.dst_size[0], h = y ? p.dst_size[1] : p.src_size[1];
    step[0] = {{p.src_at[0], p.src_at[1]}, {p.src_size[0], p.src_size[1]}, {0, 0}, {w, h}};
    step[1] = {{0, 0}, {w, h}, {p.dst_at[0], p.dst_at[1]}, {p.dst_size[0], p.dst_size[1]}};
    return 2;
}

/// (HDMI frame packing, mode 8) HDMI 1.4's 3D signal, as a 3D Blu-ray's: the left eye's whole picture, a gap, the right eye's
/// under it. 1920x2205 is 1080 rows, 45 and 1080; 1280x1470 is 720, 30 and 720: in both 24, 1 and 24 parts of 49
struct FramePacking {
    uint32_t w, eye_h, gap;   // (each eye w x eye_h)
    uint32_t height() const { return 2 * eye_h + gap; }
    uint32_t right_y() const { return eye_h + gap; }
};
/// Whether a window is that signal's size: 49 parts high, 24 of them a 16:9 eye of its width
inline bool stereo_frame_packed_window(uint32_t w, uint32_t h) {
    return w && h && h % 49 == 0 && (uint64_t)w * 9 == (uint64_t)(h / 49 * 24) * 16;
}
/// The packed picture's layout for eyes of W x H shown in a window: the window's own rows when it is the signal's size, so
/// the present copies it 1:1 and the gap falls where the display cuts; else at the picture's size, the gap in proportion
inline FramePacking stereo_frame_packing(uint32_t W, uint32_t H, uint32_t window_w, uint32_t window_h) {
    if (stereo_frame_packed_window(window_w, window_h)) return {window_w, window_h / 49 * 24, window_h / 49};
    return {W, H, (H + 12) / 24};
}

}  // namespace mkwvk
