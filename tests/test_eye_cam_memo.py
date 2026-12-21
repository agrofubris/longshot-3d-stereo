# SPDX-License-Identifier: GPL-3.0-or-later
"""The right eye's camera-block memo (gpu/vk/eye_cam_memo.h, used by gpu/vk/vk_draw.cpp's uniform path).

In stereo every right-eye uniform block of the camera classes is read, overlaid, classified and patched by
stereo_eyes_camera; ~370 a frame in Market_Child are declined, most of them the same bytes again, each a copy into the stream
for nothing. The memo keeps the decision once a frame per block content: the same key and bytes take the kept decision (and
the patched bytes), anything else is decided again.

Compile and run the memo (tests/eye_cam_memo_test.cpp): an entry answers only for its whole key and the same bytes; another
frame, slot, program, size or a changed byte is decided again; a block too large is never kept; the ring replaces its oldest.
And the source: the memo is used in the right eye only, never for the culling blocks, the left eye's occlusion grid or the
program with its own effects' view; its key carries the frame and the program; it reads and overlays the block as the path
did; a declined block skips the old copy (memo_declined) and a patched one is copied into this recording's stream; and
RX_VK_EYECAM_MEMO=0 turns it off.
No game or GPU is needed.

python -I -B tests/test_eye_cam_memo.py [--cxx g++]
"""
import argparse
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]


def check_source():
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    if '#include "eye_cam_memo.h"' not in draw:
        raise SystemExit("vk_draw.cpp does not include eye_cam_memo.h")
    start = draw.index("bool memo_declined = false;")
    path = draw[start:draw.index("if (!memo_declined) {", start)]
    gate = path[:path.index("{")]
    for cond in ("stereo_eye_right", "!cull_block", "!left_occ_block", "!prog_custom_fx", "nc <= eyecam::kMaxBytes",
                 "eyecam_memo_on()"):
        if cond not in gate:
            raise SystemExit("the right eye's memo is used without %s" % cond)
    for need in ("memory_read_as_submitted(u.addr, msrc, nc)", "ub_overlay_onto(u.addr, nc, msrc)", "key.frame = texture_frame_no()",
                 "key.prog = stereo_desc_prog", "key.slot = stereo_slot", "memo.find(key, msrc)",
                 "stereo_eyes_camera(x->out, nc, u.size, stereo_desc_prog, stereo_slot)", "memo_declined = true",
                 "std::memcpy(cur->mapped + at, m->out, nc)"):
        if need not in path:
            raise SystemExit("the right eye's memo path lacks %s" % need)
    if path.index("ub_overlay_onto(u.addr, nc, msrc)") > path.index("memo.find(key, msrc)"):
        raise SystemExit("the memo is looked up before the block's uniform updates are overlaid")
    # (the old path is the one a declined block skips: its copy into the stream and its classification are inside the guard)
    rest = draw[draw.index("if (!memo_declined) {", start):]
    if rest.index("stream_alloc(nc, align)") > rest.index("stereo_eyes_camera(p, nc, u.size, stereo_desc_prog, stereo_slot)"):
        raise SystemExit("the guarded path does not begin with the old copy")
    on = draw[draw.index("bool eyecam_memo_on() {"):]
    on = on[:on.index("\n}\n")]
    if 'getenv("RX_VK_EYECAM_MEMO")' not in on or "!e || atoi(e) != 0" not in on:
        raise SystemExit("RX_VK_EYECAM_MEMO is not on by default with =0 to turn it off")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    check_source()
    with tempfile.TemporaryDirectory(prefix="eye-cam-memo-") as tmp:
        exe = Path(tmp) / "eye-cam-memo"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS",
                        str(ROOT / "tests/eye_cam_memo_test.cpp"), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=60)


if __name__ == "__main__":
    main()
