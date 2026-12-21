"""(stereo) Game-free unit and source-wiring checks for RX_VK_STEREO_REPLAY_AUDIT (gpu/vk/stereo_replay_audit.h)."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
#include <cassert>
#include <cstdio>
#include <string>
#include "stereo_replay_audit.h"

using namespace mkwvk::replay_audit;

static void segment(bool dispatch, bool query, int draws, int cam_per_draw, int twins, int64_t close_ns, bool storage, bool hud) {
    seg_begin(dispatch, query, 10);
    for (int i = 0; i < draws; i++) {
        note_draw();
        for (int c = 0; c < cam_per_draw; c++) note_cam();
        for (int t = 0; t < twins; t++) note_twin_sample();
    }
    note_twin_target_view();
    note_pass();
    if (storage) note_storage();
    if (hud) note_hud();
    seg_end(close_ns, close_ns - 100, 10, 20, 30, 40, 50);
}

int main() {
    assert(!parse_on(nullptr) && !parse_on("") && !parse_on("0") && parse_on("1"));
    assert(classify(false, false, false, false, false) == K_CLEAN);
    assert(classify(true, true, true, true, true) == K_DISPATCH);
    assert(classify(false, true, true, true, false) == K_STORAGE);
    assert(classify(false, false, true, true, false) == K_QUERY);
    assert(classify(false, false, false, true, true) == K_HUD);
    assert(classify(false, false, false, false, true) == K_UNCOVERED);

    // off: every hook is a no-op
    g_state.on = false;
    segment(false, false, 3, 1, 1, 1000, false, false);
    assert(g_state.total[K_CLEAN].segs == 0);
    assert(frame_end().empty());

    g_state.on = true;
    g_state.log_every = 2;
    segment(false, false, 4, 2, 1, 1000000, false, false);   // clean: 4 draws, 8 camera, 4 twin samples
    segment(true, false, 1, 0, 0, 500000, false, false);     // dispatch
    segment(false, true, 2, 0, 0, 200000, false, false);     // query
    segment(false, false, 2, 0, 0, 300000, true, false);     // storage
    segment(false, false, 2, 0, 0, 400000, false, true);     // hud
    const Bucket& c = g_state.total[K_CLEAN];
    assert(c.segs == 1 && c.draws == 4 && c.cam_subst == 8 && c.twin_samples == 4 && c.twin_target_views == 1);
    assert(c.draws_with_cam == 4 && c.passes == 1 && c.close_ns == 1000000 && c.uniform_ns == 50);
    assert(g_state.total[K_DISPATCH].close_ns == 500000);
    assert(g_state.total[K_QUERY].close_ns == 200000);
    assert(g_state.total[K_STORAGE].close_ns == 300000);
    assert(g_state.total[K_HUD].close_ns == 400000);

    // flags and counters outside a segment change nothing
    note_storage(); note_hud(); note_cam(); note_draw();
    segment(false, false, 1, 0, 0, 100, false, false);
    assert(g_state.total[K_CLEAN].segs == 2);

    // a window logs once enough stereo frames had segments
    assert(frame_end().empty());   // 1 frame
    segment(false, false, 1, 0, 0, 100, false, false);
    const std::string text = frame_end();   // 2 frames
    assert(text.find("window") != std::string::npos && text.find("cumulative") != std::string::npos);
    assert(text.find("clean segs") != std::string::npos);
    assert(g_state.window_frames == 0);
    std::printf("PASS: stereo_replay_audit unit checks\n");
    return 0;
}
"""


def check_wiring():
    def read(name):
        return (ROOT / "gpu/vk" / name).read_text(encoding="utf-8")

    replay, draw, eyes = read("vk_replay.cpp"), read("vk_draw.cpp"), read("vk_stereo_eyes.cpp")
    for text, name, needles in (
        (replay, "vk_replay.cpp", ('#include "stereo_replay_audit.h"', 'env_on("RX_VK_STEREO_REPLAY_AUDIT")',
                                   "replay_audit::seg_begin(", "replay_audit::seg_end(")),
        (draw, "vk_draw.cpp", ("replay_audit::note_draw();", "replay_audit::note_cam();", "replay_audit::note_twin_sample();",
                               "replay_audit::note_twin_target_view();", "replay_audit::note_hud();", "replay_audit::note_storage();",
                               "replay_audit::note_pass();")),
        (eyes, "vk_stereo_eyes.cpp", ("replay_audit::frame_end()", "replay_audit::note_storage();", "replay_audit::note_skipped();")),
    ):
        for needle in needles:
            if needle not in text:
                raise SystemExit(f"FAIL: missing {needle!r} in gpu/vk/{name}")
    if "SW(RX_VK_STEREO_REPLAY_AUDIT," not in read("switches.def"):
        raise SystemExit("FAIL: RX_VK_STEREO_REPLAY_AUDIT missing from switches.def")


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
    with tempfile.TemporaryDirectory(prefix="stereo-replay-audit-") as tmp:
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
