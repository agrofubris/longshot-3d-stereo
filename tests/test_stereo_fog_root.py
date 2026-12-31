#!/usr/bin/env python3
"""The right eye's own fog wherever the game draws fog (HOS_STEREO_FOG_ROOT, gpu/vk/vk_stereo_eyes.cpp fog_root and
stereo_eyes_dispatch_left).

Four compute programs make the fog: ee7764a6b1ef459c, 735456b1f220de07, 27ee9883e2a20323 and 1e2fcee33a0c7209. A dispatch
ran for the right eye only when one of its images had a right-eye twin already. Where no floor mist is drawn, the only such
images are the fog's own volumes: after 120 frames of a menu their twins were gone, nothing made them again, and the right
eye was shown the left eye's fog, at the greatest depth, until some floor mist came into view (masterotaku's report, the
Deku Tree's 3F room). The first program is now an eye's own by itself, and the others follow.

The real stereo_eyes_dispatch_left, twin_of_map and the loop that frees unused twins are cut out and compiled over images
that hold which eye's fog they have. The dispatches, what each reads and writes, and the two sets of volumes the last two
take by turns are as traced in the game (2026-12-17). With the switch at 0 the fault itself is expected, step by step: that
the model breaks, and heals, as the game did. No game or GPU needed.

python -I -B tests/test_stereo_fog_root.py [--cxx clang++]
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves the check's own folder off the path)
from srccut import block

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


HARNESS = r'''
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unordered_map>
#include <utility>
#include <vector>
#include "stereo_math.h"
#if !defined(_MSC_VER) && !defined(_WIN32)
#define __declspec(x)
#endif
int failures = 0;
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), failures++; } while (0)
using VkDeviceSize = uint64_t;
using VkBuffer = int*;
#define VK_NULL_HANDLE nullptr
struct VkCommandBuffer {};
struct VkBufferCopy { VkDeviceSize srcOffset, dstOffset, size; };
struct Range { VkBuffer buffer; VkDeviceSize offset, size; };
struct Scratch { VkBuffer buffer = nullptr; };
struct GprofSpan { GprofSpan(VkCommandBuffer, const char*) {} };
void full_barrier(VkCommandBuffer, const char*) {}
int kept = 0;   // (copies of a dispatch's storage)
void vkCmdCopyBuffer(VkCommandBuffer, VkBuffer, VkBuffer, uint32_t, const VkBufferCopy*) { kept++; }
bool scratch_ok = true;
bool take_scratch(VkDeviceSize, Scratch& s) { static int b; s.buffer = &b; return scratch_ok; }
void stereo_eyes_skipped(const char*, uint64_t) {}

struct Texture { uint32_t id = 0; char fog = '.'; bool twinnable = true; };   // (fog: whose it holds, L or R)
struct Twin { uint32_t id = 0; uint64_t used = 0; char fog = '.'; bool menu = false; };   // (menu: a copy an open menu took of the picture)
struct FogTable { int range = 0; } fog_table;
struct NotedImage { const Texture* t; bool written; };
struct Readback { std::vector<Twin> free_twins; };
std::unordered_map<const Texture*, Twin> twins;
std::vector<NotedImage> noted_images;
std::vector<Range> noted, pre_left;
VkBuffer pre_in = nullptr;
bool stereo_eyes_live = true, stereo_eye_right = false, writes_open = false, dispatch_pending = false, hud_late = false;   // (hud_late: a menu's frame)
uint64_t twins_gen = 1, cur_frame = 1000, left_dispatch = 0, st_dispatches = 0;
int seeded = 0;
Twin* twin_of_map(const Texture* t);
Twin* twin_of(const Texture* t) { return t ? twin_of_map(t) : nullptr; }
bool can_twin(const Texture* t) { return t && t->twinnable; }
bool stereo_eyes_twin(VkCommandBuffer, const Texture* t) {   // (made as the left image is at that moment)
    if (twin_of(t)) return true;
    if (!can_twin(t)) return false;
    twins.emplace(t, Twin{t->id, 0, t->fog}), twins_gen++, seeded++;
    return true;
}

// PRODUCTION

void frame_end() {
    const uint64_t frame = cur_frame;
    Readback r;
    // FREE_LOOP
    cur_frame++;
}

constexpr uint64_t CELLS = 0xee7764a6b1ef459cull, BLUR = 0x735456b1f220de07ull, LIGHT = 0x27ee9883e2a20323ull,
                   SUM = 0x1e2fcee33a0c7209ull, OTHER = 0x0948a49a3c3068a8ull;
Texture stand_in{1}, noise{2}, mist{3, 'L'}, cells[2] = {{10}, {11}}, shade{12}, blurred{13}, set[2][3] = {{{20}, {21}, {22}}, {{30}, {31}, {32}}};
char seen_by(const Texture& t, bool right) { const Twin* w = right ? twin_of(&t) : nullptr; return w ? w->fog : t.fog; }

// One dispatch, both eyes, as vk_draw.cpp dispatch and vk_replay.cpp eye_close take it. follow: the images whose eye its
// result has; empty: the program's own camera gives it (the first pass). Whether the right eye ran it
bool dispatch(uint64_t key, std::vector<const Texture*> reads, std::vector<Texture*> writes, std::vector<const Texture*> follow, bool right_runs = true) {
    noted_images.clear();
    for (const Texture* t : reads) noted_images.push_back({t, false});
    for (Texture* t : writes) noted_images.push_back({t, true});
    writes_open = true, dispatch_pending = false;
    const bool armed = stereo_eyes_dispatch_left(VkCommandBuffer{}, key, right_runs);
    CHECK(armed == dispatch_pending && !writes_open);
    if (armed) for (Texture* t : writes) CHECK(twin_of(t));
    for (Texture* t : writes) t->fog = 'L';
    if (!armed || !right_runs) return false;
    char eye = 'R';
    for (const Texture* t : follow) if (seen_by(*t, true) != 'R') eye = 'L';
    for (Texture* t : writes) if (Twin* w = twin_of(t)) w->fog = eye;
    return true;
}
// One frame of play: the floor mist's depth is an eye image of its own where mist is drawn. The eye whose fog the right eye is shown
int ran = 0;
char play(bool with_mist) {
    if (with_mist) stereo_eyes_twin(VkCommandBuffer{}, &mist), twin_of(&mist)->fog = 'R';
    Texture *lit = set[cur_frame & 1], *sum = set[!(cur_frame & 1)];
    ran = dispatch(CELLS, {&stand_in, with_mist ? &mist : &stand_in}, {&cells[0], &cells[1], &shade}, {});
    ran += dispatch(BLUR, {&shade}, {&blurred}, {&shade});
    ran += dispatch(LIGHT, {&stand_in, &noise, &sum[0], &sum[1], &sum[2], &cells[0], &blurred}, {&lit[0], &lit[1], &lit[2]}, {&cells[0], &blurred});
    ran += dispatch(SUM, {&lit[0], &lit[1], &lit[2]}, {&sum[0], &sum[1], &sum[2]}, {&lit[0]});
    const char shown = seen_by(sum[0], true);
    for (const Texture* t : {&cells[1], &sum[1], &sum[2]}) CHECK(seen_by(*t, true) == shown);   // (what the scene's draws read of it)
    for (const Texture* t : {&cells[0], &cells[1], &shade, &blurred, &sum[0], &lit[0]}) CHECK(t->fog == 'L');
    CHECK(!twin_of(&stand_in) && !twin_of(&noise));
    frame_end();
    return shown;
}
void menu(int frames) { for (int i = 0; i < frames; i++) hud_late = true, frame_end(), hud_late = false; }   // (it draws no fog)

int main(int argc, char** argv) {
    const bool on = !(argc > 1 && !std::strcmp(argv[1], "off"));
    const char ROOM = on ? 'R' : 'L';   // (a room with no floor mist, and no twins left from one)
    const int RAN = on ? 4 : 0;
    // a stereo start in such a room, and the frames after it
    for (int i = 0; i < 4; i++) CHECK(play(false) == ROOM && ran == RAN);
    // past some floor mist, then into the room: right with or without the rule, for as long as the fog is drawn
    for (int i = 0; i < 3; i++) CHECK(play(true) == 'R' && ran == 4);
    for (int i = 0; i < 400; i++) CHECK(play(false) == 'R' && ran == 4);
    // a short menu, then a long one: the fault
    menu(91);
    CHECK(play(false) == 'R' && ran == 4);
    menu(150);
    CHECK(twins.empty());
    for (int i = 0; i < 4; i++) CHECK(play(false) == ROOM && ran == RAN);
    // the mist again: right, and after it too
    CHECK(play(true) == 'R' && ran == 4);
    CHECK(play(false) == 'R' && ran == 4);
    // a long menu where the mist is in view
    menu(150);
    CHECK(play(true) == 'R' && ran == 4);
    // the copy a menu takes of the picture as it opens stays as long as it is open, whatever page shows; closed, it goes as any other
    Texture behind{50}, other{51};
    stereo_eyes_twin(VkCommandBuffer{}, &behind), stereo_eyes_twin(VkCommandBuffer{}, &other);
    twin_of(&behind)->menu = true, twin_of(&other)->used = cur_frame;
    menu(400);
    CHECK(twins.size() == 1 && twins.count(&behind) == 1);
    for (int i = 0; i < 2; i++) frame_end();
    CHECK(twins.empty());
    // any other program with no eye image stays the left eye's, its images without twins
    menu(150);
    Texture a{40}, b{41};
    seeded = 0;
    for (const uint64_t key : {OTHER, BLUR, LIGHT, SUM, (uint64_t)STEREO_FOG_TABLE_PROG}) CHECK(!dispatch(key, {&a}, {&b}, {}));
    CHECK(twins.empty() && seeded == 0);
    // the first pass where the right eye will not run it: no twin that nothing would write
    CHECK(!dispatch(CELLS, {&stand_in}, {&cells[0], &cells[1], &shade}, {}, false));
    CHECK(twins.empty());
    // an output no twin can be made for: none of them made
    shade.twinnable = false;
    CHECK(!dispatch(CELLS, {&stand_in}, {&cells[0], &cells[1], &shade}, {}));
    CHECK(twins.empty());
    shade.twinnable = true;
    // stereo off, and the right eye's own replay: nothing
    stereo_eyes_live = false;
    writes_open = false, dispatch_pending = false;
    noted_images = {{&cells[0], true}};
    CHECK(!stereo_eyes_dispatch_left(VkCommandBuffer{}, CELLS, true) && twins.empty());
    stereo_eyes_live = true, stereo_eye_right = true;
    CHECK(!stereo_eyes_dispatch_left(VkCommandBuffer{}, CELLS, true) && twins.empty());
    stereo_eye_right = false;
    // the storage it writes is kept for the right eye's run, as any other's
    int guest;
    noted = {{&guest, 0, 64}}, kept = 0;
    CHECK(dispatch(CELLS, {&stand_in}, {&cells[0], &cells[1], &shade}, {}) == on);
    CHECK(kept == (on ? 1 : 0) && pre_left.size() == (on ? 1u : 0u));
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def production(eyes):
    """The functions as they are; on a tree without the rule the old stereo_eyes_dispatch_left alone, so that the test fails on what it does"""
    parts = [block(eyes, "__declspec(noinline) Twin* twin_of_map(const Texture* t) {")]
    if "static bool fog_root(uint64_t key) {" in eyes:
        parts.append(block(eyes, "static bool fog_root(uint64_t key) {"))
    parts.append(block(eyes, "bool stereo_eyes_dispatch_left(VkCommandBuffer cmd, uint64_t key, bool right_runs) {"))
    return "\n".join(parts)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    text = HARNESS.replace("// PRODUCTION", production(eyes)).replace("// FREE_LOOP", block(eyes, "for (auto it = twins.begin(); it != twins.end();) {"))
    with tempfile.TemporaryDirectory(prefix="stereo-fog-root-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(text, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-missing-field-initializers",
                        "-D_CRT_SECURE_NO_WARNINGS", "-I", str(ROOT / "gpu/vk"), str(src), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if k != "HOS_STEREO_FOG_ROOT"}
        for value, mode in ((None, "on"), ("1", "on"), ("", "on"), ("0", "off")):
            env = dict(base) if value is None else {**base, "HOS_STEREO_FOG_ROOT": value}
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_FOG_ROOT=%r, expected %s:\n%s%s" % (value, mode, r.stdout[:1500], r.stderr))
    if "SW(HOS_STEREO_FOG_ROOT, diag, bool," not in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8"):
        raise SystemExit("switches.def has no row for HOS_STEREO_FOG_ROOT")
    print("stereo fog root: ok")


if __name__ == "__main__":
    main()
