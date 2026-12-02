use aequitas::systems::si::quantities::Dimensionless;
use transport::material_per_mm;
mod transport;
use rayon::prelude::*;
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{BufWriter, Write},
};
use transport::{Launch, Model, BINS, GRID};

fn main() {
    let args = env::args().skip(1).collect::<Vec<_>>();
    assert!(
        args.len() == 3,
        "fit angle, batches, packets per emitter per batch"
    );
    let fit = args[0].parse::<usize>().unwrap();
    let batches = args[1].parse::<usize>().unwrap();
    let per_source = args[2].parse::<usize>().unwrap();
    let result: Value = serde_json::from_slice(&fs::read("results/model.json").unwrap()).unwrap();
    let labels = fs::read("work/labels.bin").unwrap();
    let depths = fs::read("work/depth.bin").unwrap();
    assert_eq!(labels.len(), GRID.iter().product::<usize>());
    assert_eq!(labels.len(), depths.len());
    let contacts = fs::read_to_string("results/contacts.csv").unwrap();
    for (band, nm) in [680, 808, 1064].into_iter().enumerate() {
        let sources: Vec<Launch> = contacts
            .lines()
            .skip(1)
            .filter_map(|row| {
                let v = row.split(',').collect::<Vec<_>>();
                if v[0].parse::<usize>().unwrap() != fit || v[2].parse::<usize>().unwrap() != nm {
                    return None;
                }
                Some((
                    std::array::from_fn(|i| v[3 + i].parse().unwrap()),
                    std::array::from_fn(|i| v[6 + i].parse().unwrap()),
                ))
            })
            .collect();
        assert_eq!(sources.len(), 76);
        let property = std::array::from_fn(|m| {
            if m == 0 {
                material_per_mm(0.,0.,0.)
            } else {
                let coeff = &result["coefficients"][band][m - 1];
                let a = coeff[0].as_f64().unwrap();
                material_per_mm(
                    a,
                    a + coeff[1].as_f64().unwrap(),
                    coeff[2].as_f64().unwrap(),
                )
            }
        });
        let model = Model {
            labels: &labels,
            depths: &depths,
            property,
            exterior_index: Dimensionless::from_base(1.),
        };
        let estimates = (0..batches)
            .into_par_iter()
            .map(|b| {
                model.run(
                    &sources,
                    per_source,
                    230011 + (fit as u64) * 1000000 + (nm as u64) * 100 + b as u64,
                    fit == 78,
                )
            })
            .collect::<Vec<_>>();
        let mut acc = vec![0.; BINS];
        let mut rows = Vec::new();
        for sample in estimates {
            assert_eq!(sample.count[0] + sample.count[1], (per_source * 76) as u64);
            assert!(sample.count[3] >= sample.count[5] && sample.count[2] >= sample.count[4]);
            for (a, v) in acc.iter_mut().zip(sample.map) {
                *a += v;
            }
            rows.push(json!({"counts":sample.count,"roi_track_mm":sample.track_roi,"roi_absorbed_track":sample.absorbed_roi_track}));
        }
        let stem = format!("results/fit{fit}_{nm}");
        if fit == 78 {
            let mut file = BufWriter::new(fs::File::create(format!("{stem}.track")).unwrap());
            for value in acc {
                file.write_all(&value.to_le_bytes()).unwrap();
            }
        }
        fs::write(
            format!("{stem}.json"),
            serde_json::to_vec_pretty(&json!({"per_emitter":per_source,"batches":rows})).unwrap(),
        )
        .unwrap();
        eprintln!(
            "Finished fit {fit}, {nm} nm, {} packets",
            batches * per_source * 76
        );
    }
}
