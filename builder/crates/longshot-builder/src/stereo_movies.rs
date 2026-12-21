//! The stereo port's 3D cutscene movies, made on the player's PC: when the setup's "3D cutscene movies" is on (the
//! profile's `"stereo_movies"`, build_driver::play::Profile), the builder converts the game's movies before the game
//! starts, in the progress window, and the game plays them from its folder's `movie_sbs/`.
//!
//! It runs the repository's own converter, `scripts/stereo_movies.py` (docs/stereo-movies.md), which the builder
//! carries in its tree (build_driver::sources::TREE), with a Python of its own: python-build-standalone's CPython at
//! [`PYTHON`], downloaded once and checked against its SHA-256 into the converter's folder ([`env_dir`], the script's
//! own default, so a player who ran the script by hand shares it). The script makes its environment there (PyTorch,
//! PyAV, iw3 at its pinned commit with its patch: `setup`, skipped once it is ready) and converts each movie the
//! player's copy has (`convert`), checking each one before it goes into the game folder.
//!
//! Cancel (or closing the window) stops it and starts the game: what is done stays, the movie that was being converted
//! is made again from its start next time, and each start goes on until every movie is done. A start whose movies are
//! all done, or listed by the converter as ones this copy can't give, starts the game at once without Python
//! ([`settled`]). Without the builder's windows (a launcher's `--output`, a headless run) nothing is converted, unless
//! [`FORCE_VAR`] is `1`.
//!
//! Nothing it makes leaves the PC: the movies are made from the player's copy of the game.

use std::io::BufRead;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

/// The setup's module key, and the profile's.
pub const KEY: &str = "stereo_movies";

/// What the setup's card says it is.
pub const BLURB: &str = "Converts the game's 26 cutscene movies to 3D on this PC, for the Stereo 3D modes, before the \
     game's first start. Optional: without it the movies play flat. Needs an NVIDIA graphics card; read what it takes \
     before you enable it.";

/// What enabling it takes and accepts, as the setup's dialog shows it.
pub const CONDITIONS: &str = "What it takes
- An NVIDIA graphics card with 8 GB of video memory or more, and a current driver. Without one it runs on the \
processor and takes days.
- Time: about 7.5 hours on an RTX 3080, with the graphics card fully busy (faster cards take less). It runs after the \
build, before the game starts, in Longshot's progress window. Cancel starts the game at once: what is done is kept, \
and the next start goes on from there.
- Disk space: about 8 GB (3.5 GB for the converter, 1.4 GB for its models, 3.2 GB for the movies).
- An internet connection the first time.

What it downloads
- Python 3.12 (python-build-standalone, GitHub), PyTorch and the converter's packages (pytorch.org, PyPI), iw3 \
(nagadomi's nunif, GitHub) and its models (Hugging Face).
- Their licences: Python (PSF), PyTorch (BSD), iw3 and nunif (MIT), Depth Anything 3 mono (Apache 2.0), TransNetV2 \
(MIT), PyAV with FFmpeg (GPL). Enabling it accepts them.

The movies are made from your own copy of the game and stay on this PC: never share them. To go back to flat \
movies, disable this and delete the game folder's movie_sbs folder.";

/// The same in Spanish, for the launcher.
pub const CONDITIONS_SPANISH: &str = "Qué hace falta
- Una tarjeta gráfica NVIDIA con 8 GB de memoria de vídeo o más y un controlador actualizado. Sin ella se hace con el \
procesador y tarda días.
- Tiempo: unas 7,5 horas en una RTX 3080, con la tarjeta gráfica a pleno rendimiento (las más rápidas tardan menos). Se \
hace después de compilar, antes de que arranque el juego, en la ventana de progreso de Longshot. Cancel inicia el juego al \
momento: lo que ya está hecho se conserva y el siguiente arranque sigue desde ahí.
- Espacio en disco: unos 8 GB (3,5 GB para el conversor, 1,4 GB para sus modelos y 3,2 GB para las cinemáticas).
- Conexión a internet la primera vez.

Qué descarga
- Python 3.12 (python-build-standalone, GitHub), PyTorch y los paquetes del conversor (pytorch.org, PyPI), iw3 (nunif, de \
nagadomi, GitHub) y sus modelos (Hugging Face).
- Sus licencias: Python (PSF), PyTorch (BSD), iw3 y nunif (MIT), Depth Anything 3 mono (Apache 2.0), TransNetV2 (MIT), PyAV \
con FFmpeg (GPL). Al activarlo, las aceptas.

Las cinemáticas se crean a partir de tu propia copia del juego y se quedan en este PC: no las compartas nunca. Para volver a \
las cinemáticas planas, desactívalo y borra la carpeta movie_sbs de la carpeta del juego.";

/// `LONGSHOT_STEREO_MOVIES=1`: converted even with no builder window (a headless or launcher run).
pub const FORCE_VAR: &str = "LONGSHOT_STEREO_MOVIES";
/// `LONGSHOT_STEREO_MOVIES_ENV`: another folder for the converter (tests).
pub const ENV_VAR: &str = "LONGSHOT_STEREO_MOVIES_ENV";

/// The Python the converter runs with: python-build-standalone's CPython for Windows x64 (install_only): its version,
/// URL, SHA-256 (as GitHub's release lists it) and size.
pub const PYTHON: (&str, &str, &str, u64) = (
    "3.12.16",
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261208/\
     cpython-3.12.16%2B20261208-x86_64-pc-windows-msvc-install_only.tar.gz",
    "a5cba4b190026e24b39c7c86393158f3efb13650ae082620470fdc8cdab7bd74",
    47_501_196,
);

/// The converter's script and its settings, under the builder's tree.
const SCRIPT: &str = "scripts/stereo_movies.py";
const SETTINGS: &str = "scripts/stereo_movies/movies.json";
/// The converter's record in the game folder's `movie_sbs/` (the script's MANIFEST) and the romfs index it reads.
const MANIFEST: &str = "stereo_movies.json";
const INDEX: &str = "longshot_romfs.idx";

/// The converter's folder: [`ENV_VAR`], else `%LOCALAPPDATA%\LongshotStereoMovies` (the script's default).
pub fn env_dir(get: impl Fn(&str) -> Option<String>) -> PathBuf {
    if let Some(d) = get(ENV_VAR).filter(|d| !d.trim().is_empty()) {
        return PathBuf::from(d.trim());
    }
    let local = get("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(std::env::temp_dir);
    local.join("LongshotStereoMovies")
}

/// The pinned Python as a build-tools tool, unpacked from the archive's `python/` folder.
fn python_tool() -> build_tools::lock::Tool {
    build_tools::lock::Tool {
        name: "python".into(),
        version: PYTHON.0.into(),
        system: build_tools::SYSTEM.into(),
        dest: "tools/python".into(),
        parts: vec![build_tools::lock::Part {
            sha256: PYTHON.2.into(),
            size: PYTHON.3,
            prefix: "python".into(),
            urls: vec![PYTHON.1.into()],
        }],
    }
}

/// The romfs index's SHA-256 in game folder `game` (which copy of the game it reads), or `romfs` for an unpacked one:
/// as the script's `index_stamp`.
fn index_stamp(game: &Path) -> String {
    use sha2::{Digest, Sha256};
    let index = [game.join(INDEX), game.join("data").join(INDEX)].into_iter().find(|p| p.is_file());
    match index.and_then(|p| std::fs::read(p).ok()) {
        Some(bytes) => Sha256::digest(&bytes).iter().map(|b| format!("{b:02x}")).collect(),
        None => "romfs".into(),
    }
}

/// Whether game folder `game` has every movie of the converter's settings (`settings`: its movies.json) as the
/// converter's record says it made it (the file there at its size, made with these settings), or listed as one its
/// copy can't give, for the copy its romfs index names now: nothing to convert, no Python started.
pub fn settled(game: &Path, settings: &Path) -> bool {
    let read = |p: &Path| std::fs::read(p).ok().and_then(|b| serde_json::from_slice::<serde_json::Value>(&b).ok());
    let (Some(s), Some(m)) = (read(settings), read(&game.join("movie_sbs").join(MANIFEST))) else { return false };
    let version = &s["settings_version"];
    if version.is_null() || m["settings_version"] != *version || m["index"].as_str() != Some(&index_stamp(game)) {
        return false;
    }
    let Some(movies) = s["movies"].as_array() else { return false };
    movies.iter().all(|movie| {
        let Some(stem) = movie["stem"].as_str() else { return false };
        if m["not_converted"].get(stem).is_some() {
            return true;
        }
        let rec = &m["movies"][stem];
        let file = game.join("movie_sbs").join(format!("{stem}.webm"));
        rec["settings_version"] == *version
            && std::fs::metadata(&file).is_ok_and(|f| rec["bytes"].as_u64() == Some(f.len()))
    })
}

/// How many of the converter's movies (`settings`: its movies.json) game folder `game` has in 3D (a file in its
/// `movie_sbs/` by the movie's name: the converter's, or one put there by hand), and how many there are. (0, 0) when the
/// settings can't be read.
pub fn count(game: Option<&Path>, settings: &Path) -> (usize, usize) {
    let Some(s) = std::fs::read(settings).ok().and_then(|b| serde_json::from_slice::<serde_json::Value>(&b).ok())
    else {
        return (0, 0);
    };
    let stems: Vec<&str> = s["movies"].as_array().into_iter().flatten().filter_map(|m| m["stem"].as_str()).collect();
    let done =
        game.map_or(0, |g| stems.iter().filter(|s| g.join("movie_sbs").join(format!("{s}.webm")).is_file()).count());
    (done, stems.len())
}

/// The launcher's line on the 3D movies: on or off, and how far.
pub fn status_text(on: bool, done: usize, total: usize) -> String {
    match (on, done, total) {
        (_, d, t) if t > 0 && d >= t => format!("All {t} movies are in 3D."),
        (false, 0, _) => "Off: the cutscene movies play flat.".into(),
        (false, d, t) => format!("Off: {d} of {t} movies are in 3D already; the rest play flat."),
        (true, 0, t) => {
            format!("On: the {t} movies are converted before the game starts (about 7.5 hours on an RTX 3080).")
        }
        (true, d, t) => format!("On: {d} of {t} in 3D; the rest are converted before the game starts."),
    }
}

/// [`status_text`] in Spanish, for the launcher.
pub fn status_text_spanish(on: bool, done: usize, total: usize) -> String {
    match (on, done, total) {
        (_, d, t) if t > 0 && d >= t => format!("Las {t} cinemáticas están en 3D."),
        (false, 0, _) => "Desactivado: las cinemáticas se ven planas.".into(),
        (false, d, t) => format!("Desactivado: {d} de {t} cinemáticas ya están en 3D; el resto se ve plano."),
        (true, 0, t) => {
            format!(
                "Activado: las {t} cinemáticas se convierten antes de iniciar el juego (unas 7,5 horas en una RTX 3080)."
            )
        }
        (true, d, t) => format!("Activado: {d} de {t} en 3D; el resto se convierte antes de iniciar el juego."),
    }
}

/// How a conversion ended.
#[derive(Debug, PartialEq, Eq)]
enum Ended {
    /// Done, or nothing left to do.
    Done,
    /// The player cancelled: the game starts, the next start goes on.
    Cancelled,
    /// It stopped: why, and the converter's last lines.
    Failed(String, String),
}

/// What the converter says, read a line at a time: its steps and how far (`@@step`, `@@progress`), the rest logged.
#[derive(Default)]
struct Said {
    step: String,
    fraction: f64,
    tail: std::collections::VecDeque<String>,
}

impl Said {
    /// One line of the converter's: whether it changed what the window shows.
    fn line(&mut self, line: &str) -> bool {
        if let Some(text) = line.strip_prefix("@@step ") {
            self.step = text.trim().to_string();
            return true;
        }
        if let Some(f) = line.strip_prefix("@@progress ").and_then(|f| f.trim().parse::<f64>().ok()) {
            self.fraction = f.clamp(0.0, 1.0);
            return true;
        }
        crate::output::log(format!("3D movies: {line}"));
        if self.tail.len() == 12 {
            self.tail.pop_front();
        }
        self.tail.push_back(line.to_string());
        false
    }

    fn tail(&self) -> String {
        self.tail.iter().cloned().collect::<Vec<_>>().join("\n")
    }
}

/// `cmd` run with its output read as the converter's ([`Said`]), shown in the window as `fallback` until it says its
/// own step (`indeterminate`: no fraction until it gives one); stopped when `stop` is set: through `stop_file` when
/// it has one (the converter keeps what it finished, then ends), else at once.
fn run(
    cmd: std::process::Command,
    fallback: &str,
    indeterminate: bool,
    stop: &AtomicBool,
    stop_file: Option<&Path>,
) -> Ended {
    use std::process::Stdio;
    let mut cmd = build_core::child::tied(cmd);
    cmd.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = match build_core::child::spawn(&mut cmd) {
        Ok(c) => c,
        Err(e) => return Ended::Failed(format!("the converter could not start: {e}"), String::new()),
    };
    let (tx, rx) = std::sync::mpsc::channel::<String>();
    let mut readers = Vec::new();
    if let Some(out) = child.stdout.take() {
        let tx = tx.clone();
        readers.push(std::thread::spawn(move || {
            for l in std::io::BufReader::new(out).lines().map_while(Result::ok) {
                let _ = tx.send(l);
            }
        }));
    }
    if let Some(err) = child.stderr.take() {
        let tx = tx.clone();
        readers.push(std::thread::spawn(move || {
            for l in std::io::BufReader::new(err).lines().map_while(Result::ok) {
                let _ = tx.send(l);
            }
        }));
    }
    drop(tx);
    let ui = crate::after::ui();
    let mut said = Said { step: fallback.into(), fraction: if indeterminate { -1.0 } else { 0.0 }, ..Said::default() };
    ui.step(&said.step, said.fraction);
    let mut asked_to_stop: Option<std::time::Instant> = None;
    let status = loop {
        // (a line, or a fifth of a second; then every line waiting: the window moved once for them all)
        let first = match rx.recv_timeout(std::time::Duration::from_millis(200)) {
            Ok(l) => Some(l),
            Err(std::sync::mpsc::RecvTimeoutError::Timeout) => None,
            Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => {
                std::thread::sleep(std::time::Duration::from_millis(200));
                None
            }
        };
        let mut moved = false;
        for l in first.into_iter().chain(rx.try_iter()) {
            moved |= said.line(&l);
        }
        if moved {
            ui.step(&said.step, said.fraction);
        }
        if let Ok(Some(status)) = child.try_wait() {
            break Some(status);
        }
        if stop.load(Ordering::SeqCst) {
            match (stop_file, asked_to_stop) {
                (Some(f), None) => {
                    let _ = std::fs::write(f, b"");
                    asked_to_stop = Some(std::time::Instant::now());
                    ui.step("Stopping the 3D movies: the game starts in a moment", -1.0);
                }
                // (the converter ends its movie's processes and itself within seconds; one that doesn't is ended)
                (Some(_), Some(t)) if t.elapsed() < std::time::Duration::from_secs(30) => {}
                _ => {
                    let _ = child.kill();
                    let _ = child.wait();
                    break None;
                }
            }
        }
    };
    for r in readers {
        let _ = r.join();
    }
    while let Ok(l) = rx.try_recv() {
        said.line(&l);
    }
    if let Some(f) = stop_file {
        let _ = std::fs::remove_file(f);
    }
    if stop.load(Ordering::SeqCst) {
        return Ended::Cancelled;
    }
    match status {
        Some(s) if s.success() => Ended::Done,
        Some(s) => Ended::Failed(format!("the converter stopped ({s})"), said.tail()),
        None => Ended::Cancelled,
    }
}

/// build-tools' host for the Python download: curl, the window's step, Cancel.
struct Fetch<'a>(&'a AtomicBool);

impl build_tools::Host for Fetch<'_> {
    fn get(&self, url: &str, to: &Path, most: u64, _: &dyn Fn(u64)) -> Result<(), String> {
        build_driver::tools::store::download(url, to, most)
    }

    fn say(&self, _: &str, done: f64) {
        crate::after::ui().step("Downloading Python for the 3D movies (47 MB)", done);
    }

    fn go_on(&self) -> Result<(), String> {
        if self.0.load(Ordering::SeqCst) { Err("cancelled".into()) } else { Ok(()) }
    }
}

/// The 3D movies for game folder `game` before the game starts, when profile folder `profile` chose them (see the
/// module's doc). Never stops the game from starting: a failure is said, and the game starts with what is there.
pub fn before_start(game: &Path, profile: &Path, asked: bool) {
    if !cfg!(windows) {
        return;
    }
    let wanted = build_driver::play::Profile::read(profile).ok().flatten().is_some_and(|p| p.stereo_movies);
    if !wanted {
        return;
    }
    let forced = build_driver::env(FORCE_VAR).is_some_and(|v| v.trim() == "1");
    if !crate::output::chosen().windows() && !forced && !asked {
        crate::output::log(format!(
            "3D movies: not converted here (no builder window; {FORCE_VAR}=1 converts them in this run)"
        ));
        return;
    }
    let root = match build_driver::layout::tree_root(None, build_driver::env) {
        Ok(r) => r,
        Err(e) => {
            crate::output::log(format!("3D movies: not converted: no tree ({e})"));
            return;
        }
    };
    let (script, settings) = (root.join(SCRIPT), root.join(SETTINGS));
    if !script.is_file() || !settings.is_file() {
        crate::output::log("3D movies: not converted: this Longshot carries no movie converter");
        return;
    }
    if settled(game, &settings) {
        return;
    }
    let ui = crate::after::ui();
    ui.again();
    let stop = Arc::new(AtomicBool::new(false));
    let cancel = stop.clone();
    ui.on_cancel(move || cancel.store(true, Ordering::SeqCst));
    let env = env_dir(build_driver::env);
    let ended = convert(game, &script, &env, &stop);
    ui.cancel_ends_builder();
    match ended {
        Ended::Done => crate::output::log("3D movies: done"),
        Ended::Cancelled => crate::output::log("3D movies: cancelled; the next start goes on"),
        Ended::Failed(why, tail) => {
            crate::output::log(format!("3D movies: {why}"));
            let text = format!(
                "The 3D cutscene movies stopped: {why}. The game starts now; the movies not converted play flat, and \
                 the next start tries again. The converter's logs are in {}.",
                env.join("logs").display()
            );
            if crate::output::chosen().windows() || asked {
                let page = crash::flow::Page {
                    title: "Longshot: the 3D movies stopped",
                    text: &text,
                    block: (!tail.is_empty()).then_some(tail.as_str()),
                    buttons: &["Continue"],
                };
                let _ = ui.page(&page);
            }
        }
    }
}

/// Python, the converter's environment, then the movies.
fn convert(game: &Path, script: &Path, env: &Path, stop: &AtomicBool) -> Ended {
    let ui = crate::after::ui();
    ui.step("Getting Python for the 3D movies", -1.0);
    let tool = python_tool();
    let python = match build_tools::install::ensure(&env.join("python"), &[&tool], &Fetch(stop)) {
        Ok(t) => match t.dir("python") {
            Ok(d) => d.join("python.exe"),
            Err(e) => return Ended::Failed(e, String::new()),
        },
        Err(_) if stop.load(Ordering::SeqCst) => return Ended::Cancelled,
        Err(e) => return Ended::Failed(format!("Python could not be downloaded: {e}"), String::new()),
    };
    let mut setup = std::process::Command::new(&python);
    setup.args(["-I", "-u"]).arg(script).args(["setup", "--progress", "--env"]).arg(env);
    match run(setup, "Getting the converter ready (about 3.5 GB the first time)", true, stop, None) {
        Ended::Done => {}
        other => return other,
    }
    let mut conv = std::process::Command::new(&python);
    let stop_file = env.join(format!("stop-{}", std::process::id()));
    conv.args(["-I", "-u"])
        .arg(script)
        .args(["convert", "--progress", "--game"])
        .arg(game)
        .arg("--env")
        .arg(env)
        .arg("--stop-file")
        .arg(&stop_file);
    run(conv, "Checking your movies", false, stop, Some(&stop_file))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("longshot-stereo-movies-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    /// A game folder with an index, the converter's settings for movies `stems`, and its record of them.
    fn game_with(d: &Path, stems: &[&str]) -> (PathBuf, PathBuf) {
        let game = d.join("game");
        std::fs::create_dir_all(game.join("data")).unwrap();
        std::fs::create_dir_all(game.join("movie_sbs")).unwrap();
        std::fs::write(game.join("data").join(INDEX), b"LSRI an index").unwrap();
        let movies: Vec<_> = stems.iter().map(|s| serde_json::json!({"stem": s, "bytes": 1, "frames": 1})).collect();
        let settings = d.join("movies.json");
        std::fs::write(&settings, serde_json::json!({"settings_version": 3, "movies": movies}).to_string()).unwrap();
        (game, settings)
    }

    fn record(game: &Path, made: &[(&str, u64)], not_converted: &[&str], version: u64, index: &str) {
        let movies: serde_json::Map<String, serde_json::Value> = made
            .iter()
            .map(|(s, n)| (s.to_string(), serde_json::json!({"settings_version": version, "bytes": n})))
            .collect();
        let not: serde_json::Map<String, serde_json::Value> =
            not_converted.iter().map(|s| (s.to_string(), serde_json::json!("missing"))).collect();
        let m =
            serde_json::json!({"settings_version": version, "index": index, "movies": movies, "not_converted": not});
        std::fs::write(game.join("movie_sbs").join(MANIFEST), m.to_string()).unwrap();
    }

    /// A start converts nothing (no Python) only when every movie is made at these settings, its file there at its
    /// size, or listed as one the copy can't give, for the copy the folder's index names now.
    #[test]
    fn a_start_is_settled_only_when_every_movie_is_made_or_out_of_reach_for_this_copy() {
        let d = scratch("settled");
        let (game, settings) = game_with(&d, &["Dm_A", "Dm_B"]);
        let stamp = index_stamp(&game);
        assert_eq!(stamp.len(), 64);
        assert!(!settled(&game, &settings), "no record: to convert");
        std::fs::write(game.join("movie_sbs/Dm_A.webm"), b"abcd").unwrap();
        record(&game, &[("Dm_A", 4)], &["Dm_B"], 3, &stamp);
        assert!(settled(&game, &settings), "one made, one the copy can't give");
        record(&game, &[("Dm_A", 4)], &[], 3, &stamp);
        assert!(!settled(&game, &settings), "one left");
        record(&game, &[("Dm_A", 5)], &["Dm_B"], 3, &stamp);
        assert!(!settled(&game, &settings), "a file of another size");
        record(&game, &[("Dm_A", 4)], &["Dm_B"], 2, &stamp);
        assert!(!settled(&game, &settings), "older settings");
        record(&game, &[("Dm_A", 4)], &["Dm_B"], 3, &"0".repeat(64));
        assert!(!settled(&game, &settings), "another copy's index");
        record(&game, &[("Dm_A", 4)], &["Dm_B"], 3, &stamp);
        std::fs::remove_file(game.join("movie_sbs/Dm_A.webm")).unwrap();
        assert!(!settled(&game, &settings), "the file gone");
        std::fs::remove_file(game.join("data").join(INDEX)).unwrap();
        assert_eq!(index_stamp(&game), "romfs", "an unpacked romfs");
        std::fs::remove_dir_all(&d).unwrap();
    }

    /// The converter's `@@step` and `@@progress` lines move the window; the rest is logged, its last lines kept.
    #[test]
    fn the_converters_steps_move_the_window_and_its_other_lines_are_kept() {
        let mut s = Said::default();
        assert!(s.line("@@step Converting the movies to 3D: 1 of 2, about 3 min left"));
        assert_eq!(s.step, "Converting the movies to 3D: 1 of 2, about 3 min left");
        assert!(s.line("@@progress 0.2500"));
        assert_eq!(s.fraction, 0.25);
        assert!(s.line("@@progress 7"));
        assert_eq!(s.fraction, 1.0);
        assert!(!s.line("@@progress soon"));
        for i in 0..20 {
            assert!(!s.line(&format!("line {i}")));
        }
        assert_eq!(s.tail().lines().count(), 12);
        assert!(s.tail().ends_with("line 19"));
    }

    /// The converter's folder: the variable's, else the script's default under LOCALAPPDATA.
    #[test]
    fn the_converters_folder_is_the_scripts_own_default() {
        let get = |vars: &'static [(&'static str, &'static str)]| {
            move |k: &str| vars.iter().find(|(n, _)| *n == k).map(|(_, v)| v.to_string())
        };
        assert_eq!(
            env_dir(get(&[("LOCALAPPDATA", "C:/Users/a/AppData/Local")])),
            Path::new("C:/Users/a/AppData/Local").join("LongshotStereoMovies")
        );
        assert_eq!(env_dir(get(&[("LOCALAPPDATA", "C:/x"), (ENV_VAR, "D:/movies-env")])), Path::new("D:/movies-env"));
    }

    /// The pinned Python: python-build-standalone's install_only archive, https on GitHub, its SHA-256 and size.
    #[test]
    fn the_pinned_python_is_a_checked_download() {
        let t = python_tool();
        let p = &t.parts[0];
        assert!(p.urls[0].starts_with("https://github.com/astral-sh/python-build-standalone/releases/download/"));
        assert!(p.urls[0].ends_with("-x86_64-pc-windows-msvc-install_only.tar.gz"));
        assert!(p.urls[0].contains(&PYTHON.0.to_string()));
        assert_eq!(p.ext(), ".tar.gz");
        assert_eq!(p.lead(), "python/");
        assert!(p.sha256.len() == 64 && p.sha256.bytes().all(|b| b.is_ascii_hexdigit()));
        assert!(p.size > 10_000_000);
    }

    /// The dialog says what it takes and what it accepts, as the setup's other modules do.
    #[test]
    fn the_dialog_says_the_conditions() {
        for needed in ["NVIDIA", "8 GB", "7.5 hours", "8 GB (", "Cancel", "Apache 2.0", "GPL", "never share"] {
            assert!(CONDITIONS.contains(needed), "{needed}");
        }
        for needed in ["NVIDIA", "8 GB", "7,5 horas", "8 GB (", "Cancel", "Apache 2.0", "GPL", "no las compartas nunca"]
        {
            assert!(CONDITIONS_SPANISH.contains(needed), "{needed}");
        }
        let lines = |t: &str| t.lines().filter(|l| l.starts_with("- ")).count();
        assert_eq!(lines(CONDITIONS), lines(CONDITIONS_SPANISH), "the same conditions in both languages");
    }
}
