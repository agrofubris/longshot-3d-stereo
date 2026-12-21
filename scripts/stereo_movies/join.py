"""A Full SBS movie that stays flat for a drawn opening, then fades into the iw3 stereo conversion (run by
scripts/stereo_movies.py in the converter's environment: needs PyAV and numpy).

    python join.py SOURCE.webm STEREO_PART.webm OUT.webm FADE_START FADE_END CRF

Frames before FADE_START show the source picture in both eyes (no depth). From FADE_END on they come from STEREO_PART, iw3's
Full SBS conversion of the same source started at or before FADE_START (iw3 --start-time). In between the two pictures are
blended by a linear ramp, so depth arrives with the movie's own cross-fade instead of popping in. Every output frame keeps
its source frame's timestamp; a stereo frame is matched to its source frame by timestamp, and the join stops if one is
missing. Encoded as iw3 encodes the others: SVT-AV1 preset 6 (iw3's "medium"), the CRF given, yuv420p, BT.709 limited range
with the sRGB transfer tag, as the game's movies are tagged.
"""
import sys

import av
import numpy as np

W, H = 1920, 1080


def sbs_flat(a):
    """A (1620, 1920) yuv420p array -> (1620, 3840), the same picture in both halves"""
    y = a[:H]
    u = a[H:H + H // 4].reshape(H // 2, W // 2)
    v = a[H + H // 4:].reshape(H // 2, W // 2)
    return np.concatenate([np.hstack([y, y]),
                           np.hstack([u, u]).reshape(H // 4, 2 * W),
                           np.hstack([v, v]).reshape(H // 4, 2 * W)])


def main():
    src_path, st_path, out_path = sys.argv[1:4]
    fade0, fade1, crf = float(sys.argv[4]), float(sys.argv[5]), sys.argv[6]
    src = av.open(src_path)
    ss = src.streams.video[0]
    st = av.open(st_path)
    st_frames = st.decode(st.streams.video[0])
    out = av.open(out_path, "w", format="webm")
    os_ = out.add_stream("libsvtav1", rate=60, options={"preset": "6", "crf": crf})
    os_.width, os_.height, os_.pix_fmt = 2 * W, H, "yuv420p"
    os_.time_base = ss.time_base
    cc = os_.codec_context
    cc.color_range, cc.colorspace, cc.color_primaries, cc.color_trc = 1, 1, 1, 13

    pending = None
    n = n_flat = n_blend = n_stereo = 0
    for fr in src.decode(ss):
        t = float(fr.pts * fr.time_base)
        a = fr.to_ndarray(format="yuv420p")
        if a.shape != (H * 3 // 2, W):
            raise SystemExit("the source is %s, not 1920x1080" % (a.shape,))
        if t < fade0:
            o = sbs_flat(a)
            n_flat += 1
        else:
            while pending is None or float(pending.pts * pending.time_base) < t - 0.0005:
                pending = next(st_frames, None)
                if pending is None:
                    raise SystemExit("the stereo part has no frame for %.4f s" % t)
            pt = float(pending.pts * pending.time_base)
            if abs(pt - t) > 0.0005:
                raise SystemExit("the stereo part's frame at %.4f s does not match the source's at %.4f s" % (pt, t))
            s = pending.to_ndarray(format="yuv420p")
            if s.shape != (H * 3 // 2, 2 * W):
                raise SystemExit("the stereo part is %s, not Full SBS 3840x1080" % (s.shape,))
            if t < fade1:
                w = (t - fade0) / (fade1 - fade0)
                o = np.clip(np.rint((1 - w) * sbs_flat(a).astype(np.float32) + w * s.astype(np.float32)), 0,
                            255).astype(np.uint8)
                n_blend += 1
            else:
                o = s
                n_stereo += 1
            pending = None
        of = av.VideoFrame.from_ndarray(o, format="yuv420p")
        of.pts, of.time_base = fr.pts, fr.time_base
        of.color_range, of.colorspace = 1, 1
        for p in os_.encode(of):
            out.mux(p)
        n += 1
    for p in os_.encode(None):
        out.mux(p)
    out.close()
    print("frames %d: flat %d, blended %d, stereo %d" % (n, n_flat, n_blend, n_stereo), flush=True)


if __name__ == "__main__":
    main()
