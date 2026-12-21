# Stereo 3D movies

With stereo output on, the game draws its scenes for two eyes. Its pre-rendered cutscene movies are flat video,
though: the intro, the title screen's scenes, the Deku Tree's story, the Song of the Sun, the credits and others, 26
in all. They play flat unless you convert them to 3D once, on your PC, from your own copy of the game. Converted
movies are made from the game and are never shared, like everything else the build makes from it.

The converter runs [iw3](https://github.com/nagadomi/nunif) (nagadomi's 2D-to-3D video converter, MIT). It estimates
each frame's depth with the Depth Anything 3 model, draws both eyes from it, and encodes the result as Full side by
side AV1. The game plays `movie_sbs/<movie>.webm` from the game folder in place of the original and packs it like any
other stereo frame. A movie without one plays flat.

## The easy way: the builder's setup (Windows)

The first run's setup window lists **3D cutscene movies** under *Optional modules*, beside the upscalers. Its dialog
says what it takes; **Accept and enable** turns it on (it is kept in the profile as `"stereo_movies": true`). Then the
builder does the rest by itself:

1. It builds the game as usual.
2. Before the game starts, in the progress window, it downloads its own Python (python-build-standalone's CPython
   3.12, 47 MB, checked against its SHA-256), makes the converter's environment below (`setup`), and converts the
   movies (`convert`), with the step and the time left shown.
3. The game starts with the movies in place.

**Cancel** (or closing the window) stops it and starts the game at once: what is done stays, the movie that was being
converted is made again from its start, and each later start goes on until every movie is done. Once they are all
done, a start goes straight to the game. A launcher's run (`--output`) and a headless one convert nothing unless
`LONGSHOT_STEREO_MOVIES=1` is set. Turning the module off in the setup stops further conversion; delete `movie_sbs`
to go back to flat movies.

Everything below still applies: the same conditions, the same converter and folder (`%LOCALAPPDATA%\LongshotStereoMovies`),
and the same checks. Running the script by hand, as below, is the way on Linux or to convert on your own schedule.

## What you need

- **A game folder** built from this source (the one with `longshot-game.exe`), and your copy of the game where the
  build found it. Playback of the 3D movies is in Windows builds; on Linux the movies play flat for now.
- **Python 3.10 to 3.13** (by hand; the builder's setup brings its own).
- **An NVIDIA graphics card with 8 GB of memory or more** and a current driver. An RTX 3080 uses about 7.7 GB and
  converts the whole set in about **7.5 hours**, busy all that time; a slower card takes longer. Other cards, or the
  CPU, would take days.
- **Disk space:** about 3.5 GB for the converter's environment, 1.4 GB for the models it downloads on first use, and
  3.2 GB for the converted movies.

## Converting

```
python -I scripts/stereo_movies.py setup
python -I scripts/stereo_movies.py status  --game "C:\Games\Longshot"
python -I scripts/stereo_movies.py convert --game "C:\Games\Longshot"
```

- **`setup`** makes the converter's environment, once: PyTorch, PyAV and nunif at the pinned commit, with the
  converter's small patch applied. It's put in `%LOCALAPPDATA%\LongshotStereoMovies` on Windows and
  `~/.cache/longshot-stereo-movies` elsewhere; `--env` puts it somewhere else.
- **`status`** lists each movie as done, to convert, missing, or another version of the game's file.
- **`convert`** checks each source movie against its SHA-256 and converts the ones not done yet, short ones first and the
  credits last. Each result is checked before it goes into `movie_sbs`: the same number of frames as the source, every
  timestamp within 2 ms, 3840×1080, and the source's colour tags. `movie_sbs/stereo_movies.json` records what was made
  with which settings.
  - **Stopping and resuming:** stop it any time; the next run starts with the movies still to do. A movie stopped part
    way is made again from its start.
  - **In parts:** `--budget 7200` (seconds) or `--until 2026-12-05T23:00` starts only the movies that fit, and stops
    one still running at the end.
  - **One movie:** `--only Dm_Title_0005` (names as in `status`).
  - **While you use the PC:** `--low-priority` runs it below normal priority. The graphics card stays fully busy, so
    don't play games during a conversion.
  - **Movies already there:** a file in `movie_sbs` that the converter didn't record is left alone; `--replace` converts
    it again.

To go back to flat movies, delete the game folder's `movie_sbs`.

## The settings

`scripts/stereo_movies/movies.json` holds them, with every movie's SHA-256 and frame count. A change to anything that
changes the output raises its `settings_version`, and the next `convert` makes the movies again.

| Setting | Value | Why |
|---|---|---|
| Depth model | `Any_V3_Mono_01` (Depth Anything 3 mono, large) at 720 | Apache 2.0; steady depth on the game's art |
| Method | `mlbw_l2_inpaint`, divergence 2.0, edge dilation 1, `--ema-normalize`, `--scene-detect` | Fills what one eye sees and the other doesn't; depth steady between cuts and reset at them |
| Encoder | SVT-AV1 preset 6 (iw3 `--preset medium`), CRF 20, 60 fps, yuv420p | Preset 10 blocked up badly in dark fades; preset 6 holds them at the same bitrate |
| Dm_Kokiri_0000 | Flat for the hand-drawn Deku Tree panels (to 58.0 s), depth fading in over the movie's own cross-fade (58.0–59.75 s) | Depth estimated on flat drawings looks wrong |

The patch (`scripts/stereo_movies/nunif.patch`) makes three changes to iw3: SVT-AV1 gets iw3's named preset as its
numeric speed level and the CRF; each output frame keeps its source frame's timestamp, so the game's movie clock
finds it; and PyAV 18 works.

## Licenses

| Part | License | Notes |
|---|---|---|
| iw3 / nunif | MIT | Downloaded by `setup`; the patch is under the same license |
| Depth Anything 3 mono (`DA3MONO-LARGE`) and its code | Apache 2.0 | Downloaded by iw3 on first use |
| iw3's own weights (inpainting, depth anti-aliasing) | Published with nunif (MIT) | Downloaded by iw3 on first use |
| TransNetV2 (scene detection) | MIT | Downloaded by iw3 on first use |
| PyAV wheels | Include FFmpeg under the GPL | Installed by `setup` |

Not used, and not to be switched to: iw3's Depth Anything V2 and Video Depth Anything models, which are
non-commercial (CC BY-NC 4.0).
