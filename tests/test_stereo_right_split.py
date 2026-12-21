"""(stereo) Game-free unit and source-wiring checks for RX_VK_STEREO_RIGHT_SPLIT (gpu/vk/stereo_right_split.h)."""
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
#include "stereo_right_split.h"

using namespace mkwvk::stereo_right_split;

int main() {
    // parse_mode (default on = 1)
    assert(parse_mode(nullptr) == 1);
    assert(parse_mode("") == 1);
    assert(parse_mode("   ") == 1);
    assert(parse_mode("0") == 0);
    assert(parse_mode("off") == 0);
    assert(parse_mode("FALSE") == 0);
    assert(parse_mode("No") == 0);
    assert(parse_mode("-5") == 1);
    assert(parse_mode("abc") == 1);
    assert(parse_mode("1") == 1);
    assert(parse_mode(" on ") == 1);
    assert(parse_mode("TRUE") == 1);
    assert(parse_mode("yes") == 1);
    assert(parse_mode("10") == 1);
    assert(parse_mode("64") == 64);
    assert(parse_mode("256") == 256);
    assert(parse_mode("384") == 384);
    assert(parse_mode("512") == 512);
    assert(parse_mode("2000") == 1024);

    // normalize_mode & ceilings
    assert(normalize_mode(0) == 0);
    assert(normalize_mode(-1) == 0);
    assert(normalize_mode(1) == 1);
    assert(normalize_mode(32) == 1);
    assert(normalize_mode(256) == 256);
    assert(normalize_mode(9999) == 1024);

    assert(right_ceiling(0) == 0);
    assert(right_ceiling(1) == 512);
    assert(right_ceiling(256) == 256);
    assert(pass_end_min(1) == 384);
    assert(pass_end_min(64) == 64);
    assert(pre_close_min(1) == 256);
    assert(pre_close_min(128) == 128);

    // should_split_before_close
    assert(!should_split_before_close(0, 300, 500, 5, 32, true, false, false, false));
    assert(!should_split_before_close(1, 255, 500, 5, 32, true, false, false, false));
    assert(!should_split_before_close(1, 256, 383, 5, 32, true, false, false, false));
    assert(should_split_before_close(1, 256, 384, 5, 32, true, false, false, false));
    // Reserve last slot for skip_tail_before_dispatch (rec_parts + 2 >= max_parts)
    assert(!should_split_before_close(1, 300, 500, 30, 32, true, false, false, false));
    assert(should_split_before_close(1, 300, 500, 29, 32, true, false, false, false));
    assert(!should_split_before_close(1, 300, 500, 5, 32, false, false, false, false));
    assert(!should_split_before_close(1, 300, 500, 5, 32, true, true, false, false));
    assert(!should_split_before_close(1, 300, 500, 5, 32, true, false, true, false));
    assert(!should_split_before_close(1, 300, 500, 5, 32, true, false, false, true));

    // should_split_in_right
    assert(!should_split_in_right(0, 600, false, 5, 32, true, false, false, false, false));
    // Pass closed: splits at 384
    assert(!should_split_in_right(1, 383, false, 5, 32, true, false, false, false, false));
    assert(should_split_in_right(1, 384, false, 5, 32, true, false, false, false, false));
    // Pass open: waits for ceiling (512 for mode=1, 256 for mode=256)
    assert(!should_split_in_right(1, 511, true, 5, 32, true, false, false, false, false));
    assert(should_split_in_right(1, 512, true, 5, 32, true, false, false, false, false));
    assert(!should_split_in_right(256, 255, true, 5, 32, true, false, false, false, false));
    assert(should_split_in_right(256, 256, true, 5, 32, true, false, false, false, false));
    // Blocked when storage saves are pending
    assert(!should_split_in_right(1, 600, false, 5, 32, true, false, false, true, false));
    assert(!should_split_in_right(1, 600, false, 30, 32, true, false, false, false, false));
    assert(!should_split_in_right(1, 600, false, 5, 32, true, true, false, false, false));
    assert(!should_split_in_right(1, 600, false, 5, 32, true, false, true, false, false));

    // should_split_after_close
    assert(!should_split_after_close(0, 600, 5, 32, true, false, false, false));
    assert(!should_split_after_close(1, 383, 5, 32, true, false, false, false));
    assert(should_split_after_close(1, 384, 5, 32, true, false, false, false));
    assert(!should_split_after_close(1, 200, 30, 32, true, false, false, false));
    assert(!should_split_after_close(1, 200, 5, 32, true, true, false, false));
    assert(!should_split_after_close(1, 200, 5, 32, true, false, true, false));

    std::printf("PASS: stereo_right_split unit checks\n");
    return 0;
}
"""


def check_wiring():
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    for needle in (
        '#include "stereo_right_split.h"',
        'host->ab_value("RX_VK_STEREO_RIGHT_SPLIT"',
        "maybe_split_before_eye_close(cmd, g.ops, g.dispatch);",
        "maybe_split_right(cmd, eye_seg.dispatch);",
        "maybe_split_after_eye_close(cmd, g.dispatch);",
        "dev.policy.split_ub_flush && !stereo_eye_right;",
        "stereo_eyes_split_blocked()",
    ):
        if needle not in replay:
            raise SystemExit(f"FAIL: missing {needle!r} in gpu/vk/vk_replay.cpp")
    switches = (ROOT / "gpu/vk/switches.def").read_text(encoding="utf-8")
    if "SW(RX_VK_STEREO_RIGHT_SPLIT," not in switches:
        raise SystemExit("FAIL: RX_VK_STEREO_RIGHT_SPLIT missing from switches.def")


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
    with tempfile.TemporaryDirectory(prefix="stereo-right-split-") as tmp:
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
