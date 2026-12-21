// eye_cam_memo (gpu/vk/eye_cam_memo.h): the right eye's camera-block decisions kept once a frame per block content. An entry
// answers only for its whole key and the same bytes; another frame, slot, program, size or one changed byte is decided again;
// a block too large is never kept; the ring replaces its oldest entry; a patched entry gives back the bytes it was given to patch.
// No game, no GPU.
#include "../gpu/vk/eye_cam_memo.h"

#include <cstdio>
#include <vector>

using mkwvk::eyecam::Entry;
using mkwvk::eyecam::Key;
using mkwvk::eyecam::kEntries;
using mkwvk::eyecam::kMaxBytes;
using mkwvk::eyecam::Memo;

namespace {
int failures = 0;
void expect(bool ok, const char* what) {
    if (!ok) std::printf("FAIL: %s\n", what), failures++;
}

Key key(uint64_t addr, uint64_t frame, uint64_t nc = 0x100) {
    Key k;
    k.addr = addr, k.n = nc, k.nc = nc, k.size = 0x300, k.prog = 0x1234, k.frame = frame, k.slot = 2;
    return k;
}

std::vector<uint8_t> bytes(uint8_t seed, size_t n = 0x100) {
    std::vector<uint8_t> b(n);
    for (size_t i = 0; i < n; i++) b[i] = (uint8_t)(seed + i * 7);
    return b;
}
}  // namespace

int main() {
    Memo memo;
    const Key k = key(0x1000, 7);
    std::vector<uint8_t> b = bytes(1);
    expect(memo.find(k, b.data()) == nullptr, "an empty memo answers nothing");

    Entry* x = memo.add(k, b.data());
    expect(x != nullptr, "a block within the size is kept");
    x->out[0] ^= 0xff, x->patched = true;   // (the caller patches its own copy)
    const Entry* hit = memo.find(k, b.data());
    expect(hit == x && hit->patched && hit->out[0] == (uint8_t)(b[0] ^ 0xff), "the same key and bytes give the kept, patched bytes");
    expect(hit && hit->src[0] == b[0], "the kept source is the bytes as given, not the patched ones");

    std::vector<uint8_t> c = b;
    c[0x80] ^= 1;
    expect(memo.find(k, c.data()) == nullptr, "one changed byte is decided again");
    expect(memo.find(key(0x1000, 8), b.data()) == nullptr, "another frame is decided again");
    Key other = k;
    other.slot = 3;
    expect(memo.find(other, b.data()) == nullptr, "another uniform slot is decided again");
    other = k, other.prog = 0x5678;
    expect(memo.find(other, b.data()) == nullptr, "another program is decided again");
    other = k, other.size = 0x400;
    expect(memo.find(other, b.data()) == nullptr, "another block size is decided again");
    other = k, other.n = 0x80;
    expect(memo.find(other, b.data()) == nullptr, "another read size is decided again");

    // (a declined block: its decision kept as it is)
    const Key d = key(0x2000, 7);
    std::vector<uint8_t> db = bytes(9);
    Entry* y = memo.add(d, db.data());
    y->patched = false;
    const Entry* dh = memo.find(d, db.data());
    expect(dh == y && !dh->patched, "a declined block answers declined");

    // (too large, or nothing to keep)
    std::vector<uint8_t> big(kMaxBytes + 0x10, 3);
    expect(memo.add(key(0x3000, 7, kMaxBytes + 0x10), big.data()) == nullptr, "a block over kMaxBytes is never kept");
    expect(memo.find(key(0x3000, 7, kMaxBytes + 0x10), big.data()) == nullptr, "and never answered");
    expect(memo.add(key(0x3000, 7, 0), big.data()) == nullptr, "an empty copy is never kept");
    std::vector<uint8_t> full(kMaxBytes, 5);
    expect(memo.add(key(0x4000, 7, kMaxBytes), full.data()) != nullptr, "a block of exactly kMaxBytes is kept");

    // (the ring: after kEntries more blocks the first are gone, the latest kept)
    for (int i = 0; i < kEntries; i++) {
        std::vector<uint8_t> r = bytes((uint8_t)i);
        memo.add(key(0x10000 + 0x100 * (uint64_t)i, 7), r.data());
    }
    expect(memo.find(k, b.data()) == nullptr, "the oldest entries are replaced");
    std::vector<uint8_t> last = bytes((uint8_t)(kEntries - 1));
    expect(memo.find(key(0x10000 + 0x100 * (uint64_t)(kEntries - 1), 7), last.data()) != nullptr, "the newest entry stays");

    if (failures) return 1;
    std::printf("eye_cam_memo: all checks passed\n");
    return 0;
}
