"""A converted movie against its source (run by scripts/stereo_movies.py in the converter's environment: needs PyAV).

    python validate.py SOURCE.webm CONVERTED.webm

Prints one JSON object: both files' stream details (codec, size, pixel format, time base, colour tags), their decoded
frame counts, how many timestamps are unique and strictly increasing, and the largest difference between a source frame's
timestamp and the converted frame's at the same place (each counted from its first frame). The caller decides.
"""
import json
import sys
from fractions import Fraction

import av


def read(path):
    with av.open(path) as container:
        stream = container.streams.video[0]
        codec = stream.codec_context
        meta = {"codec": codec.name, "width": codec.width, "height": codec.height,
                "format": codec.format.name if codec.format else None, "time_base": str(stream.time_base),
                "color_range": int(codec.color_range), "colorspace": int(codec.colorspace),
                "color_primaries": int(codec.color_primaries), "color_trc": int(codec.color_trc)}
        times = []
        for frame in container.decode(stream):
            if frame.pts is None or frame.time_base is None:
                raise SystemExit("frame %d of %s has no timestamp" % (len(times), path))
            times.append(Fraction(frame.pts) * frame.time_base)
    return meta, times


def main():
    (sm, st), (cm, ct) = (read(p) for p in sys.argv[1:3])
    if not st or not ct:
        raise SystemExit("no frames decoded")
    diffs = [abs((a - st[0]) - (b - ct[0])) for a, b in zip(st, ct)]
    print(json.dumps({
        "source": sm, "converted": cm, "source_frames": len(st), "converted_frames": len(ct),
        "converted_unique": len(set(ct)), "converted_increasing": all(a < b for a, b in zip(ct, ct[1:])),
        "max_error_ms": float(max(diffs, default=0) * 1000)}))


if __name__ == "__main__":
    main()
