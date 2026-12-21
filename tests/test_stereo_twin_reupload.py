#!/usr/bin/env python3
"""What the right eye's images keep when a texture's memory is looked at again (gpu/vk/vk_stereo_eyes.cpp
stereo_eyes_twin, stereo_eyes_replay_begin).

A texture uploaded from the game's memory is the same for both eyes, so its right-eye twin is copied again from the left image
at the next command buffer. The copy was made after any move of Texture::upload_gen, which also moves when nothing is uploaded
(a check of the memory) and for a render target sampled just before it is drawn: the right eye's full-size linear depth (f8c237d19f90b5fb's)
was replaced by the left eye's as the camera turned, and the floor mist, upsampled by that depth, had hard-edged holes.

The real functions are cut out and compiled over images that hold one number each. The texture's fields move as vk_texture.cpp
moves them, which is checked in its source. No game or GPU needed.

python -I -B tests/test_stereo_twin_reupload.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import re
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
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <map>
#include <vector>
int failures = 0;
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), failures++; } while (0)
struct VkCommandBuffer {};
using VkImage = int*;
enum { VK_IMAGE_TYPE_2D, VK_IMAGE_TYPE_3D, VK_IMAGE_LAYOUT_GENERAL };
struct Sub { int aspect; uint32_t level, layer, layers; };
struct Off { int x, y, z; };
struct Ext { uint32_t w, h, d; };
struct VkImageCopy { Sub a; Off b; Sub c; Off d; Ext e; };
struct Texture {
    uint32_t id = 1; int value = 0; bool gpu_written = false;
    uint64_t upload_gen = 0; uint32_t content_upload_gen = 0;
};
struct Twin { uint32_t id = 1; int value = 0; int* image = nullptr; uint32_t upload_gen = 0, levels = 1, layers = 1, width = 1, height = 1, depth = 1; int aspect = 1, type = 0; };
std::map<const Texture*, Twin> twins;
int copies = 0, barriers = 0;
void end_pass(VkCommandBuffer) {}
void full_barrier(VkCommandBuffer, const char*) { barriers++; }
int* left_general(VkCommandBuffer, const Texture* t) { return const_cast<int*>(&t->value); }
void vkCmdCopyImage(VkCommandBuffer, int* s, int, int* d, int, uint32_t, const VkImageCopy*) { *d = *s, copies++; }

// PRODUCTION

VkCommandBuffer cmd;
Twin& seed(const Texture* t) {   // (stereo_eyes_twin: the left image copied, then the line that says after which upload)
    Twin& w = twins[t];
    w.id = t->id, w.value = t->value, w.image = &w.value;
    SEEDED
    return w;
}
uint64_t memory = 100;
// vk_texture.cpp's ways to move upload_gen (source_checks holds it to these)
void upload(Texture& t, int v) { t.value = v, UPLOADED t.upload_gen = ++memory, t.gpu_written = false; }
void looked_at(Texture& t) { t.upload_gen = ++memory; }                     // (storage render targets took: nothing uploaded)
void written_back(Texture& t) { t.upload_gen = ++memory, t.gpu_written = false; }
void drawn(Texture& t, Twin& w, int left, int right) { t.gpu_written = true, t.value = left, w.value = right; }

int main() {
    constexpr int L = 10, R = 20, M = 5, M2 = 6;
    {   // the fault: a new render target looked at, then drawn in both eyes: the right eye's stays its own
        Texture t;
        Twin& w = seed(&t);
        looked_at(t), drawn(t, w, L, R);
        stereo_eyes_replay_begin(cmd);
        CHECK(w.value == R && copies == 0);
    }
    {   // as the game's trace had it: uploaded after the twin was made, then drawn in both eyes
        Texture t;
        Twin& w = seed(&t);
        upload(t, M), drawn(t, w, L, R);
        stereo_eyes_replay_begin(cmd);
        CHECK(w.value == R);
        // (and at every later command buffer, the next frames' draws among them)
        for (int i = 0; i < 4; i++) drawn(t, w, L + i, R + i), stereo_eyes_replay_begin(cmd);
        CHECK(w.value == R + 3);
    }
    {   // written back to memory, then looked at: the image did not change, and neither does the twin
        Texture t;
        Twin& w = seed(&t);
        drawn(t, w, L, R), written_back(t);
        stereo_eyes_replay_begin(cmd);
        CHECK(w.value == R);
    }
    copies = barriers = 0;
    {   // a texture from the game's memory: both eyes have each new upload, copied once
        Texture t;
        t.value = M;
        Twin& w = seed(&t);
        stereo_eyes_replay_begin(cmd);
        CHECK(copies == 0 && barriers == 0);
        upload(t, M2);
        stereo_eyes_replay_begin(cmd), stereo_eyes_replay_begin(cmd);
        CHECK(w.value == M2 && copies == 1 && barriers == 2);
        // drawn once, then uploaded over: the upload for both eyes
        drawn(t, w, L, R), upload(t, M);
        stereo_eyes_replay_begin(cmd);
        CHECK(w.value == M && copies == 2);
        // a twin of a texture made again at that address is not this one's
        upload(t, M2), t.id = 9;
        stereo_eyes_replay_begin(cmd);
        CHECK(w.value == M && copies == 2);
    }
    if (!failures) std::printf("ok\n");
    return failures != 0;
}
'''


def source_checks(tex):
    # (Longshot 4.2: upload also tells what an upload moved, `moved`)
    body = block(tex, "bool upload(Texture& tex, const Ranges* dirty, uint64_t* moved = nullptr) {")
    if not re.search(r"if \(ok\) \{\s*tex\.image_empty = false;\s*tex\.content_upload_gen\+\+;(?:[ \t]*//[^\n]*)?\s*\}", body) or \
            tex.count("content_upload_gen") != 1:
        raise SystemExit("vk_texture.cpp: content_upload_gen does not move with each upload that worked, and with nothing else")
    if not re.search(r"tex->uploaded = true;\s*tex->upload_gen = gen;\s*tex->gpu_written = false;", tex):
        raise SystemExit("vk_texture.cpp: an upload over a drawn image no longer makes it the memory's")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()
    eyes = (ROOT / "gpu/vk/vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    tex = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    seeded = re.findall(r"w\.upload_gen = t->\w+;", block(eyes, "bool stereo_eyes_twin(VkCommandBuffer cmd, const Texture* t) {"))
    if len(seeded) != 1:
        raise SystemExit("stereo_eyes_twin: expected one line that says which upload the twin was seeded after")
    moves = "t.content_upload_gen++," if "content_upload_gen++" in tex else ""
    code = HARNESS.replace("// PRODUCTION", block(eyes, "void stereo_eyes_replay_begin(VkCommandBuffer cmd) {"))
    code = code.replace("SEEDED", seeded[0]).replace("UPLOADED", moves)
    with tempfile.TemporaryDirectory(prefix="stereo-twin-reupload-") as d:
        src, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        src.write_text(code, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-missing-field-initializers",
                        str(src), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        if r.returncode or r.stdout.strip() != "ok":
            raise SystemExit(r.stdout + r.stderr)
    source_checks(tex)
    print("stereo twins after an upload: ok")


if __name__ == "__main__":
    main()
