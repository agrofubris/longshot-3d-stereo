# gpu/leia: the Leia SR output's module

`longshot_leia_sr.dll` weaves the stereo pair for Leia SR (Simulated Reality) eye-tracked, glasses-free displays (Acer
SpatialLabs, Samsung Odyssey 3D, Lenovo ThinkPad 3D and others). The renderer loads it only for the Stereo 3D row's
"Leia SR (eye tracking)" mode (`gpu/vk/vk_leia.h`); without it, the mode shows the pair side by side.

- `longshot_leia_sr.cpp`, `leia_sr_abi.h`, `build_leia_sr.py`: this fork's own code, MIT (`LICENSE`), ported from
  SpaceAnimalsRecomp 3D's `recomp/leia/` (the same author), with the same C interface (version 2).
- Built apart with MSVC (`python gpu/leia/build_leia_sr.py --sr-lib <SR-lib checkout>`) into `bin/`, from where
  the builder puts it beside the game. It compiles in `SR.cpp` from **SR-lib** (github.com/bo3b/SR-lib, MIT, Copyright (c)
  2026 Bo3b Johnson) and links the import libraries of **Leia's SR SDK** (1.34.10, MIT, Copyright 2025 Leia, Inc., with
  third-party notices for ASIO, Boost, GLog and others): `SR-lib-LICENSE.txt` holds both, as SR-lib's repository gives
  them. Neither is vendored here; the build finds SR-lib with `--sr-lib`, `LEIA_SR_LIB_ROOT` or `gpu/leia/SR-lib`
  (not in git).
- Not shipped and never vendored: the SR runtime itself (`SimulatedReality*.dll`, `DimencoWeaving.dll`, OpenCV's), which
  comes with the player's own SR Platform install under Leia's commercial license. The module delay-loads it.
- Without SR-lib the build makes a simulate-only module (`HOS_LEIA_SIMULATE`), for checking the Vulkan to Direct3D 12 to
  Vulkan route with no SR display.
- `HOS_LEIA_PREDICT=1..4` sets how many frames ahead the weaver predicts the eyes' place (unset: SR-lib's 1); the log's
  `[LeiaSR] weaver initialized` line names it. The woven picture waits 2 frames and V-Sync adds to it, so 2 or 3 may suit
  better: to be compared on an SR display, while moving the head and while still.
