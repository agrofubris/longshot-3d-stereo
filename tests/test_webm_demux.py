"""host/webm_demux.c, the stereo movie sidecars' WebM reader: the video track's frames come out in file order with their
timestamps (Cluster Timecode plus the block's, times TimecodeScale), from SimpleBlocks and BlockGroups, in Clusters and a
Segment of known or unknown size; other tracks and unknown elements are skipped; a rewind starts again at the first frame;
laced blocks, a cut-short file, a file with no video track and one that is not WebM are refused without a crash. And the
sidecar build needs nothing outside the repository: nn_video.c uses this reader, not libavformat, and the build plan (builder/crates/build-compile/src/plan.rs) turns
the sidecars on wherever dav1d is (no files from a workspace folder).

Synthetic files only, written by this test (no game data).

python -I -B tests/test_webm_demux.py --cxx <compiler>
"""
import argparse
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]

DRIVER = r'''
#include <stdio.h>
#include "webm_demux.h"
int main(int argc, char **argv) {
    char why[128];
    WebmDemux *d = webm_open(argv[1], why, sizeof why);
    if (!d) { printf("refused %s\n", why); return 0; }
    const WebmVideo *v = webm_video(d);
    printf("video %s %dx%d track %d\n", v->codec, v->width, v->height, v->track);
    for (int pass = 0; pass < 2; pass++) {
        const uint8_t *data; size_t size; int64_t pts; int r;
        while ((r = webm_read(d, &data, &size, &pts)) == 1) {
            printf("frame %lld %zu", (long long)pts, size);
            for (size_t i = 0; i < size; i++) printf(" %02x", data[i]);
            printf("\n");
        }
        printf(r == 0 ? "end\n" : "damaged\n");
        if (r != 0 || webm_rewind(d) != 0) break;
    }
    webm_close(d);
    return 0;
}
'''


def vint_size(n, length=None):
    """An EBML size: the shortest form, or `length` bytes"""
    length = length or next(l for l in range(1, 9) if n < (1 << (7 * l)) - 1)
    return bytes([((1 << (8 - length)) | (n >> (8 * (length - 1)))) & 0xFF]) + n.to_bytes(length, "big")[1:]


UNKNOWN = b"\x01\xff\xff\xff\xff\xff\xff\xff"


def el(eid, body, unknown=False):
    return eid.to_bytes((eid.bit_length() + 7) // 8, "big") + (UNKNOWN if unknown else vint_size(len(body))) + body


def uint(eid, n):
    return el(eid, n.to_bytes(max(1, (n.bit_length() + 7) // 8), "big"))


def block(track, rel, payload, flags=0x80):
    return bytes([0x80 | track]) + struct.pack(">h", rel) + bytes([flags]) + payload


def track(number, kind, codec, video=None):
    body = uint(0xD7, number) + uint(0x83, kind) + el(0x86, codec.encode())
    if video:
        body += el(0xE0, uint(0xB0, video[0]) + uint(0xBA, video[1]))
    return el(0xAE, body)


def webm(clusters, scale=1000000, unknown=False, doctype=b"webm", tracks=None, extra_block=None):
    header = el(0x1A45DFA3, uint(0x4286, 1) + el(0x4282, doctype) + uint(0x4287, 4))
    tracks = tracks if tracks is not None else track(1, 2, "A_OPUS") + track(2, 1, "V_AV1", (3840, 1080))
    seg = (el(0x114D9B74, b"\x00" * 12) + el(0xEC, b"\x00" * 5) + el(0x1549A966, uint(0x2AD7B1, scale)) +
           el(0x1654AE6B, tracks))
    for time, blocks in clusters:
        body = uint(0xE7, time)
        for kind, b in blocks:
            body += el(0xA3, b) if kind == "simple" else el(0xA0, el(0xA1, b) + uint(0x9B, 5))
        seg += el(0x1F43B675, body, unknown)
    seg += el(0x1C53BB6B, b"\x00" * 8)
    return header + el(0x18538067, seg, unknown)


CLUSTERS = [
    (0, [("simple", block(2, 0, b"\x12\x00\x0a")), ("simple", block(1, 0, b"\xaa\xbb")),
         ("simple", block(2, 17, b"\x34")), ("simple", block(2, 33, b"\x56\x78"))]),
    (50, [("group", block(2, 0, b"\x9a")), ("simple", block(2, 17, b"\xbc\xde\xf0"))]),
]
FRAMES = ["frame 0 3 12 00 0a", "frame 17000000 1 34", "frame 33000000 2 56 78", "frame 50000000 1 9a",
          "frame 67000000 3 bc de f0"]
HALF = [" ".join([f.split()[0], str(int(f.split()[1]) // 2)] + f.split()[2:]) for f in FRAMES]
CASES = {
    "known sizes": (webm(CLUSTERS), ["video V_AV1 3840x1080 track 2"] + FRAMES + ["end"] + FRAMES + ["end"]),
    "unknown sizes, 0.5 ms ticks": (webm(CLUSTERS, scale=500000, unknown=True),
                                    ["video V_AV1 3840x1080 track 2"] + (HALF + ["end"]) * 2),
    "laced block": (webm([(0, [("simple", block(2, 0, b"\x01", flags=0x82))])]),
                    ["video V_AV1 3840x1080 track 2", "damaged"]),
    "cut short": (webm(CLUSTERS)[:-20], ["video V_AV1 3840x1080 track 2"] + FRAMES[:4] + ["damaged"]),
    "no video track": (webm(CLUSTERS, tracks=track(1, 2, "A_OPUS")), ["refused no video track"]),
    "not WebM": (webm(CLUSTERS, doctype=b"mp4"), ["refused not a WebM file"]),
    "not EBML": (b"RIFF" + b"\x00" * 60, ["refused not an EBML file"]),
}


def check_sources():
    video = (ROOT / "host" / "nn_video.c").read_text(encoding="utf-8")
    build = (ROOT / "builder" / "crates" / "build-compile" / "src" / "plan.rs").read_text(encoding="utf-8")
    bad = []
    if "libavformat" in video or "avformat_open_input" in video:
        bad.append("host/nn_video.c still reads the sidecars through libavformat")
    if "webm_open(" not in video:
        bad.append("host/nn_video.c does not read the sidecars with webm_open")
    if "movie-ffmpeg-build" in build or "ffmpeg-9.0.2" in build or "bench" + '", "runs' in build:
        bad.append("the build plan still looks for sidecar files outside the repository")
    if 'if dav1d.is_some() && !linux && name == "nn_video.c" {' not in build or '"-DHOS_MOVIE_SBS"' not in build:
        bad.append("the build plan does not turn the sidecars on for nn_video.c in a Windows build with dav1d (HOS_MOVIE_SBS)")
    return bad


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="clang++")
    args = parser.parse_args()
    compiler = shutil.which(args.cxx)
    if not compiler:
        raise SystemExit("compiler not found: " + args.cxx)
    failed = check_sources()
    with tempfile.TemporaryDirectory(prefix="webm-demux-") as temporary:
        folder = Path(temporary)
        (folder / "driver.c").write_text(DRIVER, encoding="utf-8")
        exe = folder / ("driver.exe" if os.name == "nt" else "driver")
        subprocess.run([compiler, "-x", "c", "-std=c11", "-O1", "-Wall", "-Werror", "-I", str(ROOT / "host"),
                        str(folder / "driver.c"), str(ROOT / "host" / "webm_demux.c"), "-o", str(exe)],
                       check=True, timeout=120)
        for name, (data, expected) in CASES.items():
            path = folder / (name.replace(" ", "_").replace(",", "") + ".webm")
            path.write_bytes(data)
            got = subprocess.run([str(exe), str(path)], capture_output=True, text=True, timeout=30).stdout.split("\n")
            got = [line.strip() for line in got if line.strip()]
            if got != expected:
                failed.append("%s:\n  expected %s\n  got      %s" % (name, expected, got))
    if failed:
        raise SystemExit("\n".join(failed))
    print("ok: %d files read as expected" % len(CASES))


if __name__ == "__main__":
    main()
