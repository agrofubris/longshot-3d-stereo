# Longshot 3D Stereo

Play **The Legend of Zelda: Ocarina of Time for Nintendo Switch 2** natively on your PC, in **real stereoscopic 3D**:
on a passive 3D monitor, a 3D TV or projector, XR glasses, a VR headset, or a glasses-free Leia SR display.

This is the 3D edition of [Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot) 4.3.1, the native PC port by the
Longshot team. **Every frame is drawn twice, once from each eye's own camera**, so the depth comes from the game's real
geometry: no depth-buffer reconstruction, no 2D-plus-depth conversion, no flat picture on a virtual screen. Characters,
environments, effects, HUD, texts: each sits at its own depth. Kokiri Forest's leaves hang between you and the
houses, the Deku Tree's mist drifts at its own distance, Navi flies out of the screen, and the subtitles float just in
front of whatever is behind them.

![Hyrule Castle Town in side-by-side 3D: Link and Navi, a guard, a speech bubble and the castle on the horizon](docs/screenshots/hyrule-castle-town-sbs.jpg)

*Hyrule Castle Town. Full side by side, left eye on the left: view it on a 3D display, in a VR viewer, or with the
parallel free-viewing method. More [below](#screenshots).*

> [!NOTE]
> **Unofficial fan project.** Not affiliated with or endorsed by Nintendo, the Longshot team or Leia. **No game files are
> included**: you need your own copy of the game, dumped from your own console as a `.nup` file. This project doesn't
> include, and won't provide, game files, keys, firmware, dumping or decryption tools, or instructions to get any of
> them. The game is built on your PC, from your copy, by Longshot's own builder.

> [!IMPORTANT]
> **Made almost entirely with AI.** Nearly all of the 3D edition's code, tooling, investigation and documentation is
> written by an AI (Anthropic's Claude, through Claude Code), directed, tested and reviewed by a human, agrofubris.
> Longshot itself is the work of its own team. If you don't trust code written by AI, you can simply ignore this project.
> As with anything on the internet, you run it at your own discretion.

## What this edition adds

Everything from Longshot 4.3.1 is here: the builder that makes the game from your copy, keyboard, mouse and controllers,
high resolutions and frame rates, saves and settings. On top of it:

- **Native stereoscopic 3D**, nine ways: interlaced and interlaced reversed (passive monitors), side by side, **full side
  by side** (XR glasses, 32:9 windows), top and bottom, cross-view, **Leia SR** eye-tracked displays, **HDMI frame packing**
  (3D projectors and TVs) and a **3D screen in a VR headset**.
- **A second eye that is really there.** The right eye is the left eye's frame drawn again from its own camera, pass for
  pass: the fog, the smoke of broken pots and crates, the Deku Tree's light shafts, heat haze, the
  haze when Link holds up a big chest's treasure, the grass and foliage the game culls on the GPU. Nothing is copied
  from one eye into the other.
- **Reflections of their own in each eye**: polished metal, wet and glassy things, the glint in characters' eyes, and
  characters mirrored in water. They have depth, instead of looking painted on the surface.
- **Full view**: the 3D picture shows as much of the world as 2D does, at the same size, with no black strips at the
  sides.
- **Automatic convergence** that follows Link in play and the subject of the shot in cutscenes, and recognises camera
  cuts so a new shot never starts at the old one's depth.
- **A camera that eases in** when it comes close to a wall or an object, instead of jumping, so the depth doesn't jump
  with it.
- **Text at its own depth.** Subtitles and dialogue boxes keep one depth per line, step in front of whatever stands
  behind them, glide instead of jumping, and stay centred between the eyes. Speech bubbles sit at the speaker's depth,
  the slingshot's and the boomerang's crosshairs on what you aim at, and the HUD at a depth of your choice.
- **Longshot's Christmas event in both eyes** (24 and 25 December): the falling snow, the snow on the ground, the lights and
  the decorations have real depth.
- **Live hotkeys** for separation, convergence and HUD depth, with the value shown on screen.
- **3D cutscene movies**, converted once on your own PC from your own copy (optional; see [below](#3d-cutscene-movies)).
- **A launcher window** before each start, with the game's main settings and a **Stereo 3D** tab, in English and Spanish.

## Screenshots

Full side by side, left eye on the left, each eye at 1920 x 1080. Captured in this edition's 4.2 build at 5 % eye
separation, Full view on, convergence Auto and the HUD at the screen.

![The Deku Tree, its mist, light shafts and fireflies, and a subtitle in front of them](docs/screenshots/deku-tree-sbs.jpg)
![Navi up close in the Deku Tree's clearing](docs/screenshots/navi-sbs.jpg)
![Mido and Navi](docs/screenshots/mido-and-navi-sbs.jpg)
![Link and Navi in a light shaft in Kokiri Forest](docs/screenshots/kokiri-forest-sbs.jpg)

## Requirements

- 64-bit Windows 10 or 11.
- A Vulkan 1.3 graphics card. Longshot's minimum is a GeForce GTX 1060 6 GB or a Radeon RX 5500 XT; 3D draws every frame
  twice, so an RTX 3060-class card or better is a good start.
- A CPU with AVX2 (x86-64-v3: most CPUs since about 2013), with 4 cores at least; 6 or more is better in 3D.
- Your own dump of the game (`.nup`).
- About 25 GB free (and about 3 GB more for the 3D movies).

## Install

1. Download `LongshotStereo-v4.3.1-stereo-100-g7164a4215.zip` from the [latest release](../../releases/latest) and
   extract it into a new folder you can write to (not Program Files, and not over an older build).
2. Run `LongshotStereo\Longshot.exe`. It asks for your dump and builds the game: a few minutes.
3. It then prepares the shaders once (about 39,000 programs and 39,000 pipelines): about 5 minutes on a fast PC. If it
   doesn't then, the first start does. They are cached after that.
   Some shaders only come together during play, so the first hours can still hitch briefly (see
   [Known limitations](#known-limitations)).
4. In the launcher window, open the **Stereo 3D** tab, pick your display's mode and press **Play**.

Your saves are in `profile\saves` inside that folder. To bring saves from another build, start this one once, close it,
and copy `profile\saves` over. Saves from the 4.1 and 4.2 test builds work.

## Setting up 3D

### Displays

| Your display | Stereo 3D mode |
|---|---|
| Passive 3D monitor (polarised glasses, row by row) | **Interlaced**, or **Interlaced (reversed)** if the depth looks inside out. Borderless full screen at the monitor's native resolution |
| 3D TV or projector | **Side by side** or **Top and bottom** (half-size eyes, as 3D TVs expect); set the TV's 3D mode to match |
| XR glasses, 32:9 windows, VR viewers | **Side by side (full)**: each eye at full width. Glasses: put them in their 3D mode and the screen at 3840x1080 (or 3840x1200); each eye gets half of it |
| Leia SR display (Acer SpatialLabs, Samsung Odyssey 3D, Lenovo ThinkPad 3D…) | **Leia SR (eye tracking)**: see [Leia SR displays](#leia-sr-displays) |
| 3D projector or TV, both eyes at full size | **HDMI frame packing**: see [HDMI frame packing](#hdmi-frame-packing) |
| VR headset (OpenXR: Quest over Link, SteamVR headsets…) | **VR Headset**: see [VR headsets](#vr-headsets) |
| Shutter glasses (NVIDIA 3D Vision), through VRto3D | **VR Headset**: see [VR headsets](#vr-headsets) |
| No 3D display | **Cross-view** for cross-eyed free viewing |

The mode is in the launcher's **Stereo 3D** tab, and in the game at **Graphics > Stereo 3D** (it applies after a
restart; the menu offers **Restart Now**).

### Depth

| Setting | What it does | Default |
|---|---|---|
| **Eye separation** | How deep the picture is: the eyes' separation for distant things, in % of the picture's width (0.5 to 10 %) | 3 % |
| **Full view** | Shows as much of the world as 2D, at the same size. Off: a slightly larger picture, its edges cut more as the separation grows | On |
| **Convergence** | The distance that sits at the screen. **Auto** follows Link, slowly and only when he moves away from the screen's depth; in a cutscene, what is at the centre. Or fixed, 0.5 to 50 m | Auto |
| **Auto convergence trim** | With Auto: its distance nearer or farther, 50 to 200 % | 100 % |
| **Wide cutscene shots** | With Auto: how strong the 3D is in a cutscene's wide, far shots, 0 to 100 %. Lower is gentler, so a far view looks less like a small model. Closer shots and play don't change | 50 % |
| **HUD depth** | Where the hearts, buttons, minimap and text sit, from 5 % in front of the screen to 5 % behind | At the screen |
| **Dialogue box float** | How far the dialogue box and the text at the bottom may come out of the screen, 0 to 4.5 % | No limit |

**Hotkeys**, live while you play (they repeat while held, show the new value on screen, and can be rebound on the Stereo 3D
page):

| Key | Does |
|---|---|
| F3 / F4 | Eye separation less / more, 0.5 % a step |
| F5 / F6 | Convergence nearer / farther (at Auto: the trim, 5 % a step) |
| F9 / F10 | HUD nearer / farther, 0.5 % a step |

Start at the defaults and raise the separation while it stays comfortable. On a big TV or a projector, keep it lower:
the same percentage is a wider physical separation on a big screen.

### How it works

- **Two cameras.** The game draws the left eye as it always draws its frame. The renderer records that frame's work and
  plays it again for the right eye, with the camera moved sideways and an off-axis projection, into its own copies of
  the game's images. The right eye costs about 1.6 ms a frame on top of the left.
- **Every pass, both eyes.** Fog, smoke, light shafts, heat haze, post-processing, the GPU culling of grass and foliage:
  each runs for the right eye from the right eye's position, so what one eye sees the other sees from its own angle.
- **The interface.** Hearts, buttons and the minimap are moved into each eye at the HUD depth; speech bubbles, the
  crosshair and the text read the scene's depth to sit where they belong.
- **Automatic convergence.** A grid of the scene's depths is read back from what the game drew; camera cuts are found
  from the camera's own jumps, and each shot's depth is chosen anew instead of being carried over.
- **Anti-aliasing.** DLSS, FSR, XeSS and frame generation are off in 3D: one temporal history can't serve two eyes. Each
  eye keeps the game's own anti-aliasing.

## HDMI frame packing

*New in release 100, not tested on a real projector or TV yet: reports very welcome.*

1. Give the display a custom resolution, in the NVIDIA panel or with CRU: **1920 x 2205 at 24 Hz** (1080p an eye), or
   **1280 x 1470 at 60 Hz** (720p an eye, smoother to play). Switch Windows to it.
2. Stereo 3D: **HDMI frame packing**, then restart. Borderless full screen.
3. The game can't send HDMI's 3D signal itself. Some displays go into 3D on their own at that size; on others, turn 3D on in
   their menu.

## VR headsets

*New in release 100. Confirmed by a player through SteamVR with VRto3D, but not on a real headset yet: reports very welcome.*

1. Start your headset's OpenXR runtime first (Meta Quest Link, SteamVR…).
2. Stereo 3D: **VR Headset**, then restart. The game appears on a big 3D screen in front of you, each eye with its own picture.
3. **Headset screen size** (40 to 110°, 70° by default) and **Headset screen distance** (1.5 to 6 m, 3.5 m by default) are on the
   Stereo 3D page. Change them in the launcher or in the PC's window: the settings menu isn't visible inside the headset.

The depth is held to the distance between your eyes, so they never have to turn outwards, at any screen size. It's a 3D screen
in a room, like a cinema: this is a stereo 3D edition, not a VR port. With Stereo 3D Off, Longshot's own **VR Headset** switch
shows the game flat on that screen, as before.

**With [VRto3D](https://github.com/oneup03/VRto3D)** (a SteamVR driver that shows VR on 3D displays, shutter glasses included):
set **Headset screen size** to 90°, the same as VRto3D's default field of view, or you'll see black borders around the picture.
For a sharp picture in 4K, raise VRto3D's render resolution too (1920x1080 per eye by default), then restart SteamVR. A player
uses it with an OLED monitor and NVIDIA shutter glasses.

## Leia SR displays

1. Stereo 3D: **Leia SR (eye tracking)**, then restart.
2. Borderless full screen on the SR display, HDR off. Leia's SR Platform must be installed (it comes from the display's
   maker).
3. Output resolution: your panel's (3840 x 2160 on a 4K SR display) for the sharpest picture, or 2560 x 1440 for more
   frames per second.

The game weaves the picture with `longshot_leia_sr.dll`, built from Leia's MIT-licensed SR SDK and
[SR-lib](https://github.com/bo3b/SR-lib); Leia's own SR Platform runtime is not included. Without the SR Platform or an
SR display, the mode shows both eyes side by side instead. The picture is shown at a steady two frames behind the game
to keep camera motion smooth. masterotaku has played this edition's 4.2 and 4.3 builds extensively on his 4K SR display (Acer
SpatialLabs) and found the picture sharp and the motion smooth. If camera motion feels worse on yours, start the game with `HOS_LEIA_STEADY=0` set, and please
report it. If you see double edges when you move your head, or the picture trembles when you hold still, try `HOS_LEIA_PREDICT=2`
or `=3` (1 is the default, 4 the most): how many frames ahead your eyes' place is predicted. I have no results
from a real SR display yet, so tell me which one looks best.

**Side by side instead of 3D, and Windows says it blocked a file?** The files of this edition aren't digitally signed, so your
antivirus or Windows 11's Smart App Control can block `longshot_leia_sr.dll`. Building the game again doesn't help while it's
blocked. Look in **Windows Security > Virus & threat protection > Protection history** (or in your own antivirus) right after
starting the game, to see which one it was:

- **Your antivirus:** restore or allow the file there. It's in `LongshotStereo\builds\default`. If that isn't enough, add the
  game's folder, and only that one, to the antivirus's exceptions (it won't check anything in there any more), then install
  the game again in it. A player with a Samsung Odyssey 3D got Leia SR working this way, after also reinstalling the display's
  drivers.
- **Smart App Control:** antivirus exceptions don't count for it, and it has none of its own for a single file, so the only
  way for now is to turn it off (**App & browser control > Smart App Control settings**). Do this only if Protection history
  names it. That's your decision: it protects your whole PC, and only recent versions of Windows 11 (25H2, up to date) can
  turn it back on without reinstalling Windows.

## 3D cutscene movies

The game's pre-rendered movies play flat until you convert them, once, on your own PC. Turn on **3D cutscene movies**
during setup or in the launcher: it downloads [iw3](https://github.com/nagadomi/nunif) (nagadomi's 2D-to-3D converter,
MIT) and the Depth Anything 3 model (Apache 2.0), about 5 GB, and converts the movies before the first start: several
hours on a fast GPU (about 7.5 on an RTX 3080), about 3 GB on disk. An NVIDIA card with 8 GB or more is needed. Cancel
starts the game; the next start goes on where it stopped. The converted movies come from your copy of the game: never
share them.

## Known limitations

- 3D draws the scene twice, so the frame rate is lower than in 2D.
- **Brief hitches in the first hours of play.** The first time a new area or effect appears, the game can pause for a
  fraction of a second while its shaders are compiled. Each happens once: they're cached after that, so the hitches
  thin out the more you play.
- DLSS, FSR, XeSS and frame generation are off in 3D.
- When something near stands far out of the screen, a few distant things beside it can be missing from the right eye.
  Bringing the convergence nearer (F5) helps.
- The mods' screen effects and ReShade reach the left eye only: leave them off in 3D. The Sharpness setting reaches both.
- Over 60 fps is experimental (Longshot's own limit): a few cutscenes and bosses can misbehave.
- **AMD graphics cards** are little tested, by players only (I have none). Since release 99, leaves, grass and ground plants no longer go
  missing from the right eye on Radeon RX 6600 to 6900 cards: a player confirmed it on an RX 6900 XT.
- Cards without mesh shaders (GeForce GTX 10, Radeon RX 5000) are untested too. By the code they had the same fault, and the same fix.
- **3D on XR glasses at 3840x1080, on ultrawide and on 16:10 screens** works since the update of 27 December (before it, there was 3D at 16:9 only). It was
  checked on a PC, not on real glasses or a real ultrawide yet.
- **Not tested yet:** Intel graphics cards, a real VR headset, and HDMI frame packing on a real projector or TV. Reports are very welcome.

Tested on an NVIDIA GeForce RTX 3080 with an AMD Ryzen 9 7950X, on Windows, with a passive interlaced 3D monitor; and by
masterotaku on a 4K Leia SR display, who has played the 4.2 and 4.3 builds extensively, as far as the last scene. A player
has confirmed half side by side on a 3D projector.

## Reporting a bug

Report bugs of this edition [here](../../issues/new/choose), not to the Longshot team.

- Use the latest release, and look at the existing issues first.
- **The easy way:** in the game, press F1, then **Gameplay > Bug report**. It makes a folder with both logs, a picture and
  a `report.txt` whose last line is a link: the link opens the form here with your PC and version filled in, and you
  drag the folder's files into it. After a crash, **Report manually** in the crash window opens the form
  and copies the report for you to paste.
- By hand: say which CPU, GPU and GPU driver you use, your display and the Stereo 3D mode, and attach `longshot_log.txt`,
  taken right after the problem. It's inside the folder you unzipped, in
  `LongshotStereo\builds\default\diagnostics\logs` (Windows may show it as just `longshot_log`). `longshot_log.1.txt` to
  `.4.txt` are the four sessions before.
- For a picture problem in 3D, say where in the game it happens and, if you can, attach a screenshot in **Side by side
  (full)**.

Nothing is sent on its own: this edition sends no crash reports or statistics to anyone.

## Building from source

The release's source is this repository at the tag [`v4.3.1-stereo-100`](../../tree/v4.3.1-stereo-100), also in the release
as `longshot-stereo-7164a4215.tar.gz`. With official Longshot 4.3.1's `Longshot.exe`, or the one in the release:

```
Longshot.exe from-source --archive "C:\path\to\longshot-stereo-7164a4215.tar.gz" --out "C:\Games\LongshotStereo" --name v4.3.1-stereo-100-g7164a4215
```

For development, Longshot's own [developer setup](docs/dev/setup.md) applies; the Leia SR module is built by
`gpu/leia/build_leia_sr.py`, and the 3D movie converter is documented in [docs/stereo-movies.md](docs/stereo-movies.md).

## Respect copyright

- The Legend of Zelda: Ocarina of Time is © Nintendo. This is a fan project. It is not affiliated with, endorsed by or
  sponsored by Nintendo. Nintendo Switch and The Legend of Zelda are trademarks of Nintendo.
- This repository contains no game files, no game code and no assets, and release builds don't either. The screenshots
  in `docs/screenshots` are pictures of the game running from the maintainer's own copy; they are not game files.
- The game the builder makes from your copy, and the 3D movies converted from it, contain Nintendo's work. They are for
  your own use only: don't share them, upload them or ship them.
- Issues or discussions that contain game files, keys or links to pirated copies will be removed. Piracy is not
  supported in any way.
- Follow the copyright laws of your country. Dumping a game you own for personal use is legal in some countries and not
  in others; that is your responsibility.

## Credits

**The Legend of Zelda: Ocarina of Time** is © Nintendo. All credit for the game goes to its creators at Nintendo: thank
you for Hyrule, which still holds up in two eyes more than a quarter of a century later. This project only changes
where it runs and how its picture reaches your eyes.

**A big thank you to the Longshot team** and everyone who built the port this edition stands on. Longshot is a
continuation of NotRexed's Hookshot, and exists thanks to the work of many people: NotRexed, the Longshot maintainers,
Eden and Eglantine, suyu, EvilBoyce, and every contributor named in [Longshot's own README](README-LONGSHOT.md#credits).
Without their recompiler, renderer and builder there would be nothing to see in 3D.

**A big thank you to masterotaku**, who tested build after build on his own Leia SR display
and sent the reports that shaped this one: the soft picture and the uneven camera motion on Leia SR, the side crop made optional (now Full view), things vanishing at the right eye's
edges, the smoke of broken pots and crates, the frozen picture behind the pause menus, the Deku Tree's light shafts, the
fog of the upstairs room, the heat haze, the haze of a big chest's treasure, the largest dungeons' minimaps, the
boomerang's crosshair, a cutscene's light, the size of the movies left in 2D, the reflections, and a camera that wandered off. His eye for stereo made this edition
far better than it would otherwise be.

The 3D edition:

- **agrofubris**: stereoscopic 3D, the Leia SR output, the 3D movies and the launcher: direction, testing and review.
- **Claude** (Anthropic), through Claude Code: code, tooling, investigation and documentation, under agrofubris's
  direction.
- **[bo3b](https://github.com/bo3b)**: [SR-lib](https://github.com/bo3b/SR-lib) (MIT), the wrapper of Leia's SR SDK the
  Leia SR module is built on, and years of stereo 3D modding work.
- **[nagadomi](https://github.com/nagadomi)**: [iw3](https://github.com/nagadomi/nunif) (MIT), which converts the
  cutscene movies; **ByteDance Seed**: [Depth Anything 3](https://huggingface.co/depth-anything/DA3MONO-LARGE)
  (Apache 2.0), its depth model; **Tomáš Souček**: [TransNetV2](https://github.com/soCzech/TransNetV2) (MIT), its scene
  detection.
- Leia SR is a technology of Leia, Inc.; this project is not affiliated with Leia.

## License

Longshot is free software under the **GNU General Public License, version 3 or later** ([LICENSE](LICENSE)). It is a
modified version of Hookshot (Copyright (C) 2026 NotRexed and the Hookshot contributors), under the same license. The 3D
edition's changes are © 2026 agrofubris, under the same license. You may use, study, share and modify it; anything you
distribute that is based on it must stay under the same license, with its source code and its notices.

The Leia SR module (`gpu/leia/`: `longshot_leia_sr.cpp`, `leia_sr_abi.h`) is under the **MIT License**
([gpu/leia/LICENSE](gpu/leia/LICENSE)), because it links with Leia's SR SDK; it is a separate, optional library the game
loads at run time. SR-lib and the SR SDK's import libraries are MIT too ([gpu/leia/SR-lib-LICENSE.txt](gpu/leia/SR-lib-LICENSE.txt)).
No file of Leia's SR Platform runtime is distributed.

Third-party components keep their own licenses. [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) lists each one, its
license and where it comes from; the code under `third_party/` keeps its license and provenance files beside it. The
release zip also holds a `LICENCES` folder with the full texts for everything the builder carries: LLVM-MinGW,
MinGW-w64, FFmpeg, dav1d, SDL, the Vulkan and SPIR-V headers, Vulkan Memory Allocator, Khronos' OpenXR loader and
JsonCpp, sirit, the Rust standard library and every Rust crate.

The license covers this project's code only: it grants nothing for Nintendo's game, which you must supply yourself.
