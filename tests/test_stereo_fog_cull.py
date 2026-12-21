# SPDX-License-Identifier: GPL-3.0-or-later
"""The fog's cell skipping in the right eye (HOS_STEREO_FOG_CULL, gpu/vk/vk_draw.cpp fog_cull_copy, stereo_math.h).

The fog's cell classification (program ee7764a6b1ef459c) skips a cell that lies behind its screen tile's farthest depth: the
largest of 5 taps of fma(|tile|, scale, bias) from a scene storage buffer (c0+0x50; bias at +0, scale at +0x18). Only
left-eye passes fill that table, so the right eye skipped cells with the left eye's depths: holes in its haze beside near
things (the doorway from Link's house). With the switch at 1 the right eye's
dispatch reads a copy of the buffer with scale 0 and bias FLT_MAX: no cell is skipped, whatever the scale's sign; 2 does it
in both eyes, to check that skipping nothing leaves the left eye's picture as it was.

The source: the switch read once (1 by default, 0-2); the binding found only for the fog program's read-only single binding
at c0+0x50, in a stereo frame, after its descriptor is written by either path, each build starting with none; the copy recorded after the
descriptors are built and before they are bound, between barriers, its two words filled with the header's constants, and
the binding pointed at the copy.
And the header, compiled: the shader's test as the helper has it skips a cell behind the tile's farthest depth and keeps
one in front (and with the left eye's depths, skips a cell the right eye sees: the fault); with the copy's two words no cell
is skipped for any tile value (negative, zero, huge, infinite, NaN) and either sign of the scale; the binding choice.
No game or GPU is needed.

python -I -B tests/test_stereo_fog_cull.py [--cxx g++]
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
SWITCHES = ROOT / "gpu" / "vk" / "switches.def"


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def in_order(text, steps, what):
    at = -1
    for step in steps:
        i = text.find(step, at + 1)
        if i < 0:
            raise SystemExit("%s lacks, in order: %s" % (what, step))
        at = i


def check_source(draw):
    mode = section(draw, "int fog_cull_mode() {", "struct FogCullPending")
    for need in ('getenv("HOS_STEREO_FOG_CULL")', "e && *e ? atoi(e) : 1", "m >= 0 && m <= 2 ? m : 1", "static const int v"):
        if need not in mode:
            raise SystemExit("fog_cull_mode lacks: " + need)

    build = section(draw, "void build_descriptors(const NvnState& s, const Program& p) {", "bool bind_descriptors(")
    in_order(build, ["out.prog = &p;", "stereo_frame && p.compute ? fog_cull_mode() : 0;", "fog_pending.on = false;",
                     "for (const auto& d : info.storage_buffers_descriptors) {", "auto note_fog =",
                     "stereo_fog_cull_wanted(stereo_fog_mode, stereo_eye_right, p.key, d.cbuf_index, off, d.count, d.is_written))",
                     "fog_pending = FogCullPending{true, out.bufs.size() - 1, b.buffer, b.offset, n, at};",
                     "out.bufs.push_back({cached_ref.buffer, cached_ref.offset, n});", "note_fog(cached_ref, n, off, addr - base);",
                     "out.bufs.push_back(actual_buf);", "note_fog(b, n, off, addr - base);"],
             "build_descriptors")
    if build.count("fog_pending = FogCullPending{") != 1:
        raise SystemExit("build_descriptors finds the fog's binding in more than one place")

    # (the dispatch: descriptors built, the copy, then the bind)
    disp = draw[draw.index("grid_patch_want = indirect, grid_patch_at = UINT64_MAX;"):]
    disp = disp[:disp.index("stereo_eyes_save_op(p.key, true,")]
    in_order(disp, ["build_descriptors(s, p);", "if (fog_pending.on) fog_cull_copy(cmd, dw().bufs[fog_pending.slot]);",
                    # (Longshot 4.2: a dispatch left out says why, SKIP_DISPATCH)
                    "if (!(draw_overhead_lean_mode ? bind_descriptors_lean : bind_descriptors)(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p)) SKIP_DISPATCH("],
             "the dispatch path")
    if draw.count("fog_cull_copy(cmd,") != 1:
        raise SystemExit("fog_cull_copy is called from more than the dispatch path")

    copy = section(draw, "void fog_cull_copy(VkCommandBuffer cmd, VkDescriptorBufferInfo& binding) {", "// (stereo) RX_VK_EYECAM_MEMO")
    in_order(copy, ["fog_pending.on = false;", "VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT",
                    "f.size > STEREO_FOG_SCENE_MAX || (f.at & 3) || f.at + STEREO_FOG_SCALE_AT + 4 > f.size", "return;",
                    "full_barrier(cmd,", "vkCmdCopyBuffer(cmd, f.buffer, fog_copy_buffer, 1, &c);", "full_barrier(cmd,",
                    "vkCmdFillBuffer(cmd, fog_copy_buffer, f.at + STEREO_FOG_BIAS_AT, 4, STEREO_FOG_FAR_BITS);",
                    "vkCmdFillBuffer(cmd, fog_copy_buffer, f.at + STEREO_FOG_SCALE_AT, 4, 0u);", "full_barrier(cmd,",
                    "binding = VkDescriptorBufferInfo{fog_copy_buffer, 0, f.size};"], "fog_cull_copy")
    if "const VkBufferCopy c{f.offset, 0, f.size};" not in copy:
        raise SystemExit("the copy does not take the binding's whole range to the copy's start")

    memo = section(build, "const int sm_mode = (", "uint64_t sm_stamp")
    if "!guard" not in memo or "stereo_right_desc_memo_tls()" not in memo:
        raise SystemExit("a guarded dispatch can use a memoized binding, or right-eye storage shares the left-eye memo")

    if "SW(HOS_STEREO_FOG_CULL, kill, enum," not in SWITCHES.read_text(encoding="utf-8"):
        raise SystemExit("switches.def has no row for HOS_STEREO_FOG_CULL")


FIXTURE = r'''
#include <cfloat>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "%(math)s"

static int fail(const char* why) { printf("FAIL: %%s\n", why); return 1; }
static float from_bits(uint32_t u) { float f; memcpy(&f, &u, 4); return f; }

int main() {
    // (the shader's test with the game's encoding, scale > 0: a tile whose farthest surface is 10 m)
    const float near_tile[5] = {10, 10, 10, 10, 10}, far_tile[5] = {60, 60, 60, 60, 60};
    if (!stereo_fog_cell_skipped(20.0f, near_tile, 1.0f, 0.0f)) return fail("a cell behind the tile's farthest depth was kept");
    if (stereo_fog_cell_skipped(5.0f, near_tile, 1.0f, 0.0f)) return fail("a cell in front of the tile's surfaces was skipped");
    // (the fault: the right eye sees 60 m away in this tile, the left eye's near post 10 m: its cell at 20 m skipped)
    if (stereo_fog_cell_skipped(20.0f, far_tile, 1.0f, 0.0f)) return fail("the right eye's own depths skip a visible cell");
    if (!stereo_fog_cell_skipped(20.0f, near_tile, 1.0f, 0.0f)) return fail("the left eye's depths do not show the fault");
    // (the max ignores a NaN tap, as the shader's NMax)
    const float one_nan[5] = {NAN, 10, 10, 10, 10};
    if (!stereo_fog_cell_skipped(20.0f, one_nan, 1.0f, 0.0f)) return fail("a NaN tap hid the others");

    // (the copy: its bias and scale words as the dispatch path fills them, read back as the shader reads them)
    unsigned char buf[0x40];
    memset(buf, 0x5a, sizeof buf);
    const uint32_t far_bits = STEREO_FOG_FAR_BITS, zero = 0;
    memcpy(buf + STEREO_FOG_BIAS_AT, &far_bits, 4);
    memcpy(buf + STEREO_FOG_SCALE_AT, &zero, 4);
    float bias, scale;
    memcpy(&bias, buf + STEREO_FOG_BIAS_AT, 4);
    memcpy(&scale, buf + STEREO_FOG_SCALE_AT, 4);
    if (bias != FLT_MAX || scale != 0.0f) return fail("the fill constants are not FLT_MAX and 0");
    if ((STEREO_FOG_SCALE_AT %% 4) != 0 || (STEREO_FOG_BIAS_AT %% 4) != 0) return fail("the words are not 4-byte aligned for vkCmdFillBuffer");

    // (no cell skipped for any tile value and any slice depth up to FLT_MAX)
    const float tiles[] = {0.0f, -0.0f, 1e-38f, 1e-45f, 0.5f, 1.0f, 10.0f, 1e4f, 3e38f, -7.0f, -3e38f, FLT_MAX, -FLT_MAX,
                           INFINITY, -INFINITY, NAN, from_bits(0xffc00001u), from_bits(0x00000001u)};
    const float depths[] = {0.0f, 1e-3f, 0.1f, 1.0f, 30.0f, 1000.0f, 1e6f, 1e30f, 3e38f, FLT_MAX};
    const int nt = (int)(sizeof tiles / sizeof tiles[0]);
    int cases = 0;
    for (int a = 0; a < nt; a++)
        for (int b = 0; b < nt; b++) {
            const float taps[5] = {tiles[a], tiles[b], tiles[(a + b) %% nt], tiles[(a * 3 + 1) %% nt], tiles[(b * 5 + 2) %% nt]};
            for (float z : depths) {
                cases++;
                if (stereo_fog_cell_skipped(z, taps, scale, bias)) {
                    printf("tile %%g %%g, depth %%g\n", tiles[a], tiles[b], z);
                    return fail("the copy's words still skip a cell");
                }
            }
        }
    // (whatever the game's scale sign was: the copy replaces it; the old words with a negative scale do skip)
    if (!stereo_fog_cell_skipped(20.0f, near_tile, -1.0f, 0.0f)) return fail("a negative scale was expected to skip here");

    // (the binding choice)
    const unsigned long long fog = STEREO_FOG_PROG;
    if (!stereo_fog_cull_wanted(1, 1, fog, 0, 0x50, 1, 0)) return fail("mode 1 does not take the right eye's fog binding");
    if (stereo_fog_cull_wanted(1, 0, fog, 0, 0x50, 1, 0)) return fail("mode 1 takes the left eye's");
    if (!stereo_fog_cull_wanted(2, 0, fog, 0, 0x50, 1, 0) || !stereo_fog_cull_wanted(2, 1, fog, 0, 0x50, 1, 0))
        return fail("mode 2 does not take both eyes'");
    if (stereo_fog_cull_wanted(0, 1, fog, 0, 0x50, 1, 0) || stereo_fog_cull_wanted(3, 1, fog, 0, 0x50, 1, 0))
        return fail("a mode other than 1 or 2 takes it");
    if (stereo_fog_cull_wanted(1, 1, 0x27ee9883e2a20323ull, 0, 0x50, 1, 0)) return fail("another program's binding is taken");
    if (stereo_fog_cull_wanted(1, 1, fog, 0, 0x60, 1, 0) || stereo_fog_cull_wanted(1, 1, fog, 1, 0x50, 1, 0))
        return fail("another binding of the fog program is taken");
    if (stereo_fog_cull_wanted(1, 1, fog, 0, 0x50, 1, 1)) return fail("a written binding is taken");
    if (stereo_fog_cull_wanted(1, 1, fog, 0, 0x50, 2, 0)) return fail("a table entry is taken");
    printf("header ok (%%d cases)\n", cases);
    return 0;
}
'''

MODE_FIXTURE = r'''
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
static void logf(const char*, ...) {}
%(mode)s
int main() { printf("%%d\n", fog_cull_mode()); return 0; }
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    draw = DRAW.read_text(encoding="utf-8")
    check_source(draw)
    flags = ["-std=c++20", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS"]
    with tempfile.TemporaryDirectory(prefix="fog-cull-") as tmp:
        src = Path(tmp) / "fixture.cpp"
        src.write_text(FIXTURE % {"math": MATH.as_posix()}, encoding="utf-8")
        exe = Path(tmp) / "fixture.exe"
        subprocess.run([args.cxx, *flags, "-fno-fast-math", str(src), "-o", str(exe)], check=True, timeout=180)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
        print(r.stdout, end="")
        if r.returncode:
            raise SystemExit("FAIL: header")

        msrc = Path(tmp) / "mode.cpp"
        msrc.write_text(MODE_FIXTURE % {"mode": section(draw, "int fog_cull_mode() {", "struct FogCullPending")},
                        encoding="utf-8")
        mexe = Path(tmp) / "mode.exe"
        subprocess.run([args.cxx, *flags, str(msrc), "-o", str(mexe)], check=True, timeout=180)
        for value, want in ((None, "1"), ("0", "0"), ("1", "1"), ("2", "2"), ("3", "1"), ("-1", "1"), ("", "1")):
            env = {k: v for k, v in os.environ.items() if k != "HOS_STEREO_FOG_CULL"}
            if value is not None:
                env["HOS_STEREO_FOG_CULL"] = value
            got = subprocess.run([str(mexe)], capture_output=True, text=True, env=env, timeout=30).stdout.strip()
            if got != want:
                raise SystemExit("HOS_STEREO_FOG_CULL=%r gave mode %s, expected %s" % (value, got, want))
    print("PASS: the right eye's fog reads a copy that skips no cell, chosen, recorded and bound as intended")


if __name__ == "__main__":
    main()
