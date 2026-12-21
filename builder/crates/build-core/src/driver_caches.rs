//! The GPU drivers' shader caches of the game's own (Linux): the builder names them in the game's environment before
//! it starts the game, so the drivers inside the sandbox write under `$XDG_CACHE_HOME/longshot/` (`mesa/`, `nvidia/`)
//! and never the shared `~/.cache/mesa_shader_cache` or `~/.cache/nvidia`, which the compositor's and the browsers'
//! drivers read too (a game taken over could plant an entry there for them). A folder the player or Steam named
//! (`MESA_SHADER_CACHE_DIR`, `MESA_GLSL_CACHE_DIR`, `__GL_SHADER_DISK_CACHE_PATH`) is kept. A portable launcher's
//! (crate::portable) are in `driver-cache/` of its cache instead. The builder's fence grants
//! whichever folder the variables name (build_core::sandbox_linux rules, when it is narrow).
//!
//! (stereo port) Windows: NVIDIA's cache in the game folder's own `cache\nvidia`, at 10 GiB ([`plan_windows`]). The
//! shared `%LOCALAPPDATA%\NVIDIA\GLCache` is held to the control panel's Shader Cache Size, 1 GB by default, and a start
//! builds about 2 GB of pipelines into it: the driver dropped them as it filled, and the game's sample of its notes found
//! them gone and built every one again before the title (~42,000, minutes), or compiled them in play. The Windows driver
//! takes both variables (nvoglv64.dll, which is its Vulkan driver too; driver 617.42, RTX 3080: the folder filled to
//! 1,258 MB past the 1 GB limit, and the next starts found every pipeline there; longshot4-stereo-port.md, "Loading
//! pipelines" again). A game in the AppContainer (HOS_SANDBOX) keeps the shared folder, which its plan grants.

use std::ffi::OsString;
use std::path::{Path, PathBuf};

/// The variables to set for a game started with `get`'s environment: (name, folder) for each cache the player named
/// none of, under the cache home (`XDG_CACHE_HOME` when it is a whole path, else `HOME/.cache`). NVIDIA's only when
/// `nvidia` (its driver is loaded: `/dev/nvidiactl`). `portable`: a portable launcher's folder for them, in place of
/// the cache home's `longshot/`.
#[must_use]
pub fn plan(
    get: impl Fn(&str) -> Option<OsString>,
    nvidia: bool,
    portable: Option<&Path>,
) -> Vec<(&'static str, PathBuf)> {
    let set = |k: &str| get(k).is_some_and(|v| !v.is_empty());
    let home = get("XDG_CACHE_HOME")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .or_else(|| get("HOME").map(PathBuf::from).filter(|p| p.is_absolute()).map(|h| h.join(".cache")));
    let own = portable.map(Path::to_path_buf).or_else(|| home.map(|h| h.join("longshot")));
    let Some(own) = own else { return Vec::new() };
    let mut out = Vec::new();
    if !set("MESA_SHADER_CACHE_DIR") && !set("MESA_GLSL_CACHE_DIR") {
        out.push(("MESA_SHADER_CACHE_DIR", own.join("mesa")));
    }
    if nvidia && !set("__GL_SHADER_DISK_CACHE_PATH") {
        out.push(("__GL_SHADER_DISK_CACHE_PATH", own.join("nvidia")));
    }
    out
}

/// [`plan`] for this process's environment applied to `cmd` (Linux; nothing elsewhere): each folder made, its
/// variable set when it could be.
pub fn apply(cmd: &mut std::process::Command) {
    if cfg!(windows) {
        apply_windows(cmd);
        return;
    }
    if !cfg!(target_os = "linux") {
        return;
    }
    // (the launcher's cache, as it names it; a builder started directly in a portable copy: the data folder)
    let portable = crate::portable::own_data().map(|data| {
        let cache = std::env::var_os("LONGSHOT_CACHE").map(PathBuf::from).filter(|p| p.is_absolute());
        cache.unwrap_or(data).join("driver-cache")
    });
    for (name, dir) in plan(|k| std::env::var_os(k), Path::new("/dev/nvidiactl").exists(), portable.as_deref()) {
        if std::fs::create_dir_all(&dir).is_ok() {
            cmd.env(name, &dir);
        }
    }
}

/// The size NVIDIA's cache in the game folder may grow to: 10 GiB, in bytes (the driver's unit on Linux; on Windows the
/// folder grew past the control panel's 1 GB with it). A start fills about 2 GB, a full preparation more.
pub const WINDOWS_NVIDIA_CACHE_BYTES: u64 = 10 << 30;

/// (Windows) The variables to set for the game in `game` (its folder, whole) started with `get`'s environment: NVIDIA's
/// cache in `game\cache\nvidia` and its size, each unless the player named one. None for a confined game (the
/// AppContainer reaches the shared folder through its plan's grant, not this one) or with no folder.
#[must_use]
pub fn plan_windows(
    get: impl Fn(&str) -> Option<OsString>,
    game: Option<&Path>,
    confined: bool,
) -> Vec<(&'static str, OsString)> {
    let set = |k: &str| get(k).is_some_and(|v| !v.is_empty());
    let Some(game) = game.filter(|g| g.is_absolute()) else { return Vec::new() };
    if confined {
        return Vec::new();
    }
    let mut out = Vec::new();
    if !set("__GL_SHADER_DISK_CACHE_PATH") {
        out.push(("__GL_SHADER_DISK_CACHE_PATH", game.join("cache").join("nvidia").into_os_string()));
    }
    if !set("__GL_SHADER_DISK_CACHE_SIZE") {
        out.push(("__GL_SHADER_DISK_CACHE_SIZE", OsString::from(WINDOWS_NVIDIA_CACHE_BYTES.to_string())));
    }
    out
}

/// The game folder of the program `cmd` starts: its folder, or the one above an older build's `bin\` beside the image
/// (gpu/vk/vk_paths.h's rule); relative paths taken from the command's own folder, else this process's.
fn game_folder(cmd: &std::process::Command) -> Option<PathBuf> {
    let program = Path::new(cmd.get_program());
    let base = cmd.get_current_dir().map(Path::to_path_buf).or_else(|| std::env::current_dir().ok())?;
    let program = if program.is_absolute() { program.to_path_buf() } else { base.join(program) };
    let dir = program.parent()?.to_path_buf();
    let image_above = |up: &Path| up.join("image.bin").is_file() || up.join("data").join("image.bin").is_file();
    match dir.parent() {
        Some(up) if dir.file_name().is_some_and(|n| n.eq_ignore_ascii_case("bin")) && image_above(up) => {
            Some(up.to_path_buf())
        }
        _ => Some(dir),
    }
}

/// A variable as the game will see it: the command's own (removed there: none), else this process's.
fn var_for(cmd: &std::process::Command, k: &str) -> Option<OsString> {
    match cmd.get_envs().find(|(n, _)| n.to_str().is_some_and(|n| n.eq_ignore_ascii_case(k))) {
        Some((_, v)) => v.map(OsString::from),
        None => std::env::var_os(k),
    }
}

/// [`plan_windows`] applied to `cmd`: the folder made first (a folder that is not there may keep NVIDIA's driver from
/// keeping any cache, as on Linux), the path set only when it could be. Every game start ([`apply`]) and the builder's
/// shader preparation, which builds its predicted pipelines into the driver's cache alone.
pub fn apply_windows(cmd: &mut std::process::Command) {
    if !cfg!(windows) {
        return;
    }
    let confined = crate::sandbox_windows::wanted(cmd);
    let game = game_folder(cmd);
    let plan = plan_windows(|k| var_for(cmd, k), game.as_deref(), confined);
    for (name, value) in plan {
        if name == "__GL_SHADER_DISK_CACHE_PATH" && std::fs::create_dir_all(&value).is_err() {
            continue;
        }
        cmd.env(name, value);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn env<'a>(vars: &'a [(&str, &str)]) -> impl Fn(&str) -> Option<OsString> + 'a {
        move |k| vars.iter().find(|(n, _)| *n == k).map(|(_, v)| OsString::from(v))
    }

    #[test]
    fn the_caches_are_longshots_own_unless_one_is_named() {
        // (whole paths where the check runs: /h, or C:/h on Windows, where a path from / alone is not whole)
        let root = if cfg!(windows) { "C:" } else { "" };
        let (h, c) = (format!("{root}/h"), format!("{root}/c"));
        let p = plan(env(&[("HOME", &h)]), true, None);
        assert_eq!(
            p,
            vec![
                ("MESA_SHADER_CACHE_DIR", PathBuf::from(format!("{h}/.cache/longshot/mesa"))),
                ("__GL_SHADER_DISK_CACHE_PATH", PathBuf::from(format!("{h}/.cache/longshot/nvidia"))),
            ]
        );
        assert_eq!(
            plan(env(&[("HOME", &h), ("XDG_CACHE_HOME", &c)]), false, None)[0].1,
            PathBuf::from(format!("{c}/longshot/mesa"))
        );
        assert_eq!(
            plan(env(&[("HOME", &h), ("XDG_CACHE_HOME", "rel")]), false, None)[0].1,
            PathBuf::from(format!("{h}/.cache/longshot/mesa"))
        );
        assert!(
            plan(
                env(&[("HOME", &h), ("MESA_GLSL_CACHE_DIR", "/m"), ("__GL_SHADER_DISK_CACHE_PATH", "/n")]),
                true,
                None
            )
            .is_empty()
        );
        assert_eq!(plan(env(&[("HOME", &h)]), false, None).len(), 1, "no NVIDIA driver: none of its");
        assert!(plan(env(&[]), true, None).is_empty(), "no home: none");
        let portable = PathBuf::from(format!("{c}/driver-cache"));
        assert_eq!(
            plan(env(&[("HOME", &h)]), false, Some(&portable))[0].1,
            portable.join("mesa"),
            "a portable launcher's"
        );
    }

    #[test]
    fn windows_keeps_nvidia_s_cache_in_the_game_folder_unless_one_is_named() {
        let game = PathBuf::from(if cfg!(windows) { r"C:\g" } else { "/g" });
        let p = plan_windows(env(&[]), Some(&game), false);
        assert_eq!(
            p,
            vec![
                ("__GL_SHADER_DISK_CACHE_PATH", game.join("cache").join("nvidia").into_os_string()),
                ("__GL_SHADER_DISK_CACHE_SIZE", OsString::from("10737418240")),
            ]
        );
        assert!(plan_windows(env(&[]), Some(&game), true).is_empty(), "confined: the shared folder, granted");
        assert!(plan_windows(env(&[]), None, false).is_empty(), "no game folder: none");
        assert!(plan_windows(env(&[]), Some(Path::new("rel")), false).is_empty(), "not whole: none");
        let named = plan_windows(env(&[("__GL_SHADER_DISK_CACHE_PATH", "D:/n")]), Some(&game), false);
        assert_eq!(named.len(), 1, "the player's folder kept");
        assert_eq!(named[0].0, "__GL_SHADER_DISK_CACHE_SIZE");
        let sized = plan_windows(env(&[("__GL_SHADER_DISK_CACHE_SIZE", "123")]), Some(&game), false);
        assert_eq!(sized.len(), 1, "the player's size kept");
        assert_eq!(sized[0].0, "__GL_SHADER_DISK_CACHE_PATH");
        let empty = plan_windows(env(&[("__GL_SHADER_DISK_CACHE_PATH", "")]), Some(&game), false);
        assert_eq!(empty.len(), 2, "an empty value names nothing");
    }

    #[test]
    fn the_game_folder_is_the_program_s_or_above_an_older_bin() {
        let d = std::env::temp_dir().join(format!("driver-caches-{}", std::process::id()));
        let bin = d.join("bin");
        std::fs::create_dir_all(&bin).unwrap();
        let cmd = std::process::Command::new(d.join("longshot-game.exe"));
        assert_eq!(game_folder(&cmd), Some(d.clone()));
        let cmd = std::process::Command::new(bin.join("longshot.exe"));
        assert_eq!(game_folder(&cmd), Some(bin.clone()), "a bin folder with no image above it is the folder");
        std::fs::write(d.join("image.bin"), b"").unwrap();
        assert_eq!(game_folder(&cmd), Some(d.clone()), "an older build's bin beside the image");
        let mut rel = std::process::Command::new("longshot-game.exe");
        rel.current_dir(&d);
        assert_eq!(game_folder(&rel), Some(d.clone()), "relative to the command's folder");
        std::fs::remove_file(d.join("image.bin")).unwrap();
        std::fs::remove_dir(&bin).unwrap();
        std::fs::remove_dir(&d).unwrap();
    }

    #[test]
    fn a_variable_is_the_command_s_before_the_process_s() {
        let mut c = std::process::Command::new("x");
        c.env("__GL_SHADER_DISK_CACHE_SIZE", "5");
        assert_eq!(var_for(&c, "__GL_SHADER_DISK_CACHE_SIZE"), Some(OsString::from("5")));
        c.env_remove("__GL_SHADER_DISK_CACHE_SIZE");
        assert_eq!(var_for(&c, "__GL_SHADER_DISK_CACHE_SIZE"), None, "removed there: none");
    }
}
