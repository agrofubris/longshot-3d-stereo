// Stereo 3D hotkeys' tests, on the fake game (Longshot.exe mod test game/mods/stereo-keys; cargo test -p modtool runs
// them too): the rules of steps.ts (each key's next value, its ends, Auto's trim, the text shown, a held key's repeats),
// the keys' rows on the Stereo 3D page with their F-keys, and the keys pressed with no graphics rows faulting nothing.

import type { Tests } from "longshot/testing";
import { KEYS, REPEAT_AFTER, REPEAT_EVERY, change, convStep, hudText, owed } from "../src/steps.ts";

const ON = { stereo: 5, conv: 120, trim: 100, strength: 30, hud: 0 };

export default {
  "with Stereo 3D off, no key changes anything": async (_game, assert) => {
    for (const job of Object.keys(KEYS) as (keyof typeof KEYS)[])
      assert.equal(change(job, { ...ON, stereo: 0 }), null, job);
  },

  "a fixed convergence steps about a tenth, on the row's 0.5 m steps, never to Auto": async (_game, assert) => {
    assert.deepEqual(change("convFarther", ON), { row: "stereo_conv", value: 130, text: "Convergence 13.0 m" });
    assert.deepEqual(change("convNearer", ON), { row: "stereo_conv", value: 110, text: "Convergence 11.0 m" });
    assert.equal(convStep(5, -1), 5, "0.5 m is the nearest");
    assert.equal(change("convNearer", { ...ON, conv: 5 }), null, "at the nearest, nothing to do");
    assert.equal(convStep(10, -1), 5, "a step smaller than the row's is one of the row's");
    assert.equal(convStep(500, 1), 500, "50 m is the farthest");
    assert.equal(convStep(400, 1), 440);
    for (let v = 5; v <= 500; v += 5) {
      const up = convStep(v, 1), down = convStep(v, -1);
      assert.ok(up % 5 === 0 && down % 5 === 0 && up >= v && down <= v && down >= 5, `from ${v}: ${down}, ${up}`);
    }
  },

  "at Auto, the convergence keys trim Auto's distance 5 % a step, 50 to 200": async (_game, assert) => {
    const auto = { ...ON, conv: 0 };
    assert.deepEqual(change("convNearer", auto), { row: "stereo_conv_trim", value: 95, text: "Auto convergence trim 95 %" });
    assert.deepEqual(change("convFarther", auto), { row: "stereo_conv_trim", value: 105, text: "Auto convergence trim 105 %" });
    assert.equal(change("convNearer", { ...auto, trim: 50 }), null);
    assert.equal(change("convFarther", { ...auto, trim: 200 }), null);
  },

  "the eye separation steps 0.5 %, 0.5 to 10": async (_game, assert) => {
    assert.deepEqual(change("sepMore", ON), { row: "stereo_strength", value: 35, text: "Eye separation 3.5 %" });
    assert.deepEqual(change("sepLess", ON), { row: "stereo_strength", value: 25, text: "Eye separation 2.5 %" });
    assert.equal(change("sepLess", { ...ON, strength: 5 }), null);
    assert.equal(change("sepMore", { ...ON, strength: 100 }), null);
  },

  "the HUD's depth steps 0.5 %, from 5 % in front of the screen to 5 % behind": async (_game, assert) => {
    assert.deepEqual(change("hudNearer", ON), { row: "stereo_hud", value: -5, text: "HUD depth 0.5 % in front" });
    assert.deepEqual(change("hudFarther", ON), { row: "stereo_hud", value: 5, text: "HUD depth 0.5 % behind" });
    assert.deepEqual(change("hudFarther", { ...ON, hud: -5 }), { row: "stereo_hud", value: 0, text: "HUD depth at the screen" });
    assert.equal(change("hudNearer", { ...ON, hud: -50 }), null);
    assert.equal(change("hudFarther", { ...ON, hud: 50 }), null);
    assert.equal(hudText(-35), "HUD depth 3.5 % in front");
  },

  "a held key repeats after a moment, then ten times a second": async (_game, assert) => {
    assert.equal(owed(REPEAT_AFTER - 0.01, 1), 0, "not before the first repeat");
    assert.equal(owed(REPEAT_AFTER, 1), 1, "the first repeat");
    assert.equal(owed(REPEAT_AFTER, 2), 0, "made already");
    assert.equal(owed(REPEAT_AFTER + 3 * REPEAT_EVERY, 2), 3);
    assert.equal(owed(REPEAT_AFTER + 1, 1), 11, "a second of repeats");
  },

  "the keys are rows of the Stereo 3D page, on F5, F6, F3, F4, F9 and F10": async (game, assert) => {
    await game.frames(1);
    const want: [string, string][] = [["stereo_key_conv_nearer", "F5"], ["stereo_key_conv_farther", "F6"],
      ["stereo_key_sep_less", "F3"], ["stereo_key_sep_more", "F4"], ["stereo_key_hud_nearer", "F9"],
      ["stereo_key_hud_farther", "F10"]];
    for (const [id, key] of want) {
      const v = game.setting(id) as unknown;   // (a keybind: its key's name, or { key, pad })
      const name = typeof v === "string" ? v : (v as { key?: string } | null)?.key;
      assert.equal(name, key, `${id}'s key: ${JSON.stringify(v)}`);
      const row = game.menuRow(id);
      assert.ok(row && row.tab === "graphics" && row.section === "stereo" && row.presetExempt, `${id}'s row`);
    }
  },

  "pressing and holding the keys with no stereo rows faults nothing": async (game, assert) => {
    for (const key of ["F5", "F6", "F3", "F4", "F9", "F10"]) {
      game.input.holdKey(key);
      await game.frames(40);
      game.input.releaseKey(key);
      await game.frames(2);
    }
    assert.deepEqual(game.faults, [], "no fault");
    assert.ok(!game.logs.some((l) => l.level === "error"), game.logs.map((l) => l.text).join("\n"));
  },
} satisfies Tests;
