# Standalone laser and LED verification

This executable composes Hyperion’s public planar diffusion attenuation and deposition laws with an optical-to-thermal energy balance and the initial type-II photochemical source term. It runs outside Kwavers. A monochromatic laser supplies one spectral row. An LED supplies integrated bands with their own absorption, scattering and quantum yield. Spectral density inputs require integration over each bin first.

From an Atlas checkout with the pinned submodules initialized, run the following analytical phantom at the depth of one attenuation length. The first argument is depth in metres and the second is volumetric heat capacity in J/(m³ K).

```sh
manifest="$PWD/verification/photomedicine/Cargo.toml"
cd "$(mktemp -d)"
printf '800 10 1 0 299 0\n' | cargo +1.97.0 run --locked --quiet --manifest-path "$manifest" -- 0.03333333333333333 4000000
printf '600 4 0.75 0.25 299 0.5\n800 6 0.75 0.25 299 0.5\n' | cargo +1.97.0 run --locked --quiet --manifest-path "$manifest" -- 0.03333333333333333 4000000
cargo +1.97.0 test --locked --manifest-path "$manifest"
```

Using an external working directory keeps the Atlas root’s unrelated Cargo patches out of this example’s locked dependency graph.

Each row gives wavelength (nm), surface scalar fluence rate (W/m²), background absorption, sensitizer absorption, reduced scattering (all m⁻¹), and effective singlet oxygen quantum yield (mol/mol of photons absorbed by sensitizer). All example inputs are analytical fixtures. Each row has μeff = 30 m⁻¹, so the two spectra have the same total deposition of 10/e W/m³ at this depth.

The deposited power density divided by volumetric heat capacity gives the initial adiabatic temperature slope if all deposited energy thermalizes. It is a thermal equivalent, not a claim of PBM efficacy. The optical model for cold laser/PBM exposure reports physical deposition. The PDT observable is the onset production rate in mol/(m³ s), summing sensitizer-absorbed power times effective yield divided by molar photon energy. No simultaneous double allocation of absorbed energy is implied. This calculation assumes a specified initial yield at the local oxygenation and sensitizer state. Time-dependent oxygen supply, bleaching, diffusion of species, and biological endpoints require independent parameters and response models. A full 3D brain field comes from spatial transport, not this planar benchmark.

The kinetics distinction is developed by Wang et al. in [Explicit dosimetry for photodynamic therapy](https://pmc.ncbi.nlm.nih.gov/articles/PMC3071971/).
