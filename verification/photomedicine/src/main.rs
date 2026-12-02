//! Homogeneous planar optical benchmark with spectral energy deposition,
//! thermal-equivalent initial slope and type-II oxygen generation at onset.
use aequitas::systems::si::{
    constants::{AVOGADRO_CONSTANT, PLANCK_CONSTANT, SPEED_OF_LIGHT},
    quantities::{Intensity, Length, ReciprocalLength},
};
use hyperion::{
    coefficient::{Absorption, InteractionCoefficient, ReducedScattering},
    quantity::{FluenceRate, PathLength},
    transport::{DiffusionCoefficients, absorbed_power_density},
};
use std::{
    error::Error,
    io::{self, BufRead},
};

fn main() -> Result<(), Box<dyn Error>> {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let [depth, capacity] = args.as_slice() else {
        return Err("expected depth_m and volumetric_heat_capacity_J_m3_K".into());
    };
    let depth = PathLength::new(Length::from_base(depth.parse::<f64>()?))?;
    let capacity: f64 = capacity.parse()?;
    if !(capacity.is_finite() && capacity > 0.) {
        return Err("invalid volumetric heat capacity".into());
    }
    let mut total = 0.;
    let mut sensitized = 0.;
    let mut oxygen = 0.;
    let mut bins = 0;
    for (line_no, line) in io::stdin().lock().lines().enumerate() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let values = line
            .split_whitespace()
            .map(str::parse::<f64>)
            .collect::<Result<Vec<_>, _>>()?;
        let [
            nm,
            surface,
            background,
            sensitizer,
            scattering,
            yield_factor,
        ] = values[..]
        else {
            return Err(format!("expected six spectral values on line {}", line_no + 1).into());
        };
        if !values.iter().all(|v| v.is_finite() && *v >= 0.) || nm == 0. || yield_factor > 1. {
            return Err(format!("invalid spectral input on line {}", line_no + 1).into());
        }
        let alpha = InteractionCoefficient::<_, Absorption>::new(ReciprocalLength::from_base(
            background + sensitizer,
        ))?;
        let ps =
            InteractionCoefficient::<_, Absorption>::new(ReciprocalLength::from_base(sensitizer))?;
        let reduced = InteractionCoefficient::<_, ReducedScattering>::new(
            ReciprocalLength::from_base(scattering),
        )?;
        let medium = DiffusionCoefficients::new(alpha, reduced)?;
        let transmission = medium
            .effective_attenuation()?
            .optical_depth(depth)?
            .transmission()
            .into_quantity()
            .into_base();
        let local = FluenceRate::new(Intensity::from_base(surface * transmission))?;
        total += absorbed_power_density(alpha, local)?
            .into_quantity()
            .into_base();
        let absorbed = absorbed_power_density(ps, local)?
            .into_quantity()
            .into_base();
        sensitized += absorbed;
        let joules_per_mole = (PLANCK_CONSTANT * SPEED_OF_LIGHT * AVOGADRO_CONSTANT
            / Length::from_base(nm * 1e-9))
        .into_base();
        oxygen += yield_factor * absorbed / joules_per_mole;
        bins += 1;
    }
    let thermal = total / capacity;
    if bins == 0
        || ![total, thermal, sensitized, oxygen]
            .iter()
            .all(|v| v.is_finite())
    {
        return Err("empty spectrum or unrepresentable result".into());
    }
    println!(
        "absorbed_W_m3,thermal_equivalent_K_s,sensitizer_absorbed_W_m3,initial_singlet_oxygen_mol_m3_s"
    );
    println!("{total:.17e},{thermal:.17e},{sensitized:.17e},{oxygen:.17e}");
    Ok(())
}
