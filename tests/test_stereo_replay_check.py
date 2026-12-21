"""Game-free checks for depth attachment continuity and nonempty readback comparison."""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]

SRC = r'''
#include "stereo_replay_compare.h"
#include <cassert>
using namespace mkwvk::stereo_replay;

int main() {
    static_assert(draw_bit(0x8e2f7af4245747efull) == 1);
    static_assert(draw_bit(0x51183fe750d5d0c8ull) == 2);
    static_assert(draw_bit(0x3cb7682790143836ull) == 0);
    static_assert(draw_bit(0x8a8304edb7bdf4bfull) == 0);
    static_assert(draw_bit(0x43ec86f35fd937b9ull) == 0);
    constexpr DepthLink copied{70, 456, 2, 1, 3};
    static_assert(can_link(copied, {70, 456, 2, 1, 3}));
    static_assert(!can_link(copied, {71, 456, 2, 1, 3}));
    static_assert(!can_link(copied, {70, 457, 2, 1, 3}));
    static_assert(!can_link(copied, {70, 456, 1, 1, 3}));
    static_assert(!can_link(copied, {70, 456, 2, 0, 3}));
    static_assert(!can_link(copied, {70, 456, 2, 1, 2}));
    static_assert(!can_link({}, {}));
    static_assert(keeps_replayed_depth(0, 7, 7));
    static_assert(!keeps_replayed_depth(0, 7, 8));  // overwritten by an intervening draw
    static_assert(!keeps_replayed_depth(7, 7, 7));  // producer never touched this texel

    const uint8_t seed[] = {0, 0, 0, 0, 1, 2, 3, 0};
    const uint8_t left[] = {0, 0, 0, 3, 1, 9, 3, 4};
    const uint8_t right[] = {0, 0, 0, 5, 1, 9, 3, 6};
    const auto depth = compare(seed, left, right, 2, 4, 3);
    assert(depth.changed_left == 1 && depth.changed_right == 1 && depth.different == 0);
    const auto rgba = compare(seed, left, right, 2, 4, 4);
    assert(rgba.changed_left == 2 && rgba.changed_right == 2 && rgba.different == 2);
    const auto missed = compare(seed, left, seed, 2, 4, 3);
    assert(missed.changed_left == 1 && missed.changed_right == 0 && missed.different == 1);
    const auto empty = compare(seed, seed, seed, 2, 4, 3);
    assert(empty.changed_left == 0 && empty.changed_right == 0 && empty.different == 0);
    const auto separate = compare(seed, left, right, 2, 4, 3, right);
    assert(separate.changed_left == 1 && separate.changed_right == 0 && separate.different == 0);
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="stereo-replay-") as tmp:
        src, exe = Path(tmp) / "check.cpp", Path(tmp) / "check.exe"
        src.write_text(SRC, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"),
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
