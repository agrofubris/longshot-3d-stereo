"""The stereo port's own checks: tests/test_stereo_*.py, test_eye_cam_memo.py, test_event_skip.py and test_webm_demux.py,
each in its own process, all of them run even when one fails; the failures printed whole at the end. Exits 1 when any
failed (or a tool one needs is missing: never skipped), 2 when a name picks none.

    python -I -B tests/run_stereo.py [--jobs N] [--timeout SECONDS] [--list] [name ...]

Longshot 4.2 replaced 4.1's tests/run_all.py with tests/test.py (CMake, unittest, cargo); these checks are still 4.1's
scripts, and this is the part of run_all.py they need. A check says what it needs with a top-level literal the runner
reads with ast (it never imports the check):

    RUN_ALL_ARGS = ["--cxx", "{cxx}"]                     # its arguments; {name} a tool below
    RUN_ALL_ARGS = {"linux": [...], "windows": [...]}     # or per OS

{cxx} and {cc}: $CXX and $CC, else clang++ and clang on PATH (llvm-mingw's here: games/longshot4-tools/lsenv.sh's
toolchain); {glslang} glslang or glslangValidator; {spirv_val} spirv-val (the Vulkan SDK's). Standard library only.
"""
import argparse
import ast
import concurrent.futures
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OS = "windows" if os.name == "nt" else "linux"
EXTRA = ("test_eye_cam_memo.py", "test_event_skip.py", "test_webm_demux.py")


def checks():
    tests = os.path.join(ROOT, "tests")
    names = sorted(n for n in os.listdir(tests) if n.startswith("test_stereo_") and n.endswith(".py"))
    return [os.path.join(tests, n) for n in names + [e for e in EXTRA if os.path.exists(os.path.join(tests, e))]]


def tool(name):
    env = {"cxx": "CXX", "cc": "CC"}.get(name)
    if env and os.environ.get(env):
        return os.environ[env]
    for exe in {"cxx": ["clang++"], "cc": ["clang"], "glslang": ["glslang", "glslangValidator"],
                "spirv_val": ["spirv-val"]}.get(name, []):
        found = shutil.which(exe)
        if found:
            return found
    return None


def arguments(path):
    """(its arguments, or None and why it cannot run here)"""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    args = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "RUN_ALL_ARGS" for t in node.targets):
            args = ast.literal_eval(node.value)
            if isinstance(args, dict):
                args = args.get(OS, [])
    out = []
    for a in args:
        if a.startswith("{") and a.endswith("}"):
            found = tool(a[1:-1])
            if not found:
                return None, "needs %s, which is not here" % a
            out.append(found)
        else:
            out.append(a)
    return out, ""


def run(path, timeout):
    name = os.path.basename(path)
    args, why = arguments(path)
    if args is None:
        return name, False, 0.0, why
    t0 = time.monotonic()
    try:
        r = subprocess.run([sys.executable, "-I", "-B", path] + args, cwd=ROOT, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace", timeout=timeout)
        ok, out = r.returncode == 0, (r.stdout + r.stderr).strip()
        if not ok:
            out += "\n(exit %d)" % r.returncode
    except subprocess.TimeoutExpired as e:
        ok, out = False, "timed out after %d s\n%s" % (timeout, (e.stdout or b"").decode("utf-8", "replace")[-4000:])
    return name, ok, time.monotonic() - t0, out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("names", nargs="*")
    a = ap.parse_args()
    picked = [c for c in checks() if not a.names or any(n in os.path.basename(c) for n in a.names)]
    if not picked:
        print("run_stereo: no check matches %s" % " ".join(a.names))
        return 2
    if a.list:
        print("\n".join(os.path.relpath(c, ROOT) for c in picked))
        return 0
    results = []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for name, ok, secs, out in pool.map(lambda c: run(c, a.timeout), picked):
            print("%-4s %6.1f s  %s" % ("ok" if ok else "FAIL", secs, name), flush=True)
            results.append((name, ok, secs, out))
    failed = [r for r in results if not r[1]]
    for name, _, _, out in failed:
        print("\n==== %s ====\n%s" % (name, out[-6000:]))
    print("\nrun_stereo: %d of %d checks passed" % (len(results) - len(failed), len(results)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
