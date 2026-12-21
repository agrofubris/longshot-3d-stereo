"""The stereo movies: the game's cutscene movies converted to Full SBS 3D on your PC, from your own copy of the game.

    python -I scripts/stereo_movies.py setup   [--env DIR]
    python -I scripts/stereo_movies.py status  --game DIR
    python -I scripts/stereo_movies.py convert --game DIR [--env DIR] [--only STEM,...] [--budget SECONDS | --until TIME]
                                               [--low-priority] [--replace]

The game plays a movie in 3D when its game folder has movie_sbs/<movie>.webm (host/nn_video.c, host/webm_demux.c), and
flat without one. Nothing made from the game's movies is ever shared: each player converts their own, with this script.

setup makes the converter's own environment in DIR (default: %LOCALAPPDATA%\\LongshotStereoMovies on Windows,
~/.cache/longshot-stereo-movies elsewhere), about 3.5 GB, from the internet: a Python virtual environment with PyTorch and
PyAV, and nunif (nagadomi's iw3, MIT) at the commit scripts/stereo_movies/movies.json names, with
scripts/stereo_movies/nunif.patch applied. The depth model and iw3's other weights (about 1.4 GB) download on the first
conversion. It needs Python 3.10 to 3.13 (the one running this script) and, to convert in hours rather than days, an
NVIDIA graphics card with 8 GB of memory or more.

convert reads the game's movies from your copy of the game, where the build found it, through the game folder's romfs
index (data/longshot_romfs.idx; an older game folder's romfs/Event/Movie also works). It checks each movie against the
SHA-256 in movies.json (another version of the game is not converted), converts it with iw3 and the settings in movies.json, checks the result (the same frame count,
every timestamp within 2 ms of the source's, 3840x1080, the source's colour tags) and only then puts it in
<game>/movie_sbs/. <game>/movie_sbs/stereo_movies.json records what was made, with which settings; a later run skips
those, so a conversion can be stopped and started again. The whole set takes about 7.5 hours on an RTX 3080, which is
busy all that time; --budget or --until stops starting movies that would not finish in time, and stops a conversion
still running at the end (it is made again next time). --low-priority runs iw3 below normal priority.
A movie already in movie_sbs/ that this script did not record is left alone unless --replace is given.

To go back to flat movies, delete <game>/movie_sbs.
Standard library only (the conversion itself runs in the environment setup made).
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent / "stereo_movies"
WINDOWS = os.name == "nt"
SETTINGS = HERE / "movies.json"
MANIFEST = "stereo_movies.json"
FIRST_RUN_SECONDS = 90.0    # (the depth model's loading, once a run; the downloads of a first run take longer)
EACH_MOVIE_SECONDS = 15.0


def say(*parts):
    print(*parts, flush=True)


def load_settings(path=SETTINGS):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def default_env():
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LongshotStereoMovies"
    return Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "longshot-stereo-movies"


def env_python(env):
    return env / "venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---- the patch: a small unified-diff applier (no git needed) ----

def parse_patch(text):
    """{path: [(old_start, [(' '|'-'|'+', line), ...]), ...]} from a git-style unified diff"""
    files, path, hunk = {}, None, None
    for line in text.splitlines():
        if line.startswith("+++ "):
            path = line[4:].split("\t")[0]
            path = path[2:] if path.startswith("b/") else path
            files[path] = []
            hunk = None
        elif line.startswith("@@ ") and path:
            old = line.split(" ")[1]
            hunk = (int(old[1:].split(",")[0]), [])
            files[path].append(hunk)
        elif hunk is not None and line[:1] in (" ", "-", "+") and not line.startswith(("--- ", "+++ ")):
            hunk[1].append((line[0], line[1:]))
        elif hunk is not None and line == "":
            hunk[1].append((" ", ""))
        elif line.startswith("diff "):
            hunk = None
    return files


def apply_patch(root, text):
    """Applies a unified diff to the files under root; every hunk's context must match exactly (near its line)"""
    for rel, hunks in parse_patch(text).items():
        target = Path(root) / rel
        raw = target.read_bytes().decode("utf-8")
        crlf = "\r\n" in raw
        lines = raw.replace("\r\n", "\n").split("\n")
        shift = 0
        for start, body in hunks:
            old = [l for k, l in body if k != "+"]
            new = [l for k, l in body if k != "-"]
            want = start - 1 + shift
            at = next((p for d in range(0, 200) for p in (want - d, want + d)
                       if 0 <= p <= len(lines) - len(old) and lines[p:p + len(old)] == old), None)
            if at is None:
                raise SystemExit("the patch does not fit %s near line %d: is this nunif's pinned commit?" % (rel, start))
            lines[at:at + len(old)] = new
            shift += len(new) - len(old) + (at - want)
        out = "\n".join(lines)
        target.write_bytes((out.replace("\n", "\r\n") if crlf else out).encode("utf-8"))


# ---- setup ----

def run(cmd, **kw):
    say("  $ " + " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def step(a, text, fraction=None):
    """With --progress (the builder reads it: longshot-builder's stereo_movies.rs), the step and how far the whole run
    is (0 to 1; none: not known) as lines of their own"""
    if getattr(a, "progress", False):
        say("@@step " + text)
        if fraction is not None:
            say("@@progress %.4f" % max(0.0, min(1.0, fraction)))


def environment_spec(s):
    """What the environment is made of (the packages and nunif's commit and patch): a ready environment with the same
    spec is not installed again"""
    patch = (HERE / s["nunif"]["patch"]).read_bytes()
    text = json.dumps([s["environment"], s["nunif"]["commit_full"], hashlib.sha256(patch).hexdigest()], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def ready(env, s):
    """Whether setup made env for these settings already (its ready.json, with their spec, and its Python there)"""
    try:
        info = json.loads((Path(env) / "ready.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return info.get("spec") == environment_spec(s) and env_python(Path(env)).exists()


def setup(a):
    s = load_settings()
    env = Path(a.env)
    if ready(env, s) and not getattr(a, "again", False):
        say("The converter's environment is ready in %s (setup --again installs it again)" % env)
        return 0
    if not (3, 10) <= sys.version_info[:2] <= (3, 13):
        raise SystemExit("the converter needs Python 3.10 to 3.13 for PyTorch; this is %d.%d" % sys.version_info[:2])
    env.mkdir(parents=True, exist_ok=True)
    py = env_python(env)
    if not py.exists():
        step(a, "Making the converter's Python environment")
        say("Making the Python environment in %s" % (env / "venv"))
        run([sys.executable, "-m", "venv", env / "venv"])
    e = s["environment"]
    step(a, "Downloading PyTorch and the converter's packages (about 3.5 GB)")
    say("Installing PyTorch (about 3 GB) and the converter's packages")
    run([py, "-m", "pip", "install", "--upgrade", "pip"])
    run([py, "-m", "pip", "install", "--extra-index-url", e["torch_index"]] + e["torch"])
    run([py, "-m", "pip", "install"] + e["packages"])
    step(a, "Downloading iw3 (nunif) and applying the converter's patch")
    nunif = env / ("nunif-" + s["nunif"]["commit"])
    patch = (HERE / s["nunif"]["patch"]).read_text(encoding="utf-8")
    mark = nunif / ".stereo_movies_patch"
    want_mark = hashlib.sha256(patch.encode()).hexdigest()
    if not (mark.exists() and mark.read_text().strip() == want_mark):
        if nunif.exists():
            shutil.rmtree(nunif)
        url = "%s/archive/%s.zip" % (s["nunif"]["repository"], s["nunif"]["commit_full"])
        zpath = env / "nunif.zip"
        say("Downloading nunif %s from %s" % (s["nunif"]["commit"], url))
        urllib.request.urlretrieve(url, zpath)
        with zipfile.ZipFile(zpath) as z:
            top = z.namelist()[0].split("/")[0]
            z.extractall(env)
        (env / top).rename(nunif)
        zpath.unlink()
        apply_patch(nunif, patch)
        mark.write_text(want_mark + "\n")
        say("nunif ready, with the converter's patch")
    check = ("import json, torch, av; print(json.dumps({'torch': torch.__version__, 'cuda': torch.cuda.is_available(), "
             "'gpu': torch.cuda.get_device_name(0) if torch.cuda.is_available() else None, 'av': av.__version__, "
             "'svtav1': 'libsvtav1' in av.codecs_available, 'dav1d': 'libdav1d' in av.codecs_available}))")
    info = json.loads(subprocess.run([str(py), "-c", check], check=True, capture_output=True, text=True).stdout)
    if not (info["svtav1"] and info["dav1d"]):
        raise SystemExit("this PyAV has no %s: the converter cannot encode or read AV1"
                         % " or ".join(n for n in ("libsvtav1", "libdav1d") if not info[n.replace("lib", "")]))
    (env / "ready.json").write_text(json.dumps(dict(info, nunif=s["nunif"]["commit"], spec=environment_spec(s)),
                                               indent=2) + "\n")
    say("Environment ready: PyTorch %s, PyAV %s, GPU: %s" % (info["torch"], info["av"], info["gpu"] or "none found"))
    if not info["cuda"]:
        say("WARNING: PyTorch sees no NVIDIA GPU (CUDA). A conversion on the CPU takes days, not hours.")


# ---- what to convert ----

def read_manifest(out):
    p = Path(out) / MANIFEST
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"movies": {}}


def write_manifest(out, m):
    p = Path(out) / MANIFEST
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def video_seconds(movie):
    """The seconds of video iw3 converts: the whole movie, or from iw3_start for a flat-then-stereo one"""
    seconds = movie["frames"] / 60.0
    flat = movie.get("flat_then_stereo")
    return seconds - flat["iw3_start"] if flat else seconds


# ---- the game's movies ----

INDEX = "longshot_romfs.idx"
INDEX_MAGIC, INDEX_VERSION, INDEX_HEADER, INDEX_ENTRY = b"LSRI", 1, 0x40, 32
MOVIE_PREFIX = "Event/Movie/"


def read_index(path):
    """(the .nup's path, {stem: (offset, size, codec)}) for the movies of a romfs index (builder/crates/game-files/src/
    romfs.rs: "LSRI", version 1; the .nup it names checked by its size and its TOC's SHA-256, which its header holds at
    +0x18, as the game checks it)"""
    b = Path(path).read_bytes()
    if len(b) < INDEX_HEADER or b[:4] != INDEX_MAGIC:
        raise SystemExit("%s is not a romfs index: build the game again" % path)
    version, count = int.from_bytes(b[4:8], "little"), int.from_bytes(b[8:12], "little")
    if version != INDEX_VERSION:
        raise SystemExit("%s is a romfs index of version %d; this converter reads version %d" % (path, version, INDEX_VERSION))
    nup_size, toc = int.from_bytes(b[0x10:0x18], "little"), b[0x18:0x38]
    path_len, names_len = int.from_bytes(b[0x38:0x3c], "little"), int.from_bytes(b[0x3c:0x40], "little")
    entries = INDEX_HEADER + (path_len + 7) // 8 * 8
    names = entries + count * INDEX_ENTRY
    if names + names_len > len(b):
        raise SystemExit("%s is cut short: build the game again" % path)
    nup = Path(b[INDEX_HEADER:INDEX_HEADER + path_len].decode("utf-8"))
    movies = {}
    for i in range(count):
        e = entries + i * INDEX_ENTRY
        name_at, name_len = int.from_bytes(b[e + 24:e + 28], "little"), int.from_bytes(b[e + 28:e + 30], "little")
        name = b[names + name_at:names + name_at + name_len].decode("utf-8")
        if name.startswith(MOVIE_PREFIX) and name.endswith(".webm") and "/" not in name[len(MOVIE_PREFIX):]:
            movies[name[len(MOVIE_PREFIX):-5]] = (int.from_bytes(b[e:e + 8], "little"),
                                                  int.from_bytes(b[e + 8:e + 16], "little"), b[e + 30])
    if not nup.is_file():
        raise SystemExit("the game reads its files from %s, which is not there: put your copy of the game back where the "
                         "build found it, or build the game again from where it is now" % nup)
    with open(nup, "rb") as f:
        head = f.read(0x38)
    if nup.stat().st_size != nup_size or head[0x18:0x38] != toc:
        raise SystemExit("%s is not the copy of the game this game folder was built from: build the game again" % nup)
    return nup, movies


class Sources:
    """The game's movies by stem: the files of an unpacked romfs (<game>/romfs/Event/Movie, a game folder an older
    builder made), or read in place from the player's .nup through the romfs index the build writes
    (<game>/longshot_romfs.idx, or <game>/data/longshot_romfs.idx in an organized folder)"""

    def __init__(self, game):
        game = Path(game)
        self.folder, self.nup, self.movies = game / "romfs" / "Event" / "Movie", None, {}
        if self.folder.is_dir():
            return
        self.folder = None
        index = next((p for p in (game / INDEX, game / "data" / INDEX) if p.is_file()), None)
        if index is None:
            raise SystemExit("no game in %s: give the game folder (the one with longshot-game.exe and data/%s)"
                             % (game, INDEX))
        self.nup, self.movies = read_index(index)

    def size(self, stem):
        """The movie's size, or None when the game has no such movie"""
        if self.folder:
            p = self.folder / (stem + ".webm")
            return p.stat().st_size if p.is_file() else None
        e = self.movies.get(stem)
        return e[1] if e else None

    def _blocks(self, stem):
        offset, size, codec = self.movies[stem]
        if codec != 0:
            raise SystemExit("%s is stored compressed in %s, which this converter does not read" % (stem, self.nup))
        with open(self.nup, "rb") as f:
            f.seek(offset)
            while size:
                block = f.read(min(size, 1 << 20))
                if not block:
                    raise SystemExit("%s ends inside %s: build the game again" % (self.nup, stem))
                size -= len(block)
                yield block

    def sha256(self, stem):
        if self.folder:
            return sha256(self.folder / (stem + ".webm"))
        h = hashlib.sha256()
        for block in self._blocks(stem):
            h.update(block)
        return h.hexdigest()

    def path(self, stem, work):
        """A file iw3 can read: the romfs's own, or the movie copied out of the .nup into work (removed by release)"""
        if self.folder:
            return self.folder / (stem + ".webm")
        p = Path(work) / (stem + ".source.webm")
        with open(p, "wb") as f:
            for block in self._blocks(stem):
                f.write(block)
        return p

    def release(self, path):
        if not self.folder and Path(path).exists():
            Path(path).unlink()


def source_state(sources, movie):
    """'ok', 'missing', or 'other version' (its size or SHA-256 is not movies.json's)"""
    size = sources.size(movie["stem"])
    if size is None:
        return "missing"
    if size != movie["bytes"] or sources.sha256(movie["stem"]) != movie["sha256"]:
        return "other version"
    return "ok"


def plan(settings, game, manifest, only=None, replace=False, sources=None):
    """[(movie, state)] for every known movie (or those in `only`): 'done', 'convert', 'missing' (no source), 'other
    version' (not the source movies.json knows), 'unrecorded' (a movie_sbs file this script did not record: converted
    again only with replace)"""
    game = Path(game)
    sources = sources or Sources(game)
    out = game / "movie_sbs"
    rows = []
    for m in settings["movies"]:
        if only and m["stem"] not in only:
            continue
        dest = out / (m["stem"] + ".webm")
        rec = manifest["movies"].get(m["stem"])
        state = source_state(sources, m)
        if state == "ok":
            if (rec and dest.is_file() and rec.get("sha256") == m["sha256"] and
                    rec.get("settings_version") == settings["settings_version"] and rec.get("bytes") == dest.stat().st_size):
                state = "done"
            elif dest.is_file() and not rec and not replace:
                state = "unrecorded"
            else:
                state = "convert"
        rows.append((m, state))
    return rows


def hours(seconds):
    """A time said the way the builder's window says it: 1 h 05 min, 12 min"""
    m = int(seconds // 60)
    return "%d h %02d min" % (m // 60, m % 60) if m >= 60 else "%d min" % max(m, 1)


def index_stamp(game):
    """The SHA-256 of the game folder's romfs index (which copy of the game it reads), or 'romfs' for an unpacked one:
    longshot-builder's stereo_movies.rs reads the same"""
    game = Path(game)
    index = next((p for p in (game / INDEX, game / "data" / INDEX) if p.is_file()), None)
    return sha256(index) if index else "romfs"


def estimate(settings, movies):
    rate = settings["seconds_per_video_second_rtx3080"]
    return [rate * video_seconds(m) + EACH_MOVIE_SECONDS + (FIRST_RUN_SECONDS if i == 0 else 0)
            for i, m in enumerate(movies)]


def status(a):
    s = load_settings(a.settings or SETTINGS)
    game = Path(a.game)
    rows = plan(s, game, read_manifest(game / "movie_sbs"))
    for m, state in rows:
        say("%-22s %s" % (m["stem"], state))
    todo = [m for m, st in rows if st == "convert"]
    say("%d of %d converted; %d to convert, about %.1f h on an RTX 3080"
        % (sum(st == "done" for _, st in rows), len(rows), len(todo), sum(estimate(s, todo)) / 3600))


# ---- convert ----

def gpu_info():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    r = subprocess.run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        return None
    name, mem, driver = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
    return {"name": name, "memory_mb": int(float(mem)), "driver": driver}


def stop_asked(stop):
    """The file --stop-file names is there: the builder's Cancel (stop the run, keep what is done)"""
    return bool(stop) and Path(stop).exists()


def run_until(cmd, log, deadline, cwd=None, env=None, low=False, stop=None, tick=None):
    """Runs cmd with its output in log; stopped at the deadline (returns 'budget') or when the stop file appears
    (returns 'stopped'); tick() called every second while it runs"""
    with open(log, "a", encoding="utf-8", errors="replace") as f:
        f.write("\n$ %s\n" % " ".join(str(c) for c in cmd))
        f.flush()
        kw = {}
        if WINDOWS:
            kw["creationflags"] = 0x00004000 if low else 0   # (BELOW_NORMAL_PRIORITY_CLASS)
        else:
            kw["start_new_session"] = True
            if low:
                kw["preexec_fn"] = lambda: os.nice(10)
        p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env, stdout=f, stderr=subprocess.STDOUT, **kw)
        while True:
            try:
                return p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
            why = ("budget" if deadline is not None and time.time() >= deadline else
                   "stopped" if stop_asked(stop) else None)
            if why:
                if WINDOWS:
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
                else:
                    os.killpg(p.pid, 9)
                p.wait()
                return why
            if tick:
                tick()


def check_output(settings, report):
    """The reasons a converted movie is not accepted (an empty list: accepted)"""
    o, sm, cm = settings["output"], report["source"], report["converted"]
    bad = []
    if report["source_frames"] != report["converted_frames"]:
        bad.append("%d frames, not the source's %d" % (report["converted_frames"], report["source_frames"]))
    if report["converted_unique"] != report["converted_frames"] or not report["converted_increasing"]:
        bad.append("repeated or out-of-order timestamps")
    if report["max_error_ms"] > o["max_timestamp_error_ms"]:
        bad.append("timestamps off the source's by up to %.1f ms" % report["max_error_ms"])
    if (cm["width"], cm["height"], cm["format"]) != (o["width"], o["height"], o["pix_fmt"]):
        bad.append("%sx%s %s, not %dx%d %s" % (cm["width"], cm["height"], cm["format"], o["width"], o["height"], o["pix_fmt"]))
    if "av1" not in str(cm["codec"]):
        bad.append("not AV1 (%s)" % cm["codec"])
    for k in ("time_base", "color_range", "colorspace", "color_primaries", "color_trc"):
        if sm[k] != cm[k]:
            bad.append("%s %s, the source's is %s" % (k, cm[k], sm[k]))
    return bad


def convert(a):
    s = load_settings(a.settings or SETTINGS)
    game, env = Path(a.game), Path(a.env)
    sources, out = Sources(game), game / "movie_sbs"
    py =Path(a.python) if a.python else env_python(env)
    nunif = Path(a.nunif) if a.nunif else env / ("nunif-" + s["nunif"]["commit"])
    if not py.exists() or not (nunif / "iw3").is_dir():
        raise SystemExit("the converter's environment is not set up: run  python -I scripts/stereo_movies.py setup")
    only = set(a.only.split(",")) if a.only else None
    if only and only - {m["stem"] for m in s["movies"]}:
        raise SystemExit("not a movie this converter knows: %s" % ", ".join(sorted(only - {m["stem"] for m in s["movies"]})))
    deadline = None
    if a.until:
        deadline = datetime.datetime.fromisoformat(a.until).timestamp()
    elif a.budget:
        deadline = time.time() + a.budget

    say("Checking your movies (SHA-256)...")
    manifest = read_manifest(out)
    rows = plan(s, game, manifest, only, a.replace, sources)
    for m, state in rows:
        if state in ("missing", "other version", "unrecorded"):
            say("  %s: %s%s" % (m["stem"], state, ", left alone (--replace converts it again)" if state == "unrecorded" else
                                ", not converted" if state == "other version" else ""))
    todo = [m for m, state in rows if state == "convert"]
    done = sum(state == "done" for _, state in rows)
    if not only:
        # (what this game folder's copy can't give, kept for the builder: a start that finds every movie done or
        # listed here starts the game at once, without Python. Its index's hash says which copy that was)
        manifest["settings_version"] = s["settings_version"]
        manifest["index"] = index_stamp(game)
        manifest["not_converted"] = {m["stem"]: st for m, st in rows if st in ("missing", "other version", "unrecorded")}
        out.mkdir(exist_ok=True)
        write_manifest(out, manifest)
    if not todo:
        say("Nothing to convert: %d movies are done." % done)
        step(a, "The 3D movies are done", 1.0)
        return 0
    times = estimate(s, todo)
    gpu = gpu_info()
    say("%d to convert (%d done): about %.1f h on an RTX 3080. GPU here: %s" % (
        len(todo), done, sum(times) / 3600,
        "%s, %d MB, driver %s" % (gpu["name"], gpu["memory_mb"], gpu["driver"]) if gpu else "no NVIDIA GPU found"))
    if not gpu:
        say("WARNING: without an NVIDIA GPU, iw3 runs on the CPU: days, not hours.")
    elif gpu["memory_mb"] < 7800:
        say("WARNING: %d MB of video memory; the conversion uses about 7.7 GB on an RTX 3080 and may fail here." % gpu["memory_mb"])
    need = int(sum(m["bytes"] for m in todo) * 2.2) + 3 * max(m["bytes"] for m in todo) * 2
    free = shutil.disk_usage(game).free
    if free < need:
        raise SystemExit("about %.1f GB free on the game's drive; this needs about %.1f GB" % (free / 1e9, need / 1e9))

    out.mkdir(exist_ok=True)
    work, logs = env / "work", env / "logs"
    work.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    # (Hugging Face's cache: the player's own when they have one set, else the converter's. With --python, an existing
    # environment's PYTHONPATH is kept after nunif)
    path = str(nunif) + (os.pathsep + os.environ["PYTHONPATH"] if a.python and os.environ.get("PYTHONPATH") else "")
    run_env = dict(os.environ, HF_HOME=os.environ.get("HF_HOME") or str(env / "huggingface"), PYTHONPATH=path,
                   PYTHONUTF8="1")
    failed = 0
    total, before = max(sum(times), 1.0), 0.0
    for i, (m, t) in enumerate(zip(todo, times)):
        stem = m["stem"]
        if deadline is not None and time.time() + t > deadline:
            say("%s: not started, about %d min and %d min left" % (stem, t / 60, (deadline - time.time()) / 60))
            continue
        if stop_asked(a.stop_file):
            say("Stopped before %s: the next run goes on from there" % stem)
            break
        left = sum(times[i:])
        step(a, "Converting the movies to 3D: %d of %d, about %s left" % (i + 1, len(todo), hours(left)), before / total)
        began = time.time()
        tick = (lambda b=before, t=t, began=began: say("@@progress %.4f" % (
            (b + min(time.time() - began, 0.98 * t)) / total))) if getattr(a, "progress", False) else None
        dest, conv = out / (stem + ".webm"), work / (stem + ".webm")
        log = logs / ("%s.%s.log" % (stem, time.strftime("%Y%m%d-%H%M%S")))
        for p in (conv, work / (stem + ".stereo_part.webm"), work / (stem + ".source.webm")):
            if p.exists():
                p.unlink()
        say("%s: converting (about %d min; log %s)" % (stem, t / 60, log))
        t0 = time.time()
        src = sources.path(stem, work)
        try:
            rc = convert_one(s, m, src, conv, work, py, nunif, run_env, log, deadline, a.low_priority,
                             a.stop_file, tick)
            if rc == 0 and conv.exists():
                r = subprocess.run([str(py), str(HERE / "validate.py"), str(src), str(conv)], capture_output=True,
                                   text=True, env=run_env)
        finally:
            sources.release(src)
        before += t
        if rc == "budget":
            say("%s: stopped at the end of the time given; it is converted again next time" % stem)
            break
        if rc == "stopped":
            say("%s: stopped; it is converted again next time" % stem)
            break
        if rc != 0 or not conv.exists():
            say("%s: FAILED (exit %s): see %s" % (stem, rc, log))
            failed += 1
            break
        with open(log, "a", encoding="utf-8") as f:
            f.write("\nvalidate: %s%s\n" % (r.stdout, r.stderr))
        bad = check_output(s, json.loads(r.stdout)) if r.returncode == 0 else ["the check could not read it: " + r.stderr[-300:]]
        if bad:
            say("%s: FAILED the check: %s (see %s)" % (stem, "; ".join(bad), log))
            failed += 1
            break
        tmp = out / (stem + ".webm.part")
        shutil.copyfile(conv, tmp)
        os.replace(tmp, dest)
        conv.unlink()
        manifest["movies"][stem] = {"sha256": m["sha256"], "settings_version": s["settings_version"],
                                    "bytes": dest.stat().st_size, "frames": m["frames"],
                                    "seconds": round(time.time() - t0), "made": time.strftime("%Y-%m-%d %H:%M:%S"),
                                    "gpu": gpu["name"] if gpu else None}
        write_manifest(out, manifest)
        say("%s: done in %d min (%d frames checked)" % (stem, (time.time() - t0) / 60, m["frames"]))
    rows = plan(s, game, read_manifest(out), only, False, sources)
    left = sum(state == "convert" for _, state in rows)
    say("%d of %d movies converted%s." % (sum(state == "done" for _, state in rows), len(rows),
                                         "; run convert again for the other %d" % left if left else ""))
    if not left and not failed:
        step(a, "The 3D movies are done", 1.0)
    return 1 if failed else 0


def convert_one(s, m, src, conv, work, py, nunif, run_env, log, deadline, low, stop=None, tick=None):
    """iw3 on one movie, into conv: 0, an exit code, 'budget' or 'stopped'"""
    stem = m["stem"]
    flat = m.get("flat_then_stereo")
    iw3 = [py, "-m", "iw3", "-i", src] + s["iw3"]
    if not flat:
        return run_until(iw3 + ["--crf", str(s["crf"]), "-o", conv, "--yes"], log, deadline, cwd=nunif, env=run_env,
                         low=low, stop=stop, tick=tick)
    part = work / (stem + ".stereo_part.webm")
    rc = run_until(iw3 + ["--crf", str(flat["iw3_crf"]), "--start-time", str(flat["iw3_start"]), "-o", part, "--yes"],
                   log, deadline, cwd=nunif, env=run_env, low=low, stop=stop, tick=tick)
    if rc == 0:
        rc = run_until([py, HERE / "join.py", src, part, conv, flat["fade_start"], flat["fade_end"], s["crf"]],
                       log, deadline, env=run_env, low=low, stop=stop, tick=tick)
    if part.exists():
        part.unlink()
    return rc


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    ps = sub.add_parser("setup")
    ps.add_argument("--env", default=str(default_env()))
    ps.add_argument("--again", action="store_true", help="install the environment again, even when it is ready")
    ps.add_argument("--progress", action="store_true", help=argparse.SUPPRESS)   # (the builder: @@step lines)
    pt = sub.add_parser("status")
    pt.add_argument("--game", required=True)
    pt.add_argument("--settings", help=argparse.SUPPRESS)
    pc = sub.add_parser("convert")
    pc.add_argument("--game", required=True, help="the game folder (with longshot-game.exe and data/longshot_romfs.idx)")
    pc.add_argument("--env", default=str(default_env()))
    pc.add_argument("--only", help="these movies only (comma separated stems, e.g. Dm_Title_0005)")
    pc.add_argument("--budget", type=float, help="seconds: start no movie that would not finish in them")
    pc.add_argument("--until", help="a local time (2026-12-05T03:00): as --budget, up to then")
    pc.add_argument("--low-priority", action="store_true", help="run iw3 below normal priority")
    pc.add_argument("--replace", action="store_true", help="also convert movies already in movie_sbs that this script did not record")
    pc.add_argument("--progress", action="store_true", help=argparse.SUPPRESS)   # (the builder: @@step, @@progress)
    pc.add_argument("--stop-file", help=argparse.SUPPRESS)   # (the builder's Cancel: stop when this file appears)
    pc.add_argument("--python", help=argparse.SUPPRESS)   # (developers: an existing environment's Python ...)
    pc.add_argument("--nunif", help=argparse.SUPPRESS)    # (... and its patched nunif, instead of setup's)
    pc.add_argument("--settings", help=argparse.SUPPRESS)  # (tests: another movies.json)
    a = p.parse_args()
    if a.cmd == "setup":
        return setup(a)
    if a.cmd == "status":
        return status(a)
    return convert(a)


if __name__ == "__main__":
    sys.exit(main() or 0)
