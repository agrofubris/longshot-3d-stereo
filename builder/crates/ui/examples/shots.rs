//! Each window once, with made-up content, for a look or a screenshot (no game, no build):
//! `cargo run -p ui --example shots -- progress|error|confirm|crash|send|ready|setup`. A page waits for its button; the progress
//! window stays 30 s.

use crash::flow::Page;

fn main() {
    let which = std::env::args().nth(1).unwrap_or_else(|| "progress".into());
    let ui = match ui::Ui::open() {
        Ok(ui) => ui,
        Err(e) => {
            eprintln!("{e}");
            std::process::exit(2);
        }
    };
    let message = crash::facts::message(crash::Verdict::Crash, crash::Stage::Play, &crash::Cause::GpuDriver, true);
    let report = "Client: Longshot\nVersion: v3.1.0\nRelease build: Yes\nOperating system: CachyOS (Linux 7.3.3), KDE (wayland)\n\
                  Renderer: Vulkan\nGraphics card: AMD Radeon RX 7800 XT, radv Mesa 26.0\nCPU and RAM: Ryzen 7 7700 (16 threads), 32 GB\n\
                  Map: Kokiri Forest\nSettings: 84 (3 changed from the defaults)\n\nThe crash:\n\
                  CRASH: exception 0xc0000005 (read 0x8, guest 0x8) at libvulkan_radeon.so+0xb5a22\n\
                  CRASH: host backtrace: longshot+0x1a libvulkan_radeon.so+0x33\n\n\
                  and the 150 log lines before it, and every setting (Show all of it).";
    let hit = match which.as_str() {
        "progress" | "progress-3" | "progress-100" => {
            let f = match which.as_str() {
                "progress-3" => 0.03,
                "progress-100" => 1.0,
                _ => 0.564,
            };
            ui.set_version("v4.1.0");
            let row = |m: &str, t: &str, d: &str| ui::StageRow { marker: m.into(), title: t.into(), detail: d.into() };
            ui.progress(&ui::Progress {
                full: true,
                step: "Compiling the game (412 of 730 files)".into(),
                fraction: f,
                rows: vec![
                    row("✓", "Read your game files", "done in 41s"),
                    row("✓", "Translate the game to PC code", "done in 1m 05s"),
                    row("●", "Compiling", "56%"),
                    row("○", "Put the game together", ""),
                    row("○", "Prepare the shaders", ""),
                ],
                rings: vec![1.0, 1.0, 0.56, 0.0, 0.0],
                eta: "About 6m 20s remaining".into(),
                done: false,
                launching: true,
            });
            std::thread::sleep(std::time::Duration::from_secs(30));
            None
        }
        "rebuild" => {
            ui.step("Compiling the game (12 of 40 files)", 0.42);
            std::thread::sleep(std::time::Duration::from_secs(30));
            None
        }
        "missing" => ui
            .page(&Page {
                title: "Longshot: your game file is missing",
                text: "Longshot builds and runs the game from your own copy of it, and it isn't at \
                       /home/ann/Downloads/Game.nup any more. Move it back there, or choose where it is now (if it is on \
                       a drive that isn't connected, connect it and start Longshot again).",
                block: None,
                buttons: &["Choose your game file", "Close"],
            })
            .ok()
            .flatten(),
        "error" => ui
            .page(&Page {
                title: "Longshot: the game could not be built",
                text: "The game's code could not be lifted: the .nup is not a copy of the game this version knows (its \
                       build is 1.0.1; this one builds 1.0.2).\n\nThe update's log is in the logs folder.",
                block: None,
                buttons: &["Send report", "Open the log folder", "Save diagnostics", "Close"],
            })
            .ok()
            .flatten(),
        "confirm" => {
            let said = ui
                .confirm(&ui::Confirm {
                    title: "Longshot: trust a mod's code?",
                    lines: &[
                        "A mod asks to run its own code in the game. Trust it only if you know where it comes from.",
                        "The game can ask; only you can answer here.",
                    ],
                    facts: &[
                        ("Mod", "ann.fast-travel 1.2.0"),
                        ("Source", "https://mods.example/repo (not from a repo you added)"),
                        ("Code hash", "9f2c41d0b7e85a13c6f09d2e4b8a7710"),
                        ("Permissions", "network: mods.example"),
                    ],
                    accept: "Trust this mod",
                    decline: "Don't trust",
                })
                .ok();
            eprintln!("answer: {said:?}");
            None
        }
        "crash" => ui
            .page(&Page {
                title: crash::facts::title(crash::Verdict::Crash),
                text: &message,
                block: None,
                buttons: &["Report automatically", "Report manually", "Open the log folder", "Save diagnostics", "Close"],
            })
            .ok()
            .flatten(),
        "send" => ui
            .page(&Page {
                title: "Longshot: send to the team",
                text: "This is what goes to the Longshot team, and nothing else; only the team can read it. Show all of it opens \
                       the report as it is sent, every line of it.",
                block: Some(report),
                buttons: &["Send", "Show all of it", "Cancel"],
            })
            .ok()
            .flatten(),
        "ready" => ui
            .page(&Page {
                title: "Longshot: report ready",
                text: &crash::names::ready_text(crash::names::Copied::Kept, true, Some("~/Longshot/bug-reports/pending/report-20261124T101112Z.txt")),
                block: None,
                buttons: &["Open the report", "Done"],
            })
            .ok()
            .flatten(),
        "setup" => {
            let m = |key: &str, name: &str, licence: &str| ui::Module {
                key: key.into(),
                name: name.into(),
                blurb: format!("{name}: what it is, in a sentence or two, and what the build fetches."),
                licence: licence.into(),
                url: if licence.is_empty() { String::new() } else { "https://example.com/licence".into() },
                on: false,
            };
            let ask = ui::Setup {
                modules: vec![
                    m("dlss", "NVIDIA DLSS", "NVIDIA DLSS needs NVIDIA's DLSS SDK, under the NVIDIA RTX SDKs license."),
                    m("fsr4", "AMD FSR 4", "AMD FSR 4 needs AMD's FSR runtime for Vulkan, under AMD's FSR SDK license."),
                    m("xess", "Intel XeSS", ""),
                ],
                streamline: Some("NVIDIA Streamline's runtime, under its licence and NVIDIA's.".into()),
                folder: "/home/ann/Games/Longshot/builds".into(),
                free: "212.4 GiB free".into(),
                free_low: false,
                version: "v4.1.0".into(),
                streamline_on: false,
                ..ui::Setup::default()
            };
            println!("{:?}", ui.setup(&ask));
            if std::env::var_os("SHOTS_FLOW").is_some() {
                // (the setup's answer, then a build: the progress window shows as in play)
                ui.set_version("v4.1.0");
                for i in 0..200 {
                    ui.step("Compiling the game", i as f64 / 200.0);
                    std::thread::sleep(std::time::Duration::from_millis(100));
                }
            }
            None
        }
        "launcher" => {
            // (stereo port: the launcher with rows as the game's own, made up here)
            let choice = |key: &str, label: &str, help: &str, choices: &[&str], value: i32| ui::LauncherRow {
                key: key.into(),
                label: label.into(),
                help: help.into(),
                kind: ui::RowKind::Choice,
                choices: choices.iter().map(|c| c.to_string()).collect(),
                value,
                ..ui::LauncherRow::default()
            };
            let toggle = |key: &str, label: &str, help: &str, on: bool| ui::LauncherRow {
                key: key.into(),
                label: label.into(),
                help: help.into(),
                kind: ui::RowKind::Toggle,
                value: i32::from(on),
                ..ui::LauncherRow::default()
            };
            let slider = |key: &str, label: &str, help: &str, (min, max, step, value): (i32, i32, i32, i32), suffix: &str, default_text: &str| ui::LauncherRow {
                key: key.into(),
                label: label.into(),
                help: help.into(),
                kind: ui::RowKind::Slider,
                min,
                max,
                step,
                value,
                suffix: suffix.into(),
                default_text: default_text.into(),
                ..ui::LauncherRow::default()
            };
            let modes = ["Off", "Side by side", "Side by side (full)", "Cross-view", "Interlaced", "Interlaced (reversed)", "Top and bottom", "Leia SR (eye tracking)"];
            let ask = ui::Launcher {
                tabs: vec![
                    ui::LauncherTab {
                        name: "Display".into(),
                        blurb: "How the game's window is shown. The game's menu has the rest of its graphics settings.".into(),
                        rows: vec![
                            toggle("g:fullscreen", "Fullscreen", "Fills the screen.", true),
                            choice("g:fullscreen_mode", "Fullscreen mode", "Borderless keeps other windows a click away.", &["Auto", "Borderless", "Exclusive"], 0),
                            choice("g:output_res", "Output resolution", "The picture's size in the window.", &["Game's (2048x1152)", "1280x720", "1920x1080", "2560x1440", "3840x2160"], 2),
                            choice("g:vsync", "V-Sync", "", &["Auto", "On", "Off"], 0),
                            choice("g:frame_rate_cap", "Game frame rate cap", "Above 60 is experimental.", &["45", "30", "60 (the console's)", "90", "120", "Uncapped", "Custom"], 2),
                        ],
                    },
                    ui::LauncherTab {
                        name: "Stereo 3D".into(),
                        blurb: String::new(),
                        rows: vec![
                            choice("g:stereo", "Stereo 3D", "Draws a picture for each eye and packs both into the window.", &modes, 5),
                            slider("g:stereo_strength", "Eye separation", "How deep the picture goes.", (5, 100, 5, 40), "%", ""),
                            slider("g:stereo_conv", "Convergence", "Where the screen sits in the scene.", (0, 500, 5, 0), " m", "Auto"),
                            slider("g:stereo_hud", "HUD depth", "", (-50, 50, 5, 0), "%", "At the screen"),
                        ],
                    },
                    ui::LauncherTab { name: "Controls".into(), blurb: "Your controller and mouse.".into(), rows: vec![
                        choice("c:layout_preset", "Layout preset", "", &["Nintendo", "Xbox / PC", "Swap Face", "Switch 2 Pro", "Custom", "Auto"], 5),
                        toggle("c:invert_camera_y", "Invert camera Y", "", false),
                    ] },
                    ui::LauncherTab { name: "Gameplay".into(), blurb: "How a start begins.".into(), rows: vec![
                        toggle("s:skip_opening", "Skip opening", "Skips the new-game opening.", false),
                    ] },
                ],
                version: "v4.1.0-stereo".into(),
                game_file: "the game.nup".into(),
                stereo_key: "g:stereo".into(),
                movies_offered: true,
                movies_on: false,
                movies_status: "Off: the cutscene movies play flat.".into(),
                movies_short: "Off".into(),
                movies_conditions: "What it takes
- An NVIDIA graphics card with 8 GB or more.
- About 7.5 hours on an RTX 3080.".into(),
                show_at_start: true,
                ..ui::Launcher::default()
            };
            let tab = std::env::var("SHOTS_TAB").ok().and_then(|t| t.parse::<i32>().ok()).unwrap_or(0);
            let _ = tab;
            println!("{:?}", ui.launcher(&ask));
            None
        }
        other => {
            eprintln!("no window {other:?}");
            std::process::exit(2);
        }
    };
    println!("{hit:?}");
}
