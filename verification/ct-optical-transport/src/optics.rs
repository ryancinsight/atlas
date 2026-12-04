//! Case coefficients are in inverse millimetres and listed in voxel label order.
use crate::transport::material_per_mm;
use hyperion_photon_mc::transport::Material;
use serde_json::Value;

pub struct Optics {
    pub bands: [[Material; 7]; 3],
    pub indices: [f64; 6],
}

impl Optics {
    pub fn read(model: &Value) -> Result<Self, String> {
        let indices = match model.get("refractive_indices") {
            Some(values) => serde_json::from_value::<[f64; 6]>(values.clone())
                .map_err(|e| format!("expected six tissue refractive indices: {e}"))?,
            None => [1.37; 6],
        };
        if !indices.iter().all(|n| n.is_finite() && *n > 0.) {
            return Err("tissue indices must be finite and positive".into());
        }
        let coefficients: [[[f64; 3]; 6]; 3] =
            serde_json::from_value(model["coefficients"].clone()).map_err(|e| {
                format!("expected three bands of six tissue coefficient triples: {e}")
            })?;
        let mut bands = [[material_per_mm(0., 0., 0., 1.); 7]; 3];
        for (band, tissues) in coefficients.into_iter().enumerate() {
            for (i, [absorption, scattering, g]) in tissues.into_iter().enumerate() {
                let extinction = absorption + scattering;
                let material = material_per_mm(absorption, extinction, g, indices[i]);
                if absorption < 0.
                    || scattering < 0.
                    || !material.extinction.into_base().is_finite()
                    || !(-1.0..=1.0).contains(&g)
                {
                    return Err(format!(
                        "invalid optical coefficients in band {band}, label {}",
                        i + 1
                    ));
                }
                bands[band][i + 1] = material;
            }
        }
        Ok(Self { bands, indices })
    }
}
