use aequitas::systems::si::quantities::{Dimensionless, Length};
use aequitas::systems::si::units::Millimeter;
use hyperion_photon_mc::{
    photon::Photon,
    transport::{Boundary, Cell, End, Estimator, Grid, Material, Medium, Observer},
};
// ChaCha12 is a named, version-stable stream. SmallRng is explicitly
// platform-dependent and may change across rand releases, which would silently
// move seeded verification reference outputs.
use rand_chacha::{rand_core::SeedableRng, ChaCha12Rng};
pub const GRID: [usize; 3] = [512, 512, 208];
pub const BINS: usize = 64 * 64 * 52;
pub type Launch = ([f64; 3], [f64; 3]);

/// Archive coefficients are tabulated per millimetre. Convert them once per band.
pub fn material_per_mm(absorption: f64, extinction: f64, anisotropy: f64, index: f64) -> Material {
    let millimetre = Length::from_unit::<Millimeter>(1.);
    Material {
        absorption: Dimensionless::from_base(absorption) / millimetre,
        extinction: Dimensionless::from_base(extinction) / millimetre,
        anisotropy: Dimensionless::from_base(anisotropy),
        index: Dimensionless::from_base(index),
    }
}
pub struct Model<'a> {
    pub labels: &'a [u8],
    pub depths: &'a [u8],
    pub property: [Material; 7],
    pub exterior_index: Dimensionless,
}
pub struct Tally {
    pub count: [u64; 10], // escaped, absorbed, reached brain, reached contour, absorbed in brain, absorbed in contour, depth 10..40
    pub track_roi: f64,
    pub absorbed_roi_track: f64,
    pub map: Vec<f64>,
}
fn flat([i, j, k]: [usize; 3]) -> usize {
    (i * GRID[1] + j) * GRID[2] + k
}

impl Medium for Model<'_> {
    fn material(&self, cell: Cell) -> Option<Material> {
        let id = (self.labels[flat(cell)] & 15) as usize;
        if id == 0 {
            return None;
        }
        Some(self.property[id])
    }
    fn exterior(&self, _: Cell, next: Option<Cell>, _: usize, _: bool) -> Boundary {
        if next.is_none() {
            Boundary::Open
        } else {
            Boundary::Dielectric(self.exterior_index)
        }
    }
}
struct Passage<'a> {
    model: &'a Model<'a>,
    out: &'a mut Tally,
    first: [bool; 2],
    depth: u8,
}
impl Observer for Passage<'_> {
    fn segment(&mut self, cell: Cell, m: Material, length: Length, _: Dimensionless) {
        // A face or corner can assign a cell a segment of exactly zero length.
        if length.into_base() == 0. {
            return;
        }
        let d = length.in_unit::<Millimeter>();
        let index = flat(cell);
        let label = self.model.labels[index];
        self.first[0] |= matches!(label & 15, 4 | 5);
        self.first[1] |= label & 16 != 0;
        self.depth = self.depth.max(self.model.depths[index]);
        if label & 16 != 0 {
            self.out.track_roi += d;
            self.out.absorbed_roi_track += (length * m.absorption).into_base();
        }
        if !self.out.map.is_empty() {
            self.out.map[(cell[0] / 8 * 64 + cell[1] / 8) * 52 + cell[2] / 4] += d;
        }
    }
    fn absorb(&mut self, cell: Cell, _: Dimensionless) {
        let label = self.model.labels[flat(cell)];
        // A collision on a face still deposits energy in its assigned cell.
        self.first[0] |= matches!(label & 15, 4 | 5);
        self.first[1] |= label & 16 != 0;
        self.depth = self.depth.max(self.model.depths[flat(cell)]);
        self.out.count[1] += 1;
        self.out.count[4] += matches!(label & 15, 4 | 5) as u64;
        self.out.count[5] += (label & 16 != 0) as u64;
    }
}
impl Model<'_> {
    pub fn run(&self, sources: &[Launch], per_source: usize, seed: u64, record_map: bool) -> Tally {
        let grid = Grid {
            shape: GRID,
            spacing: [0.5, 0.5, 1.].map(Length::from_unit::<Millimeter>),
        }
        .prepare()
        .expect("valid optical grid");
        let mut rng = ChaCha12Rng::seed_from_u64(seed);
        let mut out = Tally {
            count: [0; 10],
            track_roi: 0.,
            absorbed_roi_track: 0.,
            map: if record_map {
                vec![0.; BINS]
            } else {
                Vec::new()
            },
        };
        for &(position, direction) in sources {
            for _ in 0..per_source {
                let mut passage = Passage {
                    model: self,
                    out: &mut out,
                    first: [false; 2],
                    depth: 0,
                };
                let end = grid
                    .try_trace(
                        Photon {
                            position: position.map(Length::from_unit::<Millimeter>),
                            direction: direction.map(Dimensionless::from_base),
                            weight: Dimensionless::from_base(1.),
                        },
                        self,
                        &mut passage,
                        Estimator::Analog,
                        [usize::MAX; 2],
                        &mut rng,
                    )
                    .expect("valid optical transport");
                let Passage { first, depth, .. } = passage;
                match end {
                    End::Escaped { .. } => out.count[0] += 1,
                    End::Absorbed => (),
                    other => panic!("unexpected packet termination {other:?}"),
                }
                for (i, hit) in first.into_iter().enumerate() {
                    out.count[2 + i] += hit as u64;
                }
                for (i, limit) in [10, 20, 30, 40].into_iter().enumerate() {
                    out.count[6 + i] += (depth >= limit) as u64;
                }
            }
        }
        out
    }
}

#[cfg(test)]
mod verification {
    use super::*;
    #[test]
    fn pure_absorber_matches_beer_lambert_and_track_length() {
        let _case = crate::test_trace::case();
        let arrange = tracing::info_span!("arrange").entered();
        // An index-matched 10 mm slab without scattering gives exponential survival.
        let size: usize = GRID.iter().product();
        let mut labels = vec![0; size];
        let depth = vec![0; size];
        for k in 20..30 {
            labels[flat([4, 4, k])] = 16 + 4;
        }
        let mut property = [material_per_mm(0., 0., 0., 1.37); 7];
        property[4] = material_per_mm(0.1, 0.1, 0., 1.37);
        let model = Model {
            labels: &labels,
            depths: &depth,
            property,
            exterior_index: Dimensionless::from_base(1.37),
        };
        let n = 100_000;
        drop(arrange);
        let act = tracing::info_span!("act").entered();
        let out = model.run(&[([2.25, 2.25, 20.], [0., 0., 1.])], n, 3977, true);
        drop(act);
        let _phase = tracing::info_span!("assert").entered();
        let p = (-1_f64).exp();
        let se = (p * (1. - p) / n as f64).sqrt();
        assert!((out.count[0] as f64 / n as f64 - p).abs() < 5. * se);
        assert_eq!(out.count[1] + out.count[0], n as u64);
        assert_eq!(out.count[2], n as u64);
        assert_eq!(out.count[5], out.count[1]);
        // Per-packet absorbed track is bounded in [0,1], so SE <= 1/(2 sqrt(n)).
        assert!((out.absorbed_roi_track / n as f64 - (1. - p)).abs() < 2.5 / (n as f64).sqrt());
        assert!((out.map.iter().sum::<f64>() / out.track_roi - 1.).abs() < 1e-10);
    }
}

#[cfg(test)]
mod first_entry_tests {
    use super::*;
    #[test]
    fn launch_on_face_moving_out_scores_no_path_in_initial_cell() {
        let _case = crate::test_trace::case();
        let arrange = tracing::info_span!("arrange").entered();
        let size = GRID.iter().product();
        let mut labels = vec![0; size];
        let mut depths = vec![0; size];
        labels[flat([1, 0, 0])] = 4 + 16;
        depths[flat([1, 0, 0])] = 40;
        let model = Model {
            labels: &labels,
            depths: &depths,
            property: [material_per_mm(0., 0., 0., 1.37); 7],
            exterior_index: Dimensionless::from_base(1.37),
        };
        drop(arrange);
        let act = tracing::info_span!("act").entered();
        let out = model.run(&[([0.5, 0.25, 0.5], [-1., 0., 0.])], 1, 19, false);
        drop(act);
        let _phase = tracing::info_span!("assert").entered();
        assert_eq!(out.count, [1, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
        assert_eq!(out.track_roi, 0.);
    }
}
