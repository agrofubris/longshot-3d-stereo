<h1 align="center">
  <br>
  <a>
  <img src="assets/longshot.png" alt="Longshot" width="200">
</a>

  <br>
  <b>Longshot</b>
  <br>
</h1>

<h4 align="center">A supported console game running natively on Windows & Linux, without emulation.
</h4>

<p align="center">
  <a href="https://longshot.magicbean.dev/"><b>Website</b></a> |
  <a href="https://longshot.magicbean.dev/install/"><b>Download</b></a> |
  <a href="https://discord.gg/magicbean"><b>Discord</b></a> |
  <a href="#features">Features</a> |
  <a href="#install-and-play">Install and play</a> |
  <a href="#help">Help</a> |
  <a href="#contributing">Contributing</a> |
  <a href="#license">License + Credits</a>
</p>

<p align="center">This website is our Git hosting, similar to GitHub.</p>

Longshot is a static recompilation tool. It translates a supported console game's code to LLVM IR and compiles it into
a native Windows or Linux program, with the graphics rebuilt on Vulkan and the console's system software reimplemented.
All of this happens **on your PC, from your own copy of the game**.

Longshot is a continuation of [Hookshot](https://github.com/NotRexed/Hookshot). The top maintainers have moved to this
project.

**[Join us on Discord](https://discord.gg/magicbean)!**

> [!IMPORTANT]
> This repository **does not contain the game, keys or an executable**, and it does not explain how to get them. You
> need your own copy. Everything the build creates (`longshot-game.exe`, the generated code, the shader caches and your
> saves) comes from your game and stays on your PC. Never share those files.

## Stereo 3D (this fork)

> [!NOTE]
> This is an **unofficial fork** of Longshot 4.3.1 that adds stereo 3D output (see [README.md](README.md)). The Longshot team doesn't make or
> support it: report stereo problems here, not to Longshot. The launcher and download links below install official
> Longshot, without stereo. To play this fork, build it from this repository
> ([developer setup](docs/dev/setup.md)).

The game draws a picture for each eye and packs both into the window, for a 3D monitor, a 3D TV or XR glasses.
Turn it on in the in-game menu: **Graphics → Stereo 3D**, then restart the game.

| Stereo 3D | For |
|---|---|
| Side by side | 3D TVs and monitors that take a half-width picture for each eye |
| Side by side (full) | XR glasses and displays that take a double-width picture, each eye at full width |
| Cross-view | Free viewing, the eyes crossed |
| Interlaced | Passive (polarised) row-interlaced 3D monitors |
| Interlaced (reversed) | The same, for monitors whose rows run the other way round |
| Top and bottom | 3D TVs that take each eye in half the height |
| Leia SR (eye tracking) | Glasses-free, eye-tracked Leia SR displays (Acer SpatialLabs, Samsung Odyssey 3D, Lenovo ThinkPad 3D and others) |
| HDMI frame packing | 3D projectors and TVs, as a 3D Blu-ray: both eyes at full size, one above the other. Set the display to 1920x2205 at 24 Hz or 1280x1470 at 60 Hz with a custom resolution first; some switch to 3D by themselves, others from their 3D menu |
| VR Headset | A 3D screen in an OpenXR headset (a Quest over Link or SteamVR, an Index and others); its size and distance are two more rows |

The rows beside it:
- **Eye separation:** how deep the picture is.
- **Convergence:** the distance that sits at the screen. **Auto** follows Link, slowly and only when he moves away from
  the screen's depth; in a cutscene it follows what is at the screen's centre.
- **Auto convergence trim** (with Convergence at Auto): Auto's distance, nearer or farther, 50 to 200 %.
- **Wide cutscene shots** (with Convergence at Auto): how strong the 3D is in a cutscene's wide shots, 0 to 100 %. Lower is
  gentler, so a far view does not look like a small model. Closer shots and play do not change.
- **HUD depth:** where the hearts, buttons, minimap and text sit, from 5 % of the width in front of the screen to 5 %
  behind.

Speech bubbles sit at the depth of whoever speaks. A title card and the dialogue box keep one depth while they show.

**Hotkeys** change these while you play, and show the new value at the top of the screen for a moment. Holding a key
repeats it. Each is a row of the Stereo 3D page, where it can be rebound or cleared:

| Key | Does |
|---|---|
| F5 / F6 | Convergence nearer / farther. At Auto: the Auto convergence trim, 5 % a step |
| F3 / F4 | Eye separation less / more, 0.5 % a step |
| F9 / F10 | HUD nearer / farther, 0.5 % a step |

**The cutscene movies** play flat until you convert them to 3D once, on your PC, from your own copy of the game. On
Windows the first run's setup offers it as an optional module, **3D cutscene movies**: the builder then downloads the
converter and its models and converts the movies before the game's first start (about 7.5 hours on an RTX 3080; an
NVIDIA card with 8 GB or more is needed; Cancel starts the game and the next start goes on). By hand, or on Linux:
see [Stereo 3D movies](docs/stereo-movies.md). The converted movies come from your game. Never share them.

**Leia SR displays** need Leia's SR Platform installed (from the display's maker), the game in borderless full screen
on the SR display, and HDR off. The game weaves the picture with `longshot_leia_sr.dll`, which the build puts beside it;
without the SR Platform or an SR display, that mode shows both eyes side by side instead. The window shows the weave of
the frame before (one frame later than the other modes); the eye tracking itself is not delayed.

**Known limits:**
- The game draws the 3D scene twice, so the frame rate is lower than with stereo off.
- DLSS, FSR, XeSS and frame generation are off while stereo is on. The game's own upscaler draws both eyes (NVIDIA cards; on
  others the picture is stretched, as with the Upscaler at Off).
- The mods' screen effects and ReShade run on the left eye's picture only, so the eyes differ with them on. Leave them off
  in 3D. The Sharpness row reaches both eyes.
- On Linux the movies play flat, and Leia SR is Windows only.

## Install and play

### [🪟 &nbsp;Download for Windows](https://longshot.magicbean.dev/download/launcher/windows)

### [🐧 &nbsp;Download for Linux (AppImage)](https://longshot.magicbean.dev/download/launcher/linux)

Without installing: choose **Run portable** on the first start · Not sure? [longshot.magicbean.dev/install](https://longshot.magicbean.dev/install/) picks for your computer.

Longshot doesn't come ready to play: the **Longshot Launcher** builds it on your PC, from your own copy of the game, and
keeps it up to date. Download the launcher, not the builder: the files on
[Longshot's releases](https://git.magicbean.dev/MagicBeanDev/Longshot/releases) are what the launcher installs for you.

**You need** your own copy of the game (program `0400486024DEC000`, update v131072, build `e0f3ccfa`), 64-bit Windows
10/11 or Linux, a Vulkan 1.3 graphics card with 6 GB of video memory (mesh shaders and 8 GB recommended), 12 GB of RAM (16 GB
recommended)
and 10 GB free for the build ([requirements](docs/user/requirements.md)). The game reads its files from your copy of the game where it is, so keep it there.
The [system requirements](docs/user/requirements.md) have the details.

The player guide, also at [longshot.magicbean.dev](https://longshot.magicbean.dev/):

| Page | What it covers |
|---|---|
| [Getting started](docs/user/getting-started.md) | Download the launcher, build, play |
| [System requirements](docs/user/requirements.md) | The game version, the PC, drivers and memory |
| [Playing on the Steam Deck](docs/user/steam-deck-playbook.md) | The build, the settings and the switches that help on the Deck |
| [Settings](docs/user/graphics-and-controls.md) | The in-game menu: every row, and the controls |
| [Advanced setup](docs/user/advanced.md) | Build options, DLSS, FSR 4 and XeSS, `longshot_env.txt`, the command line |
| [Updates and saves](docs/user/updates-and-saves.md) | Updates, profiles, moving saves to and from emulators and Hookshot, where the files go, what Longshot connects to |
| [Mods](docs/user/using-mods.md) | Installing, ordering and checking mods |
| [Mod packs](docs/user/mod-packs.md) | Playing, updating and sharing packs with their own saves |

## Features

- **Native on Windows and Linux**, including the Steam Deck: no emulator, built on your PC by the Longshot Launcher,
  which keeps the game and itself up to date (stable and nightly channels).
- **Modern graphics:** Vulkan, any resolution, ultrawide and 4:3 with the HUD kept in place, frame rates above 60, and
  upscaling and frame generation with NVIDIA DLSS, AMD FSR 3.1 and FSR 4, and Intel XeSS.
- **Controllers, keyboard and mouse:** any controller SDL supports, rumble and DualSense haptics, motion, a mouse
  camera, and figure tags read from files or a Switch 2 Pro Controller.
- **Ray tracing (experimental):** ray-traced ambient occlusion, sun shadows, global illumination and reflections on GPUs with Vulkan ray queries.
- **Mods:** file mods, ExeFS patches and cheats, ordered and switched on a Mods tab in the in-game menu.
- **An in-game menu** for graphics, audio, gameplay and controls ([settings](docs/user/graphics-and-controls.md)), and
  crash and bug reports you can send in one press.

## Current goals

- **Performance:** a steady high frame rate in the heaviest areas, on every supported GPU.
- **Stability:** no crashes or freezes, on AMD, Intel and NVIDIA, Windows and Linux.
- **Mods and multiplayer.**

What is being worked on now: the [open issues](https://git.magicbean.dev/MagicBeanDev/Longshot/issues).

## Help

- [Common problems](docs/user/common-issues.md): what you see, and what to do about it.
- [Report a bug](docs/user/reporting-and-contributing.md): what to include. **Gameplay → Bug report** in the in-game
  menu gathers it in one press.
- [Report slow performance](docs/user/performance-report.md): have the game measure itself.
- [Discord](https://discord.gg/magicbean): ask the team and other players.

## Contributing

Testing on other graphics cards, playing further into the game than anyone has, and
[sending your pipeline list](docs/user/reporting-and-contributing.md#send-your-pipeline-list) all help.
[CONTRIBUTING.md](CONTRIBUTING.md) is the way in for code and docs: it points to the [developer docs](docs/dev/README.md),
which cover building from source, the [setup](docs/dev/setup.md), the [daily loop](docs/dev/developing.md) and
[how Longshot works](docs/dev/reference/architecture.md).

## License

Longshot is free software under the [GNU General Public License, version 3 or later](LICENSE) (GPL-3.0-or-later).
It is a modified version of Hookshot, which NotRexed released under the same license; the changes made since the fork
are Longshot's.

    Hookshot: Copyright (C) 2026 NotRexed and the Hookshot contributors
    Longshot: Copyright (C) 2026 the Longshot contributors
    Stereo 3D fork: Copyright (C) 2026 agrofubris

This fork is a modified version of Longshot 4.3.1 (December 2026): it adds stereo 3D output and the movie converter,
under the same license.

It includes code from Eden and suyu, which are under the GPL too. Third-party parts under other licenses that
work with the GPL (Sirit, the Vulkan Memory Allocator, SDL, Opus, stb_truetype, zstd, shaderc with glslang and SPIRV-Tools,
the Atkinson Hyperlegible Next and Libertinus fonts and zbic) keep their own notices in their folders; TOTKPort's notice for the parts after a64-kit (host/, builder/rt) is
host/NOTICE.TOTKPort.md.

Longshot is an unofficial fan project, not affiliated with or endorsed by Nintendo. The Legend of Zelda and Ocarina of
Time are trademarks of Nintendo.

## Credits

Longshot is a fork of NotRexed's [Hookshot](https://github.com/NotRexed/Hookshot), and exists thanks to the work of many
people:

- **NotRexed**: [Hookshot](https://github.com/NotRexed/Hookshot), which Longshot is a fork of, BlueShell (Mario Kart World),
  Skybound (Tears of the Kingdom) and the a64-kit tools (host/ and the lifter's runtime are after them).
- **[Eden](https://git.eden-emu.dev/eden-emu/eden)** and **Eglantine**: the shader recompiler and Switch 2 shader work.
- **suyu**: the `common/` headers the shader recompiler builds with; before, the graphics decoders and the AArch64 translator.
- **[seedds/nxnative](https://github.com/seedds/nxnative)**: reference for how task and mesh shaders work.
- **[EvilBoyce / evilmfkr](https://github.com/evilmfkr/Hookshot)** (EvilOOT): the GPU culling that brings back Kokiri's foliage
  (trees, ferns, grass, falling leaves, fireflies), the ambient light probes, the pond's water, the game's own fog, the freeze
  after Load (Horizon's mutex handoff) and the exposure flicker fix.
- **[zortos293/Lichii](https://github.com/zortos293/Lichii)**: reference for Ampere shader lowering, and its compare-exchange retry fix.
- **[mstorsjo/llvm-mingw](https://github.com/mstorsjo/llvm-mingw)**: the bundled Windows compiler (no Visual Studio needed).
- **NVIDIA DLSS**: builds made with NVIDIA's DLSS SDK (optional, downloaded by each build, never bundled) use NVIDIA DLSS
  Super Resolution, NVIDIA's technology. NVIDIA and DLSS are trademarks of NVIDIA Corporation.
- **AMD FSR 3.1 and FSR 4**: every build has AMD FidelityFX Super Resolution 3.1, built from AMD's MIT-licensed FidelityFX
  SDK shaders, and uses FSR 1's upscaling pass where one of the game's own upscale networks cannot run; builds made with
  FSR 4 (optional; AMD's DLLs are never bundled) use AMD FidelityFX Super Resolution 4 through AMD's MIT-licensed FSR API
  headers. Both are AMD's technology. AMD, Radeon and FidelityFX are trademarks of Advanced Micro Devices, Inc.
- **Snapdragon Game Super Resolution 2**: Qualcomm's upscaler, built into every build from its shaders in
  [SnapdragonStudios/snapdragon-gsr](https://github.com/SnapdragonStudios/snapdragon-gsr) (BSD-3-Clause,
  [license](gpu/vk/shaders/sgsr2.LICENSE); Copyright (c) Qualcomm Innovation Center, Inc.). Snapdragon is a trademark of
  Qualcomm Incorporated.
- **MAKO Scaler**: the Upscaler's MAKO Scaler is adapted from the open spatial upscaler of
  [eugeniosegala/MAKO](https://github.com/eugeniosegala/MAKO) (GPL-3.0-or-later, Copyright (C) 2025-2026 Eugenio Segala
  and contributors; [the pinned original](third_party/mako/PROVENANCE.md)).
- **[kinnay/zbic](https://github.com/kinnay/zbic)**, **Opus** and **SDL**: decompression, audio and controllers.
- **[sostenesfreitas/ocarina-recomp](https://github.com/sostenesfreitas/ocarina-recomp)**: this README's layout, and its notes
  confirmed the mesh stage's control section.
- **[MythosOfs/Orchid](https://github.com/MythosOfs/Orchid)**: the fog and exposure workaround the game used before
  its fog and lighting were fixed.
- **Mesa (NAK)**: the reference for Ampere's instruction encoding.
- Everyone who sent fixes: SkippySteve (Linux and the AppImage, and many more), monsterlag, klimovich008, hckrman101 (NVIDIA
  DLSS, DLAA and Reflex, the exposure flicker and fog fixes, build speed, CI), madebyjordan (AMD FSR 4.1), N3oTraX (FSR 4 on
  Linux), shayderrr, gab9281, Wpaif, nicholasgower, ZurielAtr, Joey-Magnus, Zorkats,
  d3zessete, chrispository, vzeol, leonidasmark, Segmentree, ShyVortex, hiKareeem and i900gaming, among others.
