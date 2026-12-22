#!/usr/bin/env python3
"""Each eye's shaders find their own lights, the head and the list (HOS_STEREO_LIGHT_LISTS, gpu/vk/vk_draw.cpp
light_lists_in and _out, and the right eye's second run of the light grid's program).

Program 7984161db3e053b5 writes the light grid: a head for each cell (how many lights, where its list starts), and the
lists, their places handed out by an atomic counter in no fixed order. It runs again for the right eye, whose grid is the
twin. A shader reads a head through its binding (the twin in the right eye) and a list by the game buffer's address: with
the right eye's lists in the twin alone, its heads led into the left eye's lists, and the light beam at the Deku Tree's
entrance was missing from the right eye.

The real dispatch, its binding rule and the functions round it are cut out and compiled against a command buffer that runs
at once on byte arrays. The program is played as it stores (through its bindings), the readers as they load (the head bound,
the list by address or bound). A command that touches what another wrote with no barrier between fails. No game or GPU is
needed.

python -I -B tests/test_stereo_light_lists.py [--cxx g++]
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
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <string>
#include <vector>
#include "@MATH@"
using VkDeviceSize = uint64_t;
struct FakeBuffer { std::vector<uint8_t> b; };
using VkBuffer = FakeBuffer*;
using VmaAllocation = void*;
using VkBufferUsageFlags = uint32_t;
constexpr VkBufferUsageFlags VK_BUFFER_USAGE_TRANSFER_SRC_BIT = 1, VK_BUFFER_USAGE_TRANSFER_DST_BIT = 2, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT = 32;
#define VK_NULL_HANDLE nullptr
constexpr VkDeviceSize VK_WHOLE_SIZE = ~0ull;
constexpr int VK_PIPELINE_BIND_POINT_COMPUTE = 1;
struct VkCommandBuffer {};
struct VkBufferCopy { VkDeviceSize srcOffset, dstOffset, size; };
struct VkDescriptorBufferInfo { VkBuffer buffer; VkDeviceSize offset, range; };
struct GprofSpan { GprofSpan(VkCommandBuffer, const char*) {} };
struct BufferRef {
    VkBuffer buffer = nullptr;
    uint64_t offset = 0, size = 0;
    explicit operator bool() const { return buffer != nullptr; }
};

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
std::deque<FakeBuffer> pool;
std::vector<std::pair<VkBuffer, VkBufferUsageFlags>> uses;
void used_as(VkBuffer b, VkBufferUsageFlags f) {
    for (const auto& u : uses)
        if (u.first == b) CHECK(u.second & f);
}
void vkCmdCopyBuffer(VkCommandBuffer, VkBuffer s, VkBuffer d, uint32_t, const VkBufferCopy* c) {
    CHECK(c->size && c->srcOffset + c->size <= s->b.size() && c->dstOffset + c->size <= d->b.size());
    if (c->srcOffset + c->size > s->b.size() || c->dstOffset + c->size > d->b.size()) return;
    used_as(s, VK_BUFFER_USAGE_TRANSFER_SRC_BIT), used_as(d, VK_BUFFER_USAGE_TRANSFER_DST_BIT);
    touch(s, c->srcOffset, c->size, false), touch(d, c->dstOffset, c->size, true);
    std::memcpy(d->b.data() + c->dstOffset, s->b.data() + c->srcOffset, c->size);
}
void vkCmdFillBuffer(VkCommandBuffer, VkBuffer d, VkDeviceSize at, VkDeviceSize n, uint32_t v) {
    touch(d, at, n, true);
    for (VkDeviceSize i = 0; i < n; i += 4) std::memcpy(d->b.data() + at + i, &v, 4);
}
VkDeviceSize refuse = 0;   // (a buffer of this size is not to be had)
bool create_device_buffer(VkDeviceSize n, VkBufferUsageFlags use, VkBuffer& b, VmaAllocation&) {
    if (n == refuse) return false;
    pool.push_back({std::vector<uint8_t>(n, 0xee)});
    b = &pool.back();
    uses.push_back({b, use});
    return true;
}
bool create_buffer(VkDeviceSize, VkBufferUsageFlags, bool, VkBuffer&, VmaAllocation&, void**) { return false; }
void destroy_buffer(VkBuffer&, VmaAllocation&) {}
void vkDeviceWaitIdle(int) {}
struct { int device = 0; bool null_descriptor = true; } dev;
VkBuffer zero_buffer = nullptr;
template <class... A> void logf(const char*, A...) {}
uint64_t cur_frame = 7;
uint64_t texture_frame_no() { return cur_frame; }
bool stereo_eye_right = false, work_since_barrier = false, draw_overhead_lean_mode = false;
bool stereo_eyes_frame() { return true; }
bool stereo_eyes_shifting() { return true; }

// The game's side: the layout as it was read from a frame, scaled down (cells of two lists; heads, lists, room past them)
constexpr uint32_t CELLS = 96, CELL_WORDS = 4, HEAD_WORDS = CELLS * CELL_WORDS;
uint32_t LIST_WORDS = 4096;
constexpr uint64_t GRID = 0x113a406000ull, COUNTER = 0x1135e57ec0ull, GRID_AT = 0x100, COUNTER_AT = 0x40, GRID_BYTES = 0x8000;
FakeBuffer guest, guest_counter;
struct Stage {};
struct NvnState {};
struct Program { uint64_t key; std::vector<Stage> stages; };
uint32_t c3_lists_at = HEAD_WORDS;
uint32_t stage_cbuf_word(const NvnState&, const Stage&, uint32_t bank, uint32_t off) {
    if (bank == 0) switch (off) {
        case 0x30: return (uint32_t)GRID;
        case 0x34: return (uint32_t)(GRID >> 32);
        case 0x38: return (uint32_t)GRID_BYTES;
        case 0x60: return (uint32_t)COUNTER;
        case 0x64: return (uint32_t)(COUNTER >> 32);
    }
    if (bank == 3) switch (off) {
        case 0x0c: return CELL_WORDS;
        case 0x10: return c3_lists_at;
        case 0x48: return CELLS;
        case 0x4c: return LIST_WORDS;
    }
    CHECK(!"a word of the program's that the port does not know");
    return 0;
}
bool counter_held = true;
BufferRef gpu_buffer_bind(uint64_t gpu, uint64_t n, bool) {
    if (gpu == GRID) return {&guest, GRID_AT, n};
    if (gpu == COUNTER && counter_held) return {&guest_counter, COUNTER_AT, n};
    return {};
}

// PRODUCTION

struct Desc { uint32_t cbuf_index, count; bool is_written; };
// (the binding rule of build_descriptors, for one storage buffer of a program)
VkDescriptorBufferInfo bind_slot(uint32_t off, uint64_t addr, uint64_t size, bool written) {
    const Desc d{0, 1, written};
    const BufferRef b = gpu_buffer_bind(addr, size, written);
    const uint64_t n = size;
// BINDING
    return actual_buf;
}
VkDescriptorBufferInfo bound_grid, bound_counter;
bool binds = true;
void build_descriptors(const NvnState&, const Program&) {
    bound_grid = bind_slot(0x30, GRID, GRID_BYTES, true), bound_counter = bind_slot(0x60, COUNTER, 0x40, true);
}
bool bind_descriptors(VkCommandBuffer, int, const Program&) { return binds; }
bool bind_descriptors_lean(VkCommandBuffer, int, const Program&) { return binds; }

uint32_t word(const FakeBuffer& b, VkDeviceSize at) { uint32_t v; std::memcpy(&v, b.b.data() + at, 4); return v; }
void put(FakeBuffer& b, VkDeviceSize at, uint32_t v) { std::memcpy(b.b.data() + at, &v, 4); }
// The lights of a cell's list as an eye's camera has them, and whether it has any (the two eyes' differ)
using Lights = std::vector<uint32_t>;
Lights lights_of(bool right, uint32_t cell, uint32_t k) {
    Lights v;
    const uint32_t n = (cell * 7 + k * 3 + (right ? 2 : 0)) % 5;
    for (uint32_t i = 0; i < n; i++) v.push_back(1000 * (right ? 2 : 1) + cell * 10 + k * 5 + i);
    return v;
}
// 7984161d as it stores: every store through what is bound at c0+0x30, the places from the counter at c0+0x60, the cells in an
// order of their own in each run; a list past the room dropped, its count 0
int runs = 0;
void vkCmdDispatch(VkCommandBuffer, uint32_t, uint32_t, uint32_t) {
    const bool right = runs++ & 1;
    touch(bound_grid.buffer, bound_grid.offset, bound_grid.range, true), touch(bound_counter.buffer, bound_counter.offset, bound_counter.range, true);
    FakeBuffer &g = *bound_grid.buffer, &c = *bound_counter.buffer;
    const VkDeviceSize at = bound_grid.offset;
    CHECK(bound_grid.range == GRID_BYTES && at + GRID_BYTES <= g.b.size());
    for (uint32_t j = 0; j < CELLS; j++) {
        const uint32_t cell = right ? CELLS - 1 - j : (j * 5) % CELLS;
        for (uint32_t k = 0; k < 2; k++) {
            const Lights v = lights_of(right, cell, k);
            uint32_t start = word(c, bound_counter.offset), n = (uint32_t)v.size();
            put(c, bound_counter.offset, start + n);
            if (start + n >= LIST_WORDS) n = 0;
            const VkDeviceSize h = at + (cell * CELL_WORDS + k * 2) * 4;
            put(g, h, n);
            if (n) put(g, h + 4, start);
            for (uint32_t i = 0; i < n; i++) put(g, at + (HEAD_WORDS + start + i) * 4, v[i]);
        }
    }
}
// What a reader of an eye finds in a cell: the head through its binding, the list by the buffer's address (as a stage that has
// the guest page table loads it: the game's buffer, whatever is bound) or through the binding too
Lights reads(bool right, uint32_t cell, uint32_t k, bool by_address) {
    stereo_eye_right = right;
    const VkDescriptorBufferInfo b = bind_slot(0x40, GRID, GRID_BYTES, false);
    stereo_eye_right = false;
    const VkDeviceSize h = b.offset + (cell * CELL_WORDS + k * 2) * 4;
    const uint32_t n = word(*b.buffer, h), start = n ? word(*b.buffer, h + 4) : 0;
    Lights v;
    if (n > 8 || start + n > LIST_WORDS) return {~0u};
    for (uint32_t i = 0; i < n; i++)
        v.push_back(by_address ? word(guest, GRID_AT + (HEAD_WORDS + start + i) * 4) : word(*b.buffer, b.offset + (HEAD_WORDS + start + i) * 4));
    return v;
}
// (the cells an eye's reader finds other lights in than its camera has)
int wrong(bool right, bool by_address, bool as_left = false) {
    int n = 0;
    for (uint32_t c = 0; c < CELLS; c++)
        for (uint32_t k = 0; k < 2; k++) n += reads(right, c, k, by_address) != lights_of(right && !as_left, c, k);
    return n;
}
// The frame's dispatch: the left eye's run as the game has it, then the port's
std::vector<uint8_t> left_grid;
uint32_t left_count = 0;
void dispatch(uint64_t key = STEREO_LIGHT_CULL_PROG) {
    VkCommandBuffer cmd;
    NvnState s;
    Program p{key, {Stage{}}};
    const uint32_t x = 1, y = 1, z = 1;
    const bool indirect = false;
    cur_frame++;
    full_barrier(cmd, "");
    put(guest_counter, COUNTER_AT, 0);   // (the game clears it)
    build_descriptors(s, p);
    vkCmdDispatch(cmd, x, y, z);
    left_grid = guest.b, left_count = word(guest_counter, COUNTER_AT);
// DISPATCH
    if (runs & 1) runs++;   // (no run for the right eye: the next is the left eye's)
    CHECK(!stereo_eye_right && !light_grid_dispatching_right);
    full_barrier(cmd, "");
}
// The left eye's part of the game's buffer as its own run left it: its heads, its lists, all past the lists' room; its counter
bool left_whole() {
    const auto same = [&](uint64_t a, uint64_t b) { return !std::memcmp(guest.b.data() + a, left_grid.data() + a, b - a); };
    const uint64_t lists = GRID_AT + HEAD_WORDS * 4;
    return same(0, lists + 4ull * left_count) && same(std::min<uint64_t>(lists + 4ull * LIST_WORDS, guest.b.size()), guest.b.size()) &&
           word(guest_counter, COUNTER_AT) == left_count;
}

int main(int argc, char** argv) {
    const std::string mode = argc > 1 ? argv[1] : "own";   // (own: the fix; twin: the lists in the twin alone; left: no grid of its own)
    const bool own = mode == "own", left = mode == "left";
    guest.b.assign(GRID_AT + GRID_BYTES + 0x80, 0x11), guest_counter.b.assign(0x100, 0x22);
    if (mode == "refused") {   // (no buffer to keep the heads in: as before, nothing of the left eye's lost)
        refuse = STEREO_LIGHT_HEADS_MAX;
        dispatch();
        CHECK(wrong(false, true) == 0 && wrong(true, false) == 0 && left_whole());
        if (!failures) std::printf("ok\n");
        return failures != 0;
    }
    for (int frame = 0; frame < 3; frame++) {   // (the buffers hold the frame before's)
        dispatch();
        CHECK(wrong(false, true) == 0 && wrong(false, false) == 0 && left_whole());
        CHECK(wrong(true, true, left) == 0 || mode == "twin");
        CHECK(wrong(true, false, left) == 0);
        if (mode == "twin") CHECK(wrong(true, true) > 40);   // (the fault, seen)
        if (own) CHECK(light_grid_active());
    }
    if (left) {
        if (!failures) std::printf("ok\n");
        return failures != 0;
    }
    // a frame without the program: the right eye reads what the left eye does
    cur_frame++;
    CHECK(wrong(true, true, true) == 0 && wrong(true, false, true) == 0);
    // another program's dispatch is left alone
    const size_t made = pool.size();
    dispatch(0x27ee9883e2a20323ull);
    CHECK(pool.size() == made && left_whole() && !light_grid_active());
    // its descriptors not to be bound: no run, and the right eye is left with the left eye's grid or the one before, not a mixed one
    binds = false;
    dispatch();
    CHECK(left_whole() && wrong(false, true) == 0);
    if (own) CHECK(wrong(true, true, true) == 0 && wrong(true, false, true) == 0);
    binds = true;
    // the lists' room full: the right eye's that do not fit are dropped as the game's are, the left eye's stay
    dispatch();
    const uint32_t room = LIST_WORDS;
    LIST_WORDS = left_count + left_count / 2;
    dispatch();
    CHECK(wrong(false, true) == 0 && left_whole());
    if (own) {
        int found = 0, dropped = 0, bad = 0;
        for (uint32_t c = 0; c < CELLS; c++)
            for (uint32_t k = 0; k < 2; k++) {
                const Lights v = reads(true, c, k, true), t = lights_of(true, c, k);
                (v == t ? found : v.empty() ? dropped : bad)++;
            }
        CHECK(found > 40 && dropped > 10 && !bad);
    }
    LIST_WORDS = room;
    // a layout not known, lists past the buffer's end, no counter to be had: as before, in the twin
    const auto as_before = [&] {
        dispatch();
        CHECK(wrong(false, true) == 0 && wrong(true, false) == 0 && left_whole());
        if (own) CHECK(wrong(true, true) > 40);
    };
    c3_lists_at = HEAD_WORDS + 1, as_before(), c3_lists_at = HEAD_WORDS;
    LIST_WORDS = GRID_BYTES / 4, as_before(), LIST_WORDS = room;
    counter_held = false;
    {   // (the program's own counter is then unbound: only the port's part is asked)
        VkCommandBuffer cmd;
        CHECK(!light_lists_in(cmd, gpu_buffer_bind(GRID, GRID_BYTES, false), gpu_buffer_bind(COUNTER, 64, false), HEAD_WORDS * 4, (HEAD_WORDS + LIST_WORDS) * 4) && !light_lists_in_place);
    }
    counter_held = true;
    // the layout's own rules
    CHECK(stereo_light_heads(4, 0x2d900, 0xb640, 0x140000, 0x980000) == 0xb6400);   // (the game's)
    CHECK(!stereo_light_heads(4, 0x2d900, 0xb640, 0x140000, 0xb6400 + 0x500000 - 4) && stereo_light_heads(4, 0x2d900, 0xb640, 0x140000, 0xb6400 + 0x500000));
    CHECK(!stereo_light_heads(0, 0, 0, 0x140000, 0x980000) && !stereo_light_heads(4, 0x2d900, 0xb640, 0, 0x980000));
    // (a zoomed camera's, Ruto's scene in Jabu-Jabu, run jabu-ruto-7: up to 154368 cells in the same buffer; and as many as it holds)
    for (const uint32_t cells : {72576u, 150912u, 154368u, 294912u}) CHECK(stereo_light_heads(4, 4 * cells, cells, 0x140000, 0x980000) == 16ull * cells);
    CHECK(STEREO_LIGHT_HEADS_MAX >= 0x980000 - 4ull * 0x140000);
    CHECK(!stereo_light_heads(4, 0x140004, 0x50001, 0x100, 0x2000000) && !stereo_light_heads(4, 0x2d900, 0xb641, 0x140000, 0x980000));
    CHECK(!stereo_light_heads(4, 4, 0x40000001, 0x100, 0x980000));   // (a product past 32 bits)
    // and the next frame is whole again
    dispatch();
    CHECK(wrong(false, true) == 0 && wrong(true, false) == 0 && left_whole());
    if (own) CHECK(wrong(true, true) == 0);
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def production(draw):
    # (Longshot 4.2: an unbound storage binding's descriptor is storage_absent()'s, which the binding below calls)
    return "\n".join((block(draw, "VkDescriptorBufferInfo storage_absent() {"),
                      section(draw, "bool light_grid_on() {", "// (stereo) RX_VK_EYECAM_MEMO (on; =0 off)")))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    if "SW(HOS_STEREO_LIGHT_LISTS, kill, bool," not in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8"):
        raise SystemExit("switches.def has no row for HOS_STEREO_LIGHT_LISTS")
    text = HARNESS.replace("@MATH@", (ROOT / "gpu/vk/stereo_math.h").as_posix())
    text = text.replace("// PRODUCTION", production(draw))
    text = text.replace("// BINDING", section(draw, "                VkDescriptorBufferInfo actual_buf =", "                out.bufs.push_back(actual_buf);"))
    text = text.replace("// DISPATCH", block(draw, "    if (p.key == STEREO_LIGHT_CULL_PROG && !indirect && stereo_eyes_frame()"))
    with tempfile.TemporaryDirectory(prefix="stereo-light-lists-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(text, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                        str(src), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if k not in ("HOS_STEREO_LIGHT_LISTS", "HOS_STEREO_LIGHT_GRID")}
        for lists, grid, mode in ((None, None, "own"), ("1", "1", "own"), ("", None, "own"), (None, None, "refused"), ("0", None, "twin"),
                                  (None, "0", "left"), ("0", "0", "left")):
            env = dict(base)
            if lists is not None:
                env["HOS_STEREO_LIGHT_LISTS"] = lists
            if grid is not None:
                env["HOS_STEREO_LIGHT_GRID"] = grid
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_LIGHT_LISTS=%r HOS_STEREO_LIGHT_GRID=%r, expected %s:\n%s%s" % (lists, grid, mode, r.stdout, r.stderr))
    print("stereo light lists: ok")


if __name__ == "__main__":
    main()
