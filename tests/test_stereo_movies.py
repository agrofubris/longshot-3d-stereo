"""scripts/stereo_movies.py, the stereo movie converter, without the game, PyTorch or PyAV:

- movies.json: every movie once, with a SHA-256, a size and a frame count; iw3's settings without the arguments the
  script adds itself; the one flat-then-stereo movie's times in order; the pinned nunif commit and its patch;
- the patch applier: a hunk applies where its context matches (also a few lines off), and a file that does not match
  stops it with a message;
- plan(): a movie is done only when movie_sbs has it with the manifest's size, hash and settings version; another
  version of a movie is never converted; a file the script did not record is left alone unless --replace;
- the romfs index (a 4.0 game folder has no romfs: the game reads it from the player's .nup): the movies of
  Event/Movie read whole from a .nup stand-in, an index beside the exe or in data/, and a .nup moved, replaced or an
  index of another version refused with a message;
- check_output(): a frame count, timestamp, size, codec or colour tag that is off refuses the movie;
- convert end to end with a stand-in iw3 and PyAV (in the folder given as --nunif): a movie goes into movie_sbs only
  after the check, a second run converts nothing, a movie whose check fails stops the run and leaves nothing behind, a
  budget too short starts nothing, and movies read through the index leave no copy behind;
- the builder's use of it (longshot-builder's stereo_movies.rs): --progress says each step and how far, --stop-file
  stops a run before a movie or in the middle of one (nothing of it kept), the manifest records the settings version,
  the romfs index's hash and the movies this copy can't give, and setup leaves a ready environment as it is.

Synthetic files only (no game data).

python -I -B tests/test_stereo_movies.py
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "stereo_movies.py"
spec = importlib.util.spec_from_file_location("stereo_movies", SCRIPT)
sm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sm)

FAILED = []


def check(ok, what):
    if not ok:
        FAILED.append(what)


def check_settings():
    s = sm.load_settings()
    stems = [m["stem"] for m in s["movies"]]
    check(len(stems) == 26 and len(set(stems)) == 26, "movies.json: 26 movies, each once (%d)" % len(stems))
    for m in s["movies"]:
        check(len(m["sha256"]) == 64 and all(c in "0123456789abcdef" for c in m["sha256"]), m["stem"] + ": SHA-256")
        check(m["bytes"] > 0 and m["frames"] > 0, m["stem"] + ": size and frames")
    flats = [m for m in s["movies"] if m.get("flat_then_stereo")]
    check([m["stem"] for m in flats] == ["Dm_Kokiri_0000"], "only Dm_Kokiri_0000 stays flat at first")
    for m in flats:
        f = m["flat_then_stereo"]
        check(f["iw3_start"] <= f["fade_start"] < f["fade_end"] < m["frames"] / 60, "flat-then-stereo times in order")
    for added in ("-i", "-o", "--crf", "--yes", "--start-time"):
        check(added not in s["iw3"], "movies.json's iw3 arguments leave out %s (the script adds it)" % added)
    for needed in ("--depth-model", "--method", "--divergence", "--video-codec", "--preset", "--scene-detect"):
        check(needed in s["iw3"], "movies.json's iw3 arguments set " + needed)
    check(len(s["nunif"]["commit_full"]) == 40 and s["nunif"]["commit_full"].startswith(s["nunif"]["commit"]),
          "nunif pinned to a full commit")
    patch = (sm.HERE / s["nunif"]["patch"]).read_text(encoding="utf-8")
    check(sorted(sm.parse_patch(patch)) == ["iw3/utils.py", "nunif/utils/video/processor.py", "nunif/utils/video/utils.py"],
          "nunif.patch changes iw3's three files")
    check("MIT" in patch.split("diff --git")[0], "nunif.patch says nunif's license")


def check_patch(folder):
    f = folder / "a.py"
    f.write_text("one\ntwo\nthree\nfour\nfive\n", encoding="utf-8")
    patch = ("diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -3,3 +3,4 @@ x\n three\n-four\n+FOUR\n+4.5\n five\n")
    sm.apply_patch(folder, patch)
    check(f.read_text(encoding="utf-8") == "one\ntwo\nthree\nFOUR\n4.5\nfive\n", "a hunk applies")
    f.write_text("zero\none\ntwo\nthree\nfour\nfive\n", encoding="utf-8")
    sm.apply_patch(folder, patch)
    check(f.read_text(encoding="utf-8") == "zero\none\ntwo\nthree\nFOUR\n4.5\nfive\n", "a hunk a line off applies")
    f.write_text("other\n", encoding="utf-8")
    try:
        sm.apply_patch(folder, patch)
        check(False, "a patch that does not fit stops")
    except SystemExit:
        pass


FAKE_AV = r'''
"""A stand-in for PyAV: a .webm here is JSON {"w", "h", "pts": [...], "tb": [num, den], "codec"}"""
import builtins
import json
from fractions import Fraction
codecs_available = {"libsvtav1", "libdav1d"}
__version__ = "fake"
class _Fmt:
    def __init__(self, n): self.name = n
class _Ctx:
    def __init__(self, d):
        self.name, self.width, self.height, self.format = d.get("codec", "libdav1d"), d["w"], d["h"], _Fmt("yuv420p")
        self.color_range, self.colorspace, self.color_primaries, self.color_trc = d.get("tags", [1, 1, 1, 13])
class _Frame:
    def __init__(self, pts, tb): self.pts, self.time_base = pts, tb
class _Stream:
    def __init__(self, d):
        self.d, self.codec_context, self.time_base = d, _Ctx(d), Fraction(*d["tb"])
class _Streams:
    def __init__(self, d): self.video = [_Stream(d)]
class _Container:
    def __init__(self, path):
        self.d = json.load(builtins.open(path))
        self.streams = _Streams(self.d)
    def decode(self, stream):
        return iter(_Frame(p, stream.time_base) for p in self.d["pts"])
    def __enter__(self): return self
    def __exit__(self, *a): return False
def open(path, *a, **k):
    return _Container(path)
'''

FAKE_IW3 = r'''
"""A stand-in for iw3: writes the "Full SBS" of -i to -o; a source named Bad* comes out one frame short, one named
Slow* takes 30 s"""
import json, sys, time
a = sys.argv[1:]
src, out = a[a.index("-i") + 1], a[a.index("-o") + 1]
if "Slow" in src:
    time.sleep(30)
d = json.load(open(src))
d["w"] *= 2
if "Bad" in src:
    d["pts"] = d["pts"][:-1]
json.dump(d, open(out, "w"))
'''


def movie_file(path, frames):
    path.write_text(json.dumps({"w": 1920, "h": 1080, "pts": [i * 1001 for i in range(frames)], "tb": [1, 60060]}))
    return {"stem": path.stem, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size,
            "frames": frames}


def make_game(folder, names):
    src = folder / "game" / "romfs" / "Event" / "Movie"
    src.mkdir(parents=True)
    movies = [movie_file(src / (n + ".webm"), 12 + i) for i, n in enumerate(names)]
    settings = dict(sm.load_settings(), movies=movies)
    sp = folder / "movies.json"
    sp.write_text(json.dumps(settings))
    return folder / "game", settings, sp


def write_index(index, nup, files, toc=b"T" * 32):
    """A .nup stand-in holding files ({romfs name: bytes}) after a 0x40-byte header with the TOC hash at +0x18, and its
    romfs index (builder/crates/game-files/src/romfs.rs, version 1)"""
    header = bytearray(0x40)
    header[0x18:0x38] = toc
    data, entries, names = bytes(header), [], b""
    for name in sorted(files):
        entries.append((len(data), len(files[name]), len(names), name.encode()))
        data += files[name]
        names += name.encode()
    nup.write_bytes(data)
    path = str(nup).encode()
    out = (b"LSRI" + (1).to_bytes(4, "little") + len(entries).to_bytes(4, "little") + bytes(4) +
           len(data).to_bytes(8, "little") + toc + len(path).to_bytes(4, "little") + len(names).to_bytes(4, "little"))
    out += path + bytes(-len(path) % 8)
    for offset, size, name_at, name in entries:
        out += (offset.to_bytes(8, "little") + size.to_bytes(8, "little") + size.to_bytes(8, "little") +
                name_at.to_bytes(4, "little") + len(name).to_bytes(2, "little") + bytes(2))
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_bytes(out + names)


def make_indexed_game(folder, names):
    """A 4.0 game folder: no romfs, the movies read from a .nup outside it through data/longshot_romfs.idx"""
    scratch = folder / "scratch"
    scratch.mkdir(parents=True)
    movies = [movie_file(scratch / (n + ".webm"), 12 + i) for i, n in enumerate(names)]
    files = {"Event/Movie/%s.webm" % m["stem"]: (scratch / (m["stem"] + ".webm")).read_bytes() for m in movies}
    files["Event/Movie/Sub/Dm_Deep.webm"] = b"not a movie of this folder"
    files["Layout/Title.zs"] = b"something else"
    game, nup = folder / "game", folder / "dump" / "copy.nup"
    nup.parent.mkdir(parents=True)
    write_index(game / "data" / sm.INDEX, nup, files)
    settings = dict(sm.load_settings(), movies=movies)
    sp = folder / "movies.json"
    sp.write_text(json.dumps(settings))
    return game, settings, sp, nup


def check_index(folder):
    game, s, _, nup = make_indexed_game(folder, ["Dm_A", "Dm_B", "Dm_C"])
    src = sm.Sources(game)
    check(src.folder is None and sorted(src.movies) == ["Dm_A", "Dm_B", "Dm_C"],
          "index: the movies of Event/Movie, none below it or elsewhere (%s)" % sorted(src.movies))
    check(all(src.sha256(m["stem"]) == m["sha256"] for m in s["movies"]), "index: each movie read whole from the .nup")
    s2 = dict(s, movies=[s["movies"][0], dict(s["movies"][1], sha256="0" * 64), dict(s["movies"][2], stem="Dm_Z")])
    states = {m["stem"]: st for m, st in sm.plan(s2, game, {"movies": {}})}
    check(states == {"Dm_A": "convert", "Dm_B": "other version", "Dm_Z": "missing"},
          "index: convert, other version, missing (%s)" % states)
    work = folder / "work"
    work.mkdir()
    p = src.path("Dm_A", work)
    check(p.parent == work and sm.sha256(p) == s["movies"][0]["sha256"], "index: a movie copied out whole for iw3")
    src.release(p)
    check(not p.exists(), "index: the copy removed after")

    top = folder / "top"
    write_index(top / sm.INDEX, nup, {"Event/Movie/Dm_A.webm": b"x"})
    check(sm.Sources(top).nup == nup, "index: an index beside the exe is found too")

    def refused(game, want, what):
        try:
            sm.Sources(game)
            check(False, what + ": refused")
        except SystemExit as e:
            check(want in str(e), "%s: says %r (%s)" % (what, want, e))

    (folder / "empty").mkdir()
    refused(folder / "empty", "no game in", "a folder without a game")
    other = folder / "other"
    write_index(other / "data" / sm.INDEX, folder / "dump" / "other.nup", {"Event/Movie/Dm_A.webm": b"x"}, toc=b"U" * 32)
    nup.rename(nup.with_suffix(".moved"))
    refused(game, "which is not there", "a .nup moved away")
    nup.with_suffix(".moved").rename(nup)
    (folder / "dump" / "other.nup").write_bytes(nup.read_bytes())
    refused(other, "not the copy", "another .nup in its place")
    bad = folder / "bad"
    (bad / "data").mkdir(parents=True)
    (bad / "data" / sm.INDEX).write_bytes(b"LSRI" + (2).to_bytes(4, "little") + bytes(0x38))
    refused(bad, "version 2", "an index of another version")


def check_plan(folder):
    game, s, _ = make_game(folder, ["Dm_A", "Dm_B", "Dm_C", "Dm_D"])
    out = game / "movie_sbs"
    out.mkdir()
    (game / "romfs" / "Event" / "Movie" / "Dm_C.webm").write_text("another version")
    (game / "romfs" / "Event" / "Movie" / "Dm_D.webm").unlink()
    (out / "Dm_B.webm").write_bytes(b"x" * 7)
    states = {m["stem"]: st for m, st in sm.plan(s, game, {"movies": {}})}
    check(states == {"Dm_A": "convert", "Dm_B": "unrecorded", "Dm_C": "other version", "Dm_D": "missing"},
          "plan: convert, unrecorded, other version, missing (%s)" % states)
    check(dict((m["stem"], st) for m, st in sm.plan(s, game, {"movies": {}}, replace=True))["Dm_B"] == "convert",
          "plan: --replace converts a file the script did not record")
    rec = {"sha256": s["movies"][1]["sha256"], "settings_version": s["settings_version"], "bytes": 7}
    check(dict((m["stem"], st) for m, st in sm.plan(s, game, {"movies": {"Dm_B": rec}}))["Dm_B"] == "done",
          "plan: a recorded movie is done")
    check(dict((m["stem"], st) for m, st in sm.plan(s, game, {"movies": {"Dm_B": dict(rec, bytes=8)}}))["Dm_B"] == "convert",
          "plan: a recorded movie of another size is made again")
    check(dict((m["stem"], st) for m, st in sm.plan(s, game, {"movies": {"Dm_B": dict(rec, settings_version=0)}}))["Dm_B"]
          == "convert", "plan: a movie made with older settings is made again")


def check_report():
    s = sm.load_settings()
    meta = {"codec": "libdav1d", "width": 3840, "height": 1080, "format": "yuv420p", "time_base": "1/1000",
            "color_range": 1, "colorspace": 1, "color_primaries": 1, "color_trc": 13}
    good = {"source": dict(meta, width=1920), "converted": meta, "source_frames": 10, "converted_frames": 10,
            "converted_unique": 10, "converted_increasing": True, "max_error_ms": 0.5}
    check(sm.check_output(s, good) == [], "a good movie is accepted")
    for change, what in ((dict(converted_frames=9), "a frame short"), (dict(max_error_ms=3.0), "timestamps 3 ms off"),
                         (dict(converted_increasing=False), "timestamps out of order"),
                         (dict(converted=dict(meta, width=1920)), "half width"),
                         (dict(converted=dict(meta, codec="vp9")), "not AV1"),
                         (dict(converted=dict(meta, color_trc=1)), "another transfer tag")):
        check(sm.check_output(s, dict(good, **change)) != [], "refused: " + what)
    flat = next(m for m in s["movies"] if m.get("flat_then_stereo"))
    check(abs(sm.video_seconds(flat) - (flat["frames"] / 60 - flat["flat_then_stereo"]["iw3_start"])) < 1e-9,
          "the flat-then-stereo movie's estimate counts from iw3's start")


def run_convert(game, env, sp, nunif, *extra):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), "convert", "--game", str(game), "--env", str(env),
                           "--python", sys.executable, "--nunif", str(nunif), "--settings", str(sp), *extra],
                          capture_output=True, text=True, timeout=120)


def check_convert(folder):
    nunif = folder / "nunif"
    (nunif / "iw3").mkdir(parents=True)
    (nunif / "iw3" / "__main__.py").write_text(FAKE_IW3)
    (nunif / "av.py").write_text(FAKE_AV)
    game, s, sp = make_game(folder, ["Dm_A", "Dm_B"])
    env = folder / "env"
    r = run_convert(game, env, sp, nunif)
    out = game / "movie_sbs"
    check(r.returncode == 0, "convert: exit 0\n" + r.stdout + r.stderr)
    for stem in ("Dm_A", "Dm_B"):
        check((out / (stem + ".webm")).is_file() and json.loads((out / (stem + ".webm")).read_text())["w"] == 3840,
              "convert: %s in movie_sbs" % stem)
    man = json.loads((out / sm.MANIFEST).read_text()) if (out / sm.MANIFEST).exists() else {"movies": {}}
    check(sorted(man["movies"]) == ["Dm_A", "Dm_B"], "convert: both recorded")
    r = run_convert(game, env, sp, nunif)
    check(r.returncode == 0 and "Nothing to convert" in r.stdout, "convert: a second run converts nothing\n" + r.stdout)

    game2, _, sp2 = make_game(folder / "second", ["Dm_Bad", "Dm_C"])
    r = run_convert(game2, env, sp2, nunif)
    out2 = game2 / "movie_sbs"
    check(r.returncode == 1 and "FAILED the check" in r.stdout, "convert: a movie a frame short fails\n" + r.stdout)
    check(not (out2 / "Dm_Bad.webm").exists() and not list(out2.glob("*.part")), "convert: nothing left of a failed movie")
    check(not (out2 / "Dm_C.webm").exists(), "convert: a failure stops the run")

    game3, _, sp3 = make_game(folder / "third", ["Dm_D"])
    r = run_convert(game3, env, sp3, nunif, "--budget", "5")
    check(r.returncode == 0 and "not started" in r.stdout and not (game3 / "movie_sbs" / "Dm_D.webm").exists(),
          "convert: a budget too short starts nothing\n" + r.stdout)

    game4, _, sp4, _ = make_indexed_game(folder / "fourth", ["Dm_E", "Dm_F"])
    r = run_convert(game4, env, sp4, nunif)
    check(r.returncode == 0 and all((game4 / "movie_sbs" / (n + ".webm")).is_file() for n in ("Dm_E", "Dm_F")),
          "convert: the movies read through the romfs index\n" + r.stdout + r.stderr)
    check(not list((env / "work").glob("*.source.webm")), "convert: no copy of a movie left in work")
    game5, _, sp5, _ = make_indexed_game(folder / "fifth", ["Dm_Bad"])
    r = run_convert(game5, env, sp5, nunif)
    check(r.returncode == 1 and not list((env / "work").glob("*.source.webm")),
          "convert: no copy of a movie left after a failure\n" + r.stdout)


def check_builder_use(folder):
    nunif = folder / "nunif"
    (nunif / "iw3").mkdir(parents=True)
    (nunif / "iw3" / "__main__.py").write_text(FAKE_IW3)
    (nunif / "av.py").write_text(FAKE_AV)
    env = folder / "env"
    game, s, sp = make_game(folder / "one", ["Dm_A", "Dm_B", "Dm_C", "Dm_D"])
    (game / "romfs" / "Event" / "Movie" / "Dm_C.webm").write_text("another version")
    (game / "romfs" / "Event" / "Movie" / "Dm_D.webm").unlink()
    r = run_convert(game, env, sp, nunif, "--progress")
    lines = r.stdout.splitlines()
    check(r.returncode == 0 and "@@step Converting the movies to 3D: 1 of 2, about 2 min left" in lines
          and "@@step Converting the movies to 3D: 2 of 2, about 1 min left" in lines,
          "progress: a step for each movie\n" + r.stdout + r.stderr)
    check(lines[-2:] == ["@@step The 3D movies are done", "@@progress 1.0000"], "progress: done, at 1 (%s)" % lines[-2:])
    fractions = [float(l.split()[1]) for l in lines if l.startswith("@@progress ")]
    check(fractions == sorted(fractions) and fractions[0] == 0.0, "progress: from 0, never back (%s)" % fractions)
    man = json.loads((game / "movie_sbs" / sm.MANIFEST).read_text())
    check(man.get("settings_version") == s["settings_version"] and man.get("index") == "romfs"
          and man.get("not_converted") == {"Dm_C": "other version", "Dm_D": "missing"},
          "manifest: settings version, index, what this copy can't give (%s)" % {k: v for k, v in man.items() if k != "movies"})
    r = run_convert(game, env, sp, nunif, "--progress")
    check(r.returncode == 0 and r.stdout.splitlines()[-2:] == ["@@step The 3D movies are done", "@@progress 1.0000"],
          "progress: a run with nothing to do says done\n" + r.stdout)

    game2, _, sp2, _ = make_indexed_game(folder / "two", ["Dm_E"])
    run_convert(game2, env, sp2, nunif)
    man = json.loads((game2 / "movie_sbs" / sm.MANIFEST).read_text())
    check(man.get("index") == sm.sha256(game2 / "data" / sm.INDEX), "manifest: the romfs index's SHA-256")

    game3, _, sp3 = make_game(folder / "three", ["Dm_A"])
    stop = folder / "stop"
    stop.write_text("")
    r = run_convert(game3, env, sp3, nunif, "--stop-file", str(stop))
    check(r.returncode == 0 and "Stopped before Dm_A" in r.stdout and not (game3 / "movie_sbs" / "Dm_A.webm").exists(),
          "stop: a stop file there stops the run before a movie\n" + r.stdout)
    stop.unlink()
    game4, _, sp4 = make_game(folder / "four", ["Dm_Slow", "Dm_B"])
    p = subprocess.Popen([sys.executable, "-I", str(SCRIPT), "convert", "--game", str(game4), "--env", str(env),
                          "--python", sys.executable, "--nunif", str(nunif), "--settings", str(sp4),
                          "--stop-file", str(stop)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(4)
    stop.write_text("")
    t0 = time.time()
    out, _ = p.communicate(timeout=60)
    check(p.returncode == 0 and time.time() - t0 < 15 and "Dm_Slow: stopped" in out
          and not list((game4 / "movie_sbs").glob("*.webm")), "stop: a movie stopped part way, nothing of it kept\n" + out)

    s = sm.load_settings()
    ready_env = folder / "ready"
    py = sm.env_python(ready_env)
    py.parent.mkdir(parents=True)
    py.write_text("")
    (ready_env / "ready.json").write_text(json.dumps({"spec": sm.environment_spec(s)}))
    check(sm.ready(ready_env, s), "setup: an environment with this spec is ready")
    import argparse
    check(sm.setup(argparse.Namespace(env=str(ready_env), again=False, progress=False)) == 0, "setup: a ready one is kept")
    (ready_env / "ready.json").write_text(json.dumps({"spec": "0" * 64}))
    check(not sm.ready(ready_env, s), "setup: another spec is not ready")
    check(sm.hours(3900) == "1 h 05 min" and sm.hours(20) == "1 min" and sm.hours(720) == "12 min", "hours()")


def main():
    check_settings()
    check_report()
    with tempfile.TemporaryDirectory(prefix="stereo-movies-") as t:
        folder = Path(t)
        (folder / "patch").mkdir()
        check_patch(folder / "patch")
        (folder / "plan").mkdir()
        check_plan(folder / "plan")
        (folder / "index").mkdir()
        check_index(folder / "index")
        (folder / "convert").mkdir()
        check_convert(folder / "convert")
        (folder / "builder").mkdir()
        check_builder_use(folder / "builder")
    if FAILED:
        raise SystemExit("\n".join(FAILED))
    print("ok")


if __name__ == "__main__":
    main()
