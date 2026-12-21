# SPDX-License-Identifier: GPL-3.0-or-later
"""The eye images' lookup table (RX_VK_STEREO_TWIN_CACHE, gpu/vk/vk_stereo_eyes.cpp's twin_of).

twin_of tells whether a texture is an eye image and gives its twin, for every texture of every draw in both eyes: 0.38 ms a
frame in Market_Child (2026-12-05), most of it the unordered_map's hash. A small direct-mapped table in front of the map
keeps each answer (a twin or none) by the texture, its id and twins_gen; twins_gen is counted up at every change to the
map, so a kept answer is the map's until then. 1 (the default) uses the table, 0 the map at every call, 2 both, compared.

The source: every change to the map (erase, emplace, insert, clear, try_emplace, operator[]) counts twins_gen up in the
same statement; the lookup itself is the old one (the id check, the twin's last-used frame).
And the table, cut out of vk_stereo_eyes.cpp and compiled with a stand-in map: the switch's values; hits, misses, a
texture made again at the same address (another id), twins added and removed, two textures in one slot, the last-used
frame set on hits as the map's lookup sets it; 200,000 random lookups and changes give the map's answer every time; the
comparison mode counts a change made without counting twins_gen up; the 600-frame report.
No game or GPU is needed.

python -I -B tests/test_stereo_twin_cache.py [--cxx g++]
"""
import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]
EYES = ROOT / "gpu" / "vk" / "vk_stereo_eyes.cpp"


def check_source(eyes):
    # (every statement that changes the map counts twins_gen up)
    changes = [m for m in re.finditer(r"\btwins(\.(erase|emplace|insert|clear|try_emplace)\(|\[)", eyes)]
    if len(changes) < 4:
        raise SystemExit("the twins map's changes were not found")
    for m in changes:
        end = eyes.index(";", m.start())
        statement = eyes[m.start():end]
        if "twins_gen++" not in statement:
            line = eyes.count("\n", 0, m.start()) + 1
            raise SystemExit("vk_stereo_eyes.cpp:%d changes the twins map without twins_gen++ in the same statement" % line)
    look = eyes[eyes.index("Twin* twin_of_map(const Texture* t) {"):]
    look = look[:look.index("\n}\n")]
    for need in ("twins.find(t)", "it->second.id != t->id", "it->second.used = cur_frame;"):
        if need not in look:
            raise SystemExit("the map's lookup lacks " + need)
    body = eyes[eyes.index("Twin* twin_of(const Texture* t) {"):]
    body = body[:body.index("\n}\n")]
    for need in ("if (mode == 0) return twin_of_map(t);", "e.t == t && e.id == t->id && e.gen == twins_gen",
                 "if (e.w) e.w->used = cur_frame;", "e = {t, t->id, twins_gen, w};"):
        if need not in body:
            raise SystemExit("twin_of lacks " + need)
    sw = (ROOT / "gpu" / "vk" / "switches.def").read_text(encoding="utf-8")
    if "SW(RX_VK_STEREO_TWIN_CACHE, kill, enum," not in sw:
        raise SystemExit("switches.def has no row for RX_VK_STEREO_TWIN_CACHE")


FIXTURE = r'''
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <string>
#include <unordered_map>
#include <vector>

struct Texture { uint32_t id; };
struct Twin { uint32_t id = 0; uint64_t used = 0; };
static std::unordered_map<const Texture*, Twin> twins;
static uint64_t twins_gen = 1, cur_frame = 0;
static std::string logged;
static void logf(const char* fmt, ...) {
    char line[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    logged += line, logged += "\n";
}

%(code)s

// (the map's answer without the table, and without touching used: the reference)
static const Twin* reference(const Texture* t) {
    const auto it = twins.find(t);
    return it == twins.end() || it->second.id != t->id ? nullptr : &it->second;
}
static int fail(const char* why) { printf("FAIL: %%s\n%%s", why, logged.c_str()); return 1; }

int main(int argc, char** argv) {
    const std::string c = argc > 1 ? argv[1] : "";
    if (c == "mode") { printf("%%d\n", twin_cache_mode()); return 0; }
    static Texture tex[600];
    for (unsigned i = 0; i < 600; i++) tex[i].id = i + 1;
    if (c == "cases") {
        cur_frame = 5;
        if (twin_of(&tex[0]) || twin_of(&tex[0])) return fail("a texture with no twin answered");
        twins.emplace(&tex[0], Twin{tex[0].id, 0}), twins_gen++;
        Twin* w = twin_of(&tex[0]);
        if (!w || w != &twins[&tex[0]]) return fail("a new twin not seen after twins_gen moved");
        cur_frame = 9;
        if (twin_of(&tex[0]) != w || w->used != 9) return fail("a kept answer did not set the twin's last-used frame");
        tex[0].id = 1000;   // (freed and made again at the same address: another texture)
        if (twin_of(&tex[0])) return fail("a texture made again at the twin's address answered with the old twin");
        tex[0].id = 1;
        if (twin_of(&tex[0]) != w) return fail("the twin's own texture lost its answer");
        twins.erase(&tex[0]), twins_gen++;
        if (twin_of(&tex[0])) return fail("a removed twin still answered");
        // (two textures in one slot: each its own answer)
        int a = -1, b = -1;
        for (int i = 1; i < 600 && b < 0; i++)
            for (int j = i + 1; j < 600; j++)
                if (twin_cache_slot(&tex[i]) == twin_cache_slot(&tex[j])) { a = i, b = j; break; }
        if (b < 0) return fail("no two textures in one slot");
        twins.emplace(&tex[a], Twin{tex[a].id, 0}), twins_gen++;
        for (int k = 0; k < 4; k++)
            if (twin_of(&tex[a]) != reference(&tex[a]) || twin_of(&tex[b]) != nullptr) return fail("a slot's two textures mixed up");
        puts("cases ok");
        return 0;
    }
    if (c == "random") {
        std::mt19937_64 rng(12345);
        uint64_t lookups = 0;
        for (int step = 0; step < 200000; step++) {
            const unsigned i = (unsigned)(rng() %% 300);
            const unsigned r = (unsigned)(rng() %% 100);
            if (r < 3) twins.emplace(&tex[i], Twin{tex[i].id, 0}), twins_gen++;
            else if (r < 5) twins.erase(&tex[i]), twins_gen++;
            else if (r < 6) tex[i].id += 1000;   // (the texture made again: no change to the map)
            else if (r < 7) cur_frame++;
            else {
                const Twin* want = reference(&tex[i]);
                Twin* got = twin_of(&tex[i]);
                lookups++;
                if (got != want) { printf("step %%d texture %%u\n", step, i); return fail("the table's answer is not the map's"); }
                if (got && got->used != cur_frame) return fail("the last-used frame not set");
            }
            if (r == 99 && twins.size() > 200) twins.clear(), twins_gen++;
        }
        printf("random ok: %%llu lookups\n", (unsigned long long)lookups);
        return 0;
    }
    if (c == "compare") {   // (RX_VK_STEREO_TWIN_CACHE=2)
        cur_frame = 100;
        twins.emplace(&tex[3], Twin{tex[3].id, 0}), twins_gen++;
        twin_of(&tex[3]), twin_of(&tex[3]);
        if (twin_cache_stats.differed) return fail("equal answers counted as differing");
        twins.erase(&tex[3]);   // (a change without twins_gen++: the table's kept answer is stale)
        if (twin_of(&tex[3])) return fail("the compared lookup did not answer with the map's");
        if (twin_cache_stats.differed != 1 || logged.find("differs from the map's") == std::string::npos)
            return fail("a stale answer was not counted and logged");
        puts("compare ok");
        return 0;
    }
    if (c == "report") {
        cur_frame = 10;
        twin_of(&tex[1]);
        if (!logged.empty()) return fail("reported at the first look");
        for (cur_frame = 11; cur_frame < 610; cur_frame++) twin_of(&tex[1]);
        if (!logged.empty()) return fail("reported before 600 frames");
        cur_frame = 610;
        twin_of(&tex[1]);
        if (logged.find("eye image lookups 1.0 a frame from the table, 0.0 from the map; 0.0 a frame compared, 0 differed (RX_VK_STEREO_TWIN_CACHE=1)") == std::string::npos)
            return fail("the 600-frame report is not the expected line");
        puts("report ok");
        return 0;
    }
    return fail("unknown case");
}
'''


def code(eyes):
    start = eyes.index("// The map's answer: the texture's twin")
    end = eyes.index("// The bytes of a texel as copied to a buffer", start)
    return eyes[start:end].replace("__declspec(noinline) ", "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    eyes = EYES.read_text(encoding="utf-8")
    check_source(eyes)
    with tempfile.TemporaryDirectory(prefix="twin-cache-") as tmp:
        src = Path(tmp) / "fixture.cpp"
        src.write_text(FIXTURE % {"code": code(eyes)}, encoding="utf-8")
        exe = Path(tmp) / "fixture.exe"
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-D_CRT_SECURE_NO_WARNINGS", str(src), "-o", str(exe)], check=True, timeout=180)
        base = {k: v for k, v in os.environ.items() if k != "RX_VK_STEREO_TWIN_CACHE"}
        for value, want in ((None, "1"), ("0", "0"), ("1", "1"), ("2", "2"), ("9", "1"), ("", "1")):
            env = dict(base)
            if value is not None:
                env["RX_VK_STEREO_TWIN_CACHE"] = value
            got = subprocess.run([str(exe), "mode"], capture_output=True, text=True, env=env, timeout=30).stdout.strip()
            if got != want:
                raise SystemExit("RX_VK_STEREO_TWIN_CACHE=%r gave mode %s, expected %s" % (value, got, want))
        for case, value in (("cases", None), ("random", None), ("random", "0"), ("compare", "2"), ("report", None)):
            env = dict(base)
            if value is not None:
                env["RX_VK_STEREO_TWIN_CACHE"] = value
            r = subprocess.run([str(exe), case], capture_output=True, text=True, env=env, timeout=60)
            print(r.stdout, end="")
            if r.returncode:
                raise SystemExit("FAIL: %s (RX_VK_STEREO_TWIN_CACHE=%s)" % (case, value))
    print("PASS: the eye images' table answers as the map does until the map changes")


if __name__ == "__main__":
    main()
