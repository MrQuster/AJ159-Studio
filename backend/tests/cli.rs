use std::process::Command;
fn cli(args: &[&str]) -> (bool, String) {
    let o = Command::new(env!("CARGO_BIN_EXE_aj159ctl"))
        .args(args)
        .output()
        .unwrap();
    (o.status.success(), String::from_utf8(o.stdout).unwrap())
}
#[test]
fn previews_do_not_change_values() {
    let (ok, s) = cli(&["--simulate", "set", "dpi", "800"]);
    assert!(
        ok && s.contains("\"operation\":\"preview\"")
            && s.contains("\"dpi\":1200")
            && s.contains("\"requested_dpi\":800")
    );
}
#[test]
fn simulated_explicit_readback() {
    let (ok, s) = cli(&["--simulate", "--apply", "set", "rate", "4000"]);
    assert!(
        ok && s.contains("\"operation\":\"applied\"")
            && s.contains("\"rate_hz\":4000")
            && s.contains("\"mode\":\"simulated\"")
    );
}
#[test]
fn invalid_flags_and_unknowns_fail_before_open() {
    for a in [
        vec!["--simulate", "--apply", "status"],
        vec!["--simulate", "--device", "/dev/hidraw0", "status"],
        vec!["set", "lod", "4"],
        vec!["--device", "/tmp/x", "status"],
        vec!["flash"],
        vec!["set", "rate", "6000"],
    ] {
        let (ok, s) = cli(&a);
        assert!(!ok && s.contains("\"ok\":false"));
    }
}
#[test]
fn clock_never_claims_confirmed_readback() {
    let (ok, s) = cli(&[
        "--simulate",
        "set",
        "clock",
        "2026-12-31T23:59:59",
        "--apply",
    ]);
    assert!(ok && s.contains("\"operation\":\"sent_unverified\""));
}

#[test]
fn requested_stage_independent_xy_roundtrip() {
    let (ok,s)=cli(&["--simulate","--apply","set","dpi-stage","2349:1759:1:2:6:4:800:800:1600:2400"]);
    assert!(ok && s.contains("\"stage_write\":true") && s.contains("[1600,2400]") && s.contains("\"active_slot\":2"));
    let (ok,s)=cli(&["--simulate","--apply","set","dpi-stage","2349:1759:1:2:6:4:801:800:1600:2400"]);
    assert!(!ok && s.contains("\"ok\":false"));
}
