#!/usr/bin/env python3
"""The game's own anti-aliasing in the right eye: its blend weights are made from its own edge list (HOS_STEREO_AA_EDGES,
gpu/vk/vk_stereo_eyes.cpp stereo_eyes_aa_edges_in and _out).

The edge pass 26fe0c70ab9fc547 writes a list of edges, their count and the weights pass's grid to storage; 685adb41edc19de7
reads them. The right eye's storage results are put back to the left eye's after each dispatch, so without the list kept the
right eye's weights had the left eye's edges. The real functions are cut out and compiled against a command buffer that
runs its copies at once on byte arrays, and checked over what each eye's weights pass reads and what the game is left with.
A copy that follows another with no barrier between, where one writes what the other touches, fails.
"""
import argparse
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


HARNESS = r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <utility>
#include <vector>
using VkDeviceSize = uint64_t;
struct FakeBuffer { std::vector<uint8_t> b; };
using VkBuffer = FakeBuffer*;
#define VK_NULL_HANDLE nullptr
struct VkCommandBuffer {};
struct VkBufferCopy { VkDeviceSize srcOffset, dstOffset, size; };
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
std::deque<FakeBuffer> pool;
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
std::vector<Range> pre_left;
VkBuffer pre_in = nullptr, post_in = nullptr;

// PRODUCTION

constexpr uint64_t EDGES = 0x26fe0c70ab9fc547ull, WEIGHTS = 0x685adb41edc19de7ull, OTHER = 0x4b03b3040d7cf076ull;
FakeBuffer list{std::vector<uint8_t>(64, 1)}, counter{std::vector<uint8_t>(48, 1)};
const Range list_r{&list, 8, 40}, counter_r{&counter, 16, 16};
using Seen = std::pair<int, int>;   // (the bytes a weights run reads: of the list, of the count and grid; -1 mixed)
int same(const Range& r) {
    for (VkDeviceSize i = 1; i < r.size; i++)
        if (r.buffer->b[r.offset + i] != r.buffer->b[r.offset]) return -1;
    return r.buffer->b[r.offset];
}
Seen now() { return {same(list_r), same(counter_r)}; }
void shade(const std::vector<Range>& w, int value) {
    for (const Range& r : w) touch(r.buffer, r.offset, r.size, true), std::memset(r.buffer->b.data() + r.offset, value, r.size);
}
// One dispatch in both eyes, in eye_close's order (source_checks holds it to that): what it writes, the value each eye
// writes, whether the right eye's run is recorded or left out. What the right eye read is returned
Seen dispatch(uint64_t key, const std::vector<Range>& writes, int left_value, int right_value, bool right_runs = true) {
    VkCommandBuffer cmd;
    full_barrier(cmd, "");
    if (!writes.empty()) {   // (stereo_eyes_dispatch_left: the storage as it was)
        VkDeviceSize total = 0, at = 0;
        for (const Range& r : writes) total += (r.size + 15) & ~VkDeviceSize{15};
        Scratch sc;
        take_scratch(total, sc);
        for (const Range& r : writes) std::memcpy(sc.buffer->b.data() + at, r.buffer->b.data() + r.offset, r.size), at += (r.size + 15) & ~VkDeviceSize{15};
        pre_left = writes, pre_in = sc.buffer;
    }
    left_dispatch = key;
    shade(writes, left_value);
    full_barrier(cmd, "");
    stereo_eyes_right_inputs(cmd);
    stereo_eyes_aa_edges_in(cmd);
    const Seen seen = now();
    if (right_runs) shade(writes, right_value), stereo_eyes_dispatch_right(key);
    stereo_eyes_aa_edges_out(cmd);
    stereo_eyes_left_results(cmd);
    full_barrier(cmd, "");
    return seen;
}
void draws() {   // (a draw segment closes through the same calls)
    VkCommandBuffer cmd;
    const Seen before = now();
    full_barrier(cmd, "");
    stereo_eyes_right_inputs(cmd), stereo_eyes_aa_edges_in(cmd);
    CHECK(now() == before);
    stereo_eyes_aa_edges_out(cmd), stereo_eyes_left_results(cmd);
    CHECK(now() == before);
}

int main(int argc, char** argv) {
    const bool on = argc < 2 || std::strcmp(argv[1], "off") != 0;
    const std::vector<Range> both{list_r, counter_r};
    const Seen L{10, 10}, R{20, 20};
    // the right eye's weights read its own list, and the game is left with the left eye's
    dispatch(EDGES, both, 10, 20);
    CHECK(now() == L);
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == (on ? R : L));
    CHECK(now() == L);
    // (bytes beside the ranges never touched)
    CHECK(list.b[7] == 1 && list.b[48] == 1 && counter.b[15] == 1 && counter.b[32] == 1);
    // a second weights run has no list of its own left: the left eye's, never an old one
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == L);
    // draws and other dispatches between the two see and leave the left eye's; the list still reaches the weights
    dispatch(EDGES, both, 10, 20);
    draws();
    CHECK(dispatch(OTHER, {}, 0, 0) == L);
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == (on ? R : L));
    CHECK(now() == L);
    // another dispatch's storage is not kept
    dispatch(OTHER, both, 11, 21);
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == Seen(11, 11));
    // the right eye's edge run left out: nothing kept
    dispatch(EDGES, both, 10, 20, false);
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == L);
    // the weights run left out (Anti-aliasing Off clears their image instead): the list does not reach the next frame
    dispatch(EDGES, both, 10, 20);
    cur_frame++;
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == L && now() == L);
    // the right eye's weights run left out after the list was put in place: the left eye's back all the same
    dispatch(EDGES, both, 10, 20);
    dispatch(WEIGHTS, {}, 0, 0, false);
    CHECK(now() == L);
    // the pointer table bound whole (dispatch_copy_guard.h's proof failed): not kept, the old way
    FakeBuffer table{std::vector<uint8_t>((16u << 20) + 64)};
    dispatch(EDGES, {list_r, counter_r, {&table, 0, (16u << 20) + 1}}, 10, 20);
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == L && now() == L);
    // no scratch, at either step: the left eye's list, and nothing lost
    dispatch(EDGES, both, 10, 20);
    scratch_left = 0;
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == L && now() == L);
    scratch_left = 2;   // (the storage as it was, the left eye's results; none for the list)
    dispatch(EDGES, both, 10, 20);
    scratch_left = 1000;
    CHECK(dispatch(WEIGHTS, {}, 0, 0) == L && now() == L);
    // nothing copied for a dispatch that has nothing to do with it
    copied = 0;
    dispatch(OTHER, {}, 0, 0);
    CHECK(copied == 0);
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def source_checks():
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    order = ("stereo_eyes_right_inputs(cmd);", "stereo_eyes_aa_edges_in(cmd);", "replay(cmd, s, g.p, turf_actor, end);",
             "stereo_eyes_restore(cmd);", "stereo_eyes_aa_edges_out(cmd);", "stereo_eyes_left_results(cmd);")
    for text in order:
        if replay.count(text) != 1:
            raise SystemExit("vk_replay.cpp: expected one " + text)
    if sorted(order, key=replay.index) != list(order):
        raise SystemExit("vk_replay.cpp eye_close: the edge list's steps are out of order")
    # (told only once the right eye's run is recorded: after both kinds of dispatch command, before anything else runs)
    ran = "    if (stereo_eye_right) stereo_eyes_dispatch_right(p.key);\n"
    if draw.count(ran) != 1 or not draw.index("vkCmdDispatchIndirect(cmd, args.buffer, args.offset);") < draw.index(ran) < \
            draw.index("if (p.key == STEREO_LIGHT_CULL_PROG && !indirect"):
        raise SystemExit("vk_draw.cpp dispatch: the right eye's run is not told after it is recorded")
    left = block(eyes, "bool stereo_eyes_dispatch_left(VkCommandBuffer cmd, uint64_t key, bool right_runs) {")
    if "dispatch_pending = true;\n    left_dispatch = key;" not in left or left.count("left_dispatch") != 1:
        raise SystemExit("stereo_eyes_dispatch_left: the dispatch's program is not noted where its right-eye run is armed")
    release = eyes[eyes.index("for (const Scratch& s : scratches) destroy_buffer"):][:200]
    if "aa_edges = AaEdges{};" not in release:
        raise SystemExit("the kept list outlives the scratch buffers that hold it")
    if "SW(HOS_STEREO_AA_EDGES, diag, bool," not in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8"):
        raise SystemExit("switches.def has no row for HOS_STEREO_AA_EDGES")


def production():
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    start = eyes.index("constexpr uint64_t kAaEdgesProg")
    parts = [eyes[start:eyes.index("// (scratch whose frame's work is done", start)]]
    for marker in ("void stereo_eyes_right_inputs(VkCommandBuffer cmd) {", "void stereo_eyes_left_results(VkCommandBuffer cmd) {",
                   "void stereo_eyes_dispatch_right(uint64_t key) {",
                   "static void aa_edges_copy(VkCommandBuffer cmd, VkBuffer scratch, bool to_scratch) {",
                   "static bool aa_edges_on() {", "void stereo_eyes_aa_edges_in(VkCommandBuffer cmd) {",
                   "void stereo_eyes_aa_edges_out(VkCommandBuffer cmd) {"):
        parts.append(block(eyes, marker))
    return "\n".join(parts)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    source_checks()
    import os
    with tempfile.TemporaryDirectory(prefix="stereo-aa-edges-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(HARNESS.replace("// PRODUCTION", production()), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(src), "-o", str(exe)],
                       check=True)
        base = {k: v for k, v in os.environ.items() if k != "HOS_STEREO_AA_EDGES"}
        for value, mode in ((None, "on"), ("1", "on"), ("", "on"), ("0", "off")):
            env = dict(base) if value is None else {**base, "HOS_STEREO_AA_EDGES": value}
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_AA_EDGES=%r, expected %s:\n%s%s" % (value, mode, r.stdout, r.stderr))
    print("stereo anti-aliasing edges: ok")


if __name__ == "__main__":
    main()
