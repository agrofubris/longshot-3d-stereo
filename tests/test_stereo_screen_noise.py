#!/usr/bin/env python3
"""A noise the game reads at the screen's place, given the right eye's move (HOS_STEREO_SCREEN_NOISE, gpu/vk/stereo_noise_patch.h).

The light around an important item held out of a big chest (program 79ce11b9e1a29d45) reads its clouds' noise at the
pixel's place on the screen, u = Fma((x + w) / 2, 1 / w, offset): the same place of both eyes' pictures, which the packing
shows at infinity, far behind the chest (masterotaku, 2026-12-17). The patched stage adds du / w to the offset, du a push
constant the right eye's draws set to k conv and the left eye's to 0.

A fragment stage of the same shape, made up here (no game's code), compiled by glslang: two noise places from x, one from y,
the depth lookup at the screen's place (the plain product), and a place from another input's x. The patch is run over it,
spirv-val checks the result, and each place is looked at: the two from x take c + du * (1 / w), read from the push constant at
the offset given; the one from y, the depth lookup and the other input's are as they were. Words it must leave alone (a vertex
stage, a stage with a push constant block of its own, a stage with no such place) come back the same. Then the renderer's
side, in its source: the patch where the program cache makes the module, the push at the same offset in both the draw's and
the stereo plan's replay, the move k conv in the right eye only, and the switch. No game or GPU needed.

python -I -B tests/test_stereo_screen_noise.py [--cxx clang++] [--glslang glslangValidator] [--spirv-val spirv-val]
"""
import argparse
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}", "--glslang", "{glslang}", "--spirv-val", "{spirv_val}"]
ROOT = Path(__file__).resolve().parents[1]
PUSH_AT = 36

STAGE = r'''#version 450
layout(location = 12) in vec4 clip;      // (the clip position, as the game's stage has it)
layout(location = 3) in vec4 other;
layout(set = 0, binding = 0) uniform sampler2D noise;
layout(set = 0, binding = 1) uniform sampler2D depth;
layout(set = 0, binding = 2, std430) buffer Offsets { float off[4]; };
layout(location = 0) out vec4 colour;
void main() {
    float inv = 1.0 / clip.w;
    float a = (clip.x + clip.w) * 0.5;
    float b = fma(clip.y, -0.5, clip.w * 0.5);
    float u1 = fma(a, inv, off[0]);
    float u2 = fma(a, inv, off[1]);
    float v = fma(b, inv, off[2]);
    precise float du = a * inv, dv = b * inv;   // (precise, as the game's own: no reassociation into (x + w) / 2w)
    float far = texture(depth, vec2(du, dv)).x;
    float o = fma(other.x, inv, off[3]);
    colour = texture(noise, vec2(u1, v)) + texture(noise, vec2(u2, v + dv)) + vec4(far, o, 0.0, 1.0);
}
'''
VERTEX = r'''#version 450
layout(location = 0) in vec4 p;
layout(location = 12) out vec4 clip;
void main() { clip = p; gl_Position = p; }
'''
OWN_PUSH = STAGE.replace("void main() {", "layout(push_constant) uniform P { float s; } pc;\nvoid main() {").replace(
    "vec4(far, o, 0.0, 1.0)", "vec4(far, o, pc.s, 1.0)")
NO_PLACE = STAGE.replace("float far = texture(depth, vec2(du, dv)).x;", "float far = texture(depth, vec2(0.5)).x;")

HARNESS = r'''
#include <cstdio>
#include <vector>
#include "stereo_noise_patch.h"
int main(int, char** v) {
    FILE* f = std::fopen(v[1], "rb");
    std::vector<uint32_t> w;
    uint32_t x;
    while (std::fread(&x, 4, 1, f) == 1) w.push_back(x);
    std::fclose(f);
    std::printf("%d\n", stereo_screen_noise_patch(w, %PUSH%));
    f = std::fopen(v[2], "wb");
    std::fwrite(w.data(), 4, w.size(), f);
    std::fclose(f);
    return 0;
}
'''


def words(path):
    b = Path(path).read_bytes()
    return list(struct.unpack("<%dI" % (len(b) // 4), b))


def parse(w):
    """(opcode, operands) of each instruction"""
    out, i = [], 5
    while i < len(w):
        n, op = w[i] >> 16, w[i] & 0xffff
        out.append((op, w[i + 1:i + n]))
        i += n
    return out


def check(ins, failed):
    defs = {o[1]: (op, o) for op, o in ins if op in (12, 61, 65, 129, 133, 136) and len(o) > 1}
    glsl = next(o[0] for op, o in ins if op == 11)
    loads = {o[1]: o[2] for op, o in ins if op == 61}
    push_vars = [o[1] for op, o in ins if op == 59 and o[2] == 9]
    if len(push_vars) != 1:
        return failed("one push constant variable expected, got %d" % len(push_vars))
    pv = push_vars[0]
    struct_ptr = next(o[0] for op, o in ins if op == 59 and o[1] == pv)
    st = next(o[2] for op, o in ins if op == 32 and o[0] == struct_ptr)
    if not any(op == 71 and o[:2] == [st, 2] for op, o in ins):
        failed("the push constant block is not decorated Block")
    if not any(op == 72 and o[:4] == [st, 0, 35, PUSH_AT] for op, o in ins):
        failed("the push constant's member is not at offset %d" % PUSH_AT)
    entry = next(o for op, o in ins if op == 15)
    if pv not in entry:
        failed("the push constant variable is not in the entry point's interface (SPIR-V 1.4 on)")
    # (the clip position's components: loads through an access chain into the input at location 12)
    loc = {o[0]: o[2] for op, o in ins if op == 71 and o[1] == 30}
    clip = next(v for v, l in loc.items() if l == 12)
    consts = {o[1]: o[2] for op, o in ins if op == 43}
    comp = {}
    for op, o in ins:
        if op == 65 and o[2] == clip and len(o) == 4:
            comp[o[1]] = consts.get(o[3])
    def made_of(i, seen=None):
        """the clip components a value is made from"""
        seen = seen if seen is not None else set()
        if i in seen or i not in defs:
            return set()
        seen.add(i)
        op, o = defs[i]
        if op == 61:
            return {comp[o[2]]} if o[2] in comp else set()
        return set().union(*(made_of(x, seen) for x in (o[4:] if op == 12 else o[2:])))   # (an ExtInst's set and number are literals)
    def du_term(c, inv):
        """c is FAdd(c0, FMul(Load(AccessChain(push var, 0)), inv)): c0, or None"""
        if c not in defs or defs[c][0] != 129:
            return None
        c0, m = defs[c][1][2], defs[c][1][3]
        if m not in defs or defs[m][0] != 133 or defs[m][1][3] != inv:
            return None
        ld = defs[m][1][2]
        if ld not in loads or loads[ld] not in defs or defs[loads[ld]][0] != 65 or defs[loads[ld]][1][2] != pv:
            return None
        return c0
    fmas = [o for op, o in ins if op == 12 and o[2] == glsl and o[3] == 50]
    x_places = [f for f in fmas if made_of(f[4]) == {0, 3}]
    y_places = [f for f in fmas if made_of(f[4]) == {1, 3}]
    others = [f for f in fmas if not made_of(f[4]) & {0, 1}]
    if len(x_places) != 2 or len(y_places) != 1 or len(others) != 1:
        return failed("the made-up stage's places not found (x %d, y %d, other %d)" % (len(x_places), len(y_places), len(others)))
    for f in x_places:
        if du_term(f[6], f[5]) is None:
            failed("a noise place from x does not take + du * (1 / w) from the push constant")
    for f in y_places + others:
        if du_term(f[6], f[5]) is not None or (f[6] in defs and defs[f[6]][0] == 129):
            failed("a place that is not the noise's from x was changed")
    reads = [o for op, o in ins if op == 133 and any(x in loads and loads[x] in defs and defs[loads[x]][0] == 65 and defs[loads[x]][1][2] == pv
                                                      for x in o[2:4])]
    if len(reads) != 2:
        failed("%d products take the push constant, 2 expected (du * (1 / w) at each noise place from x)" % len(reads))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    p.add_argument("--glslang", default="glslangValidator")
    p.add_argument("--spirv-val", default="spirv-val")
    a = p.parse_args()
    errors = []
    failed = lambda m: errors.append(m)
    with tempfile.TemporaryDirectory(prefix="stereo-screen-noise-") as d:
        d = Path(d)
        (d / "t.cpp").write_text(HARNESS.replace("%PUSH%", str(PUSH_AT)), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                        "-I", str(ROOT / "gpu/vk"), str(d / "t.cpp"), "-o", str(d / "t.exe")], check=True)
        def patched(src, name, stage):
            (d / (name + "." + stage)).write_text(src, encoding="utf-8")
            subprocess.run([a.glslang, "-V", "-Os", "--target-env", "vulkan1.3", "-o", str(d / (name + ".spv")), str(d / (name + "." + stage))],
                           check=True, stdout=subprocess.DEVNULL)
            r = subprocess.run([str(d / "t.exe"), str(d / (name + ".spv")), str(d / (name + "_p.spv"))], capture_output=True, text=True, check=True)
            return int(r.stdout), words(d / (name + ".spv")), words(d / (name + "_p.spv")), d / (name + "_p.spv")
        n, before, after, path = patched(STAGE, "stage", "frag")
        if n != 2:
            failed("the made-up stage: %d places patched, 2 expected" % n)
        r = subprocess.run([a.spirv_val, "--target-env", "vulkan1.3", str(path)], capture_output=True, text=True)
        if r.returncode:
            failed("spirv-val refuses the patched stage: " + (r.stdout + r.stderr)[:600])
        if after[3] <= before[3]:
            failed("the module's bound was not raised")
        check(parse(after), failed)
        for src, name, stage in ((VERTEX, "vertex", "vert"), (OWN_PUSH, "own_push", "frag"), (NO_PLACE, "no_place", "frag")):
            n, before, after, _ = patched(src, name, stage)
            if n or before != after:
                failed("%s: %d places patched, the words %s: expected none, as they were" % (name, n, "the same" if before == after else "changed"))
    # (the renderer's side)
    src = lambda f: (ROOT / f).read_text(encoding="utf-8")
    prog, draw, eyes, lit = src("gpu/vk/vk_progcache.cpp"), src("gpu/vk/vk_draw.cpp"), src("gpu/vk/vk_stereo_eyes.cpp"), src("gpu/vk/vk_rt_lit.cpp")
    # (Longshot 4.2 dropped the fallback's fit shift: the patch's offset is kStereoNoisePushOffset, the push range's last 4
    # bytes, which no stage reads and nothing else pushes; vk_draw.cpp pins it to the fallback's push layout)
    if "stereo_screen_noise_patch(spirv, kStereoNoisePushOffset)" not in prog:
        failed("vk_progcache.cpp does not patch at kStereoNoisePushOffset")
    if "constexpr uint32_t kStereoNoisePushOffset = 88;" not in src("gpu/vk/vk_stereo_eyes.h") or not re.search(
            r"static_assert\(kStereoNoisePushOffset == Shader::Backend::SPIRV::MESH_FALLBACK_INDIRECT_INPUT_PUSH_OFFSET \+ 8 &&\s*"
            r"kStereoNoisePushOffset \+ 4 <= Shader::Backend::SPIRV::MESH_FALLBACK_PUSH_END\);", draw):
        failed("kStereoNoisePushOffset is not pinned to the mesh fallback's push range")
    # (Longshot 4.2's mesh capture keeps a temporal program's code between the two: the patched code, as the module's)
    if len(re.findall(r"stereo_noise_stage\((?:key|prog\.key), st\.vk_stage, spirv\);\s*\n(?:\s*if \(keep_code\) kept_code\.push_back\(spirv\);\s*\n)?"
                      r"\s*(?:if \(ok\) made\[i\]|st\.module) = make_module", prog)) != 2:
        failed("the program cache's two places that make a stage's module from its code do not patch it first")
    if "stereo_noise_stage(plain.key, VK_SHADER_STAGE_FRAGMENT_BIT, code);" not in lit:
        failed("a lit variant's fragment stage is not patched as the program's own")
    if "if (stage != VK_SHADER_STAGE_FRAGMENT_BIT || !stereo_screen_noise_prog(key) || !stereo_screen_noise_on()) return;" not in prog:
        failed("the patch is not limited to the listed programs' fragment stages, with the switch on")
    pushes = re.findall(r"const float du = stereo_eyes_screen_du\(\);\s*\n\s*std::memcpy\((data|eye_push) \+ kStereoNoisePushOffset, &du, 4\);", draw)
    if sorted(pushes) != ["data", "eye_push"]:
        failed("the draw's push and the stereo plan's replay do not both push the move at the patch's offset (%s)" % pushes)
    if "vkCmdPushConstants(cmd, rec.layout, rec.push_stages, 0, kPushSize, push);" not in draw:
        failed("the stereo plan's replay pushes the left eye's recorded data, not its own copy with the move")
    if "if (!p.fallback && stereo_screen_noise_prog(p.key) && stereo_screen_noise_on()) p.uses_push = true;" not in draw:
        failed("a patched program is not marked as using push constants: nothing would be pushed")
    m = re.search(r"float stereo_eyes_screen_du\(\) \{(.*?)\n\}", eyes, re.S)
    body = m.group(1) if m else ""
    for need in ("!stereo_eye_right", "!stereo_screen_noise_on()", "!stereo_eyes_shifting()", "camera_in_projection()",
                 "const float k = eye_k();", "effective_conv(k, pic_p00);", "const float du = k * conv;"):
        if need not in body:
            failed("stereo_eyes_screen_du lacks %r: the move is k conv, in the right eye's shifted draws only" % need)
    m = re.search(r"bool stereo_screen_noise_on\(\) \{(.*?)\n\}", eyes, re.S)
    if not m or 'getenv("HOS_STEREO_SCREEN_NOISE")' not in m.group(1) or '!strcmp(e, "0")' not in m.group(1):
        failed("HOS_STEREO_SCREEN_NOISE=0 does not turn the patch off")
    if "SW(HOS_STEREO_SCREEN_NOISE, diag, bool," not in src("gpu/vk/switches.def"):
        failed("switches.def has no row for HOS_STEREO_SCREEN_NOISE")
    if errors:
        raise SystemExit("stereo screen noise:\n  " + "\n  ".join(errors))
    print("stereo screen noise: ok")


if __name__ == "__main__":
    main()
