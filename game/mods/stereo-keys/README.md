# Stereo 3D hotkeys (`system/stereo-keys`)

A system mod.

Keys that change the stereo 3D while playing, each step shown for a moment at the top of the screen and kept as a
change in the Insert menu would be:

| Key | Does |
|---|---|
| F5 | Convergence nearer: a fixed distance about a tenth nearer; at Auto, the Auto convergence trim 5 % nearer |
| F6 | Convergence farther: the same, farther |
| F3 | Eye separation 0.5 % less |
| F4 | Eye separation 0.5 % more |
| F9 | HUD nearer: the HUD depth 0.5 % nearer, to 5 % in front of the screen at most |
| F10 | HUD farther: the same, farther, to 5 % behind |

Holding a key repeats it, after 0.4 s, ten times a second. With Stereo 3D off the keys do nothing. Each key is a row
of the Stereo 3D page (Graphics), where it can be rebound or cleared.

## How

The keys are actions (`longshot/input`) on the mod's keybind settings. A step reads the graphics mod's rows
(`stereo`, `stereo_conv`, `stereo_conv_trim`, `stereo_strength`, `stereo_hud`, through mod.toml's `reads`), works out the next value
(`src/steps.ts`), and sets it with `longshot/settings-host`'s `set`, as the menu does: the settings file keeps it and
the renderer takes it at once. The Auto convergence trim scales the distance Auto chooses (the renderer's
`vk_stereo_eyes.cpp`, `conv_trim`).

The keys are plain F-keys, the 3D Vision layout without its Ctrl: Ctrl is the game's LS key by default (a dialogue
box's Hide), so Ctrl+F5 would press it too, and F8 opens the mod inspector. F10 is also the Insert menu's way back from a mod's
theme that cannot be read, a key of the menu's own: the keys' actions never fire while the menu has the input.

## Tests

`Longshot.exe mod test` in this folder, or `cargo test -p modtool the_stereo_keys_pass_their_tests`.
