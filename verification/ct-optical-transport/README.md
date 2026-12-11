# Registered head optical transport

This is the Atlas runner for the WeberBrain CT/MR penetration study. It depends directly on Hyperion packet transport and requires no acoustic, ultrasound or therapy crate. The case owns its CT material lookup, emitter positions, open outer scan, scalp-air boundary, track-length maps and first-entry statistics. Hyperion owns each flight and interaction.

Run the executable from the prepared study directory. It expects the study's `results/model.json`, `results/contacts.csv`, native C-order `work/labels.bin` and `work/depth.bin`, each binary volume shaped 512 × 512 × 208. See `main.rs` for coefficient and contact parsing. Arguments are fit angle, independent batches, packets per emitter per batch and an optional layout (`home` or `pro`). Home is the default. Per-band JSON tallies and baseline track-length maps are written into the case's results directory. A matched-index absorption-only slab test exercises this same path against Beer–Lambert transmission.

The default baseline used 78°, 28 batches and 28,000 packets per emitter. Replay both 68° and 85° sensitivity fits with 14 batches and 5,600 packets per emitter.

## Source and interface verification (runner 0.2.0)

| Layout | Apertures on the registered head | Emitters per wavelength | Total emitters |
| --- | ---: | ---: | ---: |
| Home | 228 | 76 | 228 |
| Pro | 228 | 228 | 684 |

Supply the full Home-labelled coordinate table for either layout. The file contains two aperture positions per wavelength on each of the 38 panels at each fit. Pro launches each wavelength along each of the 228 registered axes. This assumes the three beams at each Pro aperture share a position and direction. The manufacturer specifies six sources per wavelength per Pro panel. Per-diode beam profiles and the fit on this head require independent measurements. [Home specification](https://webermedical.com/en/home-use/products/weberbrain/) · [Pro specification](https://webermedical.com/en/clinic/products/weberbrain-pro/)

Use `weberbrain-transport 78 1 2048 pro` from a prepared case directory for a single Pro batch. Pro outputs use the prefix `pro_fit`. Home retains `fit`. Each band records the layout, emitter count, packets per emitter and tissue indices. To convert a band track-length sum to fluence rate, divide by the number of launched packets and the tally volume, then multiply by the band's total coupled optical power, using consistent length units. The transport tally contains no assumption about per-diode watts. Use separate output directories for different index or power studies.

The optional `refractive_indices` array in `model.json` follows tissue labels 1 through 6. It supplies one index per tissue for all three wavelengths. Omitting it reproduces the uniform internal index of 1.37. The exterior of segmented tissue has index 1.0 and the scan edge is open. Hyperion samples unpolarized Fresnel reflection and applies Snell refraction at internal voxel faces. The launch starts at the registered contact inside tissue. The model therefore requires a separate estimate of coupling into tissue for an absolute power calculation. [MCML reference implementation](https://omlc.org/software/mc/mcml/)

- [x] A lossless two-layer slab with incident sine 0.8 and indices 1.5 and 1.0 gives total internal reflection. All 76 Home packets at 808 nm stay out of the second layer. The old runner scored 76 entries.
- [x] A spatially marked slab intercepts 76 Home rays at 680 nm, zero at the other Home bands and 76 at each Pro band. This checks aperture assignment independently of total launch count.
- [x] A launch exactly on a face and directed out of its starting voxel contributes zero path and zero penetration there. A collision depositing weight still counts as reaching its cell.
- [x] On the registered CT/MR, batch zero matches all ten archived counters and both contour track tallies at 680, 808 and 1064 nm for both Home checks below. For Pro, every packet terminates in escape or absorption. The direct Pro run uses a single random stream per band and batch across the aperture list. The historical grouped study restarted the stream for each group.

| Case | Fit | Tissue indices | Packets per emitter | Packets across three bands |
| --- | ---: | --- | ---: | ---: |
| Home, archived batch zero | 68° | Uniform 1.37 | 5,600 | 1,276,800 |
| Home, archived batch zero | 78° | 1.37, 1.43, 1.33, 1.37, 1.38, 1.46 | 28,000 | 6,384,000 |
| Pro, direct launch check | 78° | Same six indices | 2,048 | 1,400,832 |

The analytical cases verify transport and scoring. The registered runs verify computational reproducibility on one anatomy. Estimating uncertainty in Pro fluence requires multiple independent batches. Measuring transmitted power and angular spread at the scalp remains a separate validation step.

## Independent multiple-scattering benchmark

The published MCML three-layer example includes isotropic and forward scattering, absorption, internal reflection at the slab-air interfaces, and an initial specular reflection of 2.43729%. Run `python3 verification/mcml_slab.py /path/to/weberbrain-transport` from this example directory. The driver supplies the MCML optical coefficients to the normal CT-case executable. Three independent band seeds sample the same phantom. The two lossless detector planes intercept every escaping packet. Results are fractions of incident energy. [Published MCML input and output](https://omlc.org/software/mc/mcml/mcml-src/sample.mco)

| Observable | Atlas, 1,003,200 packets | MCML, 1,000,000 packets | Difference (percentage points) |
| --- | ---: | ---: | ---: |
| Diffuse reflectance | 23.81145% | 23.75440% | +0.0570 |
| Absorption | 64.14855% | 64.15940% | −0.0108 |
| Transmission | 9.60271% | 9.64896% | −0.0462 |

This is a numerical comparison against an independent solver for a defined slab. The published MCML output omits sampling variances. The driver uses the published fractions as fixed regression targets and derives its tolerance from the Atlas analog sampling budget.

## Sampling

Runner 0.2.1 and later seed `ChaCha12` (`rand_chacha`) separately per batch. Runner 0.2.0 used `SmallRng`, whose algorithm is platform-dependent and not stable across `rand` releases. The Moirai scheduler migration plus the named stream deliberately changes seeded Monte-Carlo histories at the same seed; the transport and statistical tests do not depend on a particular stream. The archived-study comparison below was produced by 0.2.0 and must be regenerated before it is treated as a byte-level baseline for 0.2.1.

## Replay against the archived study

The extraction with the original millimetre arithmetic reproduced all nine JSON tallies and three baseline maps byte for byte. The Aequitas runner converts the study millimetres and inverse millimetres into SI before propagation. We repeated all 214,502,400 packet histories with the original seeds and emitter fits. Each batch accounted for every launch as absorption or escape.

| Baseline wavelength | Change in contour absorption | Paired standard error of change | Relative L1 difference in track-length map |
| --- | ---: | ---: | ---: |
| 680 nm | +0.942% | 0.900% | 0.0483% |
| 808 nm | +0.101% | 0.126% | 0.0275% |
| 1064 nm | −1.04 × 10⁻⁸% | <0.000001% | 5.03 × 10⁻¹⁰% |

Contour absorption uses the sum of μa times path length in the contour. Changes and their paired standard errors use the archived mean as denominator. The map comparison uses the sum of absolute bin differences divided by the archived sum. Across all fits the largest absolute change in contour absorption was 0.942%. The archived 680 nm baseline estimate itself had an 8.20% batch standard error. A single seed can follow different collision histories when coordinate rounding changes. These comparisons measure numerical reproducibility on this anatomy.
