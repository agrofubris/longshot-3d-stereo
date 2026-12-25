//! (stereo port) The launcher: before each start, a window of the game's main settings (Display, Stereo 3D with the 3D
//! cutscene movies, Controls, Gameplay) in the launcher's panels, then Play. A person looking (the builder's windows),
//! the profile's `"launcher"` not `false` ("Show this window at every start"), or Shift held as Longshot starts.
//!
//! The rows are the game's own settings, read from their mods' declarations in the builder's tree
//! (`game/mods/<mod>/mod.toml`: label, help, choices, range, default), each at the value the profile's
//! `settings/settings.toml` holds (a setting with no line there is at its default: build_driver::play::settings). Play
//! writes the rows the player changed into that file, under their mod's table and as the game writes them
//! (docs/dev/reference/profiles.md, "The settings file": a choice by its label's name, a toggle true or false, a number a
//! number, a size `WxH`), the rest of the file kept as it is; the game is not running then (one copy per profile:
//! single.rs). A row left alone is not written, so a value the Quality preset or the game's own menu set stays theirs.
//! The 3D cutscene movies' choice is the profile's (`"stereo_movies"`, stereo_movies.rs), and so are the launcher's own.
//!
//! It speaks English or Spanish (the header's ES | EN button; kept in the profile, [`LANGUAGE_KEY`]). The settings' names,
//! choices and help are the game menu's own Spanish ([`MENU_SPANISH`]), so both say the same; the launcher's own words are
//! here, in stereo_movies.rs and in the window's windows.slint.

use std::path::{Path, PathBuf};

/// profile.json's key: `false` hides the launcher at a start (Shift as Longshot starts shows it again).
pub const SHOW_KEY: &str = "launcher";

/// profile.json's key: the launcher's language, `"es"` or `"en"`, once the player swapped it (none: Spanish when the game's
/// language is).
pub const LANGUAGE_KEY: &str = "launcher_language";

/// The game menu's Spanish, in the tree: an English text to the Spanish one.
const MENU_SPANISH: &str = "game/mods/menu/strings/es.json";

/// A tab: its name, a sentence, and its rows as (the mod's folder under game/mods, the setting's id).
type TabSpec = (&'static str, &'static str, &'static [(&'static str, &'static str)]);

/// The tabs.
const TABS: [TabSpec; 4] = [
    (
        "Display",
        "How the game's window is shown. The game's menu has the rest of its graphics settings.",
        &[
            ("graphics", "fullscreen"),
            ("graphics", "fullscreen_mode"),
            ("graphics", "output_res"),
            ("graphics", "vsync"),
            ("graphics", "frame_rate_cap"),
            ("graphics", "frame_rate_cap_custom"),
            ("graphics", "quality_preset"),
        ],
    ),
    (
        "Stereo 3D",
        "",
        &[
            ("graphics", "stereo"),
            ("graphics", "stereo_strength"),
            ("graphics", "stereo_full_view"),
            ("graphics", "stereo_conv"),
            ("graphics", "stereo_wide_shots"),
            ("graphics", "stereo_hud"),
            ("graphics", "stereo_text_float"),
            ("graphics", "stereo_headset_size"),
            ("graphics", "stereo_headset_distance"),
        ],
    ),
    (
        "Controls",
        "Your controller and mouse. Each button's binding is in the game's menu, Controls.",
        &[
            ("controls", "layout_preset"),
            ("controls", "button_prompts"),
            ("controls", "mouse_camera"),
            ("controls", "mouse_sensitivity"),
            ("controls", "camera_speed"),
            ("controls", "invert_camera_x"),
            ("controls", "invert_camera_y"),
            ("controls", "vibration"),
            ("controls", "motion_controls"),
        ],
    ),
    (
        "Gameplay",
        "How a start begins. Any cutscene can also be skipped by holding the button the game shows.",
        &[("skip-title", "skip_title_screen"), ("skip-title", "skip_opening")],
    ),
];

/// The tabs' names and sentences in Spanish, in [`TABS`]' order.
const TABS_SPANISH: [(&str, &str); 4] = [
    ("Pantalla", "Cómo se muestra la ventana del juego. El resto de los ajustes gráficos está en el menú del juego."),
    ("3D estereoscópico", ""),
    ("Controles", "Tu mando y tu ratón. La asignación de cada botón está en el menú del juego, en Controles."),
    (
        "Juego",
        "Cómo empieza cada partida. Las cinemáticas también se saltan manteniendo pulsado el botón que muestra el juego.",
    ),
];

/// The output sizes offered besides the game's own and the one the profile has.
const SIZES: [(u32, u32); 6] = [(1280, 720), (1600, 900), (1920, 1080), (2560, 1440), (3440, 1440), (3840, 2160)];

/// A setting as its mod declares it, as far as the launcher needs it.
#[derive(Clone, Debug, PartialEq)]
pub struct Decl {
    /// Its mod's id (`system/graphics`): its table in settings.toml.
    pub mod_id: String,
    /// Its id: its key in that table.
    pub key: String,
    /// Its name and help, as the menu's.
    pub label: String,
    pub help: String,
    pub kind: Kind,
}

/// How a setting is chosen and written.
#[derive(Clone, Debug, PartialEq)]
pub enum Kind {
    /// true or false.
    Toggle { default: bool },
    /// One of its options: `labels` in the order of their values (`first` and on), as the game reads them
    /// (api::manifest::setting); `shown` the indexes a player may pick, in the order the menu lists them; written by its
    /// name (`names`, the game's own) or, when the game keeps a number, by its value.
    Choice { labels: Vec<String>, names: Option<Vec<String>>, first: i64, shown: Vec<usize>, default: usize },
    /// A number.
    Slider { min: i32, max: i32, step: i32, default: i32, unit: String, default_text: String },
    /// An output size, written `WxH`; its first choice the game's own (no line).
    Size { game: String },
}

/// The settings a mod declares that the launcher can show: those of `table`'s `[[settings]]` with a type it knows
/// (not a list of this PC's: a monitor, a device, an aspect), `mod_id` from its `id`; the whole help, for the help box.
pub fn decls_of(text: &str) -> Result<Vec<Decl>, String> {
    let doc: toml::Table = toml::from_str(text).map_err(|e| e.to_string())?;
    let mod_id = doc.get("id").and_then(|v| v.as_str()).ok_or("no id")?.to_string();
    let mut out = Vec::new();
    for s in doc.get("settings").and_then(|v| v.as_array()).into_iter().flatten() {
        let Some(s) = s.as_table() else { continue };
        let text = |k: &str| s.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string();
        let int = |k: &str, d: i64| s.get(k).and_then(|v| v.as_integer()).unwrap_or(d);
        let key = text("id");
        let kind = match text("type").as_str() {
            "toggle" => Kind::Toggle { default: s.get("default").and_then(|v| v.as_bool()).unwrap_or(false) },
            "choice" if text("codec") == "size" => {
                let labels = s.get("options").and_then(|v| v.as_array());
                let game = labels.and_then(|l| l.first()).and_then(option_label).unwrap_or("Game's").to_string();
                Kind::Size { game }
            }
            "choice" if s.get("choicesFrom").is_none() => match choice_of(s) {
                Some(kind) => kind,
                None => continue,
            },
            "slider" => Kind::Slider {
                min: int("min", 0) as i32,
                max: int("max", 100) as i32,
                step: int("step", 1).max(1) as i32,
                default: int("default", 0) as i32,
                unit: text("unit"),
                default_text: text("defaultText"),
            },
            _ => continue,
        };
        if key.is_empty() {
            continue;
        }
        out.push(Decl { mod_id: mod_id.clone(), key, label: text("label"), help: text("help"), kind });
    }
    Ok(out)
}

/// An option's label: the text itself, or a table's `label` (Longshot 4.2's `{ label, hint, value, hidden }`).
fn option_label(v: &toml::Value) -> Option<&str> {
    v.as_str().or_else(|| v.as_table().and_then(|t| t.get("label")).and_then(|l| l.as_str()))
}

/// A choice setting as the game reads it: its declaration through the game's own reader (api's manifest::setting and
/// settings::decl), so options as tables, their values and `first`, the order shown and the options a player never
/// picks (Layout preset's Custom) are the menu's. None for one the game's reader refuses, or with no option.
fn choice_of(s: &toml::Table) -> Option<Kind> {
    let json = serde_json::to_value(s).ok()?;
    let spec = api::manifest::setting::read(&json, true).ok()?;
    let d = api::settings::decl::decl_of(&spec);
    let api::settings::SettingKind::Choice { choices, .. } = &d.kind else { return None };
    let labels: Vec<String> = choices.iter().map(|c| (*c).to_string()).collect();
    let n = labels.len();
    if n == 0 {
        return None;
    }
    let first = d.native.first;
    let order: Vec<usize> = if d.native.shown_order.is_empty() {
        (0..n).collect()
    } else {
        d.native.shown_order.iter().filter_map(|&i| usize::try_from(i).ok()).filter(|&i| i < n).collect()
    };
    let shown: Vec<usize> = order.into_iter().filter(|&i| !d.native.not_pickable.contains(&(first + i as i64))).collect();
    let default = match d.default {
        api::settings::SettingValue::Int(i) => usize::try_from(i).unwrap_or(0).min(n - 1),
        _ => 0,
    };
    Some(Kind::Choice { labels, names: d.choice_names(), first, shown, default })
}

/// A size's text (`1920x1080`) as its numbers.
fn size_of(text: &str) -> Option<(u32, u32)> {
    let (w, h) = text.trim().split_once(['x', 'X'])?;
    Some((w.trim().parse().ok()?, h.trim().parse().ok()?))
}

/// A row of the launcher for `d`, at the value `now` (its line in settings.toml; None: its default). A Size's choices
/// are the game's own, [`SIZES`] and the profile's own size; its value the index.
pub fn row_of(d: &Decl, now: Option<&toml_edit::Item>) -> ui::LauncherRow {
    let key = format!("{}:{}", d.mod_id, d.key);
    let mut row = ui::LauncherRow { key, label: d.label.clone(), help: d.help.clone(), ..ui::LauncherRow::default() };
    match &d.kind {
        Kind::Toggle { default } => {
            row.kind = ui::RowKind::Toggle;
            row.value = i32::from(now.and_then(|v| v.as_bool()).unwrap_or(*default));
        }
        Kind::Choice { labels, names, first, shown, default } => {
            row.kind = ui::RowKind::Choice;
            // (the file's option: by its name as the game writes it, or by its value where the game keeps a number)
            let named = now.and_then(|v| v.as_str()).and_then(|n| {
                let names = names.clone().unwrap_or_else(|| labels.iter().map(|l| api::settings::choice_name(l)).collect());
                names.iter().position(|x| x == n)
            });
            let numbered = now
                .and_then(|v| v.as_integer())
                .and_then(|n| usize::try_from(n - first).ok())
                .filter(|&i| i < labels.len());
            let at = named.or(numbered).unwrap_or(*default);
            // (an option a player never picks, held by the file, stays shown: Play leaves the line as it was)
            let mut list = shown.clone();
            if !list.contains(&at) {
                list.push(at);
            }
            row.choices = list.iter().map(|&i| labels[i].clone()).collect();
            row.value = list.iter().position(|&i| i == at).unwrap_or(0) as i32;
        }
        Kind::Slider { min, max, step, default, unit, default_text } => {
            row.kind = ui::RowKind::Slider;
            (row.min, row.max, row.step, row.default) = (*min, *max, *step, *default);
            row.suffix = match unit.as_str() {
                "%" => "%".into(),
                "" => String::new(),
                u => format!(" {u}"),
            };
            row.default_text = default_text.clone();
            let n = now.and_then(|v| v.as_integer()).map(|n| n as i32).unwrap_or(*default);
            row.value = n.clamp(*min, (*max).max(*min));
        }
        Kind::Size { game } => {
            row.kind = ui::RowKind::Choice;
            let mut sizes: Vec<(u32, u32)> = SIZES.to_vec();
            let had = now.and_then(|v| v.as_str()).and_then(size_of);
            if let Some(s) = had
                && !sizes.contains(&s)
            {
                sizes.push(s);
                sizes.sort();
            }
            row.choices = std::iter::once(game.clone()).chain(sizes.iter().map(|(w, h)| format!("{w}x{h}"))).collect();
            row.value = had.and_then(|s| sizes.iter().position(|x| *x == s)).map_or(0, |i| i as i32 + 1);
        }
    }
    row
}

/// The value `v` of row `d` as settings.toml holds it: None for a size at the game's own (its line taken out).
pub fn file_value(d: &Decl, row: &ui::LauncherRow, v: i32) -> Option<toml_edit::Value> {
    match &d.kind {
        Kind::Toggle { .. } => Some((v != 0).into()),
        Kind::Choice { labels, names, first, .. } => {
            let label = row.choices.get(v.max(0) as usize)?;
            let i = labels.iter().position(|l| l == label)?;
            Some(match names {
                Some(names) => names[i].clone().into(),
                None => (first + i as i64).into(),
            })
        }
        Kind::Slider { .. } => Some(i64::from(v).into()),
        Kind::Size { .. } => (v > 0).then(|| row.choices.get(v as usize).cloned().unwrap_or_default().into()),
    }
}

/// The settings file's text with `changes` (each a setting and its new value: None takes its line out) put in, the rest
/// as it was; a mod's table made when it has none.
pub fn edited(text: &str, changes: &[(&Decl, Option<toml_edit::Value>)]) -> Result<String, String> {
    let mut doc: toml_edit::DocumentMut = text.parse().map_err(|e: toml_edit::TomlError| e.to_string())?;
    for (d, value) in changes {
        if !doc.contains_key(&d.mod_id) {
            doc.insert(&d.mod_id, toml_edit::Item::Table(toml_edit::Table::new()));
        }
        let Some(table) = doc.get_mut(&d.mod_id).and_then(|t| t.as_table_like_mut()) else {
            return Err(format!("[\"{}\"] is not a table", d.mod_id));
        };
        match value {
            Some(v) => {
                table.insert(&d.key, toml_edit::Item::Value(v.clone()));
            }
            None => {
                table.remove(&d.key);
            }
        }
    }
    Ok(doc.to_string())
}

/// The tabs as the launcher shows them: the tree's declarations of [`TABS`]' rows (a row whose mod or setting is not
/// there is left out), each at `file`'s value. With the declarations, by each row's key.
pub fn tabs(tree: &Path, file: &toml_edit::DocumentMut) -> (Vec<ui::LauncherTab>, Vec<Decl>) {
    let mut by_folder: std::collections::HashMap<&str, Vec<Decl>> = std::collections::HashMap::new();
    let mut all = Vec::new();
    let mut out = Vec::new();
    for (name, blurb, picks) in TABS {
        let mut rows = Vec::new();
        for (folder, key) in picks {
            let decls = by_folder.entry(folder).or_insert_with(|| {
                std::fs::read_to_string(tree.join("game/mods").join(folder).join("mod.toml"))
                    .ok()
                    .and_then(|t| decls_of(&t).ok())
                    .unwrap_or_default()
            });
            let Some(d) = decls.iter().find(|d| d.key == *key) else { continue };
            let now = file.get(&d.mod_id).and_then(|t| t.as_table_like()).and_then(|t| t.get(&d.key));
            rows.push(row_of(d, now));
            all.push(d.clone());
        }
        if !rows.is_empty() {
            out.push(ui::LauncherTab { name: name.into(), blurb: blurb.into(), rows });
        }
    }
    (out, all)
}

/// `tabs` in Spanish, the same rows and values in the same order: the tabs' own words from [`TABS_SPANISH`], the settings'
/// from `menu`, the game menu's (a text it does not have, such as a brand's name or a number, stays as it is).
pub fn in_spanish(tabs: &[ui::LauncherTab], menu: &std::collections::HashMap<String, String>) -> Vec<ui::LauncherTab> {
    let say = |t: &String| menu.get(t).filter(|s| !s.is_empty()).unwrap_or(t).clone();
    tabs.iter()
        .map(|tab| {
            let own = TABS.iter().position(|t| t.0 == tab.name).map(|i| TABS_SPANISH[i]);
            let (name, blurb) = own.unwrap_or((&tab.name, &tab.blurb));
            let rows = tab.rows.iter().map(|r| ui::LauncherRow {
                label: say(&r.label),
                help: say(&r.help),
                choices: r.choices.iter().map(say).collect(),
                default_text: say(&r.default_text),
                ..r.clone()
            });
            ui::LauncherTab { name: name.into(), blurb: blurb.into(), rows: rows.collect() }
        })
        .collect()
}

/// Whether the launcher opens in Spanish: the profile's own choice (`kept`), else the game's language in its settings.
fn opens_in_spanish(kept: Option<&str>, file: &toml_edit::DocumentMut) -> bool {
    let game = file.get("system/interface").and_then(|t| t.as_table_like()).and_then(|t| t.get("game_language"));
    kept.or(game.and_then(|v| v.as_str())).is_some_and(|code| code == "es" || code.starts_with("es-"))
}

/// What the launcher came to.
#[derive(Debug, PartialEq, Eq)]
pub enum Launched {
    /// Play (or no launcher this start): the start goes on.
    Play,
    /// Closed: nothing starts.
    Closed,
}

/// `LONGSHOT_LAUNCHER=1`: the launcher before `longshot-builder game`'s start too (a start script's: the stereo port's
/// play41.cmd), which shows no window otherwise (tools and tests start the game with it).
pub const GAME_VAR: &str = "LONGSHOT_LAUNCHER";

/// The launcher before a start (see the module's doc): `version` the version folder, `profile` the profile's folder and
/// `p` its profile (its 3D movies' choice and the launcher's own updated and written when changed), `game` the game
/// folder this profile plays when one is built (the 3D movies' state is read there). `asked`: shown whatever this run's
/// output is (`game` with [`GAME_VAR`]), else only to a person looking at the builder's windows.
pub fn before_play(
    version: &Path,
    profile: &Path,
    p: &mut build_driver::play::Profile,
    game: Option<&Path>,
    asked: bool,
) -> Launched {
    if !asked && !crate::output::chosen().windows() {
        return Launched::Play;
    }
    let shown = p.file.raw(SHOW_KEY).is_none_or(|v| v.get() != "false");
    if !shown && !build_core::shift_held() {
        return Launched::Play;
    }
    let Ok(tree) = build_driver::layout::tree_root(None, build_driver::env) else { return Launched::Play };
    let settings_path = build_driver::play::settings(profile);
    let text = std::fs::read_to_string(&settings_path).unwrap_or_default();
    let file: toml_edit::DocumentMut = text.parse().unwrap_or_default();
    let (tabs, decls) = tabs(&tree, &file);
    if tabs.is_empty() {
        return Launched::Play;
    }
    let movies_settings = tree.join("scripts/stereo_movies/movies.json");
    let (done, total) = crate::stereo_movies::count(game, &movies_settings);
    let menu: std::collections::HashMap<String, String> = std::fs::read_to_string(tree.join(MENU_SPANISH))
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or_default();
    let spanish = ui::LauncherTexts {
        tabs: in_spanish(&tabs, &menu),
        movies_status: crate::stereo_movies::status_text_spanish(p.stereo_movies, done, total),
        movies_short: match (p.stereo_movies, done, total) {
            (_, d, t) if t > 0 && d >= t => format!("Las {t} en 3D"),
            (false, 0, _) => "Desactivado".into(),
            (_, d, t) => format!("{d} de {t} en 3D{}", if p.stereo_movies { ", resto al jugar" } else { "" }),
        },
        movies_conditions: crate::stereo_movies::CONDITIONS_SPANISH.into(),
    };
    let opened_in_spanish = opens_in_spanish(p.file.string(LANGUAGE_KEY).as_deref(), &file);
    let ask = ui::Launcher {
        tabs,
        spanish: Some(spanish),
        in_spanish: opened_in_spanish,
        version: version_text(game).unwrap_or_else(crate::after::shown_version),
        game_file: p
            .game_in(profile)
            .and_then(|g| g.file_name().map(|n| n.to_string_lossy().into_owned()))
            .unwrap_or_default(),
        stereo_key: "system/graphics:stereo".into(),
        movies_offered: cfg!(windows) && movies_settings.is_file(),
        movies_on: p.stereo_movies,
        movies_status: crate::stereo_movies::status_text(p.stereo_movies, done, total),
        movies_short: match (p.stereo_movies, done, total) {
            (_, d, t) if t > 0 && d >= t => format!("All {t} in 3D"),
            (false, 0, _) => "Off".into(),
            (_, d, t) => format!("{d} of {t} in 3D{}", if p.stereo_movies { ", rest at Play" } else { "" }),
        },
        movies_conditions: crate::stereo_movies::CONDITIONS.into(),
        show_at_start: shown,
    };
    let answer = match crate::after::ui().launcher(&ask) {
        Ok(Some(a)) => a,
        Ok(None) => return Launched::Closed,
        Err(_) => return Launched::Play,
    };
    // (the window's other uses after it: a build's progress, the 3D movies, from their first step)
    crate::after::ui().again();
    if !answer.changed.is_empty() {
        let rows: Vec<ui::LauncherRow> = ask.tabs.iter().flat_map(|t| t.rows.iter().cloned()).collect();
        let changes: Vec<(&Decl, Option<toml_edit::Value>)> = answer
            .changed
            .iter()
            .filter_map(|(key, v)| {
                let i = rows.iter().position(|r| r.key == *key)?;
                let d = decls.get(i)?;
                Some((d, file_value(d, &rows[i], *v)))
            })
            .collect();
        match edited(&text, &changes) {
            Ok(new) => {
                let written = settings_path
                    .parent()
                    .map_or(Ok(()), std::fs::create_dir_all)
                    .and_then(|()| write_whole(&settings_path, &new));
                match written {
                    Ok(()) => crate::output::log(format!("launcher: {} settings written", changes.len())),
                    Err(e) => {
                        crate::output::log(format!("launcher: {} could not be written: {e}", settings_path.display()))
                    }
                }
            }
            Err(e) => crate::output::log(format!(
                "launcher: {} is not TOML the launcher can edit ({e})",
                settings_path.display()
            )),
        }
    }
    let mut changed = false;
    if let Some(on) = answer.movies {
        p.stereo_movies = on;
        changed = true;
    }
    if answer.in_spanish != opened_in_spanish {
        let code = if answer.in_spanish { "\"es\"" } else { "\"en\"" };
        p.file.put(LANGUAGE_KEY, serde_json::value::RawValue::from_string(code.into()).expect("JSON"));
        changed = true;
    }
    if answer.show_at_start != shown {
        if answer.show_at_start {
            p.file.remove(SHOW_KEY);
        } else {
            p.file.put(SHOW_KEY, serde_json::value::RawValue::from_string("false".into()).expect("JSON"));
        }
        changed = true;
    }
    if changed {
        let _lock = launcher_profile::edit_lock(profile);
        if let Err(e) = p.write(profile) {
            crate::output::log(format!("launcher: the profile could not be written: {e}"));
        }
    }
    let _ = version;
    Launched::Play
}

/// The game folder's version as the start-up screen says it (`v4.1.0-stereo-14-g28361e7ea` is `v4.1.0 stereo`), from
/// its longshot_version.txt; None when there is none.
fn version_text(game: Option<&Path>) -> Option<String> {
    let text = std::fs::read_to_string(game?.join("longshot_version.txt")).ok()?;
    let v = text.lines().find_map(|l| l.strip_prefix("version="))?.trim();
    Some(match v.split_once("-stereo") {
        Some((base, _)) => format!("{base} stereo"),
        None => v.to_string(),
    })
}

/// `text` as `path` whole: written beside it, then moved over it (the game's own way with the file).
fn write_whole(path: &Path, text: &str) -> std::io::Result<()> {
    let tmp = PathBuf::from(format!("{}.launcher-tmp", path.display()));
    std::fs::write(&tmp, text.as_bytes())?;
    std::fs::rename(&tmp, path).inspect_err(|_| {
        let _ = std::fs::remove_file(&tmp);
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const MOD: &str = r#"
id = "system/graphics"
[[settings]]
id = "fullscreen"
type = "toggle"
label = "Fullscreen"
help = "Fills the screen. Applies at once."
[[settings]]
id = "stereo"
type = "choice"
options = ["Off", "Side by side", "Side by side (full)", "Interlaced (reversed)"]
default = 0
label = "Stereo 3D"
[[settings]]
id = "stereo_conv"
type = "slider"
min = 0
max = 500
step = 5
default = 0
defaultText = "Auto"
unit = "m"
label = "Convergence"
[[settings]]
id = "output_res"
type = "choice"
options = ["Game's (2048x1152)"]
choicesFrom = "outputSizes"
codec = "size"
label = "Output resolution"
[[settings]]
id = "gpu_device"
type = "choice"
options = ["Auto"]
choicesFrom = "devices"
label = "GPU device"
"#;

    fn decl(key: &str) -> Decl {
        decls_of(MOD).unwrap().into_iter().find(|d| d.key == key).unwrap()
    }

    /// A mod's declarations: toggles, choices, sliders and the output size; a list of this PC's (a device) left out;
    /// the help cut to its first sentence.
    #[test]
    fn the_launcher_reads_the_settings_its_rows_can_show() {
        let d = decls_of(MOD).unwrap();
        let keys: Vec<&str> = d.iter().map(|d| d.key.as_str()).collect();
        assert_eq!(keys, ["fullscreen", "stereo", "stereo_conv", "output_res"]);
        assert!(d.iter().all(|d| d.mod_id == "system/graphics"));
        assert_eq!(d[0].help, "Fills the screen. Applies at once.", "the whole help: the launcher's help box shows it");
        assert!(matches!(d[3].kind, Kind::Size { .. }));
    }

    /// Each row opens at the file's value, by the choice's name as the game writes it; with no line, at its default.
    #[test]
    fn a_row_opens_at_the_files_value_or_its_default() {
        let file: toml_edit::DocumentMut =
            "[\"system/graphics\"]\nfullscreen = true\nstereo = \"side-by-side-full\"\noutput_res = \"1920x1080\"\n"
                .parse()
                .unwrap();
        let t = file["system/graphics"].as_table().unwrap();
        let stereo = row_of(&decl("stereo"), t.get("stereo"));
        assert_eq!(
            (stereo.kind, stereo.value, stereo.shown(stereo.value).as_str()),
            (ui::RowKind::Choice, 2, "Side by side (full)")
        );
        assert_eq!(row_of(&decl("fullscreen"), t.get("fullscreen")).value, 1);
        let conv = row_of(&decl("stereo_conv"), None);
        assert_eq!((conv.value, conv.shown(0).as_str(), conv.shown(50).as_str()), (0, "Auto", "50 m"));
        let size = row_of(&decl("output_res"), t.get("output_res"));
        assert_eq!(size.choices[0], "Game's (2048x1152)");
        assert_eq!(size.shown(size.value), "1920x1080");
        let odd: toml_edit::DocumentMut = "[\"system/graphics\"]\noutput_res = \"1366x768\"\n".parse().unwrap();
        let size = row_of(&decl("output_res"), odd["system/graphics"].get("output_res"));
        assert_eq!(size.shown(size.value), "1366x768", "the profile's own size kept among the choices");
        assert_eq!(row_of(&decl("output_res"), None).value, 0, "none: the game's own");
    }

    /// Play writes only the changed rows, as the game writes them, under their mod's table; the rest of the file as it
    /// was (its comments too); a size at the game's own takes its line out; a file with no such table gets one.
    #[test]
    fn play_writes_the_changed_rows_as_the_game_does_and_keeps_the_rest() {
        let text = "# Longshot's settings\n\n[\"system/graphics\"]\nquality_preset = \"auto-this-pc\"\noutput_res = \"1920x1080\"\n\n[lines]\nstereo_3d = 5\n";
        let (stereo, conv, size, full) = (decl("stereo"), decl("stereo_conv"), decl("output_res"), decl("fullscreen"));
        let size_row = row_of(&size, None);
        let changes = vec![
            (&stereo, file_value(&stereo, &row_of(&stereo, None), 3)),
            (&conv, file_value(&conv, &row_of(&conv, None), 120)),
            (&size, file_value(&size, &size_row, 0)),
            (&full, file_value(&full, &row_of(&full, None), 0)),
        ];
        let out = edited(text, &changes).unwrap();
        assert!(out.starts_with("# Longshot's settings\n"), "{out}");
        let doc: toml_edit::DocumentMut = out.parse().unwrap();
        let g = &doc["system/graphics"];
        assert_eq!(g["stereo"].as_str(), Some("interlaced-reversed"));
        assert_eq!(g["stereo_conv"].as_integer(), Some(120));
        assert_eq!(g["fullscreen"].as_bool(), Some(false));
        assert_eq!(g["quality_preset"].as_str(), Some("auto-this-pc"), "a row not changed is left");
        assert!(g.get("output_res").is_none(), "the game's own size: no line");
        assert_eq!(doc["lines"]["stereo_3d"].as_integer(), Some(5));
        let fresh = edited("", &[(&stereo, file_value(&stereo, &row_of(&stereo, None), 1))]).unwrap();
        let doc: toml_edit::DocumentMut = fresh.parse().unwrap();
        assert_eq!(doc["system/graphics"]["stereo"].as_str(), Some("side-by-side"));
    }

    /// Longshot 4.2's choices, read by the game's own reader: options as tables; options with values, listed in the
    /// list's order and written by value where the game keeps numbers (Frame rate cap's names read as numbers); and a
    /// hidden option, never offered, but kept on its row when the file holds it (Layout preset's Custom).
    #[test]
    fn choices_as_tables_with_values_or_a_hidden_option_read_and_write_as_the_game_does() {
        const M: &str = r#"
id = "system/graphics"
[[settings]]
id = "frame_rate_cap"
type = "choice"
options = [
  { label = "Uncapped", value = 1 },
  { label = "30", value = -1 },
  { label = "45", value = -2 },
  { label = "60", value = 0 },
]
default = 0
label = "Frame rate cap"
[[settings]]
id = "layout_preset"
type = "choice"
options = [
  { label = "Nintendo", hint = "n." },
  { label = "Custom", hint = "c.", hidden = true },
  { label = "Auto", hint = "a." },
]
default = 2
label = "Layout preset"
"#;
        let d = decls_of(M).unwrap();
        let (cap, layout) = (&d[0], &d[1]);
        let row = row_of(cap, None);
        assert_eq!(row.choices, ["Uncapped", "30", "45", "60"], "the list's own order");
        assert_eq!(row.shown(row.value), "60", "the default names a value");
        assert_eq!(file_value(cap, &row, 1).unwrap().as_integer(), Some(-1), "30 is written as its value");
        let file: toml_edit::DocumentMut = "[\"system/graphics\"]\nframe_rate_cap = -2\n".parse().unwrap();
        let row = row_of(cap, file["system/graphics"].get("frame_rate_cap"));
        assert_eq!(row.shown(row.value), "45", "read back by its value");

        let row = row_of(layout, None);
        assert_eq!((row.choices.clone(), row.shown(row.value)), (vec!["Nintendo".to_owned(), "Auto".to_owned()], "Auto".into()));
        assert_eq!(file_value(layout, &row, 0).unwrap().as_str(), Some("nintendo"), "written by its name");
        let file: toml_edit::DocumentMut = "[\"system/graphics\"]\nlayout_preset = \"custom\"\n".parse().unwrap();
        let row = row_of(layout, file["system/graphics"].get("layout_preset"));
        assert_eq!(row.shown(row.value), "Custom", "a hidden option the file holds stays on its row");
        assert_eq!(file_value(layout, &row, row.value).unwrap().as_str(), Some("custom"));
    }

    /// The launcher's rows exist in the tree's mods as written (a renamed setting would drop its row silently).
    #[test]
    fn every_row_of_the_launcher_is_a_setting_of_the_trees_mods() {
        let tree = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
        let file = toml_edit::DocumentMut::new();
        let (tabs, decls) = tabs(&tree, &file);
        let wanted: usize = TABS.iter().map(|t| t.2.len()).sum();
        assert_eq!(decls.len(), wanted, "{:?}", decls.iter().map(|d| &d.key).collect::<Vec<_>>());
        assert_eq!(tabs.len(), 4);
        let stereo = &tabs[1].rows[0];
        assert_eq!((stereo.key.as_str(), stereo.value), ("system/graphics:stereo", 0), "a new profile starts in 2D");
    }

    /// In Spanish: the same rows and values in the same order, every name, help and choice said as the game's menu says
    /// it (what stays is a brand, a number or V-Sync), so a setting reworded in English is missed here, not by a player.
    #[test]
    fn the_spanish_launcher_has_every_text_the_english_one_has() {
        let tree = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
        let (tabs, _) = tabs(&tree, &toml_edit::DocumentMut::new());
        let menu: std::collections::HashMap<String, String> =
            serde_json::from_str(&std::fs::read_to_string(tree.join(MENU_SPANISH)).unwrap()).unwrap();
        let es = in_spanish(&tabs, &menu);
        let same = |r: &ui::LauncherRow| (r.key.clone(), r.kind, r.value, r.choices.len(), r.min, r.max, r.step);
        assert_eq!(es.len(), tabs.len());
        for (e, s) in tabs.iter().zip(&es) {
            assert_ne!(e.name, s.name);
            assert_eq!(e.blurb.is_empty(), s.blurb.is_empty());
            assert_eq!(e.rows.iter().map(same).collect::<Vec<_>>(), s.rows.iter().map(same).collect::<Vec<_>>());
            for r in &e.rows {
                let texts =
                    [&r.label, &r.help, &r.default_text].into_iter().chain(&r.choices).filter(|t| !t.is_empty());
                for t in texts.filter(|t| !menu.contains_key(*t)) {
                    let names = ["V-Sync", "Nintendo", "Xbox", "PlayStation", "Switch", "Steam Deck", "Ultra ("];
                    // (a number, or a size with its shape: Longshot 4.2's game's own size, "2048x1152 (16:9)")
                    let number = t.chars().all(|c| c.is_ascii_digit() || "x (:)".contains(c));
                    assert!(number || names.iter().any(|n| t.starts_with(n)), "{}: no Spanish for {t:?}", r.key);
                }
            }
        }
        assert_eq!(es[1].rows[0].label, "3D estereoscópico");
    }

    /// It opens in the language the player left it in, else in the game's.
    #[test]
    fn the_launcher_opens_in_the_players_language() {
        let file = |code: &str| -> toml_edit::DocumentMut {
            format!("[\"system/interface\"]\ngame_language = \"{code}\"\n").parse().unwrap()
        };
        assert!(!opens_in_spanish(None, &toml_edit::DocumentMut::new()), "nothing said: English");
        assert!(opens_in_spanish(None, &file("es")) && opens_in_spanish(None, &file("es-419")));
        assert!(!opens_in_spanish(None, &file("en-US")));
        assert!(opens_in_spanish(Some("es"), &file("en-US")) && !opens_in_spanish(Some("en"), &file("es")));
    }
}
