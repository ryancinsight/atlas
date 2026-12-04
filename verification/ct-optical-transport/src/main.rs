use aequitas::systems::si::quantities::Dimensionless;
mod optics;
mod sources;
#[cfg(test)]
#[path = "../tests/support/trace.rs"]
mod test_trace;
mod transport;
use rayon::prelude::*;
use serde_json::{json, Value};
use sources::{Layout, BANDS};
use std::{
    env, fs,
    io::{BufWriter, Write},
};
use transport::{Model, BINS, GRID};

fn main() {
    let args = env::args().skip(1).collect::<Vec<_>>();
    assert!(
        (3..=4).contains(&args.len()),
        "fit angle, batches, packets per emitter per batch, optional layout (home or pro)"
    );
    let fit = args[0].parse::<usize>().unwrap();
    let batches = args[1].parse::<usize>().unwrap();
    let per_source = args[2].parse::<usize>().unwrap();
    assert!(
        batches > 0 && per_source > 0,
        "batch and packet counts must be positive"
    );
    let layout = match args.get(3).map(String::as_str) {
        None | Some("home") => Layout::Home,
        Some("pro") => Layout::Pro,
        _ => panic!("layout must be home or pro"),
    };
    let result: Value = serde_json::from_slice(&fs::read("results/model.json").unwrap()).unwrap();
    let labels = fs::read("work/labels.bin").unwrap();
    let depths = fs::read("work/depth.bin").unwrap();
    assert_eq!(labels.len(), GRID.iter().product::<usize>());
    assert_eq!(labels.len(), depths.len());
    let contacts = fs::read_to_string("results/contacts.csv").unwrap();
    let sources = layout
        .sources(&contacts, fit)
        .expect("registered aperture layout");
    let optics = optics::Optics::read(&result).expect("optical material table");
    for (band, &nm) in BANDS.iter().enumerate() {
        let sources = &sources[band];
        let packets = per_source
            .checked_mul(sources.len())
            .expect("packet count overflow");
        let model = Model {
            labels: &labels,
            depths: &depths,
            property: optics.bands[band],
            exterior_index: Dimensionless::from_base(1.),
        };
        let estimates = (0..batches)
            .into_par_iter()
            .map(|b| {
                model.run(
                    sources,
                    per_source,
                    230011 + (fit as u64) * 1000000 + (nm as u64) * 100 + b as u64,
                    fit == 78,
                )
            })
            .collect::<Vec<_>>();
        let mut acc = vec![0.; BINS];
        let mut rows = Vec::new();
        for sample in estimates {
            assert_eq!(sample.count[0] + sample.count[1], packets as u64);
            assert!(sample.count[3] >= sample.count[5] && sample.count[2] >= sample.count[4]);
            for (a, v) in acc.iter_mut().zip(sample.map) {
                *a += v;
            }
            rows.push(json!({"counts":sample.count,"roi_track_mm":sample.track_roi,"roi_absorbed_track":sample.absorbed_roi_track}));
        }
        let prefix = match layout {
            Layout::Home => "",
            Layout::Pro => "pro_",
        };
        let stem = format!("results/{prefix}fit{fit}_{nm}");
        if fit == 78 {
            let mut file = BufWriter::new(fs::File::create(format!("{stem}.track")).unwrap());
            for value in acc {
                file.write_all(&value.to_le_bytes()).unwrap();
            }
            file.flush().unwrap();
        }
        fs::write(
            format!("{stem}.json"),
            serde_json::to_vec_pretty(&json!({"layout":layout.name(),"emitters_per_band":sources.len(),"refractive_indices":optics.indices,"per_emitter":per_source,"batches":rows})).unwrap(),
        )
        .unwrap();
        eprintln!(
            "Finished fit {fit}, {nm} nm, {} packets",
            (batches as u128) * (packets as u128)
        );
    }
}
