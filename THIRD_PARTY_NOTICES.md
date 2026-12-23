# Third-Party Notices

This distribution is a community stereoscopic 3D edition of Longshot. It includes or links against the following third-party software. All copyright and license terms remain with their respective authors.

Paths are those of the source archive that comes with each release. The notices in each folder and in each file's header are the authoritative ones; this file is the list of them.

## Upstream Project
- **Longshot (`v4.3.1`)** — Licensed under **GPL-3.0-or-later** (`LICENSE`).
  - Upstream repository: `https://git.magicbean.dev/MagicBeanDev/Longshot`
  - Historical ancestor: Hookshot, by NotRexed (GPL-3.0).
  - Stereoscopic 3D modifications: Copyright © 2026 agrofubris, licensed under GPL-3.0-or-later.

## Leia SR Stereoscopic 3D Module (`gpu/leia/bin/longshot_leia_sr.dll`)
- **Longshot Leia SR Wrapper (`longshot_leia_sr.cpp`, `leia_sr_abi.h`)** — Copyright © 2026 agrofubris, licensed under the **MIT License** (see `gpu/leia/LICENSE`).
- **SR-lib (`SR.cpp`)** — By Bo3b Johnson, licensed under the **MIT License** (see `gpu/leia/SR-lib-LICENSE.txt`).
- **Leia SR SDK Import Libraries** — Copyright © 2025 Leia, Inc., licensed under the **MIT License** (includes notices for ASIO, Boost, and GLog; see `gpu/leia/SR-lib-LICENSE.txt`).
  - *Note:* No proprietary Leia SR runtime DLLs (`SimulatedReality*.dll`, `DimencoWeaving.dll`, OpenCV) are distributed. They are delay-loaded at runtime from the user's own installed Leia SR Platform.

## Emulator Code
- **Eden, Eglantine and yuzu** — Copyright © Eden Emulator Project, yuzu Emulator Project and the other holders named in each file. **GPL-2.0-or-later** or **GPL-3.0-or-later** per file; a few small files carry other licenses, named in their headers.
  - `gpu/vk/eden/`: Eden's shader recompiler as Eglantine carries it, with Longshot's changes. Compiled into the game.
  - `gpu/vk/compat/common/` and the texture shaders in `gpu/vk/host_shaders/` (each with its `.notice`), and parts of `host/nn_audio.c`, `host/hos_motion.h` and `gpu/vk/`, as those files say.
- **suyu** — Copyright © suyu Emulator Project, yuzu Emulator Project and the other holders named in each file. Longshot 4.2 removed its folder (`gpu/third_party/suyu/`, whose sources were not compiled); what the tree keeps of it is the yuzu and suyu `common/` headers in `gpu/vk/compat/`, licensed per file under **GPL-2.0-or-later** or **GPL-3.0-or-later** (texts in `gpu/LICENSES/`).
  - It came to Longshot through TOTKPort's renderer, and was modified there and since; its origin and changes are in `gpu/PROVENANCE.md`.
- **sirit (`gpu/vk/sirit/`)** — Copyright © 2019 sirit (`https://github.com/ReinUsesLisp/sirit`), **BSD-3-Clause**, as its source files say (text: `LICENCES/sirit-BSD-3-Clause.txt` in the release). This copy is Eden's fork at v1.0.5 with Eden's mesh shader patch; the fork is distributed under the **AGPL-3.0** (`LICENSE`), which section 13 of the GPL-3.0 allows to be combined with GPL-3.0 code.

## Other Ports
- **TOTKPort / a64-kit** — By NotRexed; the origin of `host/` and `builder/rt/`. Its own notice, which covers the parts it took from others, is `host/NOTICE.TOTKPort.md`; see also `host/PROVENANCE.md` and `builder/rt/PROVENANCE.md`.
- **TotK Recomp (`valentderah/totk-pc-recomp`)** — Copyright © 2026 Valiantsin Dzerakh, **MIT**. The Vulkan runtime's design and parts of it in `gpu/vk/`, and the mod loader's and cheats' parts (the notice is in `host/restbl.h`, `game/crates/content/src/restbl.rs` and `game/mods/cheats/src/lib.rs`).
- **MacNativeGames / d2r-mobile** — Copyright © 2026 jhaizhou, **MIT**. The NVN layer's design; `host/nvn_layout.c`, itself based on **deko3d** (Copyright © 2018-2020 fincs, **zlib**; altered).
- **NVN API types (`gpu/render/nvn_api.h`)** — By h1k421, as adapted by jhaizhou, **MIT**.
- **CPU texture decoders (`gpu/vk/texdecode/`)** — Ported from other projects through ocarina-recomp: **LAS Recomp** (Copyright © 2026 Peiikai), **MacNativeGames** (Copyright © 2026 jhaizhou) and possibly **TotK Recomp** (Copyright © 2026 Valiantsin Dzerakh). **MIT** (see `gpu/vk/texdecode/LICENSE-MIT` and `PROVENANCE.md`).
- **NX2navi's widescreen sites (`game/mods/widescreen/`)** — Copyright © 2026 Ivan0xFF, **MIT**.
- **Lichii** (FSR 4) and **the Bloodborne PC port** with **OptiScaler's DLSS-NR fork** (`gpu/vk/dlss_nr_forwarder.c`, part of `gpu/vk/vk_dlss.cpp`) — **GPL-3.0-or-later**, as `gpu/PROVENANCE.md` and those files say (OptiScaler's fork is credited there as GPL-3.0).

## Libraries, Shaders and Headers in the Source
Each has its license and origin in its folder.

| Part | Where | License |
|---|---|---|
| libretro slang-shaders: CRT Lottes (Timothy Lottes), CRT Hyllian (Hyllian and others), zfast CRT (Greg Hogan) | `third_party/crt_shaders/`, `gpu/vk/shaders/`, `game/mods/crt/effects/` | Public domain; MIT; GPL-2.0-or-later |
| AMD FidelityFX SDK: FSR 3.1 sources and the FSR API headers | `third_party/fidelityfx-sdk/`, `third_party/fidelityfx/` | MIT |
| Snapdragon Game Super Resolution 2, Qualcomm Innovation Center, Inc. (changed) | `gpu/vk/shaders/sgsr2_*.comp`, `sgsr2.LICENSE` | BSD-3-Clause |
| MAKO's scaler, Eugenio Segala and contributors (changed) | `third_party/mako/`, `gpu/vk/shaders/mako_scale.comp` | GPL-3.0-or-later |
| PsychoV35 tone mapper from RenoDX, Carlos Lopez Jr. | `game/mods/hdr/` (`LICENSE-renodx.md`) | MIT |
| Khronos OpenXR headers | `third_party/openxr/` | Apache-2.0 OR MIT |
| libopus, Xiph.Org and others | `third_party/opus/` | BSD-3-Clause |
| oxc formatter, VoidZero Inc. and contributors, Boshen; based on Biome's | `third_party/oxc-formatter/` (others' notices in `THIRD-PARTY-LICENSE`) | MIT |
| `@oxc-project/runtime`, Sebastian McKenzie and contributors | `third_party/oxc-runtime/` | MIT |
| QuickJS-ng, Fabrice Bellard, Charlie Gordon, Ben Noordhuis, Saúl Ibarra Corretgé | `third_party/quickjs-ng/` | MIT |
| RenHDrum, Three-Dola (with parts from Ryujinx, SDL and Eden: `NOTICE`) | `third_party/renhdrum/` | MIT OR Apache-2.0 |
| ReShade FX, Patrick Mours | `third_party/reshade_fx/` | BSD-3-Clause |
| shaderc, glslang, SPIRV-Tools, SPIRV-Headers | `third_party/shaderc/` (notices) | Apache-2.0, BSD, MIT and others, as each file there says |
| stb_truetype and stb_rect_pack, Sean Barrett, as Dear ImGui (Omar Cornut) ships them | `third_party/stb/` | MIT or public domain |
| stb_image, Sean Barrett | `third_party/stb_image/` | MIT |
| NVIDIA Streamline headers | `third_party/streamline/` | MIT |
| Intel XeSS API headers | `third_party/xess/` | MIT |
| zbic (kinnay), with Atmosphère-NX's ZBIC changes to zstd | `third_party/zbic/` | GPL-2.0-only for the ZBIC changes, which are in the source archive and not compiled into the program; zstd itself, which is compiled in: BSD-3-Clause or GPL-2.0 |
| zstd, Meta Platforms, Inc. | `third_party/zstd/` | BSD-3-Clause |
| Tracy Profiler, Bartosz Taudul (developers' builds only) | `third_party/tracy/` | BSD-3-Clause |
| doctest, Viktor Kirilov (the C/C++ checks only, not compiled into the program) | `third_party/doctest/` | MIT |
| Valve's controller protocol, after SDL's drivers | `builder/crates/build-core/src/hid_imu.rs` | zlib |

*Note:* No NVIDIA DLSS, Streamline or Reflex library, AMD FSR 4 DLL or Intel XeSS DLL is in this distribution. Where an optional upscaler needs one, it comes from its vendor, or from the user's PC, under the vendor's own license.

## Fonts and Artwork
- **Atkinson Hyperlegible Next** — Copyright © 2020-2024 The Atkinson Hyperlegible Next Project Authors, **SIL Open Font License 1.1** (`third_party/fonts/`, `builder/crates/ui/fonts/`).
- **Libertinus** — **SIL Open Font License 1.1** (`third_party/fonts/libertinus/`).
- **Longshot Display** — A renamed instance of **Encode Sans**, Copyright © 2020 The Encode Project Authors, **SIL Open Font License 1.1** (`builder/crates/ui/fonts/`).
- **Kenney Input Prompts** — By Kenney, **CC0** (`third_party/kenney_input/`, `third_party/kenney_input_keyboard/`).
- **Christmas** (the seasonal mod's models, textures and code) — By omgitsgela, **CC0-1.0** (`game/mods/christmas/`).

## Tools and Libraries Carried in `Longshot.exe`
The program builds the game on the user's PC with these, unpacked from itself. Their versions and download addresses are in `tools.lock`, and the scripts that make them in `builder/tools/`. Their license texts are in the release's `LICENCES/tools/` folder.

- **llvm-mingw** (LLVM, clang and lld, with the mingw-w64 headers and runtime) — **Apache-2.0 WITH LLVM-exception**; mingw-w64's parts under their own licenses.
- **FFmpeg 9.0.2** (VP8 and VP9 decoding only, linked into the game) — **LGPL-2.1-or-later**. This software uses libraries from the FFmpeg project.
- **dav1d 1.5.4** — VideoLAN and dav1d authors, **BSD-2-Clause**.
- **SDL 3.4.20 and sdl2-compat 2.32.74** — Copyright © 1997-2026 Sam Lantinga, **zlib** (`third_party/sdl2/LICENSE.txt`).
- **Vulkan-Headers, SPIRV-Headers and VulkanMemoryAllocator** — Khronos Group (**Apache-2.0**, **MIT**) and Advanced Micro Devices, Inc. (**MIT**).
- **Khronos OpenXR loader 1.1.65** (`openxr_loader.dll`, Khronos' own build, put beside the game for VR headsets) — **Apache-2.0**, with JsonCpp (**MIT** or public domain). A build also copies its notices into the game folder's `data\licenses\openxr\`; see `third_party/openxr/PROVENANCE.md`.

## Rust Crates
Several hundred crates are linked into `Longshot.exe` and the game's library. `Cargo.lock` names each with its exact version and checksum. The release's `LICENCES/RUST-CRATES.txt` lists them with their licenses and license texts, and `LICENCES/rust-standard-library.html` has those of Rust's standard library. Almost all are under MIT, Apache-2.0, BSD, ISC, zlib, BSL-1.0, Unicode-3.0 or similar permissive licenses. The one that is not:

- **Slint** (the launcher's interface) — SixtyFPS GmbH, **GPL-3.0-only** or Slint's own licenses.

## 3D Movie Converter (`scripts/stereo_movies/`)
- **iw3 / nunif** — © nagadomi, **MIT**. `nunif.patch` holds changes to it, under the same license.
- *Note:* Nothing else of the converter is distributed. Python, PyTorch, PyAV with FFmpeg, iw3 and its models are downloaded on the user's PC, only when the 3D movies are turned on. Their licenses are in `docs/stereo-movies.md` and shown in that setup.
