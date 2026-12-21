# SPDX-License-Identifier: GPL-3.0-or-later
"""The culling block's staged patch (RX_VK_STEREO_CULL_STAGE, gpu/vk/vk_draw.cpp's uniform path).

In stereo the culling block (0x700 bytes, both eyes' runs) had its planes widened in place in the recording's stream. A
write-combined stream's reads are uncached: 0.22 ms a frame of stereo_eyes_cull in Market_Child (2026-12-05). The main
camera block was already patched in a thread-local buffer and stored once; the culling block now is too (1, the default).
0 keeps the in-place patch; 2 makes the staged patch on a copy first, then the in-place one that is bound, and compares
them on every block.

The source: the culling block is staged only with the switch at 1, in a write-combined stream, a block no longer than the
culling block's size; the stored copy is made only when the patch took; the comparison's copy is made from the same
overlaid bytes before the in-place patch; the other staged blocks (the main camera block, the left eye's occlusion grid)
are staged as before.
And the helpers, cut out of vk_draw.cpp and compiled with the real widening (stereo_math.h): the switch's values; a staged
patch equal to the in-place one counted as compared and not differing; a changed byte or decision counted and logged with
its offset; a block the patch refuses (an orthographic view's) the same both ways; the 600-frame report.
No game or GPU is needed.

python -I -B tests/test_stereo_cull_stage.py [--cxx g++]
"""
import argparse
import os
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "gpu" / "vk" / "vk_draw.cpp"
MATH = ROOT / "gpu" / "vk" / "stereo_math.h"


def check_source(draw):
    start = draw.index("const int cull_stage = ")
    site = draw[start:draw.index("// (longshot) the mods' constant hooks", start)]
    gate = site[:site.index(";")]
    for cond in ("cull_block", "nc <= STEREO_CULL_BLOCK_BYTES", "!cur->streams[cur->si].cached", "cull_stage_mode()"):
        if cond not in gate:
            raise SystemExit("the culling block is staged without %s" % cond)
    stage = site[site.index("const bool stage = "):]
    stage = stage[:stage.index(";")]
    for need in ("cull_block ? cull_stage == 1", "left_occ_block || (stereo_eye_right && u.size == STEREO_BLOCK_BYTES)",
                 "nc <= STEREO_BLOCK_BYTES", "!cur->streams[cur->si].cached"):
        if need not in stage:
            raise SystemExit("the staging decision lacks %s" % need)
    # (the copy, then the overlay, then the comparison's staged patch, then the in-place one, then the comparison)
    order = ["uint8_t* const p = stage ? staging : mapped;", "ub_overlay_onto(u.addr, nc, p);",
             "const int staged = cull_stage == 2 ? cull_stage_copy(p, nc) : -1;", "const bool patched = cull_block ? stereo_eyes_cull(p, nc)",
             "if (staged >= 0) cull_stage_check(staged != 0, patched, p, nc);", "if (patched) {",
             "if (stage) std::memcpy(mapped, p, nc), cull_stage_stats.staged += cull_block;"]
    at = -1
    for step in order:
        i = site.find(step)
        if i < 0:
            raise SystemExit("the patch site lacks: " + step)
        if i < at:
            raise SystemExit("the patch site's steps are out of order at: " + step)
        at = i
    if ": left_occ_block ? stereo_eyes_occlusion_left(p, nc)" not in site or \
            ": stereo_eyes_camera(p, nc, u.size, stereo_desc_prog, stereo_slot);" not in site:
        raise SystemExit("the other blocks' patches are no longer decided at the site")
    if "alignas(64) static thread_local uint8_t staging[STEREO_BLOCK_BYTES];" not in draw[start - 300:start]:
        raise SystemExit("the staging buffer changed")
    sw = (ROOT / "gpu" / "vk" / "switches.def").read_text(encoding="utf-8")
    if "SW(RX_VK_STEREO_CULL_STAGE, kill, enum," not in sw:
        raise SystemExit("switches.def has no row for RX_VK_STEREO_CULL_STAGE")


FIXTURE = r'''
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include "%(math)s"

static std::string logged;
static void logf(const char* fmt, ...) {
    char line[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    logged += line, logged += "\n";
}
static uint64_t frame_no = 0;
static uint64_t texture_frame_no() { return frame_no; }
// (the renderer's patch, its eye distance fixed: stereo_eyes_cull widens the planes, stereo_math.h)
static bool stereo_eyes_cull(uint8_t* b, uint64_t n) {
    return stereo_cull_widen(b, (unsigned)(n < STEREO_CULL_BLOCK_BYTES ? n : STEREO_CULL_BLOCK_BYTES), 0.03f, 5.0f) != 0;
}

%(helpers)s

static void planes(unsigned char* b, bool ortho) {
    const float p00 = 1.206f, p11 = 2.144f, cs = 0.8f, sn = 0.6f;
    const float c[3] = {10.0f, 2.0f, -3.0f}, r[3] = {cs, 0, -sn}, u[3] = {0, 1, 0}, f[3] = {-sn, 0, -cs};
    float pl[6][4];
    const float ax = atanf(1.0f / p00), ay = atanf(1.0f / p11);
    for (int j = 0; j < 3; j++) {
        pl[0][j] = ortho ? -r[j] : -cosf(ax) * r[j] - sinf(ax) * f[j];
        pl[1][j] = ortho ? r[j] : cosf(ax) * r[j] - sinf(ax) * f[j];
        pl[2][j] = -f[j], pl[3][j] = f[j];
        pl[4][j] = cosf(ay) * u[j] - sinf(ay) * f[j];
        pl[5][j] = -cosf(ay) * u[j] - sinf(ay) * f[j];
    }
    for (int i = 0; i < 6; i++) pl[i][3] = -(pl[i][0] * c[0] + pl[i][1] * c[1] + pl[i][2] * c[2]);
    pl[2][3] += 0.1f, pl[3][3] -= 25000.0f;
    memcpy(b + STEREO_CULL_PLANES_AT, pl, sizeof pl);
}

static int fail(const char* why) { printf("FAIL: %%s\n%%s", why, logged.c_str()); return 1; }

int main(int argc, char** argv) {
    const std::string c = argc > 1 ? argv[1] : "";
    if (c == "mode") { printf("%%d\n", cull_stage_mode()); return 0; }
    alignas(64) static uint8_t src[STEREO_CULL_BLOCK_BYTES], in_place[STEREO_CULL_BLOCK_BYTES], stream[STEREO_CULL_BLOCK_BYTES];
    const uint64_t nc = STEREO_CULL_BLOCK_BYTES;
    if (c == "compare") {
        for (unsigned i = 0; i < nc; i++) src[i] = (uint8_t)(i * 7);
        planes(src, false);
        // (the old path: patched in place in the stream; the new one: patched in the buffer, stored when patched)
        memcpy(in_place, src, nc);
        const bool old_patched = stereo_eyes_cull(in_place, nc);
        alignas(64) static uint8_t staging[STEREO_CULL_BLOCK_BYTES];
        memcpy(staging, src, nc);
        memset(stream, 0xcd, nc);
        const bool new_patched = stereo_eyes_cull(staging, nc);
        if (new_patched) memcpy(stream, staging, nc);
        if (!old_patched || !new_patched) return fail("the authored planes were not widened");
        if (memcmp(stream, in_place, nc)) return fail("the staged block's stored bytes differ from the in-place patch's");
        if (!memcmp(stream, src, nc)) return fail("the patch changed nothing");
        // (=2 at the site: the staged patch on a copy first, then the in-place one, compared)
        memcpy(in_place, src, nc);
        int staged = cull_stage_copy(in_place, nc);
        bool direct = stereo_eyes_cull(in_place, nc);
        cull_stage_check(staged != 0, direct, in_place, nc);
        if (cull_stage_stats.compared != 1 || cull_stage_stats.differed != 0 || !logged.empty())
            return fail("equal patches were counted as differing");
        // (a byte the in-place patch left otherwise: counted, its offset logged)
        memcpy(in_place, src, nc);
        staged = cull_stage_copy(in_place, nc);
        direct = stereo_eyes_cull(in_place, nc);
        in_place[0x4c4] ^= 1;
        cull_stage_check(staged != 0, direct, in_place, nc);
        if (cull_stage_stats.compared != 2 || cull_stage_stats.differed != 1) return fail("a changed byte was not counted");
        if (logged.find("first byte 0x4c4 of 0x700") == std::string::npos) return fail("the changed byte's offset was not logged");
        // (a decision apart: counted)
        cull_stage_check(true, false, in_place, nc);
        if (cull_stage_stats.differed != 2) return fail("a differing decision was not counted");
        // (an orthographic view's planes: refused both ways, nothing to compare in its bytes)
        for (unsigned i = 0; i < nc; i++) src[i] = (uint8_t)(i * 7);
        planes(src, true);
        memcpy(in_place, src, nc);
        staged = cull_stage_copy(in_place, nc);
        direct = stereo_eyes_cull(in_place, nc);
        if (staged || direct) return fail("an orthographic view's planes were taken");
        cull_stage_check(staged != 0, direct, in_place, nc);
        if (cull_stage_stats.differed != 2 || memcmp(in_place, src, nc)) return fail("a refused block was counted or changed");
        puts("compare ok");
        return 0;
    }
    if (c == "report") {
        frame_no = 10;
        cull_stage_report();
        cull_stage_stats.staged = 1200;
        frame_no = 609;
        cull_stage_report();
        if (!logged.empty()) return fail("reported before 600 frames");
        frame_no = 610;
        cull_stage_report();
        if (logged.find("culling blocks staged 2.0 a frame, compared 0.0 a frame, 0 differed (RX_VK_STEREO_CULL_STAGE=") == std::string::npos)
            return fail("the 600-frame report is not the expected line");
        if (cull_stage_stats.staged || cull_stage_stats.frame != 610) return fail("the report did not start a new period");
        puts("report ok");
        return 0;
    }
    return fail("unknown case");
}
'''


def helpers(draw):
    start = draw.index("int cull_stage_mode() {")
    end = draw.index("// (stereo) HOS_STEREO_FOG_CULL", start)
    return draw[start:end].replace("__declspec(noinline) ", "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    draw = DRAW.read_text(encoding="utf-8")
    check_source(draw)
    with tempfile.TemporaryDirectory(prefix="cull-stage-") as tmp:
        src = Path(tmp) / "fixture.cpp"
        src.write_text(FIXTURE % {"math": MATH.as_posix(), "helpers": helpers(draw)}, encoding="utf-8")
        exe = Path(tmp) / "fixture.exe"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-D_CRT_SECURE_NO_WARNINGS", str(src), "-o", str(exe)], check=True, timeout=180)
        for value, want in ((None, "1"), ("0", "0"), ("1", "1"), ("2", "2"), ("7", "1"), ("", "1")):
            env = {k: v for k, v in os.environ.items() if k != "RX_VK_STEREO_CULL_STAGE"}
            if value is not None:
                env["RX_VK_STEREO_CULL_STAGE"] = value
            got = subprocess.run([str(exe), "mode"], capture_output=True, text=True, env=env, timeout=30).stdout.strip()
            if got != want:
                raise SystemExit("RX_VK_STEREO_CULL_STAGE=%r gave mode %s, expected %s" % (value, got, want))
        for case in ("compare", "report"):
            env = {k: v for k, v in os.environ.items() if k != "RX_VK_STEREO_CULL_STAGE"}
            r = subprocess.run([str(exe), case], capture_output=True, text=True, env=env, timeout=30)
            print(r.stdout, end="")
            if r.returncode:
                raise SystemExit("FAIL: " + case)
    print("PASS: the culling block's staged patch is the in-place one's bytes, compared and reported")


if __name__ == "__main__":
    main()
