// Stereo 3D hotkeys, a system mod: keys that change the stereo 3D's convergence, eye separation and HUD depth while playing, each
// step shown for a moment at the top of the screen and kept as the menu's own change would be (the graphics mod's rows,
// through longshot/settings-host's set: written to the settings file, the renderer told at once).
//
// - Convergence nearer and farther (F5, F6): a fixed Convergence about a tenth of its distance a step; at Auto, the Auto
//   convergence trim 5 % a step (Auto's distance, nearer or farther, the renderer's vk_stereo_eyes.cpp conv_trim).
// - Eye separation less and more (F3, F4): 0.5 % a step.
// - HUD nearer and farther (F9, F10): the HUD depth row 0.5 % a step, from 5 % in front of the screen to 5 % behind.
// - Holding a key repeats it (steps.ts: after 0.4 s, then ten a second). With Stereo 3D off the keys do nothing.
//
// The keys are plain F-keys, rebindable on the Stereo 3D page: Ctrl is the game's LS key by default (a dialogue's Hide),
// so the 3D Vision's Ctrl+F-keys would press it too. A key's action never fires while the Insert menu has the input.

import { action } from "longshot/input";
import { frame } from "longshot/game";
import log from "longshot/log";
import settings from "longshot/settings";
import * as host from "longshot/settings-host";
import { notify } from "longshot/ui";
import { KEYS, change, num, owed } from "./steps.ts";
import type { Job, Now } from "./steps.ts";

/** Another mod's setting (mod.toml's "reads" lists each; the types know the mod's own ids only). */
function graphics(key: string, otherwise: number): number {
  return num(settings.get(`system/graphics:${key}` as never), otherwise);
}

function now(): Now {
  return {
    stereo: graphics("stereo", 0),
    conv: graphics("stereo_conv", 0),
    trim: graphics("stereo_conv_trim", 100),
    strength: graphics("stereo_strength", 30),
    hud: graphics("stereo_hud", 0),
  };
}

/** The value each row was last set to, until the settings show it (a set settles at the next acquire phase: a repeat
 *  in between steps from it, not from the old value). */
const pending = new Map<string, number>();

function step(job: Job): void {
  const n = now();
  const ahead = (row: string, v: number): number => pending.get(row) ?? v;
  const c = change(job, {
    stereo: n.stereo,
    conv: ahead("stereo_conv", n.conv),
    trim: ahead("stereo_conv_trim", n.trim),
    strength: ahead("stereo_strength", n.strength),
    hud: ahead("stereo_hud", n.hud),
  });
  if (!c) return;
  pending.set(c.row, c.value);
  try {
    host.set(c.row, c.value).then(
      () => { if (pending.get(c.row) === c.value) pending.delete(c.row); },
      (e: unknown) => {
        pending.delete(c.row);
        log.warn(`stereo keys: ${c.row} not set to ${c.value}: ${String(e)}`);
      },
    );
  } catch (e) {
    pending.delete(c.row);
    log.warn(`stereo keys: ${c.row} not set to ${c.value}: ${String(e)}`);
    return;
  }
  notify(c.text, { key: "stereo-keys", seconds: 1.5 });
}

interface Held {
  job: Job;
  act: ReturnType<typeof action>;
  /** Seconds it has been held, and the steps made in that time (the press one). */
  time: number;
  made: number;
}

const held: Held[] = (Object.keys(KEYS) as Job[]).map((job) => {
  const act = action(KEYS[job]);
  const h: Held = { job, act, time: 0, made: 0 };
  act.pressed.on(() => {
    h.time = 0;
    h.made = 1;
    step(job);
  });
  return h;
});

frame.on((e) => {
  for (const h of held) {
    if (!h.act.held()) {
      h.made = 0;
      continue;
    }
    if (h.made === 0) continue;   // (held before its press was seen: the press starts it)
    h.time += e.dt;
    for (let i = owed(h.time, h.made); i > 0; i--, h.made++) step(h.job);
  }
});
