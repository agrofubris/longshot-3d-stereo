// Stereo 3D hotkeys' rules, with no game: which setting a key changes, its next value, the text shown, and when a held
// key repeats. The graphics mod's rows (game/mods/graphics/mod.toml), as their stored integers:
//
// - stereo: 0 Off (the keys do nothing), else a packing.
// - stereo_conv: 0 Auto, else the distance at the screen in tenths of a metre, 5 to 500 in steps of 5.
// - stereo_conv_trim: Auto's distance in percent, 50 to 200 in steps of 5 (100: as Auto chooses).
// - stereo_strength: the eye separation in tenths of a percent of the width, 5 to 100 in steps of 5.
// - stereo_hud: the HUD's depth in tenths of a percent of the width, -50 (in front of the screen) to 50 (behind) in steps
//   of 5, 0 at the screen.

/** The keybind settings, each a key's job. */
export const KEYS = {
  convNearer: "stereo_key_conv_nearer",
  convFarther: "stereo_key_conv_farther",
  sepLess: "stereo_key_sep_less",
  sepMore: "stereo_key_sep_more",
  hudNearer: "stereo_key_hud_nearer",
  hudFarther: "stereo_key_hud_farther",
} as const;

export type Job = keyof typeof KEYS;

/** The graphics mod's rows the keys read and change. */
export const ROWS = {
  stereo: "stereo",
  conv: "stereo_conv",
  trim: "stereo_conv_trim",
  strength: "stereo_strength",
  hud: "stereo_hud",
} as const;

/** The rows' values now (the stored integers). */
export interface Now {
  stereo: number;
  conv: number;
  trim: number;
  strength: number;
  hud: number;
}

/** A change to make: the row, its new value, and the text to show. */
export interface Change {
  row: string;
  value: number;
  text: string;
}

/** A held key: its first repeat after this long, then one each [`REPEAT_EVERY`], seconds. */
export const REPEAT_AFTER = 0.4;
export const REPEAT_EVERY = 0.1;

/** A fixed convergence's step: a tenth of the distance, at least one of the row's steps (0.5 m). */
const CONV_RATIO = 1.1;

const onStep = (v: number, step: number): number => Math.round(v / step) * step;
const clamp = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));

/** A row's value as a number of its own: anything else reads as `otherwise`. */
export function num(v: unknown, otherwise: number): number {
  return typeof v === "number" && Number.isFinite(v) ? v : otherwise;
}

/** The fixed convergence one step nearer (`dir` -1) or farther (1): about a tenth, on the row's steps, never Auto. */
export function convStep(conv: number, dir: -1 | 1): number {
  const from = clamp(onStep(conv, 5), 5, 500);
  let to = clamp(onStep(dir > 0 ? from * CONV_RATIO : from / CONV_RATIO, 5), 5, 500);
  if (to === from) to = clamp(from + 5 * dir, 5, 500);
  return to;
}

/** The HUD's depth as shown: at the screen, or how far in front of it or behind, in percent of the width. */
export function hudText(hud: number): string {
  if (hud === 0) return "HUD depth at the screen";
  return `HUD depth ${(Math.abs(hud) / 10).toFixed(1)} % ${hud < 0 ? "in front" : "behind"}`;
}

/** The change a key's press makes, or null when it makes none (stereo off, or the row at its end already). */
export function change(job: Job, now: Now): Change | null {
  if (!(now.stereo > 0)) return null;
  if (job === "convNearer" || job === "convFarther") {
    const dir = job === "convNearer" ? -1 : 1;
    if (now.conv <= 0) {
      const from = clamp(onStep(now.trim, 5), 50, 200);
      const to = clamp(from + 5 * dir, 50, 200);
      return to === from ? null : { row: ROWS.trim, value: to, text: `Auto convergence trim ${to} %` };
    }
    const from = clamp(onStep(now.conv, 5), 5, 500);
    const to = convStep(from, dir);
    return to === from ? null : { row: ROWS.conv, value: to, text: `Convergence ${(to / 10).toFixed(1)} m` };
  }
  if (job === "hudNearer" || job === "hudFarther") {
    const dir = job === "hudNearer" ? -1 : 1;   // (below 0: in front of the screen)
    const from = clamp(onStep(now.hud, 5), -50, 50);
    const to = clamp(from + 5 * dir, -50, 50);
    return to === from ? null : { row: ROWS.hud, value: to, text: hudText(to) };
  }
  const dir = job === "sepLess" ? -1 : 1;
  const from = clamp(onStep(now.strength, 5), 5, 100);
  const to = clamp(from + 5 * dir, 5, 100);
  return to === from ? null : { row: ROWS.strength, value: to, text: `Eye separation ${(to / 10).toFixed(1)} %` };
}

/** A held key's repeats: how many steps are owed after it was held `held` seconds, `made` of them made already (the
 *  press itself is one). */
export function owed(held: number, made: number): number {
  if (!(held >= REPEAT_AFTER)) return 0;
  const due = 2 + Math.floor((held - REPEAT_AFTER) / REPEAT_EVERY + 1e-9);   // (the press, then the repeats)
  return Math.max(0, due - made);
}
