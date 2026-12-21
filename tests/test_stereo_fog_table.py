#!/usr/bin/env python3
"""The right eye's fog skips its cells by its own tile depths (HOS_STEREO_FOG_TABLE, gpu/vk/vk_stereo_eyes.cpp
stereo_eyes_fog_table_in and _out, gpu/vk/vk_draw.cpp fog_cull_copy).

Program 3018813b775edcb6 writes a table of tile depths into the scene buffer, for each eye; the right eye's is put back to
the left eye's after it, so the right eye's fog (ee7764a6b1ef459c) had the left eye's, or tiles read as infinitely far
(HOS_STEREO_FOG_CULL: then smoke by a wall in a dark place is grey in the right eye). The fog reads the tiles by the
buffer's address and only bias and scale through its binding, so a table in the copy bound for it is never read.

The real functions are cut out and compiled against a command buffer that runs its copies at once on byte arrays, and the
fog is played as the program reads: what each eye's fog is given, what the game is left with. A copy that follows another
with no barrier between, where one writes what the other touches, fails. No game or GPU is needed.

python -I -B tests/test_stereo_fog_table.py [--cxx g++]
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


def block(source, marker):
    if source.count(marker) != 1:
        raise SystemExit("Expected exactly one " + marker)
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


HARNESS = r'''
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <mutex>
#include <utility>
#include <vector>
#include "@MATH@"
using VkDeviceSize = uint64_t;
struct FakeBuffer { std::vector<uint8_t> b; };
using VkBuffer = FakeBuffer*;
using VmaAllocation = void*;
using VkBufferUsageFlags = uint32_t;
constexpr VkBufferUsageFlags VK_BUFFER_USAGE_STORAGE_BUFFER_BIT = 1, VK_BUFFER_USAGE_TRANSFER_DST_BIT = 2;
#define VK_NULL_HANDLE nullptr
struct VkCommandBuffer {};
struct VkBufferCopy { VkDeviceSize srcOffset, dstOffset, size; };
struct VkDescriptorBufferInfo { VkBuffer buffer; VkDeviceSize offset, range; };
struct Range { VkBuffer buffer; VkDeviceSize offset, size; };
struct Scratch { VkBuffer buffer = nullptr; VkDeviceSize size = 0; };
struct GprofSpan { GprofSpan(VkCommandBuffer, const char*) {} };

int failures = 0;
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), failures++; } while (0)

struct Touch { VkBuffer b; VkDeviceSize at, n; bool write; };
std::vector<Touch> since;   // (since the last barrier)
void touch(VkBuffer b, VkDeviceSize at, VkDeviceSize n, bool write) {
    for (const Touch& t : since)
        if (t.b == b && (t.write || write) && at < t.at + t.n && t.at < at + n) std::printf("FAIL: no barrier\n"), failures++;
    since.push_back({b, at, n, write});
}
void full_barrier(VkCommandBuffer, const char*) { since.clear(); }
uint64_t copied = 0;
void vkCmdCopyBuffer(VkCommandBuffer, VkBuffer s, VkBuffer d, uint32_t, const VkBufferCopy* c) {
    CHECK(c->srcOffset + c->size <= s->b.size() && c->dstOffset + c->size <= d->b.size());
    touch(s, c->srcOffset, c->size, false), touch(d, c->dstOffset, c->size, true);
    std::memcpy(d->b.data() + c->dstOffset, s->b.data() + c->srcOffset, c->size);
    copied += c->size;
}
void vkCmdFillBuffer(VkCommandBuffer, VkBuffer d, VkDeviceSize at, VkDeviceSize n, uint32_t v) {
    CHECK(n == 4 && at + n <= d->b.size());
    touch(d, at, n, true);
    std::memcpy(d->b.data() + at, &v, 4);
}
std::deque<FakeBuffer> pool;
bool create_device_buffer(VkDeviceSize n, VkBufferUsageFlags, VkBuffer& b, VmaAllocation&) {
    pool.push_back({std::vector<uint8_t>(n, 0xee)});
    b = &pool.back();
    return true;
}
bool create_buffer(VkDeviceSize, VkBufferUsageFlags, bool, VkBuffer&, VmaAllocation&, void**) { return false; }
int scratch_left = 1000;
bool take_scratch(VkDeviceSize n, Scratch& out) {
    if (!scratch_left) return false;
    scratch_left--;
    pool.push_back({std::vector<uint8_t>(n, 0xee)});
    out.buffer = &pool.back(), out.size = n;
    return true;
}
template <class... A> void logf(const char*, A...) {}
uint64_t cur_frame = 7;
uint64_t texture_frame_no() { return cur_frame; }
bool stereo_eye_right = false;
std::vector<Range> pre_left;
VkBuffer pre_in = nullptr, post_in = nullptr;

// PRODUCTION

constexpr uint64_t TABLE = 0x3018813b775edcb6ull, FOG = 0xee7764a6b1ef459cull, OTHER = 0x7984161db3e053b5ull;
constexpr VkDeviceSize AT = 0x100, SIZE = 0x3980;   // (the scene buffer's place in the one that holds it)
FakeBuffer guest, guest2;
void put(FakeBuffer& b, VkDeviceSize at, float v) { std::memcpy(b.b.data() + at, &v, 4); }
float get(const FakeBuffer& b, VkDeviceSize at) { float v; std::memcpy(&v, b.b.data() + at, 4); return v; }
void fresh(FakeBuffer& b) {
    b.b.assign(AT + SIZE + 0x80, 0x11);
    put(b, AT, 0.5f), put(b, AT + 0x18, 2.0f);   // (bias, scale)
}
// (a tile's two depths as the table program writes them: the nearest, then the farthest; and its own words past the table)
void shade_table(FakeBuffer& b, float far_depth) {
    touch(&b, AT, SIZE, true);
    for (int i = 0; i < 576; i++) put(b, AT + 0x240 + i * 8, far_depth / 2), put(b, AT + 0x244 + i * 8, far_depth + (float)i);
    for (int i = 0; i < 576; i++) put(b, AT + 0x1570 + i * 4, far_depth);
}
// (the depth the guest's table holds: every tile and what the program writes beside them; -1 mixed)
float table_of(const FakeBuffer& b) {
    const float v = get(b, AT + 0x244);
    for (int i = 0; i < 576; i++)
        if (get(b, AT + 0x240 + i * 8) != v / 2 || get(b, AT + 0x244 + i * 8) != v + (float)i || get(b, AT + 0x1570 + i * 4) != v) return -1;
    return v;
}
// What one eye's fog is given, as ee7764a6 reads it: bias and scale through the binding, the tiles at the buffer's address
// (the guest's, whatever is bound). INFINITY: no cell skipped; else the table's depth, -1 a mixed one
float fog_reads(FakeBuffer& b, const VkDescriptorBufferInfo& bound) {
    touch(bound.buffer, bound.offset, bound.range, false), touch(&b, AT, SIZE, false);
    const float bias = get(*bound.buffer, bound.offset), scale = get(*bound.buffer, bound.offset + 0x18);
    if (scale == 0.0f && bias > 1e38f) return INFINITY;
    if (bias != 0.5f || scale != 2.0f) return -2;
    const float v = get(b, AT + 0x244);
    for (int i = 0; i < 576; i++)
        if (get(b, AT + 0x244 + i * 8) != v + (float)i) return -1;
    return v;
}
// One dispatch in both eyes, in eye_close's order (source_checks holds it to that). Its own run by `key`
struct Seen { float left = 0, right = 0; };
Seen dispatch(uint64_t key, FakeBuffer& b, float l, float r, bool right_runs = true, std::vector<Range> writes = {}) {
    VkCommandBuffer cmd;
    Seen seen;
    const VkDescriptorBufferInfo whole{&b, AT, SIZE};
    full_barrier(cmd, "");
    if (key != FOG && writes.empty()) writes = {{&b, AT, SIZE}};
    if (key == STEREO_FOG_TABLE_PROG) NEW_TABLE   // (stereo_eyes_dispatch_left's own line)
    if (!writes.empty()) {   // (stereo_eyes_dispatch_left: the storage as it was)
        VkDeviceSize total = 0, at = 0;
        for (const Range& w : writes) total += (w.size + 15) & ~VkDeviceSize{15};
        pool.push_back({std::vector<uint8_t>(total, 0xee)});
        for (const Range& w : writes) std::memcpy(pool.back().b.data() + at, w.buffer->b.data() + w.offset, w.size), at += (w.size + 15) & ~VkDeviceSize{15};
        pre_left = writes, pre_in = &pool.back();
    }
    left_dispatch = key;
    if (key == FOG) {
        VkDescriptorBufferInfo bound = whole;
        if (fog_cull_mode() == 2) fog_pending = FogCullPending{true, 0, &b, AT, SIZE, 0}, fog_cull_copy(cmd, bound);
        seen.left = fog_reads(b, bound);
    } else shade_table(b, l);
    full_barrier(cmd, "");
    stereo_eye_right = true;
    stereo_eyes_right_inputs(cmd);
    if (right_runs) {
        if (key == FOG) {
            VkDescriptorBufferInfo bound = whole;
            if (fog_cull_mode()) fog_pending = FogCullPending{true, 0, &b, AT, SIZE, 0}, fog_cull_copy(cmd, bound);
            CHECK(!fog_pending.on);
            seen.right = fog_reads(b, bound);
        } else shade_table(b, r);
        stereo_eyes_dispatch_right(key);
    }
    stereo_eyes_fog_table_out(cmd);
    right_dispatch = 0;   // (stereo_eyes_aa_edges_out takes it)
    stereo_eyes_left_results(cmd);
    stereo_eye_right = false;
    full_barrier(cmd, "");
    return seen;
}

int main(int argc, char** argv) {
    // own: the right eye's tiles; far: none skipped (the switch at 0); left: the left eye's (HOS_STEREO_FOG_CULL=0); both: far in both eyes (=2)
    const char* mode = argc > 1 ? argv[1] : "own";
    const bool own = !std::strcmp(mode, "own"), left = !std::strcmp(mode, "left"), both = !std::strcmp(mode, "both");
    const float L = 10, R = 4000, NONE = left ? L : INFINITY, OWN = own ? R : NONE, EYE = both ? INFINITY : L;
    fresh(guest), fresh(guest2);
    const std::vector<uint8_t> clean = guest.b;
    // the right eye's fog is given its own tiles, the left eye's fog and the game keep the left eye's
    dispatch(TABLE, guest, L, R);
    CHECK(table_of(guest) == L);
    const std::vector<uint8_t> before = guest.b;
    Seen s = dispatch(FOG, guest, 0, 0);
    CHECK(s.left == EYE && s.right == OWN);
    CHECK(guest.b == before);   // (every byte, the table's and those beside it)
    for (VkDeviceSize i = 0; i < AT; i++) CHECK(guest.b[i] == clean[i]);
    // a second fog of the same frame has them too
    s = dispatch(FOG, guest, 0, 0);
    CHECK(s.left == EYE && s.right == OWN && guest.b == before);
    // the fog left out of the right eye: nothing is left in place
    dispatch(FOG, guest, 0, 0, false);
    CHECK(guest.b == before);
    // other programs that write the buffer between the two do not replace the kept table
    dispatch(TABLE, guest, L, R);
    dispatch(OTHER, guest, L, 77);
    s = dispatch(FOG, guest, 0, 0);
    CHECK(s.left == EYE && s.right == OWN && table_of(guest) == L);
    // a frame with no table of its own: no cell skipped, never an old table
    cur_frame++;
    s = dispatch(FOG, guest, 0, 0);
    CHECK(s.left == EYE && s.right == NONE && table_of(guest) == L);
    // the right eye's table run left out: the one before it in the frame is not the scene's
    dispatch(TABLE, guest, L, R);
    dispatch(TABLE, guest, L, R, false);
    CHECK(dispatch(FOG, guest, 0, 0).right == NONE);
    // another buffer than the fog's (the game uses two by turns)
    dispatch(TABLE, guest2, L, R);
    CHECK(dispatch(FOG, guest, 0, 0).right == NONE);
    CHECK(dispatch(FOG, guest2, 0, 0).right == OWN);
    CHECK(table_of(guest) == L && table_of(guest2) == L);
    // the table's buffer beside a small one the program writes too, and a range too short to hold it
    FakeBuffer counter{std::vector<uint8_t>(64, 1)};
    dispatch(TABLE, guest, L, R, true, {{&counter, 16, 16}, {&guest, AT, SIZE}});
    CHECK(dispatch(FOG, guest, 0, 0).right == OWN && table_of(guest) == L);
    cur_frame++;
    dispatch(TABLE, guest, L, R, true, {{&guest, AT, 0x1400}, {&guest, AT + 0x1400, SIZE - 0x1400}});
    CHECK(dispatch(FOG, guest, 0, 0).right == NONE);
    // no scratch, to keep it or to put it in place: no cell skipped, nothing lost
    cur_frame++;
    scratch_left = 1;   // (the left eye's results; none for the table)
    dispatch(TABLE, guest, L, R);
    scratch_left = 1000;
    s = dispatch(FOG, guest, 0, 0);
    CHECK(s.left == EYE && s.right == NONE && table_of(guest) == L);
    dispatch(TABLE, guest, L, R);
    scratch_left = 0;
    s = dispatch(FOG, guest, 0, 0);
    CHECK(s.right == NONE && table_of(guest) == L);
    scratch_left = 1000;
    // both eyes alike: the right eye's fog does what the left eye's does
    dispatch(TABLE, guest, L, L);
    s = dispatch(FOG, guest, 0, 0);
    CHECK(!own || s.left == s.right);
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def source_checks(replay, draw, eyes):
    order = ("stereo_eyes_right_inputs(cmd);", "replay(cmd, s, g.p, turf_actor, end);", "stereo_eyes_restore(cmd);",
             "stereo_eyes_fog_table_out(cmd);", "stereo_eyes_aa_edges_out(cmd);", "stereo_eyes_left_results(cmd);")
    for text in order:
        if replay.count(text) != 1:
            raise SystemExit("vk_replay.cpp: expected one " + text)
    if sorted(order, key=replay.index) != list(order):
        raise SystemExit("vk_replay.cpp eye_close: the fog table's steps are out of order")
    release = eyes[eyes.index("for (const Scratch& s : scratches) destroy_buffer"):][:200]
    if "fog_table = FogTable{};" not in release:
        raise SystemExit("the kept table outlives the scratch buffers that hold it")
    if "SW(HOS_STEREO_FOG_TABLE, kill, bool," not in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8"):
        raise SystemExit("switches.def has no row for HOS_STEREO_FOG_TABLE")
    # (a new table's dispatch drops the old one before anything in it can return)
    left = block(eyes, "bool stereo_eyes_dispatch_left(VkCommandBuffer cmd, uint64_t key, bool right_runs) {")
    new = "if (key == STEREO_FOG_TABLE_PROG) fog_table = FogTable{};"
    if left.count(new) != 1 or left.index(new) > left.index("bool eye = false;"):
        raise SystemExit("stereo_eyes_dispatch_left: an old table is not dropped when a new one is written")


def production(draw, eyes):
    start = eyes.index("struct FogTable {")
    parts = [eyes[start:eyes.index("// (scratch whose frame's work is done", start)]]
    for marker in ("void stereo_eyes_right_inputs(VkCommandBuffer cmd) {", "void stereo_eyes_left_results(VkCommandBuffer cmd) {",
                   "void stereo_eyes_dispatch_right(uint64_t key) {", "static bool fog_table_on() {",
                   "static void fog_table_copy(VkCommandBuffer cmd, VkBuffer scratch, bool to_scratch) {",
                   "bool stereo_eyes_fog_table_in(VkCommandBuffer cmd, VkBuffer buffer, VkDeviceSize at) {",
                   "void stereo_eyes_fog_table_out(VkCommandBuffer cmd) {"):
        parts.append(block(eyes, marker))
    parts.append(section(draw, "int fog_cull_mode() {", "// (stereo, HOS_STEREO_LIGHT_GRID)"))
    return "\n".join(parts)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    replay, draw, eyes = ((ROOT / "gpu/vk" / f).read_text(encoding="utf-8") for f in ("vk_replay.cpp", "vk_draw.cpp", "vk_stereo_eyes.cpp"))
    source_checks(replay, draw, eyes)
    text = HARNESS.replace("@MATH@", (ROOT / "gpu/vk/stereo_math.h").as_posix()).replace("NEW_TABLE", "fog_table = FogTable{};")
    with tempfile.TemporaryDirectory(prefix="stereo-fog-table-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(text.replace("// PRODUCTION", production(draw, eyes)), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                        str(src), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if k not in ("HOS_STEREO_FOG_TABLE", "HOS_STEREO_FOG_CULL")}
        for table, cull, mode in ((None, None, "own"), ("1", "1", "own"), ("", None, "own"), ("0", None, "far"), ("0", "1", "far"),
                                  (None, "0", "left"), ("0", "0", "left"), (None, "2", "both")):
            env = dict(base)
            if table is not None:
                env["HOS_STEREO_FOG_TABLE"] = table
            if cull is not None:
                env["HOS_STEREO_FOG_CULL"] = cull
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_FOG_TABLE=%r HOS_STEREO_FOG_CULL=%r, expected %s:\n%s%s" % (table, cull, mode, r.stdout, r.stderr))
    print("stereo fog table: ok")


if __name__ == "__main__":
    main()
