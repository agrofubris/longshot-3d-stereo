#!/usr/bin/env python3
"""The floor mist's own depth in the right eye (HOS_STEREO_MIST_ROOT, gpu/vk/vk_draw.cpp stereo_eye_targets).

Program 974ea2c913cc8443 (a mesh draw) puts the mist's surface into a depth image of its own, and da7a7ab28b8e73d9 draws the
mist where that depth lets it. The depth draw binds no picture camera block, only the mist's (0x2c0 bytes, its view-projection
at 0x1b0), so it ran for the right eye only when its image still had a twin from an earlier use: otherwise the right eye's
mist was cut by the left eye's depth, with hard-edged holes. A segment that starts with a mesh draw whose task or mesh stage
binds that block with the picture's camera in it is now an eye root.

The real functions are cut out and compiled with the real stereo_math.h over a small replay: images hold which eye's mist
they have, a twin is seeded from its left image as stereo_eyes_twin does, and the segments open as vk_replay.cpp opens them.
Checked over what the right eye's depth holds, and which segments must stay the left eye's alone. No game or GPU needed.

python -I -B tests/test_stereo_mist_root.py [--cxx clang++]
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


HARNESS = r'''
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <vector>
#include "stereo_math.h"
static float stereo_eyes_wide() { return 0.0f; }   // (16:9)
int failures = 0;
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), failures++; } while (0)
struct VkCommandBuffer {};
struct nvn_p_bind_buf { uint64_t addr = 0, size = 0; };
struct Texture { uint32_t id; int value; };   // (value: whose mist the depth holds)
struct Targets { int n = 0; const Texture* color[8]{}; const Texture* depth = nullptr; bool has_block_images = false; };
struct NvnState { nvn_p_bind_buf ubo[8][16]; Targets rt; };
Targets targets(NvnState& s) { return s.rt; }
std::map<uint64_t, std::vector<uint8_t>> memory;   // (as submitted)
struct Update { uint64_t at; std::vector<uint8_t> b; };
std::vector<Update> updates;   // (the stream's, over it)
bool memory_read_as_submitted(uint64_t a, void* d, uint64_t n) {
    const auto it = memory.find(a);
    if (it == memory.end() || it->second.size() < n) return false;
    std::memcpy(d, it->second.data(), n);
    return true;
}
void ub_overlay_onto(uint64_t a, uint64_t n, uint8_t* p) {
    for (const Update& u : updates)
        for (uint64_t i = 0; i < u.b.size(); i++)
            if (u.at + i >= a && u.at + i < a + n) p[u.at + i - a] = u.b[i];
}
bool stereo_eyes_live = true, stereo_eye_right = false, mode_on = true;
float pic_p00 = 0.0f, pic_two_near = 0.0f;
std::map<const Texture*, int> twins;   // (what the right eye's image holds)
int twins_made = 0, conv_notes = 0, passes_open = 1, seeded_in_pass = 0;
bool refuse = false;
enum { STT_ROOTS };
int64_t prof_now() { return 0; }
void stereo_eyes_time(int, int64_t) {}
int stereo_eyes_mode() { return mode_on; }
bool stereo_eyes_is_eye(const Texture* t) { return stereo_eyes_live && twins.count(t); }
void stereo_eyes_view_seen(const uint8_t*, bool) {}
void stereo_eyes_conv_note(const Texture*, const uint8_t*, uint64_t) { conv_notes++; }
void stereo_eyes_uncovered(const char*, const Texture*) {}
void end_pass(VkCommandBuffer) { passes_open = 0; }
bool stereo_eyes_twin(VkCommandBuffer, const Texture* t) {
    if (!stereo_eyes_live || refuse) return false;
    if (twins.count(t)) return true;
    seeded_in_pass += passes_open;
    twins[t] = t->value, twins_made++;   // (seeded from the left image)
    return true;
}

// PRODUCTION

constexpr int CLEARED = 0, LEFT = 1, RIGHT = 2;
using Mat = float[16];
void mul(const Mat a, const Mat b, Mat o) {
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) { o[r * 4 + c] = 0; for (int i = 0; i < 4; i++) o[r * 4 + c] += a[r * 4 + i] * b[i * 4 + c]; }
}
void proj(float p00, float p11, float two_near, Mat p) {
    const Mat m = {p00, 0, 0, 0, 0, p11, 0, 0, 0, 0, -1, -two_near, 0, 0, -1, 0};
    std::memcpy(p, m, sizeof m);
}
void view(float yaw, float x, float y, float z, Mat v) {   // (a camera turned about y, at x y z)
    const float c = std::cos(yaw), s = std::sin(yaw);
    const Mat m = {c, 0, -s, -(c * x - s * z), 0, 1, 0, -y, s, 0, c, -(s * x + c * z), 0, 0, 0, 1};
    std::memcpy(v, m, sizeof m);
}
std::vector<uint8_t> mist(const Mat p, const Mat v, const float eye[3]) {
    std::vector<uint8_t> b(STEREO_MIST_BLOCK_BYTES);
    Mat vp;
    mul(p, v, vp);
    std::memcpy(b.data() + 0x1b0, vp, sizeof vp), std::memcpy(b.data() + 0x210, eye, 12);
    return b;
}
// The replay's rule for a segment (vk_replay.cpp: eye_starts, stereo_eye_targets, eye_open), the twin drawn at its end
enum Op { CLEAR, DRAW, MESH };
struct Work { Op op; int value; };
int roots = 0;
void run(NvnState& s, const std::vector<Work>& ops) {
    VkCommandBuffer cmd;
    Texture* t = const_cast<Texture*>(s.rt.depth);
    bool open = false;
    size_t from = 0;
    for (size_t i = 0; i < ops.size(); i++) {
        passes_open = 1;
        if (!open && OPENS(cmd, s, ops[i].op == MESH)) open = true, from = i, roots++;
        t->value = ops[i].op == CLEAR ? CLEARED : LEFT;
    }
    if (open)
        for (size_t i = from; i < ops.size(); i++) twins[t] = ops[i].op == CLEAR ? CLEARED : RIGHT;
}
void fresh() {
    twins.clear(), updates.clear();
    twins_made = conv_notes = roots = seeded_in_pass = 0;
    refuse = false, mode_on = stereo_eyes_live = true, stereo_eye_right = false;
    pic_p00 = 1.2063f, pic_two_near = 0.2f;
}

int main(int argc, char** argv) {
    const bool on = argc < 2 || std::strcmp(argv[1], "off") != 0;
    Mat picture, cube, shadow, v;
    proj(1.2063f, 1.2063f * 16 / 9, 0.2f, picture), proj(1.0f, 1.0f, 0.2f, cube), proj(1.5302f, 1.5302f, 0.7471f, shadow);
    const float eye[3] = {0.26f, 102.81f, 12.02f};
    const uint64_t A = 0x113a2d9a00, B = 0x113a2e0000;
    Texture depth{562, LEFT}, color{7, LEFT};
    NvnState s{};
    s.rt.depth = &depth;
    s.ubo[7][0] = {A, STEREO_MIST_BLOCK_BYTES};
    const std::vector<Work> frame = {{CLEAR, 0}, {MESH, 0}};

    // a new depth image, through a whole turn: the right eye's mist has its own depth in every frame, and the image is
    // cleared for it too (the clear comes before the block is bound: here it is never seen by the rule)
    for (int i = 0; i < 64; i++) {
        fresh();
        view(0.1f * (float)i, eye[0], eye[1], eye[2], v), memory[A] = mist(picture, v, eye);
        run(s, frame);
        CHECK((twins.count(&depth) && twins[&depth] == RIGHT) == on);
        CHECK(roots == (on ? 1 : 0) && twins_made == (on ? 1 : 0));
        CHECK(depth.value == LEFT && conv_notes == 0 && seeded_in_pass == 0);
    }
    // the twin made by the rule starts as the cleared left image
    fresh();
    depth.value = CLEARED;
    VkCommandBuffer cmd;
    CHECK(OPENS(cmd, s, true) == on && (!on || twins[&depth] == CLEARED));
    // the same image again: the old rule's path, its clear in the segment, one twin made in all
    fresh();
    run(s, frame), run(s, frame);
    CHECK(twins_made == (on ? 1 : 0) && roots == (on ? 2 : 0) && (!on || twins[&depth] == RIGHT));
    // an image with a twin from an earlier use ran for both eyes already, switch or not
    fresh();
    twins[&depth] = LEFT;
    run(s, frame);
    CHECK(roots == 1 && twins[&depth] == RIGHT);
    // the block in the task stage too; and the bytes the stream put over the submitted ones
    fresh();
    s.ubo[7][0] = {}, s.ubo[6][0] = {A, STEREO_MIST_BLOCK_BYTES};
    run(s, frame);
    CHECK(roots == (on ? 1 : 0));
    s.ubo[6][0] = {}, s.ubo[7][0] = {B, STEREO_MIST_BLOCK_BYTES};
    memory[B] = std::vector<uint8_t>(STEREO_MIST_BLOCK_BYTES);
    fresh(), updates.push_back({B, memory[A]});
    run(s, frame);
    CHECK(roots == (on ? 1 : 0));

    // ---- what must stay the left eye's alone ----
    const auto never = [&](const char* what) {
        run(s, frame);
        if (roots || twins_made || conv_notes) std::printf("FAIL: an eye root: %s\n", what), failures++;
        fresh();
    };
    fresh(), never("a block with no matrix in it");
    view(0.4f, eye[0], eye[1], eye[2], v);
    memory[B] = mist(cube, v, eye), never("a cube face's camera, the picture's near plane (2n 0.2, P00 1)");
    memory[B] = mist(shadow, v, eye), never("a shadow map's camera");
    memory[B] = mist(picture, v, eye);
    run(s, {{CLEAR, 0}, {DRAW, 0}});
    CHECK(roots == 0);   // (a later draw of vertices with the mist's block still bound at the mesh stage)
    fresh(), pic_p00 = 0.0f, pic_two_near = 0.0f, never("no picture camera met yet");
    pic_p00 = 0.0f, never("no P00 yet");
    pic_two_near = 0.0f, never("no near plane yet");
    mode_on = false, never("stereo off");
    stereo_eyes_live = false, never("no stereo frame");
    s.ubo[7][0].size = STEREO_MIST_BLOCK_BYTES + 0x40, never("a block of another size");
    s.ubo[7][0] = {0, STEREO_MIST_BLOCK_BYTES}, never("nothing bound");
    s.ubo[7][0] = {0x5000, STEREO_MIST_BLOCK_BYTES}, never("memory that cannot be read");
    s.ubo[7][0] = {}, s.ubo[7][1] = {B, STEREO_MIST_BLOCK_BYTES}, never("another slot");
    s.ubo[7][1] = {}, s.ubo[1][2] = {B, STEREO_MIST_BLOCK_BYTES}, never("the fragment stage alone");
    s.ubo[1][2] = {}, s.ubo[7][0] = {B, STEREO_MIST_BLOCK_BYTES};
    s.rt.depth = nullptr;
    CHECK(!OPENS(cmd, s, true));   // (no targets)
    s.rt.depth = &depth;
    // a target no twin can be made for: not replayed
    refuse = true;
    CHECK(!OPENS(cmd, s, true));
    // ---- the picture's own camera is as it was, and named to the convergence; the mist is not ----
    fresh();
    std::vector<uint8_t> cam(STEREO_BLOCK_BYTES);
    std::memcpy(cam.data() + 0x70, picture, sizeof picture);
    memory[0x9000] = cam;
    s.ubo[7][0] = {}, s.ubo[0][0] = {0x9000, STEREO_BLOCK_BYTES};
    CHECK(OPENS(cmd, s, false) && conv_notes == 1);
    fresh();
    s.ubo[7][0] = {B, STEREO_MIST_BLOCK_BYTES};
    CHECK(OPENS(cmd, s, true) && conv_notes == 1);
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def production():
    """The functions as they are; on a tree without the rule the old stereo_eye_targets alone, so that the test fails on what it does"""
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    parts = ["static bool mist_root_open = false;", block(draw, "static bool picture_camera_block(const NvnState& s, uint8_t out[0xb0]) {")]
    for source, marker in ((eyes, "static bool mist_root_on() {"),
                           (eyes, "bool stereo_eyes_mist_picture(const uint8_t* block, uint64_t n) {"),
                           (draw, "static bool mist_camera_block(const NvnState& s) {")):
        if marker in source:
            parts.append(block(source, marker))
    new = "bool stereo_eye_targets(VkCommandBuffer cmd, NvnState& s, bool mesh) {"
    parts.append(block(draw, new if new in draw else "bool stereo_eye_targets(VkCommandBuffer cmd, NvnState& s) {"))
    parts.append("#define OPENS(cmd, s, mesh) " + ("stereo_eye_targets(cmd, s, mesh)" if new in draw else "((void)(mesh), stereo_eye_targets(cmd, s))"))
    return "\n".join(parts)


def source_checks():
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    if replay.count("eye_starts(h.op, s) && stereo_eye_targets(cmd, s, h.op == NOP_DRAW_MESH)") != 1:
        raise SystemExit("vk_replay.cpp: a segment's start does not say whether it is a mesh draw")
    if "SW(HOS_STEREO_MIST_ROOT, diag, bool," not in (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8"):
        raise SystemExit("switches.def has no row for HOS_STEREO_MIST_ROOT")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="stereo-mist-root-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(HARNESS.replace("// PRODUCTION", production()), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
                        "-Wno-unused-but-set-variable", "-I", str(ROOT / "gpu/vk"), str(src), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if k != "HOS_STEREO_MIST_ROOT"}
        for value, mode in ((None, "on"), ("1", "on"), ("", "on"), ("0", "off")):
            env = dict(base) if value is None else {**base, "HOS_STEREO_MIST_ROOT": value}
            r = subprocess.run([str(exe), mode], env=env, capture_output=True, text=True, timeout=60)
            if r.returncode or r.stdout.strip() != "ok":
                raise SystemExit("HOS_STEREO_MIST_ROOT=%r, expected %s:\n%s%s" % (value, mode, r.stdout[:1500], r.stderr))
    source_checks()
    print("stereo floor mist root: ok")


if __name__ == "__main__":
    main()
