# Atlas patch sprint checklist

These are Atlas coordination milestones. A member records the Atlas gate beside its own package version or evidence-only candidate. A patch sprint closes on the linked evidence regardless of whether it produces a public artifact.

Each row has one checkable exit. Record the owner, candidate revision, command or workflow, artifact digest and reviewer in the [execution backlog](../../../backlog/atlas-stable-stack-001.md). The [handoff table](README.md#provider-changes-and-consumer-acceptance) supplies concrete product and artifact expectations. Independent lanes can run ahead while a blocking handoff remains open.

After any v0.y.9, use v0.y.10 and later for compatible repairs or reruns that still belong to that minor. Add a separate row for each extra patch, record its exact entry issue and evidence, and rerun the affected handoffs. Promote to the next minor when its stated entry is met and the previous milestone exits are resolved. Actual package versions follow their own history and release channels.

- [x] [patch] Verify the [shared migration inventory](../../../tools/xtask-policy/README.md) on three isolated member revisions and compare the five reports.

## v0.1.x · Establish the scope, exact baseline and owners

- [ ] **v0.1.0** Inventory all current Atlas gitlinks, including Electra, and name maintainers for each release handoff.
- [ ] **v0.1.1** Record the exact manifest and candidate source for each crate, tool, binary and verification project.

The baseline inventory implementation in [Atlas #885](https://github.com/ryancinsight/atlas/pull/885) records all 29 gitlinks and 290 Cargo manifest blob IDs on the audited revision. The historical replay matches the current-HEAD scan at that revision. Handoff owner review and release-candidate selection remain open for these sprints.

- [ ] **v0.1.2** Reconcile default-branch drift and identify whether each difference affects the selected product path.
- [ ] **v0.1.3** Record each Rust, Python, Git and installed-app artifact line, including first-publication and private scope decisions.
- [ ] **v0.1.4** Review the [registered product paths and evidence assignments](critical-features.md) with member owners and independent reviewers.
- [ ] **v0.1.5** Close the four WP-001 reference inventories against frozen public references. Review the [frozen reference receipt](../../parity/execution.md#wp-001-frozen-reference-receipt) and resolve the remaining public-surface gaps.
- [ ] **v0.1.6** Run WP-002 and resolve duplicate identities, missing definitions and denominator discrepancies.
- [ ] **v0.1.7** Compare current package and feature baselines with the runtime and board records. The [initial lock and feature replay](README.md#v017-lock-and-feature-reconciliation) covers F05, F15 and F20.
- [x] **v0.1.8** Open [evidence slots](README.md#v018-evidence-slots) for hardware, independent oracles, registry visibility and reviewer capacity.
- [x] **v0.1.9** Review the [scope, remaining gates and next increments](README.md#v019-scope-review) across Atlas and the 29 registered members.
- [ ] [patch] **v0.1.10** Verify the [pin deadline repair](../../../gap_audit.md#pin-verification-deadlines) on the hosted schedule and record the reviewer and log artifacts. The local replay compiles the recorded Aequitas consumer against its locked Eunomia crates.
- [ ] [patch] **v0.1.11** Confirm the [SemVer isolation tests](../../../gap_audit.md#semver-output-isolation) run on the hosted pinned toolchain and audit the native `registry` and `tag` modes before closing [#1045](https://github.com/ryancinsight/atlas/issues/1045).

The [WP-002 binding audit](../../parity/execution.md#wp-002-binding-conservation) records v0.1.6 validation of the current denominator and the remaining definition and ownership gaps.

- [ ] [patch] **v0.1.12** Verify [native SemVer dependency selection](../../../gap_audit.md#native-semver-dependency-selection) on both ARM and x86 hosts with all four feature policies and the excluded provider check intact.

### v0.1.2 default-branch evidence

The 2026-12-03 GitHub comparison used all 29 gitlinks at Atlas [`efb7538e`](https://github.com/ryancinsight/atlas/commit/efb7538e6293845e105e41f6ca817abca431d9d0). The published defaults matched four gitlinks (apollo, harmonia, moirai, proteus). The other 25 pins were ancestors of their observed defaults, two to 20 commits behind. No pin was ahead or diverged.

Six comparisons changed only documentation (ares, consus, gaia, metis, ritk, themis). The remaining 19 require review of changed source, tests, build metadata or workflows before adopting a candidate. The differences below affect existing release handoffs.

| Handoff | Default revision under review | Required reconciliation |
| --- | --- | --- |
| F20 · CFDrs | [`3c100046`](https://github.com/ryancinsight/CFDrs/commit/3c100046892c77df95ef6e49c1d0229a51c79095) | Review the Electra network manifest and lock changes with the existing cohort in [Atlas #887](https://github.com/ryancinsight/atlas/pull/887). |
| F20 · electra | [`c0308d06`](https://github.com/ryancinsight/electra/commit/c0308d06b6afebe87b935f99b0d4628532768ea2) | Replay board geometry, Driver and the CFD electrical-network consumers on the selected shared artifact. |
| F10 · coeus | [`905d9406`](https://github.com/ryancinsight/coeus/commit/905d9406e47b21166d66561d9a51863be5248e4b) | Keep the released 0.16 CPU cohort and the newer convolution and backend changes separate when reviewing [Atlas #878](https://github.com/ryancinsight/atlas/pull/878). |
| F21 · asclepius | [`5f099f1e`](https://github.com/ryancinsight/asclepius/commit/5f099f1e3b4cc372db6538f9d4f50e26ccb268ae) | Verify that the adapter resolves one Coeus CPU version and source, then replay the law and gradient fixtures. |
| F19 · hyperion | [`bbfdbbff`](https://github.com/ryancinsight/hyperion/commit/bbfdbbffe9e8050d16cd9237ae2a4b2d0047b9a3) | Reconcile the prepared-grid and transport-estimator changes with Atlas’s CT/optical harness and Kwavers deposition. |
| F19/F20 · kwavers | [`9a1833cf`](https://github.com/ryancinsight/kwavers/commit/9a1833cf1a1f5eb2da503e7b06ec340e777f5c94) | Review the transport and Electra dependency changes as separate adoption checks. |

[Atlas #889](https://github.com/ryancinsight/atlas/pull/889) adds the exact-tip drift report. Keep these decisions and the exact consumer results open until the selected candidates pass their acceptance paths.

### v0.1.3 artifact evidence

| Channel | Artifact declarations at the audited member pins | Evidence to close |
| --- | --- | --- |
| crates.io | The [crate inventory](packages.tsv) records manifest versions and publication settings. Use `scripts/atlas-published-drift.py` to compare owned archives, report yanks and record sparse-index SHA-256. | A matching cached archive records its identity at the cached index revision. Verify live index availability, first-publication ownership and clean consumer resolution for the selected cohort. |
| PyPI | `aequitas-python`, `apollo-fft`, `cfdrs-python`, `coeus-python`, `consus-python`, `helios-python`, `hephaestus-python`, `kwavers-python`, `leto-python`, `metis-ui`, `moirai-python`, and `ritk-python` have dynamic Python versions in the pinned `pyproject.toml` files. | Record the wheel's actual package name, metadata version, target, embedded source revision and published checksum. Install the selected wheel in a clean environment. |
| Git and private | The pinned `harmonia-coupling 0.1.4` and `hyperion 0.1.1` manifests disable registry publication. The Photon MC and Electra consumer manifests identify exact Git sources. | Verify checkout or archive identity at the selected pin, document each owner’s channel decision, and run the clean consumer handoffs F15, F19 and F20. |
| Desktop | RITK `ritk-snap 0.4.0` is the pinned AsterSlice application. Its Métis packaging workflow creates a Windows package. Metis provides the packaging tool, and Electra's workspace release workflow verifies crate archives. | Attach an installed-app receipt with OS, exact packaging-tool revision, digest and workflow replay for each admitted desktop product. |

Cached Cargo receipts matched the sparse index checksum and recorded unyanked status for `electra-network 0.9.4` and `eunomia 0.12.1`. Electra's archive embeds the audited revision `b17666d8`. Eunomia's archive embeds `b05dc061`, which is a separate source identity from the Atlas gitlink. Receipt and consumer qualification remain open for the full release cohort.

### v0.1.5 pinned source evidence

The [pinned Keras replay](../../parity/reference/torch-tensorflow-notes.md#december-3-pinned-keras-replay)
matched all 1,732 exported names and module records in the frozen TensorFlow
snapshot. Broader public-surface reconciliation remains open.

The [installed-wheel runtime census](../../parity/reference/census/README.md)
reconciles all four inventories against the exact released wheels. Only 2
NumPy, 8 JAX and 170 PyTorch Python declarations are absent at runtime. The
rest resolve or have underscored names that the census does not enumerate.
Platform, optional-dependency and instance-attribute cases explain the
NumPy and PyTorch absences. With legacy Keras routing, 37 TensorFlow
declarations remain absent. Scope counts only unique TensorFlow, Keras and
Torch components, so the Keras 3 route is the denominator and the legacy
`tf_keras` duplicates are out of scope. Close v0.1.5 by admitting or
rejecting the runtime-only candidates under the public-scope policy.

## v0.2.x · Freeze the first provider contracts

- [x] [minor] **v0.2.0** Verify the [within-member identity report](../../../gap_audit.md#within-member-package-identities) against the pinned locks before attributing duplicate dependencies to a consumer.
- [ ] **v0.2.0** Complete WP-003/004 semantic mapping and provider decisions for the [first consumer slice](../../parity/execution.md#wp-003004-first-consumer-slice).
- [ ] **v0.2.1** Qualify Eunomia subnormal integer powers and scalar layout at the Rust floor (F01).
- [ ] **v0.2.2** Qualify Aequitas native dimension algebra and affine boundary conversions (F02).
- [ ] **v0.2.3** Prove Themis topology fallback, affinity and deterministic failure behavior (F03).
- [ ] **v0.2.4** Prove Melinoe branded disjoint partitions and the declared atomic target floor (F03).
- [ ] **v0.2.5** Prove Mnemosyne alignment, ownership, reclamation and failure rollback under its real callers (F03).
- [ ] **v0.2.6** Qualify Hermes scaled CSR ISA dispatch with independent CPU reference and fallback (F03).
- [ ] **v0.2.7** Replay Aequitas, Hermes and Leto using the selected Eunomia contract.
- [ ] **v0.2.8** Replay Moirai task allocation and Apollo scratch/cached plan ownership on the selected foundation.
- [ ] **v0.2.9** Record the first coherent foundation artifact and clean-consumer receipts.

### v0.2.1 Eunomia provider evidence

[Eunomia #253](https://github.com/ryancinsight/eunomia/pull/253) records the
candidate `30021b7bf7f49cd788be1338dae6082a1b98423c` and Apple Silicon results
at Rust 1.95.0. The
workspace passed 287 tests and doctests with `rkyv,serde`. The no-default
run passed 46 focused tests, including the layout and complex provider
contracts. The derive-only layout test also passed.

The ordered trace of 2,345,088 signed subnormal cases matched the upstream
baseline. Both sweeps used zero heap allocations in the measured sections
and median runtime fell from 94.16 ms to 65.08 ms across 17 interleaved
release runs. The candidate adds complex integer-power checks at both signed exponent
limits across all ten floating-point component formats.

The Atlas gitlink at the audited baseline predates this provider evidence.
F01 remains open for candidate adoption, independent review and the Aequitas,
Hermes and Leto replays in v0.2.7.

## v0.3.x · Qualify numerical and scientific provider increments

- [ ] **v0.3.0** Select exact provider candidate sources and commit deterministic scientific and viewer workload inputs.
- [ ] **v0.3.1** Prove Leto sparse storage and pivot/permutation correctness with bounded memory (F06).
- [ ] **v0.3.2** Prove Athena LSQR/MINRES and rectangular operator contracts on the selected numerical cohort (F07).
- [ ] **v0.3.3** Prove Hephaestus core/host queue, ownership and adapter contracts (F08).
- [ ] **v0.3.4** Prove Apollo FFT, DCT/DST, NUFFT and SHT on enabled product features against references (F09).
- [ ] **v0.3.5** Prove Horae rejection, convergence order and civil/elapsed time boundaries (F13).
- [ ] **v0.3.6** Prove Proteus material ranges and Prometheus rate, conservation and integration laws (F14/F23).
- [ ] **v0.3.7** Prove Gaia clipping/topology, unit and boundary identity through mesh consumers (F12).
- [ ] **v0.3.8** Run Electra KCL and pivot, Ares structure/residual and CFDrs solver recovery on those providers.
- [ ] **v0.3.9** Collect baseline science and viewer smoke outputs from the pinned snapshot and file every regression.

## v0.4.x · Qualify runtime, data and tensor adoption

- [ ] **v0.4.0** Select the Moirai runtime/parallel/sync and host/transport cohorts (F04/F05).
- [ ] **v0.4.1** Verify cancellation, task shutdown and enabled native/browser transports with clean provider resolution.
- [ ] **v0.4.2** Verify Consus archive filter order, format tolerance and malformed-input handling (F11).
- [ ] **v0.4.3** Qualify the Coeus CPU package spine, autograd and physical typed migration (F10).
- [ ] **v0.4.4** Carry backend adapter and mixed precision evidence separately for each Coeus enabled device lane.
- [ ] **v0.4.5** Verify the Asclepius law and Coeus adapter paths against the selected CPU cohort (F21).
- [ ] **v0.4.6** Replay Helios archive ingestion, RITK raster/DICOM and Kwavers scientific import against their selected Consus lines.
- [ ] **v0.4.7** Rehearse Tyche stream and retained-state replay through scheduler and persistence (F22).
- [ ] **v0.4.8** Qualify Moirai WebView artifact and Metis host event/IPC adoption on actual targets (F05/F17).
- [ ] **v0.4.9** Record product lock/feature deltas and resolve duplicated type-bearing provider identities.

## v0.5.x · Release the contracts currently holding downstream products

- [ ] **v0.5.0** Run a full Harmonia structural window with Ares and a CFDrs 2D restart/rollback replay (F15).
- [ ] **v0.5.1** Review and implement the Harmonia channel or consumer boundary decision.
- [ ] **v0.5.2** Verify the Ares Coupling and CFDrs 2D package or approved channel from clean external projects.
- [ ] **v0.5.3** Qualify Electra 0.9.4 artifact identity and Windows capacity and replay CFDrs 1D adoption (F20).
- [ ] **v0.5.4** Replay Kwavers Driver network and board compatibility on the same Electra artifact.
- [ ] **v0.5.5** Reconcile Hyperion Photon MC 0.2/0.3, settle its release channel and replay deposition consumers (F19).
- [ ] **v0.5.6** Qualify Iris coordinates, field stride/order and unit readback in Metis, RITK and Electra (F16).
- [ ] **v0.5.7** Qualify Metis installed host lifecycle and capture real OS/device artifacts (F17).
- [ ] **v0.5.8** Qualify RITK geometry, DICOM I/O and registration as separate upstream artifacts (F18).
- [ ] **v0.5.9** Collect accepted handoff receipts and queue only required migrations for the next product increments.

## v0.6.x · Exercise the assembled product paths

- [ ] **v0.6.0** Run AsterSlice multi-series open, orientation, measurement, de-identification, export and reopen (F17/F18).
- [ ] **v0.6.1** Run Helios geometry-to-projection-to-reconstruction and dose/archive workflows on selected providers.
- [ ] **v0.6.2** Run Kwavers acoustic/spectral oracles, Python output units and optical deposition on candidate providers.
- [ ] **v0.6.3** Run Kwavers Driver planning/stamping and Electra board/circuit/field export readback.
- [ ] **v0.6.4** Run CFDrs recovery, typed networks, coupled restart and archive/mesh validation.
- [ ] **v0.6.5** Run Ares structural conservation and transfer work/energy checks across full coupled windows.
- [ ] **v0.6.6** Run the native CUDA/Metal/ROCm/WGPU lanes applicable to the selected product contracts.
- [ ] **v0.6.7** Repeat the AMD ROCm Laplacian on an identified device and record actual execution evidence.
- [ ] **v0.6.8** Replay the Atlas optical and photomedicine workflows with selected material and transport artifacts.
- [ ] **v0.6.9** Record per-product rejection, checkpoint recovery, numerical metrics and independent oracle reviews.

## v0.7.x · Qualify cross-product interoperability and distribution

- [ ] **v0.7.0** Validate crate, feature and target ordering, including dev/Git-only/private fixtures, at candidate gitlinks.
- [ ] **v0.7.1** Dry-run the exact registry cohort after checking package ownership, embedded revision and sibling minimum requirements.
- [ ] **v0.7.2** Rebuild supported source-only artifacts from a clean directory at the pinned source.
- [ ] **v0.7.3** Build and independently install declared Python wheels and desktop installers on supported platforms.
- [ ] **v0.7.4** Test cross-version file, project, checkpoint and data exchanges using retained real fixtures.
- [ ] **v0.7.5** Qualify binding semantics and language/environment floors on equivalent Rust product paths.
- [ ] **v0.7.6** Rehearse artifact checksums, consumer locks and restoration to the prior tested graph.
  - [patch] For local Rust archives, [verify the revision and executed test inventory](../../local-archive-tests.md) in fresh Cargo output directories.
- [ ] **v0.7.7** Resolve migration and packaging decisions for all held packages, including optional product routes.
- [ ] **v0.7.8** Recheck drift between member defaults, candidate pins and published artifacts.
- [ ] **v0.7.9** Approve the first distribution rehearsal and record all open adoption gates.

## v0.8.x · Close parity, hardware, performance and recovery gates

- [ ] **v0.8.0** Complete retained tensor/AD/compiler/NN/optimizer coverage on the exact compatible closure (WP-019 to WP-024).
- [ ] **v0.8.1** Complete sharding, distributed failure/recovery, checkpoint and deployment workloads (WP-025 to WP-029).
- [ ] **v0.8.2** Close RNG and transform variants and the applicable native provider evidence (WP-014 to WP-018).
- [ ] **v0.8.3** Close storage and format exchange, including old checkpoints and failure diagnostics.
- [ ] **v0.8.4** Resolve remaining supported device/backend acceptance with measured native evidence.
- [ ] **v0.8.5** Pin baseline versions, fixtures, environment and latency/memory/error budgets for each qualified product.
- [ ] **v0.8.6** Re-run the multi-repo matrix on release-mode candidates and diagnose regressions against their owner.
- [ ] **v0.8.7** Close applicable portability, fuzz, Miri/Loom and domain evidence gates.
- [ ] **v0.8.8** Exercise failure, recovery and evidence-budget bounds in shared Atlas gate tooling (F24).
- [ ] **v0.8.9** Review parity definition and release gaps against actual evidence and delivery ownership.

## v0.9.x · Prepare stable candidates and the graph freeze

- [ ] **v0.9.0** Freeze the planned supported product and critical-feature inventory per member and review remaining scope decisions.
- [ ] **v0.9.1** Run the exhaustive provider and consumer feature/target matrix on the proposed stable gitlinks.
- [ ] **v0.9.2** Run independent differential oracles and performance budgets on the same candidate graph.
- [ ] **v0.9.3** Compare supported public APIs, formats and migration paths against the released compatibility baseline.
- [ ] **v0.9.4** Resolve every required archive, source tag/pin, wheel, installer and clean-product consumer.
- [ ] **v0.9.5** Complete candidate documentation, compatibility notes and artifact provenance reviews.
- [ ] **v0.9.6** Rehearse release ordering with mixed existing and candidate versions and test rollback.
- [ ] **v0.9.7** Rerun all required branch checks, board checks and Atlas definition and release gates on the proposed graph.
- [ ] **v0.9.8** Review remaining blockers against named owners and regenerate a coherent stack manifest.
- [ ] **v0.9.9** Record beta readiness with all required implementation and product evidence available for final review.

## v1.0.0 · Stable promotion

- [ ] **v1.0.0-beta.1** Freeze the supported surfaces, distribution channels, SemVer verdicts, migration notes and the exact signed-off critical-feature inventories. Execute the candidate matrix and record provider/consumer receipts.
- [ ] **v1.0.0-rc.1** Repeat the required checks on the release candidate, independently install its artifacts, run clean cross-repo workloads, and obtain review of the Atlas definition and release verdicts. Assign a new RC and replay affected lanes after source, inputs, artifacts or support changes.
- [ ] **v1.0.0** Promote the reviewed stack snapshot after exact gitlinks, member receipts and all positive and recovery acceptance results agree. Verify artifact identity after publication and archive the reproducible restore procedure.

After stable promotion, v1.0.1 and later carry compatible fixes on the stable line. A newly supported capability belongs to a reviewed v1.y minor, and a breaking public change belongs to a new major on the affected package line.
