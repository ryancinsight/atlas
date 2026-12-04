<a id="atlas-modality-003"></a>
## ATLAS-MODALITY-003 — Spatial optical diffusion and RF/EM promotion watchpoint [arch] — blocked

The standalone CT/MR study resolves the merged optical packet engine. Atlas pins the merged [Kwavers Physics 6.0 adapter](https://github.com/ryancinsight/kwavers/pull/1201). The shared [packet crate 0.2.0](https://crates.io/crates/hyperion-photon-mc/0.2.0) is published. The Hyperion law crate and `hyperion-photon-mc` are separate workspace members. The planar laser/LED/PDT benchmark runs without an acoustic dependency.

All nine [Kwavers release packages](https://github.com/ryancinsight/kwavers/commit/ebc3d44fa63a78cc073f4eedec2b7773798ca747) resolve from crates.io. Their archive checksums match the registry and consumer lockfile, and every archive records the release commit. The Atlas pin at `08c3c0170` includes that commit. In a fresh consumer of the published adapter, sixteen packets launched at the centre of the first of eight vacuum cells traverse 7.5 cell widths each. With a cell width of 1/1024 m, all 128 cell tallies agree exactly and total 0.1171875 m.

The registered head runner 0.2.0 [minor] closes the source-layout and tissue-interface checks. [Acceptance results and remaining coupling measurements](../verification/ct-optical-transport/README.md#source-and-interface-verification-runner-020).

The remaining spatial diffusion and RF/EM tracks need separate production consumers. Sonoluminescence, SDT and optoacoustic coupling stay with Kwavers. See [ADR 0032](../docs/adr/0032-modality-transport-and-therapy-boundaries.md).
