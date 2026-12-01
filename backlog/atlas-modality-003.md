<a id="atlas-modality-003"></a>
## ATLAS-MODALITY-003 — Spatial optical diffusion and RF/EM promotion watchpoint [arch] — blocked

Shared optical photon Monte Carlo is implemented for Kwavers and the standalone CT/MR light study. The Hyperion law crate and `hyperion-photon-mc` are separate workspace members. The planar laser/LED/PDT benchmark runs without an acoustic dependency.

The remaining spatial diffusion and RF/EM tracks need separate production consumers. Sonoluminescence, SDT and optoacoustic coupling stay with Kwavers. See [ADR 0032](../docs/adr/0032-modality-transport-and-therapy-boundaries.md).
