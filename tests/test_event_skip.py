"""Game-free: every cutscene skippable (host/event_skip.c hos_event_skip_byml, the stereo port's, from Hookshot's). The game's
skip setting is a BYML of one entry {IsDisableSkip: true}; the host serves a copy with the value false, the same size.
Built BYMLs (synthetic, no game data) check that:

- true becomes false in place, only those four bytes changing, and the size kept;
- a file already false, one whose bool is under another key (a longer name too: the terminator is compared), a value of
  another type, a root that is not a dictionary, a key table that is not one, another magic, and files cut short at every
  length are each left as they are (0, no byte changed);
- the switch HOS_SKIP_ANY_EVENT has its row (gpu/vk/switches.def) and the OpenFile hook sits beside the damaged files'.

host/event_skip.c is compiled with HOS_EVENT_SKIP_TEST, which leaves out its file and host parts.

python -I -B tests/test_event_skip.py [--cc gcc]
"""
import argparse
import os
import struct
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "{cc}"]

ROOT = Path(__file__).resolve().parents[1]
FAILED = []


def check(ok, what):
    if not ok:
        FAILED.append(what)


def byml(key=b"IsDisableSkip", value=1, vtype=0xD0, root_type=0xC1, keys_type=0xC2, magic=b"YB"):
    """A BYML v7 whose root dictionary holds one entry: key -> value of type vtype"""
    keys_at = 16
    names = key + b"\0"
    keys = bytes([keys_type]) + (1).to_bytes(3, "little") + struct.pack("<II", 12, 12 + len(names)) + names
    keys += bytes(-len(keys) % 4)
    root_at = keys_at + len(keys)
    root = bytes([root_type]) + (1).to_bytes(3, "little") + (0).to_bytes(3, "little") + bytes([vtype]) + struct.pack("<I", value)
    return magic + struct.pack("<HIII", 7, keys_at, 0, root_at) + keys + root


HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
int hos_event_skip_byml(uint8_t *d, size_t n);
int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "rb");
    uint8_t buf[4096];
    size_t n = fread(buf, 1, sizeof buf, f);
    fclose(f);
    if (argc > 3) n = (size_t)atoi(argv[3]);
    const int r = hos_event_skip_byml(buf, n);
    f = fopen(argv[2], "wb");
    fwrite(buf, 1, n, f);
    fclose(f);
    printf("%d\n", r);
    return 0;
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default=os.environ.get("CC", "gcc"))
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="event-skip-") as t:
        t = Path(t)
        (t / "harness.c").write_bytes(HARNESS.encode())
        exe = t / ("skip.exe" if os.name == "nt" else "skip")
        r = subprocess.run([a.cc, "-std=c11", "-O1", "-Wall", "-Werror", "-DHOS_EVENT_SKIP_TEST", "-o", str(exe),
                            str(t / "harness.c"), str(ROOT / "host" / "event_skip.c")], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("could not compile host/event_skip.c:\n" + r.stdout + r.stderr)

        def run(data, n=None):
            (t / "in.bin").write_bytes(data)
            args = [str(exe), str(t / "in.bin"), str(t / "out.bin")] + ([str(n)] if n is not None else [])
            res = int(subprocess.run(args, capture_output=True, text=True, check=True).stdout.strip())
            return res, (t / "out.bin").read_bytes()

        on = byml()
        res, out = run(on)
        check(res == 1 and len(out) == len(on), "true becomes false, the size kept (%d)" % res)
        changed = [i for i in range(len(on)) if on[i] != out[i]]
        check(changed == [len(on) - 4], "only the value's bytes change (%s)" % changed)
        check(out[-4:] == bytes(4), "the value is false")
        res, out = run(out)
        check(res == 0, "a file already false is left as it is")
        for what, data in (("another key", byml(key=b"IsEnableSkip")),
                            ("a longer key", byml(key=b"IsDisableSkipX")),
                            ("an int, not a bool", byml(vtype=0xD1)),
                            ("a root that is an array", byml(root_type=0xC0)),
                            ("a key table that is not one", byml(keys_type=0xC1)),
                            ("another magic", byml(magic=b"BY"))):
            res, out = run(data)
            check(res == 0 and out == data, "left as it is: " + what)
        for n in range(len(on)):
            res, out = run(on, n)
            check(res == 0 and out == on[:n], "a file cut short at %d bytes is left as it is" % n)
    sw = (ROOT / "gpu" / "vk" / "switches.def").read_text(encoding="utf-8")
    check("SW(HOS_SKIP_ANY_EVENT, kill, bool," in sw, "switches.def has HOS_SKIP_ANY_EVENT's row")
    fs = (ROOT / "host" / "nn_fs.c").read_text(encoding="utf-8")
    check(fs.find("hos_stand_in_damaged(g, path") < fs.find("hos_event_skip_stand_in(g, path") and
          "hos_event_skip_stand_in(g, path" in fs, "OpenFile asks for the skip setting's stand-in after the damaged files'")
    if FAILED:
        raise SystemExit("\n".join(FAILED))
    print("ok")


if __name__ == "__main__":
    main()
