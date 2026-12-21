// SPDX-License-Identifier: GPL-3.0-or-later
// (stereo) The right eye's camera-block decisions, once a frame per block content. In the right eye every uniform block of the
// camera classes (vk_draw.cpp, `uniform_range`: the main camera block, the effects' view, mist, boxes, froxels, ...) is read as
// submitted, overlaid with the stream's uniform updates, then classified and patched by stereo_eyes_camera; a block the patch
// leaves alone was copied into the stream for nothing and the normal path bound the game's. Market_Child, a frame: ~2,400 such
// blocks, ~1,950 answered by the recording's own cache of patched copies, ~370 declined, most of them the same bytes again, and
// ~95 patched, nearly all unique (1.07 ms a frame in the path, 0.21 with this memo; the right eye's replay 0.74 ms shorter).
//
// The key is the block (address, the size the program reads, the copy's size, the block's size, the uniform slot, the program)
// and the frame (texture_frame_no: the eye separation, the convergence and the picture's projection the patch reads are the
// frame's); an entry answers only for the same bytes (memcmp of the read, overlaid copy), so a block the CPU or the GPU wrote
// in between is decided again. An entry keeps the decision and, when patched, the patched bytes, which the caller copies into
// its own stream: no stream offset outlives its recording. No Vulkan, no NvnState: tests/eye_cam_memo_test.cpp drives it.
#pragma once
#include <cstdint>
#include <cstring>
#include <memory>

namespace mkwvk::eyecam {

constexpr uint64_t kMaxBytes = 0x1000;   // (the largest block the patch reads: a light box's 0x1000)
constexpr int kEntries = 64;

struct Key {
    uint64_t addr = 0, n = 0, nc = 0, size = 0, prog = 0, frame = UINT64_MAX;
    int slot = -1;
    bool operator==(const Key& o) const {
        return addr == o.addr && n == o.n && nc == o.nc && size == o.size && prog == o.prog && frame == o.frame && slot == o.slot;
    }
};

struct Entry {
    Key key;
    bool used = false, patched = false;
    uint8_t src[kMaxBytes];   // (the block as read and overlaid)
    uint8_t out[kMaxBytes];   // (patched: the right eye's bytes)
};

/// A thread's memo: a ring of kEntries, looked up by key and bytes
class Memo {
public:
    Memo() : e_(new Entry[kEntries]) {}
    /// the entry for this key whose source bytes are src's first key.nc, or null
    const Entry* find(const Key& k, const uint8_t* src) const {
        if (k.nc == 0 || k.nc > kMaxBytes) return nullptr;
        for (int i = 0; i < kEntries; i++)
            if (e_[i].used && e_[i].key == k && std::memcmp(e_[i].src, src, k.nc) == 0) return &e_[i];
        return nullptr;
    }
    /// a new entry for this key and bytes (the oldest replaced), its out a copy of src for the caller to patch; null when the
    /// block is too large to keep
    Entry* add(const Key& k, const uint8_t* src) {
        if (k.nc == 0 || k.nc > kMaxBytes) return nullptr;
        Entry& x = e_[next_++ % kEntries];
        x.key = k, x.used = true, x.patched = false;
        std::memcpy(x.src, src, k.nc);
        std::memcpy(x.out, src, k.nc);
        return &x;
    }

private:
    std::unique_ptr<Entry[]> e_;
    unsigned next_ = 0;
};

}  // namespace mkwvk::eyecam
