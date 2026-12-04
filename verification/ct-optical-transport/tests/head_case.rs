//! The registered-case CLI on a lossless two-layer slab. A launch with
//! sin(theta)=4/5 totally reflects from n=1.5 into n=1.0.
#[path = "support/trace.rs"]
mod trace;
use serde_json::{json, Value};
use std::{
    fmt::Write as _,
    fs,
    io::{Seek, SeekFrom, Write},
    path::PathBuf,
    process::{Command, Output},
    sync::atomic::{AtomicUsize, Ordering},
};

struct Case(PathBuf);
impl Drop for Case {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap();
    }
}
impl Case {
    fn slab(indices: Option<Value>) -> Self {
        let _phase = tracing::info_span!("arrange").entered();
        static SERIAL: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "atlas-optical-slab-{}-{}",
            std::process::id(),
            SERIAL.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).unwrap();
        let case = Self(path);
        for dir in ["results", "work"] {
            fs::create_dir(case.0.join(dir)).unwrap();
        }
        for name in ["labels", "depth"] {
            let mut f = fs::File::create(case.0.join(format!("work/{name}.bin"))).unwrap();
            f.set_len(512 * 512 * 208).unwrap();
            if name == "labels" {
                for i in 0..512 {
                    f.seek(SeekFrom::Start(i * 512 * 208)).unwrap();
                    f.write_all(&[1, 16 + 4]).unwrap();
                }
            }
        }
        let mut contacts = String::from("fit_deg,panel,nm,sim_x_mm,sim_y_mm,sim_z_mm,dx,dy,dz\n");
        for i in 0..228 {
            writeln!(
                contacts,
                "68,{},{},{},0.25,0.75,0.8,0,0.6",
                i / 6 + 1,
                [680, 808, 1064][(i / 2) % 3],
                10.25 + i as f64 * 0.5
            )
            .unwrap();
        }
        fs::write(case.0.join("results/contacts.csv"), contacts).unwrap();
        let mut model = json!({"coefficients":vec![vec![[0.,0.,0.];6];3]});
        if let Some(value) = indices {
            model["refractive_indices"] = value;
        }
        fs::write(case.0.join("results/model.json"), model.to_string()).unwrap();
        case
    }
    fn run(&self, extra: &[&str]) -> Output {
        let _phase = tracing::info_span!("act", args = ?extra).entered();
        Command::new(env!("CARGO_BIN_EXE_weberbrain-transport"))
            .current_dir(&self.0)
            .args(["68", "1", "1"])
            .args(extra)
            .output()
            .unwrap()
    }
    fn counts(&self, stem: &str) -> Vec<u64> {
        let _phase = tracing::info_span!("assert", stem).entered();
        let data: Value =
            serde_json::from_slice(&fs::read(self.0.join(format!("results/{stem}.json"))).unwrap())
                .unwrap();
        serde_json::from_value(data["batches"][0]["counts"].clone()).unwrap()
    }
}
#[test]
fn home_and_pro_launch_every_spectral_emitter() {
    let _case = trace::case();
    let case = Case::slab(Some(json!(vec![1.; 6])));
    // A vertical ray sees the ROI only below the two Home 680 nm positions on
    // each panel. Repeating a single band three times gives the wrong answer.
    let contacts = case.0.join("results/contacts.csv");
    let axes = fs::read_to_string(&contacts)
        .unwrap()
        .replace("0.8,0,0.6", "0,0,1");
    fs::write(contacts, axes).unwrap();
    let mut labels = fs::OpenOptions::new()
        .write(true)
        .open(case.0.join("work/labels.bin"))
        .unwrap();
    for i in 0..228 {
        labels
            .seek(SeekFrom::Start((20 + i) * 512 * 208 + 1))
            .unwrap();
        labels.write_all(&[if i % 6 < 2 { 20 } else { 1 }]).unwrap();
    }
    for (args, prefix, expected) in [(&[][..], "", 76), (&["pro"][..], "pro_", 228)] {
        let out = case.run(args);
        assert!(
            out.status.success(),
            "{}",
            String::from_utf8_lossy(&out.stderr)
        );
        for nm in [680, 808, 1064] {
            let counts = case.counts(&format!("{prefix}fit68_{nm}"));
            let crossings = if prefix == "pro_" || nm == 680 { 76 } else { 0 };
            assert_eq!((counts[0], counts[1], counts[3]), (expected, 0, crossings));
        }
    }
}
#[test]
fn total_internal_reflection_excludes_second_layer() {
    let _case = trace::case();
    let case = Case::slab(Some(json!([1.5, 1., 1., 1., 1., 1.])));
    let out = case.run(&[]);
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert_eq!(case.counts("fit68_808")[3], 0);
}
#[test]
fn malformed_indices_fail_before_writing_a_tally() {
    let _case = trace::case();
    for bad in [json!([1.37]), json!([1., 1., 1., 1., 1., 0.]), Value::Null] {
        let case = Case::slab(Some(bad));
        let status = case.run(&[]).status;
        let _phase = tracing::info_span!("assert").entered();
        assert!(!status.success());
        assert!(!case.0.join("results/fit68_680.json").exists());
    }
}

#[test]
fn invalid_source_geometry_is_rejected_before_transport() {
    let _case = trace::case();
    for (before, after) in [
        ("10.25,", "10.75,"),
        ("0.8,0,0.6", "0,0,0"),
        ("68,1,680", "68,2,680"),
    ] {
        let case = Case::slab(None);
        let path = case.0.join("results/contacts.csv");
        let contacts = fs::read_to_string(&path).unwrap();
        fs::write(path, contacts.replacen(before, after, 1)).unwrap();
        let status = case.run(&["pro"]).status;
        let _phase = tracing::info_span!("assert").entered();
        assert!(!status.success());
        assert!(!case.0.join("results/pro_fit68_680.json").exists());
    }
}
#[test]
fn invalid_last_band_coefficients_fail_before_first_band() {
    let _case = trace::case();
    for bad in [
        json!([-1., 1., 0.]),
        json!([0., -1., 0.]),
        json!([0., 1., 1.01]),
    ] {
        let case = Case::slab(None);
        let path = case.0.join("results/model.json");
        let mut model: Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        model["coefficients"][2][5] = bad;
        fs::write(path, model.to_string()).unwrap();
        let status = case.run(&[]).status;
        let _phase = tracing::info_span!("assert").entered();
        assert!(!status.success());
        assert!(!case.0.join("results/fit68_680.json").exists());
    }
}
