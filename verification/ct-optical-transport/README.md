# Registered head optical transport

This is the Atlas runner for the WeberBrain CT/MR penetration study. It depends directly on Hyperion packet transport and requires no acoustic, ultrasound or therapy crate. The case owns its CT material lookup, emitter positions, open outer scan, scalp-air boundary, track-length maps and first-entry statistics. Hyperion owns each flight and interaction.

Run the executable from the prepared study directory. It expects the study's `results/model.json`, `results/contacts.csv`, native C-order `work/labels.bin` and `work/depth.bin`, each binary volume shaped 512 × 512 × 208. See `main.rs` for coefficient and contact parsing. Arguments are fit angle, independent batches and packets per emitter per batch. Per-band JSON tallies and baseline track-length maps are written into the case's results directory. A matched-index absorption-only slab test exercises this same path against Beer–Lambert transmission.

The default baseline used 78°, 28 batches and 28,000 packets per emitter. Replay both 68° and 85° sensitivity fits with 14 batches and 5,600 packets per emitter.

## Replay against the archived study

The extraction with the original millimetre arithmetic reproduced all nine JSON tallies and three baseline maps byte for byte. The Aequitas runner converts the study millimetres and inverse millimetres into SI before propagation. We repeated all 214,502,400 packet histories with the original seeds and emitter fits. Each batch accounted for every launch as absorption or escape.

| Baseline wavelength | Change in contour absorption | Paired standard error of change | Relative L1 difference in track-length map |
| --- | ---: | ---: | ---: |
| 680 nm | +0.942% | 0.900% | 0.0483% |
| 808 nm | +0.101% | 0.126% | 0.0275% |
| 1064 nm | −1.04 × 10⁻⁸% | <0.000001% | 5.03 × 10⁻¹⁰% |

Contour absorption uses the sum of μa times path length in the contour. Changes and their paired standard errors use the archived mean as denominator. The map comparison uses the sum of absolute bin differences divided by the archived sum. Across all fits the largest absolute change in contour absorption was 0.942%. The archived 680 nm baseline estimate itself had an 8.20% batch standard error. A single seed can follow different collision histories when coordinate rounding changes. These comparisons measure numerical reproducibility on this anatomy.
