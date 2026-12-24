"""(stereo) Longshot 4.3's two shortcuts over the game's state, with two eyes. No game, no GPU.

1. dynamic_state_gen_hit skips dynamic_state() while no state op of the game's came. The HUD's and the pause menu's depth is
   decided in dynamic_state(), from what the draw samples: a draw that may be theirs must be asked every time.
2. program_for_fast keeps the last program by a counter kept beside the state, found by the state's address. The right eye
   draws from copies of the state, each at the last one's address: every copy needs counters no state had before, or its first
   draw takes the last copy's program.

The pieces are cut from gpu/vk/vk_draw.cpp and gpu/vk/vk_replay.cpp. Each fix is also taken out of the cut text, and the
check has to fail then.
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import between, block, find

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]
DRAW = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
REPLAY = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")

HARNESS = r"""
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <set>
#include <unordered_map>
#include <vector>
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)

// ---- the draw state's shortcut ----
struct NvnState { int program = 0; uint64_t bind_gen = 0, rt_serial = 0; };
@GENS@
@READERS@
enum VkPrimitiveTopology { TRIANGLES, LINES };
typedef int VkCommandBuffer;
struct Program { bool fallback = false; };
struct Targets { uint64_t rt_serial = 7; };
struct DynFast {
    bool on = false;
    uint32_t wm0 = 0, wm_n = 0;
    uint64_t hooks_gen = 0;
    bool tie = false;
    float sun = 0.0f;
    uint64_t dyn_gen = 0, rt_serial = ~0ull, tex_dgen = 0, wm_sig = 0;
    VkPrimitiveTopology topo = LINES;
    bool mesh = false;
};
struct CmdBound { bool dyn_valid = false; DynFast dyn_fast; } the_bound;
CmdBound& bound() { return the_bound; }
struct Pass { uint32_t wm_or = 0, wm_n = 0; } the_pass;
Pass& pass() { return the_pass; }
namespace program_hooks { struct Table { bool pipelines_by_program = false; uint64_t generation = 1; std::vector<int> pipelines; }; }
const program_hooks::Table* program_hooks_now() { return nullptr; }
uint64_t program_wm_sig(const Program&) { return 3; }
uint64_t texture_destroy_generation() { return 5; }
bool tie_bias_wanted(const NvnState&, const Targets&, const Program&, const program_hooks::Table*, bool) { return false; }
float sun_bias_slope(const NvnState&, const Targets&, const Program&, const program_hooks::Table*, bool) { return 0.0f; }
bool dump_on() { return false; }
#define FINE_N(a, b) ((void)0)
#define FINE_SCOPE(a) ((void)0)
@NOTE@
@HIT@

int asked = 0;           // (dynamic_state's calls)
float viewport_x = 0;    // (the viewport the draw goes out with)
float wanted_shift = 0;  // (what dynamic_state finds for the draw: the HUD's depth)
bool painted = false;    // (the draw is the right eye's of a painted reflection: stereo_eyes_matcap)
bool margin = false;     // (the depth margin the draw goes out with: such a draw's alone)
void dynamic_state(VkCommandBuffer, const NvnState& s, const Targets& at, VkPrimitiveTopology topo, bool mesh, const Program& p) {
    asked++;
    viewport_x = wanted_shift, margin = painted;
    bound().dyn_valid = true;
    bound().dyn_fast.on = wanted_shift == 0.0f && !painted;   // (a shifted state is not the inputs' own)
    dyn_fast_note_gen(bound().dyn_fast, s, at, topo, mesh, p);
}
void draw_state_of(const NvnState& s, bool hud_candidate, bool menu_copy) {
    const VkCommandBuffer cmd = 1;
    const VkPrimitiveTopology topo = TRIANGLES;
    const Targets at;
    const Program p;
    struct { bool mesh = false; } d;
    const bool matcap = painted;
    @SITE@
}

// ---- the last program, by the state's counter ----
uint64_t memo_gen = 0;
int memo_program = 0;
[[gnu::noinline]] int program_of(const NvnState& s) {   // (program_for_fast's first question)
    const uint64_t gen = state_prog_vattr_gen(s);
    if (gen && gen == memo_gen) return memo_program;
    memo_gen = gen, memo_program = s.program;
    return s.program;
}
std::set<const void*> places;
[[gnu::noinline]] int right_draw(const NvnState& st, bool state_op) {
    NvnState eye = st;
    @COPY@
    places.insert(&eye);
    if (state_op) ubo_gen_for(eye)[kProgVattrGenIdx]++, ubo_gen_for(eye)[kDynGenIdx]++;
    return program_of(eye);
}

int main() {
    // a 3D draw: asked once, then left alone while nothing changed; one that may be the HUD's or the menu's: asked each time
    draw_state_of(state, false, false);
    draw_state_of(state, false, false);
    CHECK(asked == 1 && viewport_x == 0.0f);
    wanted_shift = 12.0f;   // (the HUD's first pane: no state op of the game's since)
    draw_state_of(state, true, false);
    CHECK(asked == 2 && viewport_x == 12.0f);
    wanted_shift = -4.0f;   // (another pane, at another depth)
    draw_state_of(state, true, false);
    CHECK(asked == 3 && viewport_x == -4.0f);
    wanted_shift = 0.0f;    // (back to a draw that is not the HUD's: the shift must not stay)
    draw_state_of(state, false, false);
    CHECK(asked == 4 && viewport_x == 0.0f);
    wanted_shift = 9.0f;    // (the pause menu's picture)
    draw_state_of(state, false, true);
    CHECK(asked == 5 && viewport_x == 9.0f);
    wanted_shift = 0.0f;
    draw_state_of(state, false, false);
    CHECK(asked == 6 && !margin);
    painted = true;         // (a painted reflection's right-eye draw, by another program and no state op since: its own margin)
    draw_state_of(state, false, false);
    CHECK(asked == 7 && margin);
    painted = false;        // (and the draw after it goes out without)
    draw_state_of(state, false, false);
    CHECK(asked == 8 && !margin);

    // the right eye's copies: each one's own program, though all lie at one address and no op of theirs says so
    NvnState a, b;
    a.program = 1, b.program = 2;
    CHECK(right_draw(a, true) == 1);
    CHECK(right_draw(a, false) == 1);
    CHECK(right_draw(b, false) == 2);
    CHECK(right_draw(a, false) == 1);
    CHECK(right_draw(b, true) == 2);
    CHECK(right_draw(a, true) == 1);
    CHECK(places.size() == 1);   // (else the check above shows nothing)
    // and never the game's own counters
    std::set<uint64_t> seen{state_prog_vattr_gen(state), state_dyn_gen(state)};
    for (int i = 0; i < 1000; i++) {
        NvnState eye = a;
        @COPY@
        CHECK(state_dyn_gen(eye) != 0 && seen.insert(state_dyn_gen(eye)).second);
    }
    std::puts("PASS: stereo state shortcuts");
    return 0;
}
"""

COPY = "eye_state_gens(eye);"
GUARD = "hud_candidate || menu_copy || matcap || "


def cut():
    site = DRAW[find(DRAW, "        FINE_SCOPE(FT_DYN);\n"):]
    return {
        "GENS": between(REPLAY, "constexpr size_t kSideGenN", "/// (longshot) The first query of the oldest occlusion run"),
        "READERS": between(REPLAY, "const uint64_t* state_ubo_gen(", "void ub_thread_off("),
        "NOTE": block(DRAW, "[[gnu::noinline]] void dyn_fast_note_gen("),
        "HIT": block(DRAW, "inline bool dynamic_state_gen_hit("),
        "SITE": site[:site.index("\n    }\n")],
        "COPY": COPY,
    }


def wiring():
    """Every copy of a state the right eye draws from is given its counters on the next line."""
    close = block(REPLAY, "void eye_close(VkCommandBuffer& cmd, const uint8_t* end, NvnState& main_s, const TurfActorSnapshot& turf_actor) {")
    copies = re.findall(r"NvnState (\w+) = [\w.]+;\n\s*(.*)", close)
    if len(copies) != 2:
        raise SystemExit(f"FAIL: eye_close makes {len(copies)} copies of a state, not 2: {copies}")
    for name, after in copies:
        if after != f"eye_state_gens({name});":
            raise SystemExit(f"FAIL: eye_close's copy {name} is not given counters of its own: {after!r}")
    if "state_prog_vattr_gen(s)" not in block(DRAW, "[[gnu::noinline, gnu::hot]] const Program* program_for_fast("):
        raise SystemExit("FAIL: program_for_fast no longer asks the state's counter: this check models it")


def run(cxx, parts, tmp, name):
    text = HARNESS
    for key, piece in parts.items():
        text = text.replace(f"@{key}@", piece)
    src, exe = tmp / f"{name}.cpp", tmp / (name + (".exe" if sys.platform == "win32" else ""))
    src.write_text(text, encoding="utf-8")
    r = subprocess.run([cxx, "-std=c++20", "-O1", "-DMKWVK_IN_VK_DRAW", str(src), "-o", str(exe)], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    if r.returncode:
        raise SystemExit(f"FAIL: {name} does not compile:\n{r.stderr[:4000]}")
    return subprocess.run([str(exe)], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default="clang++")
    cxx = p.parse_args().cxx
    wiring()
    parts = cut()
    if parts["SITE"].count(GUARD) != 1:
        raise SystemExit("FAIL: the draw's shortcut is taken without asking whether it may be the HUD's or the menu's")
    broken = {
        "no_hud_guard": {**parts, "SITE": parts["SITE"].replace(GUARD, "menu_copy || matcap || ")},
        "no_menu_guard": {**parts, "SITE": parts["SITE"].replace(GUARD, "hud_candidate || matcap || ")},
        "no_matcap_guard": {**parts, "SITE": parts["SITE"].replace(GUARD, "hud_candidate || menu_copy || ")},
        "no_counters": {**parts, "COPY": ""},
        "same_counters": {**parts, "GENS": parts["GENS"].replace("    base += 1ull << 32;\n", "")},
    }
    with tempfile.TemporaryDirectory(prefix="stereo-state-shortcuts-") as t:
        tmp = Path(t)
        r = run(cxx, parts, tmp, "as_is")
        if r.returncode:
            raise SystemExit(f"FAIL: {r.stdout}{r.stderr}")
        print(r.stdout.strip())
        for name, changed in broken.items():
            if changed == parts:
                raise SystemExit(f"FAIL: {name} changed nothing")
            r = run(cxx, changed, tmp, name)
            if r.returncode != 1 or "FAIL line" not in r.stdout:
                raise SystemExit(f"FAIL: the check passes on {name}, a broken copy (exit {r.returncode})")
            print(f"caught {name}: {r.stdout.strip()}")


if __name__ == "__main__":
    main()
