//! The stereo edition's reports are its own: every link a player is given to report a problem opens its GitHub tracker
//! and the form there, and nothing it builds names an address of the Longshot team's to send to.

#![allow(missing_docs)]

use crash::names::{ISSUE_FORM, ISSUES, IssueFields, LINK_MAX, issue_url};
use std::path::Path;

const OWN: &str = "https://github.com/agrofubris/longshot-3d-stereo/issues/new";

fn root() -> std::path::PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..")
}

#[test]
fn the_links_open_this_edition_s_form_with_its_fields() {
    assert!(ISSUES.starts_with(OWN) && ISSUE_FORM.starts_with(OWN));
    let file = ISSUE_FORM.split("template=").nth(1).unwrap();
    let form = std::fs::read_to_string(root().join(".github/ISSUE_TEMPLATE").join(file)).unwrap();
    let url = issue_url(&IssueFields {
        title: "Game: a crash",
        version: "v4.2.0",
        gpu: "TestGPU & driver",
        system: "TestOS",
        what: "It stopped.",
        where_: "Kokiri Forest",
        settings: "FPS: 120",
    });
    assert!(
        url.starts_with(ISSUE_FORM) && url.len() <= LINK_MAX && url.contains("&gpu=TestGPU%20%26%20driver"),
        "{url}"
    );
    let mut fields = 0;
    for part in url[ISSUE_FORM.len()..].split('&').filter(|p| !p.is_empty()) {
        let key = part.split('=').next().unwrap();
        if key != "title" {
            fields += 1;
            assert!(form.contains(&format!("    id: {key}\n")), "the form has no field {key}");
        }
    }
    assert_eq!(fields, 7);
    assert!(form.contains("- Crash, freeze or black screen\n"), "the kind the crash window fills in");
}

#[test]
fn no_address_of_the_longshot_team_s_to_send_to() {
    let ini = std::fs::read_to_string(root().join("assets/addresses.ini")).unwrap();
    for key in ["crash_reports", "perf_reports"] {
        let line = ini.lines().find(|l| l.starts_with(key)).unwrap();
        assert_eq!(line.split_once('=').unwrap().1.trim(), "", "{key}");
    }
    for f in ["crash/src/names.rs", "build-driver/src/bug_report.rs", "longshot-builder/src/after.rs"] {
        let s = std::fs::read_to_string(root().join("builder/crates").join(f)).unwrap();
        assert!(!s.contains("MagicBeanDev/Longshot/issues") && !s.contains("\"Send report\""), "{f}");
    }
}
