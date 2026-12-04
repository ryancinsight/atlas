//! A contact row identifies an aperture by its Home wavelength. In the Pro
//! layout each aperture carries all three wavelengths on its registered axis.
use crate::transport::Launch;
use std::collections::HashSet;

pub const BANDS: [usize; 3] = [680, 808, 1064];
const PANELS: usize = 38;
const PAIR: usize = 2;

#[derive(Clone, Copy)]
pub enum Layout {
    Home,
    Pro,
}
impl Layout {
    pub fn name(self) -> &'static str {
        match self {
            Self::Home => "home",
            Self::Pro => "pro",
        }
    }

    pub fn sources(self, contacts: &str, fit: usize) -> Result<[Vec<Launch>; 3], String> {
        let mut sources: [Vec<Launch>; 3] = Default::default();
        let mut counts = [[0; 3]; PANELS];
        let mut positions = HashSet::new();
        for row in contacts.lines().skip(1) {
            let fields: Vec<_> = row.split(',').collect();
            let get = |i: usize| fields.get(i).copied().ok_or("missing contact field");
            let integer = |i| {
                get(i)?
                    .parse::<usize>()
                    .map_err(|_| "invalid contact identifier")
            };
            if integer(0)? != fit {
                continue;
            }
            let panel = integer(1)?
                .checked_sub(1)
                .filter(|&p| p < PANELS)
                .ok_or("invalid panel number")?;
            let nm = integer(2)?;
            let band = BANDS
                .iter()
                .position(|b| *b == nm)
                .ok_or("unknown contact wavelength")?;
            let coord = |i| {
                get(i)?
                    .parse::<f64>()
                    .ok()
                    .filter(|x| x.is_finite())
                    .ok_or("invalid contact coordinate")
            };
            let position = [coord(3)?, coord(4)?, coord(5)?];
            let direction = [coord(6)?, coord(7)?, coord(8)?];
            // Allow roundoff in normalizing the input (three squares, two additions,
            // a square root and component divisions) and checking its squared norm.
            let norm_squared: f64 = direction.iter().map(|v| v * v).sum();
            if (norm_squared - 1.).abs() > 8. * f64::EPSILON {
                return Err("contact direction must have unit length".into());
            }
            if !positions.insert(position.map(|x| if x == 0. { 0 } else { x.to_bits() })) {
                return Err("duplicate aperture position in registered fit".into());
            }
            counts[panel][band] += 1;
            let launch = (position, direction);
            match self {
                Self::Home => sources[band].push(launch),
                Self::Pro => sources.iter_mut().for_each(|s| s.push(launch)),
            }
        }
        if counts != [[PAIR; 3]; PANELS] {
            return Err(format!(
                "fit {fit} requires two apertures per Home band on each of {PANELS} panels"
            ));
        }
        Ok(sources)
    }
}
