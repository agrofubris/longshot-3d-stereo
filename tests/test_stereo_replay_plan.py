"""(stereo) Game-free unit and source-wiring checks for RX_VK_STEREO_REPLAY_PLAN (gpu/vk/stereo_replay_plan.h)."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

RUN_ALL_ARGS = ["--cc", "clang++"]
ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
#include <cassert>
#include <cstdio>
#include "stereo_replay_plan.h"

using namespace mkwvk::stereo_replay_plan;

int main() {
    assert(parse_mode(nullptr) == 1);
    assert(parse_mode("") == 1);
    assert(parse_mode("0") == 0);
    assert(parse_mode("off") == 0);
    assert(parse_mode("1") == 1);
    assert(parse_mode(" ON ") == 1);
    assert(parse_mode("true") == 1);
    assert(parse_mode("2") == 2);
    assert(parse_mode("check") == 2);
    assert(parse_mode(" CHECK ") == 2);
    assert(parse_mode("junk") == 1);

    assert(normalize_mode(-1) == 0);
    assert(normalize_mode(0) == 0);
    assert(normalize_mode(1) == 1);
    assert(normalize_mode(2) == 2);
    assert(normalize_mode(9) == 2);

    CaptureControl c;
    c.open(0, false);
    assert(!c.can_capture() && !c.usable());

    c.open(1, true);  // late_open disables plan
    assert(!c.can_capture() && !c.usable());

    c.open(1, false);
    assert(c.can_capture() && c.need_full_state && !c.usable());
    c.on_clean_draw();
    assert(!c.need_full_state && c.usable() && c.clean_draws == 1);

    // Mixed segment: fallback op keeps plan usable and forces full state on next clean draw
    assert(c.on_fallback_op());
    assert(c.need_full_state && c.usable() && c.fallback_ops == 1);
    c.on_clean_draw();
    assert(!c.need_full_state && c.clean_draws == 2);

    // Split forces full state on next clean draw
    c.on_split();
    assert(c.need_full_state && c.usable());
    c.on_clean_draw();
    assert(!c.need_full_state);

    // Too many fallback ops aborts the plan cleanly
    for (uint32_t i = 0; i < CaptureControl::kMaxFallbackOpsPerSeg; ++i) {
        c.on_fallback_op();
    }
    assert(!c.can_capture() && !c.usable());

    // Segment with only fallback ops (0 clean draws) is not usable
    c.open(1, false);
    assert(c.on_fallback_op());
    assert(!c.usable());

    // Uniform-only push set (delta_push_writes). Writes 0, 2, 4 are uniform buffers; 1 and 3 are not.
    {
        const bool ubo[5] = {true, false, true, false, true};
        const auto is_ubo = [&](size_t i) { return ubo[i]; };
        std::vector<uint32_t> out{99};
        // Nothing dirty: nothing pushed, either rule
        delta_push_writes({}, 5, false, is_ubo, out);
        assert(out.empty());
        delta_push_writes({}, 5, true, is_ubo, out);
        assert(out.empty());
        // Default rule: exactly the dirty writes, in their order, out-of-range dropped
        delta_push_writes({4, 2, 7}, 5, false, is_ubo, out);
        assert((out == std::vector<uint32_t>{4, 2}));
        // Intel rule: one dirty uniform write brings every uniform write, in write order
        delta_push_writes({2}, 5, true, is_ubo, out);
        assert((out == std::vector<uint32_t>{0, 2, 4}));
        // Intel rule keeps a dirty write that is not a uniform buffer, and drops out-of-range ones
        delta_push_writes({3, 9}, 5, true, is_ubo, out);
        assert((out == std::vector<uint32_t>{0, 2, 3, 4}));
        // Intel rule with every write dirty: each once
        delta_push_writes({0, 1, 2, 3, 4}, 5, true, is_ubo, out);
        assert((out == std::vector<uint32_t>{0, 1, 2, 3, 4}));
    }

    std::printf("PASS: stereo_replay_plan unit checks\n");
    return 0;
}
"""


def check_wiring():
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    for needle in (
        '#include "stereo_replay_plan.h"',
        'host->ab_value("RX_VK_STEREO_REPLAY_PLAN"',
        "void stereo_plan_replay(",
        "void stereo_plan_check_begin(",
        "stereo_plan_after_draw(",
    ):
        if needle not in draw:
            raise SystemExit(f"FAIL: missing {needle!r} in gpu/vk/vk_draw.cpp")
    # The replay's uniform-only push follows the left eye's Intel rule (bind_descriptors_ubo_delta's ub_every)
    start = draw.index("void stereo_plan_replay(")
    body = draw[start:draw.index("\nvoid stereo_plan_check_begin(", start)]
    for needle in (
        "ub_snapshot_wanted() && ub_snap_dedup_mode() == 1",
        "stereo_replay_plan::delta_push_writes(",
        "for (const uint32_t wi : rd.push_indices)",
    ):
        if needle not in body:
            raise SystemExit(f"FAIL: missing {needle!r} in stereo_plan_replay")
    # The direct dirty list only where the rule is off, the helper (every uniform write) where it is on
    direct = body.find("for (const uint32_t wi : rd.dirty_indices)")
    gate = body.find("if (!ub_every) {")
    helper = body.find("stereo_replay_plan::delta_push_writes(")
    if direct < 0 or gate < 0 or not (gate < direct < helper) or body.count("rd.dirty_indices)") != 1:
        raise SystemExit("FAIL: stereo_plan_replay pushes rd.dirty_indices outside the !ub_every branch")
    if "rd.dirty_indices, rd.writes.size(), true," not in body:
        raise SystemExit("FAIL: stereo_plan_replay's Intel branch does not ask delta_push_writes for every uniform write")
    left = draw[draw.index("bool bind_descriptors_ubo_delta("):]
    if "ub_snapshot_wanted() && ub_snap_dedup_mode() == 1" not in left[:left.index("\n}\n")]:
        raise SystemExit("FAIL: bind_descriptors_ubo_delta's Intel rule changed: compare stereo_plan_replay's")
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    for needle in (
        "stereo_plan_segment_open(",
        "stereo_plan_replay(",
        "stereo_plan_check_begin(",
        "stereo_plan_on_split();",
        "stereo_plan_frame_end();",
    ):
        if needle not in replay:
            raise SystemExit(f"FAIL: missing {needle!r} in gpu/vk/vk_replay.cpp")
    switches = (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")
    if "SW(RX_VK_STEREO_REPLAY_PLAN," not in switches:
        raise SystemExit("FAIL: RX_VK_STEREO_REPLAY_PLAN missing from switches.def")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cc", default="clang++")
    a = p.parse_args()
    check_wiring()
    cc = shutil.which(a.cc)
    if not cc:
        llvm = ROOT.parent / "toolchain/llvm-mingw/bin/clang++.exe"
        if llvm.is_file():
            cc = str(llvm)
        else:
            raise SystemExit(f"FAIL: compiler {a.cc!r} not found")
    with tempfile.TemporaryDirectory(prefix="stereo-replay-plan-") as tmp:
        src = Path(tmp) / "test.cpp"
        exe = Path(tmp) / ("test.exe" if sys.platform == "win32" else "test")
        src.write_text(HARNESS, encoding="utf-8")
        cmd = [cc, "-std=c++20", "-Wall", "-Wextra", "-Werror", f"-I{ROOT / 'gpu/vk'}", str(src), "-o", str(exe)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise SystemExit(f"FAIL: compile failed:\n{r.stdout}\n{r.stderr}")
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise SystemExit(f"FAIL: run failed:\n{r.stdout}\n{r.stderr}")
        print(r.stdout.strip())


if __name__ == "__main__":
    main()
