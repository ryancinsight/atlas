use std::{
    io::Write,
    process::{Command, Output, Stdio},
};

fn run(depth: &str, spectrum: &str) -> Output {
    let mut p = Command::new(env!("CARGO_BIN_EXE_photomedicine-verification"))
        .args([depth, "4000000"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    p.stdin
        .take()
        .unwrap()
        .write_all(spectrum.as_bytes())
        .unwrap();
    p.wait_with_output().unwrap()
}
fn values(depth: &str, spectrum: &str) -> Vec<f64> {
    let result = run(depth, spectrum);
    assert!(result.status.success(), "{:?}", result.stderr);
    String::from_utf8(result.stdout)
        .unwrap()
        .lines()
        .nth(1)
        .unwrap()
        .split(',')
        .map(|s| s.parse().unwrap())
        .collect()
}
#[test]
fn laser_and_spectral_led_respect_partition_and_photon_energy() {
    // mu_a=1, mu_s'=299 -> mu_eff=30/m. z=1/30 m is one e-fold.
    let depth = (1.0_f64 / 30.).to_string();
    let laser = values(&depth, "800 10 1 0 299 0\n");
    let led = values(&depth, "600 4 0.75 0.25 299 0.5\n800 6 0.75 0.25 299 0.5\n");
    let expected = 10. / std::f64::consts::E;
    let eps = 16. * f64::EPSILON;
    for result in [&laser, &led] {
        assert!((result[0] / expected - 1.).abs() < eps);
        assert!((result[1] / (expected / 4e6) - 1.).abs() < eps);
    }
    assert_eq!(laser[2], 0.);
    assert_eq!(laser[3], 0.);
    assert!((led[2] / (expected / 4.) - 1.).abs() < eps);
    // Independent exact SI constants; photons carry hc/lambda joules.
    let production = (4. * 600. + 6. * 800.) * 1e-9 / std::f64::consts::E * 0.25 * 0.5
        / (6.62607015e-34 * 299792458. * 6.02214076e23);
    assert!((led[3] / production - 1.).abs() < eps);
}
#[test]
fn dark_source_and_zero_yield() {
    assert_eq!(values("0", "800 0 1 0 299 0\n"), [0.; 4]);
    let dark_chemistry = values("0", "680 1 0.75 0.25 299 0\n");
    assert_eq!(dark_chemistry[2], 0.25);
    assert_eq!(dark_chemistry[3], 0.);
}
#[test]
fn reject_invalid_coefficients_and_spectra() {
    for row in [
        "",
        "800 -1 1 0 299 0",
        "800 1 0 -1 299 0",
        "0 1 1 0 299 0",
        "800 1 1 0 299 1.1",
        "800 NaN 1 0 299 0",
        "800 1 1 0 299",
        "800 1 1 0 299 0\nbad",
    ] {
        let result = run("0", row);
        assert!(!result.status.success());
        assert!(result.stdout.is_empty());
    }
    assert!(!run("-1", "800 1 1 0 299 0").status.success());
}
