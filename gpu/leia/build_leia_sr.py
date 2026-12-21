#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 agrofubris (the Leia SR module, MIT: see LICENSE beside this file).
"""Builds longshot_leia_sr.dll (the Leia SR output) with MSVC: longshot_leia_sr.cpp and SR-lib's SR.cpp.

    python gpu/leia/build_leia_sr.py [--sr-lib FOLDER] [--out FILE.dll] [--no-sr]

SR-lib (github.com/bo3b/SR-lib, MIT) brings SR.cpp and Leia's SR SDK (SR-SDK-<version>/x64: headers and import libraries
only; the SR DLLs stay the ones of the player's installed SR Platform, never shipped). The folder is looked for in this
order: --sr-lib, the LEIA_SR_LIB_ROOT variable, gpu/leia/SR-lib (not in git). With no SR-lib, or with --no-sr,
the module is built without the SDK: it can then only simulate the weave (HOS_LEIA_SIMULATE=1), which checks the Vulkan ->
Direct3D 12 -> Vulkan route with no SR display.

All the SR DLLs (and OpenCV's) are delay-loaded (/DELAYLOAD): the module loads, and its create() fails cleanly, on a PC
without the SR Platform. It needs the MSVC x64 build tools (Visual Studio or Build Tools, found through vswhere); the game
itself is built with clang and loads this module at run time. Ported from SpaceAnimalsRecomp 3D's recomp/leia/construire.py.
"""
import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "longshot_leia_sr.cpp")
OUT = os.path.join(HERE, "bin", "longshot_leia_sr.dll")
OBJ = os.path.join(HERE, "obj")

# As SR-lib's SRLIB_DELAYLOAD_DLLS (CMakeLists.txt): the whole list, delay-loaded
SR_DLLS = ["simulatedreality.dll", "SimulatedRealityCore.dll", "SimulatedRealityCameras.dll",
           "SimulatedRealityHandTrackers.dll", "SimulatedRealityFaceTrackers.dll", "SimulatedRealityUserModelers.dll",
           "SimulatedRealityDisplays.dll", "SimulatedRealityDirectX.dll", "SimulatedRealityOpenGL.dll",
           "DimencoWeaving.dll", "opencv_world343.dll"]
SR_LIBS = ["simulatedreality", "SimulatedRealityCore", "SimulatedRealityCameras", "SimulatedRealityHandTrackers",
           "SimulatedRealityFaceTrackers", "SimulatedRealityUserModelers", "SimulatedRealityDisplays",
           "SimulatedRealityDirectX", "SimulatedRealityOpenGL", "DimencoWeaving"]


def fail(msg):
    print("build_leia_sr: " + msg, file=sys.stderr)
    sys.exit(1)


def vcvars():
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    vswhere = os.path.join(pf86, "Microsoft Visual Studio", "Installer", "vswhere.exe")
    if not os.path.exists(vswhere):
        return None
    r = subprocess.run([vswhere, "-latest", "-products", "*", "-requires",
                        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                       capture_output=True, text=True)
    path = os.path.join(r.stdout.strip(), "VC", "Auxiliary", "Build", "vcvars64.bat") if r.stdout.strip() else ""
    return path if path and os.path.exists(path) else None


def sr_lib(arg):
    for c in [arg, os.environ.get("LEIA_SR_LIB_ROOT"), os.path.join(HERE, "SR-lib")]:
        if c and os.path.exists(os.path.join(c, "SR.cpp")) and os.path.exists(os.path.join(c, "SR.hpp")):
            return c
    return None


def sdk(root):
    versions = sorted((d for d in os.listdir(root) if re.fullmatch(r"SR-SDK-[0-9.]+", d)),
                      key=lambda d: [int(x) for x in d[7:].split(".") if x.isdigit()])
    if not versions:
        return None
    x64 = os.path.join(root, versions[-1], "x64")
    return x64 if os.path.exists(os.path.join(x64, "lib", "SimulatedRealityCore.lib")) else None


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--sr-lib")
    p.add_argument("--out", default=OUT)
    p.add_argument("--no-sr", action="store_true")
    a = p.parse_args()
    vc = vcvars()
    if not vc:
        fail("vcvars64.bat not found: install the MSVC x64 build tools (Visual Studio or Build Tools)")
    root = None if a.no_sr else sr_lib(a.sr_lib)
    x64 = sdk(root) if root else None
    with_sr = bool(root and x64)
    if with_sr:
        print(f"SR-lib: {root}\nSR SDK: {x64}")
    else:
        print("SR-lib / SR SDK not used: building the simulate-only module (HOS_LEIA_SIMULATE)."
              + ("" if a.no_sr else " Set LEIA_SR_LIB_ROOT or pass --sr-lib for the real weave."))
    os.makedirs(OBJ, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    defs = ["/DUNICODE", "/D_UNICODE", "/DNOMINMAX", "/D_CRT_SECURE_NO_WARNINGS"] + (["/DLEIA_WITH_SR"] if with_sr else [])
    inc = [f'/I"{HERE}"']
    if with_sr:
        inc += [f'/I"{root}"', f'/I"{os.path.join(x64, "include")}"']
        for t in ("asio/include", "GLog/include", "OpenCV/include", "rapidxml", "Leap/include"):
            d = os.path.join(x64, "third_party", *t.split("/"))
            if os.path.exists(d):
                inc.append(f'/I"{d}"')
    cl = " ".join(["cl /nologo /std:c++17 /EHsc /O2 /W3 /MD /DNDEBUG"] + defs + inc)
    objs = [os.path.join(OBJ, "longshot_leia_sr.obj")]
    lines = ["@echo off", f'call "{vc}" >nul 2>&1', f'{cl} /c "{SOURCE}" /Fo"{objs[0]}"', "if errorlevel 1 exit /b %errorlevel%"]
    libs = ["d3d12.lib", "dxgi.lib", "user32.lib"]
    if with_sr:
        objs.append(os.path.join(OBJ, "SR.obj"))
        lines += [f'{cl} /c "{os.path.join(root, "SR.cpp")}" /Fo"{objs[1]}"', "if errorlevel 1 exit /b %errorlevel%"]
        for n in SR_LIBS:
            f = os.path.join(x64, "lib", n + ".lib")
            if os.path.exists(f):
                libs.append(f'"{f}"')
        for f in (os.path.join(x64, "third_party", "OpenCV", "lib", "x64", "opencv_world343.lib"),
                  os.path.join(x64, "third_party", "GLog", "lib", "x64", "glog.lib"),
                  os.path.join(x64, "third_party", "Leap", "lib", "LeapC.lib")):
            if os.path.exists(f):
                libs.append(f'"{f}"')
        libs += ["opengl32.lib", "delayimp.lib"] + [f"/DELAYLOAD:{d}" for d in SR_DLLS] + ["/ignore:4199"]
    lines += [" ".join(["link /NOLOGO /DLL", f'/OUT:"{os.path.abspath(a.out)}"'] + [f'"{o}"' for o in objs] + libs),
              "if errorlevel 1 exit /b %errorlevel%"]
    script = os.path.join(OBJ, "build.cmd")
    with open(script, "w", encoding="mbcs" if os.name == "nt" else "utf-8") as f:
        f.write("\r\n".join(lines) + "\r\n")
    r = subprocess.run(["cmd.exe", "/d", "/c", script])
    if r.returncode or not os.path.exists(a.out):
        fail(f"MSVC build failed (exit {r.returncode})")
    print(f"built: {os.path.abspath(a.out)} ({os.path.getsize(a.out)} bytes, SR SDK {'yes' if with_sr else 'no: simulate only'})")


if __name__ == "__main__":
    main()
