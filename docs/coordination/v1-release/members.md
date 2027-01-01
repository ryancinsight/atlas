# Member and crate release plan

This is the cross-repository portion of each member’s backlog. The local scope and version ladders govern each package release. Select the next eligible patch in the listed line, record the exact candidate number beside the handoff and repeat at each affected increment. Where an independent package line already has a later version, use its latest qualified compatible candidate. Each row is planning work until its owner records acceptance.

The [crate inventory](packages.tsv) names every package and its local required dependencies. The [dependency inventory](dependencies.tsv) records the exact manifest edge and feature selector for each cross-repo declaration. The [handoff table](README.md#provider-changes-and-consumer-acceptance) gives provider deliverables and downstream acceptance. The [sprint checklist](sprints.md) records the Atlas increments.

| Member | Starting line | Incoming gates | Outgoing gates | Next verifiable outcome |
| --- | --- | --- | --- | --- |
| [aequitas](#aequitas) | 0.5.x → 0.6.x | F01 | F02 | Native dimension algebra, affine temperatures and typed serialization |
| [apollo](#apollo) | FFT 0.31.x → 0.32.x, independent transform lines | F01, F03, F04, F06, F08 | F09 | FFT plan/axis/stride/normalization, cached Bluestein, DCT/DST direct differentials |
| [ares](#ares) | 0.3.x → 0.4.x | F02, F07, F14, F15 | F23 | Assembly boundary, structural residual and coupling rollback |
| [asclepius](#asclepius) | 0.5.x → 0.6.x | F01, F02, F10 | F21 | Biophysical laws and CPU autodiff adapter |
| [athena](#athena) | Core 0.4.x and adapters 0.5.x | F01, F06, F08 | F07 | LSQR scaling, MINRES breakdown and rectangular operator contracts |
| [CFDrs](#cfdrs) | 0.3.x → 0.4.x | F02, F04, F07, F08, F09, F10, F11, F12, F13, F14, F15, F16, F20, F22 | F23 | Typed network, solver recovery, coupled 2D and native 3D lanes |
| [coeus](#coeus) | Pinned 0.15.x, default CPU 0.16.x, backend lines separately | F01, F02, F03, F04, F06, F08, F09 | F10 | CPU core/tensor/ops/autograd, physical AD, DSP and backend parity |
| [consus](#consus) | HDF5/Zarr 0.6.x, Raster and IO 0.5.x | F04, F09 | F11 | Archive/filter semantics, bounded decode and file/format readback |
| [daedalus](#daedalus) | 0.1.0 | F01; publication approval | Kwavers migration and deletion | L-BFGS slice and external objective driver parity |
| [electra](#electra) | 0.9.4 → next verified 0.9.x → v1 prereleases | F02, F06, F07, F16, F17 | F20 | Typed network and board artifact closure, field and manufacturing readback |
| [eunomia](#eunomia) | 0.12.x → 0.13.x | Independent entry | F01 | Scalar, FP and derive invariants |
| [gaia](#gaia) | 0.8.x → 0.9.x | F01, F02, F03, F04, F06, F11 | F12 | Geometry, topology and mesh feature choices |
| [harmonia](#harmonia) | 0.1.4 source → 0.2.x → 0.3.x | F01, F02, F07, F13 | F15 | Interface work, conservation, rejected step and restart |
| [helios](#helios) | Domain 0.2.x, imaging 0.3.x, own later minor ladder | F02, F07, F08, F09, F10, F11, F12, F13, F14, F18, F21, F22 | F23 | Projection geometry, RITK registration, archive admission and absolute dose |
| [hephaestus](#hephaestus) | 0.32.x → 0.33.x with Host separately | F01, F02, F03, F04, F06 | F08 | Core/host and WGPU/CUDA/Metal/ROCm artifact contracts |
| [hermes](#hermes) | 0.10.x → v1 prereleases | F01, F03, F13 | F03 | Scaled CSR and SIMD scalar/fallback behavior |
| [horae](#horae) | Time 0.4.x and Civil Time 0.1.x | F01, F02, F03 | F13 | Integration order, rejected steps and timestamp typing |
| [hyperion](#hyperion) | Laws 0.1.x source, Photon MC 0.2 → 0.3.x | F01, F02, F14 | F19 | Optical laws, reproducible photons and deposition grids |
| [iris](#iris) | 0.2.x after the audited 0.1.4 pin | Independent entry | F16 | Field views, color mapping, physical cursor and units |
| [kwavers](#kwavers) | Driver 0.5.x → 0.6.x, deployed majors 5–8 stay on their supported lines | F01, F02, F03, F04, F06, F07, F08, F09, F10, F11, F12, F13, F14, F16, F18, F19, F20, F21, F22 | F20, F23 | Spectral and acoustic output, thermal deposition, and board/driver boundary |
| [leto](#leto) | 0.52.x → 0.53.x | F01, F02, F03, F04 | F06 | Sparse storage, views, scalar ops and non-dense pivoting |
| [melinoe](#melinoe) | 0.10.x → 0.11.x | F08 | F03 | Branded partitions and atomic target matrix |
| [metis](#metis) | 0.5.x → 0.6.x → 0.9.x on its host ladder | F03, F05, F11, F16 | F17 | Host install, events, lifecycle, display and permission contracts |
| [mnemosyne](#mnemosyne) | Memory 0.10.x → 0.11.x; component versions independently | F01, F03 | F03 | Allocator ownership, alignment, failure recovery and task memory |
| [moirai](#moirai) | 0.12.x → 0.13.x → 0.15.x on the runtime and host ladder | F03 | F04, F05 | Runtime cancellation, async/parallel/sync, transport and native host packages |
| [prometheus](#prometheus) | 0.1.x → 0.2.x | F01, F02, F06, F13 | F23 | Typed reaction laws, conservation and integrator behavior |
| [proteus](#proteus) | 0.3.x → 0.4.x | F01, F02, F03 | F14 | Material validity and derived units/moduli |
| [ritk](#ritk) | Snap 0.4.x onward; DICOM 0.6.x, I/O 0.10.x, registration 0.57.x independently | F01, F02, F03, F04, F06, F09, F10, F11, F12, F13, F16, F17 | F18 | Native DICOM/geometry pipeline and installed viewer |
| [themis](#themis) | 0.11.x → 0.12.x | Independent entry | F03 | Topology/affinity and no-affinity fallback |
| [tyche](#tyche) | Core 0.5.x → 0.6.x; private integrations separately | F01, F04, F11 | F22 | Seeded state, correlations and durable study workflow |
| Atlas | v0.1.0 through v0.9.9 and v1 prereleases | Member handoff receipts | F24 | Definition, qualification, tooling and coherent gitlink promotion |

## aequitas

Atlas pin [`5615ccfd`](https://github.com/ryancinsight/aequitas/commit/5615ccfd9f3df95f34df4e4058e295f58ba24aa6) covers 3 package manifests. Default [`5615ccfd`](https://github.com/ryancinsight/aequitas/commit/5615ccfd9f3df95f34df4e4058e295f58ba24aa6) matched the audited gitlink.

**Incoming package repos:** eunomia. **Outgoing package repos:** ares, asclepius, atlas, CFDrs, coeus, electra, gaia, harmonia, helios, hephaestus, horae, hyperion, kwavers, leto, prometheus, proteus, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Native dimension algebra, affine temperatures and typed serialization. Review F01 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Replay strict dimension tests with Electra, physical AD with Coeus, thermal output with Kwavers and geometry with RITK/Helios. Stage breaking type changes on the next local minor once the migration can ship.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/aequitas/blob/5615ccfd9f3df95f34df4e4058e295f58ba24aa6/backlog.md) · [backlog/milestones.md](https://github.com/ryancinsight/aequitas/blob/5615ccfd9f3df95f34df4e4058e295f58ba24aa6/backlog/milestones.md) · [docs/adr/0020-release-scope-1-0.md](https://github.com/ryancinsight/aequitas/blob/5615ccfd9f3df95f34df4e4058e295f58ba24aa6/docs/adr/0020-release-scope-1-0.md)

## apollo

Atlas pin [`34ce5cd6`](https://github.com/ryancinsight/apollo/commit/34ce5cd674de5efa35f302985f735a08b75c1edd) covers 26 package manifests. Default [`34ce5cd6`](https://github.com/ryancinsight/apollo/commit/34ce5cd674de5efa35f302985f735a08b75c1edd) matched the audited gitlink.

**Incoming package repos:** eunomia, hephaestus, hermes, leto, melinoe, mnemosyne, moirai, themis. **Outgoing package repos:** CFDrs, coeus, consus, helios, kwavers, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** FFT plan/axis/stride/normalization, cached Bluestein, DCT/DST direct differentials. Review F01, F03, F04, F06, F08 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Qualify separately the FFT, DCT/DST Core, NUFFT and SHT consumers, including native plans. Select each transform’s next unused local patch after its differential and adoption verdict.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/apollo/blob/34ce5cd674de5efa35f302985f735a08b75c1edd/backlog.md) · [checklist.md](https://github.com/ryancinsight/apollo/blob/34ce5cd674de5efa35f302985f735a08b75c1edd/checklist.md) · [docs/adr/0076-release-scope.md](https://github.com/ryancinsight/apollo/blob/34ce5cd674de5efa35f302985f735a08b75c1edd/docs/adr/0076-release-scope.md)

## ares

Atlas pin [`16970dc4`](https://github.com/ryancinsight/ares/commit/16970dc4bf846fe7e867bb4a1e4bcacc2fe83984) covers 3 package manifests. Default [`16970dc4`](https://github.com/ryancinsight/ares/commit/16970dc4bf846fe7e867bb4a1e4bcacc2fe83984) matched the audited gitlink.

**Incoming package repos:** aequitas, athena, eunomia, harmonia, leto, proteus. **Outgoing package repos:** None in this manifest class. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Assembly boundary, structural residual and coupling rollback. Review F02, F07, F14, F15 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Test Ares Solid and Operator independently. Qualify the complete Harmonia structural window and establish Coupling’s distribution and registry resolution before its release.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/ares/blob/16970dc4bf846fe7e867bb4a1e4bcacc2fe83984/backlog.md) · [docs/adr/0003-release-scope.md](https://github.com/ryancinsight/ares/blob/16970dc4bf846fe7e867bb4a1e4bcacc2fe83984/docs/adr/0003-release-scope.md)

## asclepius

Atlas pin [`135f625a`](https://github.com/ryancinsight/asclepius/commit/135f625afd652f0ddc4dcf8915629f4242f24d19) covers 2 package manifests. Default [`5f099f1e`](https://github.com/ryancinsight/asclepius/commit/5f099f1e3b4cc372db6538f9d4f50e26ccb268ae) is a separate candidate (Merge pull request #138 from ryancinsight/chore/lock-coeus-016). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, coeus, eunomia. **Outgoing package repos:** helios, kwavers. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Biophysical laws and CPU autodiff adapter. Review F01, F02, F10 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Run the law oracle independently of Coeus; replay the adapter on a single selected Coeus CPU source, then the enabled Helios and Kwavers workflows.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/asclepius/blob/135f625afd652f0ddc4dcf8915629f4242f24d19/backlog.md) · [checklist.md](https://github.com/ryancinsight/asclepius/blob/135f625afd652f0ddc4dcf8915629f4242f24d19/checklist.md) · [docs/adr/0002-release-scope-1-0.md](https://github.com/ryancinsight/asclepius/blob/135f625afd652f0ddc4dcf8915629f4242f24d19/docs/adr/0002-release-scope-1-0.md)

## athena

Atlas pin [`f0cea866`](https://github.com/ryancinsight/athena/commit/f0cea866f3816cc18a401e42dff5c2ff7a82ace7) covers 4 package manifests. Default [`925cf89d`](https://github.com/ryancinsight/athena/commit/925cf89d983b52a818803c8afff909766172b690) is a separate candidate (Merge pull request #210 from ryancinsight/test/athena-minres-closed-space). Compare its manifest changes before moving Atlas.

**Incoming package repos:** eunomia, hephaestus, leto. **Outgoing package repos:** ares, CFDrs, electra, harmonia, kwavers. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** LSQR scaling, MINRES breakdown and rectangular operator contracts. Review F01, F06, F08 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Verify actual applications with Electra GMRES, Harmonia/Ares residual and CFDrs/Kwavers solver replay. Stage incompatible trait changes on the consuming adapter line.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/athena/blob/f0cea866f3816cc18a401e42dff5c2ff7a82ace7/backlog.md) · [docs/adr/0005-release-scope.md](https://github.com/ryancinsight/athena/blob/f0cea866f3816cc18a401e42dff5c2ff7a82ace7/docs/adr/0005-release-scope.md)

## CFDrs

Atlas pin [`14ac2715`](https://github.com/ryancinsight/CFDrs/commit/14ac2715dd8c7afcc87488d41fc2853f58b02521) covers 12 package manifests. Default [`d3400819`](https://github.com/ryancinsight/CFDrs/commit/d3400819462e639c0af1ee84dc1ee4aaee7d5077) is a separate candidate (build(release): Declare sibling versions). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, apollo, athena, coeus, consus, electra, eunomia, gaia, harmonia, hephaestus, hermes, horae, iris, leto, melinoe, moirai, proteus, ritk, themis, tyche. **Outgoing package repos:** None in this manifest class. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Typed network, solver recovery, coupled 2D and native 3D lanes. Review F02, F04, F07, F08, F09, F10, F11, F12, F13, F14, F15, F16, F20, F22 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Reproduce CFDrs 1D with the same Electra 0.9.4 revision as Driver, run CFDrs 2D through Harmonia rollback and registry admission, and capture real AMD ROCm Laplacian evidence separately.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/CFDrs/blob/14ac2715dd8c7afcc87488d41fc2853f58b02521/backlog.md) · [docs/adr/0002-release-scope-1-0.md](https://github.com/ryancinsight/CFDrs/blob/14ac2715dd8c7afcc87488d41fc2853f58b02521/docs/adr/0002-release-scope-1-0.md)

## coeus

Atlas pin [`4fb6400f`](https://github.com/ryancinsight/coeus/commit/4fb6400f584610180c4b914feed3f7aaf1239f8a) covers 16 package manifests. Default [`941f58a7`](https://github.com/ryancinsight/coeus/commit/941f58a793ab49c2d8f905ae939aef3c9cfff482) is a separate candidate (Merge pull request #707 from ryancinsight/release/cpu-cohort-0.16.0). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, apollo, eunomia, hephaestus, hermes, leto, mnemosyne, moirai, themis. **Outgoing package repos:** asclepius, CFDrs, helios, kwavers, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** CPU core/tensor/ops/autograd, physical AD, DSP and backend parity. Review F01, F02, F03, F04, F06, F08, F09 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Record exact package and source identity for each 0.16 CPU archive; qualify the ordinary Asclepius and migrated RITK, Helios and Kwavers callers separately before advancing their locks.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/coeus/blob/4fb6400f584610180c4b914feed3f7aaf1239f8a/backlog.md) · [docs/adr/0083-release-scope.md](https://github.com/ryancinsight/coeus/blob/4fb6400f584610180c4b914feed3f7aaf1239f8a/docs/adr/0083-release-scope.md) · [docs/adr/0085-release-scope.md](https://github.com/ryancinsight/coeus/blob/4fb6400f584610180c4b914feed3f7aaf1239f8a/docs/adr/0085-release-scope.md)

## consus

Atlas pin [`a16d8b97`](https://github.com/ryancinsight/consus/commit/a16d8b9759a95398d9cb1283c6250d392e4f1fb3) covers 20 package manifests. Default [`a16d8b97`](https://github.com/ryancinsight/consus/commit/a16d8b9759a95398d9cb1283c6250d392e4f1fb3) matched the audited gitlink.

**Incoming package repos:** apollo, moirai, themis. **Outgoing package repos:** CFDrs, gaia, helios, kwavers, metis, ritk, tyche. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Archive/filter semantics, bounded decode and file/format readback. Review F04, F09 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Replay Helios HDF5/IEEE admission, RITK and Metis raster, Kwavers MAT/NPY/HDF5, Gaia ZIP and Tyche Zarr against their declared lines.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/consus/blob/a16d8b9759a95398d9cb1283c6250d392e4f1fb3/backlog.md) · [checklist.md](https://github.com/ryancinsight/consus/blob/a16d8b9759a95398d9cb1283c6250d392e4f1fb3/checklist.md) · [docs/adr/0008-release-scope-1-0.md](https://github.com/ryancinsight/consus/blob/a16d8b9759a95398d9cb1283c6250d392e4f1fb3/docs/adr/0008-release-scope-1-0.md)

## daedalus

Atlas founding pin records `daedalus-optim` 0.1.0; its only first-party required dependency is Eunomia. No downstream manifest edge has moved yet.

- [ ] Verify founding package publication with explicit approval and fresh registry consumer.
- [ ] Qualify the acoustic and elastic FWI migrations and remove superseded Leto and Coeus L-BFGS implementations; preserve Coeus neural-network training rules.

[ADR 0079](../../adr/0079-optimization-ownership-daedalus.md)

## electra

Atlas pin [`b17666d8`](https://github.com/ryancinsight/electra/commit/b17666d830a6e36337ff692e75d5f791e130ac29) covers 10 package manifests. Default [`39f916b9`](https://github.com/ryancinsight/electra/commit/39f916b9f0a8ea0a100d8291b03bf39ca262c43a) is a separate candidate (docs(release): Record candidate evidence). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, athena, eunomia, iris, kwavers, leto, metis. **Outgoing package repos:** CFDrs, kwavers. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Typed network and board artifact closure, field and manufacturing readback. Review F02, F06, F07, F16, F17 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Reconcile both released consumers from a clean graph and capture Windows capacity on the candidate. Schedule the private placement study only after the Kwavers Driver handoff.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/electra/blob/b17666d830a6e36337ff692e75d5f791e130ac29/backlog.md) · [docs/checklist.md](https://github.com/ryancinsight/electra/blob/b17666d830a6e36337ff692e75d5f791e130ac29/docs/checklist.md)

## eunomia

Atlas pin [`eb44a501`](https://github.com/ryancinsight/eunomia/commit/eb44a5014ad84e386ba045b4020bffa0e90d4710) covers 2 package manifests. Default [`eb44a501`](https://github.com/ryancinsight/eunomia/commit/eb44a5014ad84e386ba045b4020bffa0e90d4710) matched the audited gitlink.

**Incoming package repos:** None in this manifest class. **Outgoing package repos:** aequitas, apollo, ares, asclepius, athena, CFDrs, coeus, electra, gaia, harmonia, helios, hephaestus, hermes, horae, hyperion, kwavers, leto, metis, mnemosyne, prometheus, proteus, ritk, tyche. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Scalar, FP and derive invariants. Review Independent entry on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Complete the subnormal cases and representation matrix, then replay typed Aequitas, Hermes and Leto before dependent solver, FFT and device migration.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/eunomia/blob/eb44a5014ad84e386ba045b4020bffa0e90d4710/backlog.md) · [checklist.md](https://github.com/ryancinsight/eunomia/blob/eb44a5014ad84e386ba045b4020bffa0e90d4710/checklist.md) · [docs/adr/0012-release-scope-1-0.md](https://github.com/ryancinsight/eunomia/blob/eb44a5014ad84e386ba045b4020bffa0e90d4710/docs/adr/0012-release-scope-1-0.md)

## gaia

Atlas pin [`fd521dd4`](https://github.com/ryancinsight/gaia/commit/fd521dd4f3d40ea01516dd796caf769705c5a33e) covers 2 package manifests. Default [`fd521dd4`](https://github.com/ryancinsight/gaia/commit/fd521dd4f3d40ea01516dd796caf769705c5a33e) matched the audited gitlink.

**Incoming package repos:** aequitas, consus, eunomia, leto, melinoe, mnemosyne, moirai. **Outgoing package repos:** CFDrs, helios, kwavers, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Geometry, topology and mesh feature choices. Review F01, F02, F03, F04, F06, F11 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Independently replay plane/segment and malformed meshes before CFDrs, RITK, Kwavers and the enabled Helios geometry paths adopt a candidate.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/gaia/blob/fd521dd4f3d40ea01516dd796caf769705c5a33e/backlog.md) · [CHECKLIST.md](https://github.com/ryancinsight/gaia/blob/fd521dd4f3d40ea01516dd796caf769705c5a33e/CHECKLIST.md) · [docs/adr/0010-release-scope-1-0.md](https://github.com/ryancinsight/gaia/blob/fd521dd4f3d40ea01516dd796caf769705c5a33e/docs/adr/0010-release-scope-1-0.md)

## harmonia

Atlas pin [`373e19dc`](https://github.com/ryancinsight/harmonia/commit/373e19dc8bbd90ba37b1dd4a0e7ebedd7c0e2ca6) covers 1 package manifests. Default [`373e19dc`](https://github.com/ryancinsight/harmonia/commit/373e19dc8bbd90ba37b1dd4a0e7ebedd7c0e2ca6) matched the audited gitlink.

**Incoming package repos:** aequitas, athena, eunomia, horae. **Outgoing package repos:** ares, CFDrs. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Interface work, conservation, rejected step and restart. Review F01, F02, F07, F13 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Run two coupled product fixtures, reconcile the existing Git pin, then qualify the distribution decision with Ares Coupling and CFDrs 2D.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/harmonia/blob/373e19dc8bbd90ba37b1dd4a0e7ebedd7c0e2ca6/backlog.md) · [backlog/milestones.md](https://github.com/ryancinsight/harmonia/blob/373e19dc8bbd90ba37b1dd4a0e7ebedd7c0e2ca6/backlog/milestones.md) · [docs/adr/0005-release-scope-1-0.md](https://github.com/ryancinsight/harmonia/blob/373e19dc8bbd90ba37b1dd4a0e7ebedd7c0e2ca6/docs/adr/0005-release-scope-1-0.md)

## helios

Atlas pin [`b5637053`](https://github.com/ryancinsight/helios/commit/b56370532290d3074cf3ed884b5c08a4cbb80b6a) covers 13 package manifests. Default [`640b7f9b`](https://github.com/ryancinsight/helios/commit/640b7f9b638a548532ffbd60b1c93d8c0700d1b7) is a separate candidate (Merge pull request #239 from ryancinsight/docs/helios-h-hdf5-ieee-close). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, apollo, asclepius, coeus, consus, eunomia, gaia, hephaestus, horae, leto, mnemosyne, moirai, proteus, ritk, themis, tyche. **Outgoing package repos:** None in this manifest class. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Projection geometry, RITK registration, archive admission and absolute dose. Review F02, F07, F08, F09, F10, F11, F12, F13, F14, F18, F21, F22 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Replay exact HDF5/IEEE and projection/dose acceptance; qualify enabled Asclepius/Coeus planning, target solver and artifact profiles. Carry forward only matching evidence from Helios #239.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/helios/blob/b56370532290d3074cf3ed884b5c08a4cbb80b6a/backlog.md) · [CHECKLIST.md](https://github.com/ryancinsight/helios/blob/b56370532290d3074cf3ed884b5c08a4cbb80b6a/CHECKLIST.md) · [docs/adr/0021-release-scope-1-0.md](https://github.com/ryancinsight/helios/blob/b56370532290d3074cf3ed884b5c08a4cbb80b6a/docs/adr/0021-release-scope-1-0.md)

## hephaestus

Atlas pin [`92cc0ad2`](https://github.com/ryancinsight/hephaestus/commit/92cc0ad2b62d4fdff690cadbdfb5bd4a403cb0c2) covers 9 package manifests. Default [`92cc0ad2`](https://github.com/ryancinsight/hephaestus/commit/92cc0ad2b62d4fdff690cadbdfb5bd4a403cb0c2) matched the audited gitlink.

**Incoming package repos:** aequitas, eunomia, leto, moirai, themis. **Outgoing package repos:** apollo, athena, CFDrs, coeus, helios, kwavers, melinoe. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Core/host and WGPU/CUDA/Metal/ROCm artifact contracts. Review F01, F02, F03, F04, F06 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Qualify the five published providers and selected Host release separately. Require named native device evidence from Coeus, Apollo, Helios, Kwavers and CFDrs for their required product lanes.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/hephaestus/blob/92cc0ad2b62d4fdff690cadbdfb5bd4a403cb0c2/backlog.md) · [backlog/milestones.md](https://github.com/ryancinsight/hephaestus/blob/92cc0ad2b62d4fdff690cadbdfb5bd4a403cb0c2/backlog/milestones.md) · [docs/adr/0088-release-scope-1-0.md](https://github.com/ryancinsight/hephaestus/blob/92cc0ad2b62d4fdff690cadbdfb5bd4a403cb0c2/docs/adr/0088-release-scope-1-0.md)

## hermes

Atlas pin [`5f4f3cd3`](https://github.com/ryancinsight/hermes/commit/5f4f3cd3c6c29eef8b0777c4da12dfece09661e3) covers 7 package manifests. Default [`89730387`](https://github.com/ryancinsight/hermes/commit/897303871b17a22c52560749b13dddffdaa65df0) is a separate candidate (Merge pull request #321 from ryancinsight/docs/hermes-spmv-panics-doc). Compare its manifest changes before moving Atlas.

**Incoming package repos:** eunomia, horae, mnemosyne, themis. **Outgoing package repos:** apollo, CFDrs, coeus, kwavers, leto, metis. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Scaled CSR and SIMD scalar/fallback behavior. Review F01, F03, F13 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Replay Leto CSR, Apollo transforms and Coeus CPU with ISA and fallback differential tests, and preserve timestamp semantics for the selected Horae line.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/hermes/blob/5f4f3cd3c6c29eef8b0777c4da12dfece09661e3/backlog.md) · [checklist.md](https://github.com/ryancinsight/hermes/blob/5f4f3cd3c6c29eef8b0777c4da12dfece09661e3/checklist.md) · [docs/adr/026-release-scope.md](https://github.com/ryancinsight/hermes/blob/5f4f3cd3c6c29eef8b0777c4da12dfece09661e3/docs/adr/026-release-scope.md)

## horae

Atlas pin [`4679ae3a`](https://github.com/ryancinsight/horae/commit/4679ae3a46ecdedf415666b9b4a39f23f5b9afbf) covers 2 package manifests. Default [`ab442bd7`](https://github.com/ryancinsight/horae/commit/ab442bd77bee6a5c5f93358d32cb3940d42582ae) is a separate candidate (Merge pull request #154 from ryancinsight/test/horae-march-tableau-mutants). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, eunomia. **Outgoing package repos:** CFDrs, harmonia, helios, hermes, kwavers, prometheus, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Integration order, rejected steps and timestamp typing. Review F01, F02, F03 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Run Harmonia, Helios and enabled Prometheus integration on Time. Verify distinct RITK, Kwavers and CFDrs timestamp paths on Civil Time.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/horae/blob/4679ae3a46ecdedf415666b9b4a39f23f5b9afbf/backlog.md) · [checklist.md](https://github.com/ryancinsight/horae/blob/4679ae3a46ecdedf415666b9b4a39f23f5b9afbf/checklist.md) · [docs/adr/0004-release-scope-1-0.md](https://github.com/ryancinsight/horae/blob/4679ae3a46ecdedf415666b9b4a39f23f5b9afbf/docs/adr/0004-release-scope-1-0.md)

## hyperion

Atlas pin [`584de508`](https://github.com/ryancinsight/hyperion/commit/584de5084193ab0901ad5d943b4bb54b2e3be711) covers 2 package manifests. Default [`71629e3b`](https://github.com/ryancinsight/hyperion/commit/71629e3bbfdb599ab5a2dcc76aeeaf7c9c7525b8) is a separate candidate (Merge pull request #137 from ryancinsight/feat/photon-mc-030). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, eunomia, proteus. **Outgoing package repos:** atlas, kwavers. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Optical laws, reproducible photons and deposition grids. Review F01, F02, F14 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Reconcile 0.3.0 with the audited 0.2.0 Git pin. Select a channel and artifact with Kwavers and Atlas, and replay static slabs, refractive interfaces and thermal deposition before switching.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/hyperion/blob/584de5084193ab0901ad5d943b4bb54b2e3be711/backlog.md) · [backlog/milestones.md](https://github.com/ryancinsight/hyperion/blob/584de5084193ab0901ad5d943b4bb54b2e3be711/backlog/milestones.md) · [docs/adr/0002-release-scope-1-0.md](https://github.com/ryancinsight/hyperion/blob/584de5084193ab0901ad5d943b4bb54b2e3be711/docs/adr/0002-release-scope-1-0.md)

## iris

Atlas pin [`972854f1`](https://github.com/ryancinsight/iris/commit/972854f110ff2e2260f4f7d7bf465a851327a652) covers 1 package manifests. Default [`e05f3cc9`](https://github.com/ryancinsight/iris/commit/e05f3cc983df2d605706008027ba28211e4e019b) is a separate candidate (Merge pull request #112 from ryancinsight/docs/iris-022-close-m-correctness). Compare its manifest changes before moving Atlas.

**Incoming package repos:** None in this manifest class. **Outgoing package repos:** CFDrs, electra, kwavers, metis, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Field views, color mapping, physical cursor and units. Review Independent entry on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Check zero-size and strided fields, then real frame/readback with Metis, RITK orientation and Electra board/PSD coordinate probes.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/iris/blob/972854f110ff2e2260f4f7d7bf465a851327a652/backlog.md) · [backlog/milestones.md](https://github.com/ryancinsight/iris/blob/972854f110ff2e2260f4f7d7bf465a851327a652/backlog/milestones.md) · [docs/adr/0003-release-scope-1-0.md](https://github.com/ryancinsight/iris/blob/972854f110ff2e2260f4f7d7bf465a851327a652/docs/adr/0003-release-scope-1-0.md)

## kwavers

Atlas pin [`6e126dc5`](https://github.com/ryancinsight/kwavers/commit/6e126dc57a7d6fb41ff42d6b5ea7ca7e1ecb79f4) covers 25 package manifests. Default [`bd5b39f7`](https://github.com/ryancinsight/kwavers/commit/bd5b39f708766d626cbc9e64a2e012bea610a966) is a separate candidate (docs(driver): Explain Electra type migration). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, apollo, asclepius, athena, coeus, consus, electra, eunomia, gaia, hephaestus, hermes, horae, hyperion, iris, leto, mnemosyne, moirai, proteus, ritk, themis, tyche. **Outgoing package repos:** electra. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Spectral and acoustic output, thermal deposition, and board/driver boundary. Review F01, F02, F03, F04, F06, F07, F08, F09, F10, F11, F12, F13, F14, F16, F18, F19, F20, F21, F22 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Qualify Driver’s Electra adoption and Photon MC artifacts independently. Verify mixed existing package majors, reference solver evidence, Python result units and released sources before promoting the qualified stack.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/kwavers/blob/6e126dc57a7d6fb41ff42d6b5ea7ca7e1ecb79f4/backlog.md) · [backlog/kwavers-stable-qualification.md](https://github.com/ryancinsight/kwavers/blob/6e126dc57a7d6fb41ff42d6b5ea7ca7e1ecb79f4/backlog/kwavers-stable-qualification.md) · [docs/adr/138-release-scope-4-0.md](https://github.com/ryancinsight/kwavers/blob/6e126dc57a7d6fb41ff42d6b5ea7ca7e1ecb79f4/docs/adr/138-release-scope-4-0.md) · [docs/adr/146-stable-driver-surface.md](https://github.com/ryancinsight/kwavers/blob/6e126dc57a7d6fb41ff42d6b5ea7ca7e1ecb79f4/docs/adr/146-stable-driver-surface.md)

## leto

Atlas pin [`488e1ce6`](https://github.com/ryancinsight/leto/commit/488e1ce650c24e4adaa7021bb2c9ff6e85703d92) covers 3 package manifests. Default [`beebc302`](https://github.com/ryancinsight/leto/commit/beebc302c3e6b676860e21c6184bd5ebffbe03c3) is a separate candidate (Merge pull request #448 from ryancinsight/test/leto-coverage-vacuity-threshold-2026-11-16). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, eunomia, hermes, mnemosyne, moirai, themis. **Outgoing package repos:** apollo, ares, athena, CFDrs, coeus, electra, gaia, helios, hephaestus, kwavers, prometheus, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Sparse storage, views, scalar ops and non-dense pivoting. Review F01, F02, F03, F04 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Run pivot orientation, residual and resource comparisons on Athena, Apollo, Coeus and Electra with the actual enabled layouts and held baselines.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/leto/blob/488e1ce650c24e4adaa7021bb2c9ff6e85703d92/backlog.md) · [checklist.md](https://github.com/ryancinsight/leto/blob/488e1ce650c24e4adaa7021bb2c9ff6e85703d92/checklist.md) · [docs/adr/0037-release-scope-1-0.md](https://github.com/ryancinsight/leto/blob/488e1ce650c24e4adaa7021bb2c9ff6e85703d92/docs/adr/0037-release-scope-1-0.md)

## melinoe

Atlas pin [`bbe4ac33`](https://github.com/ryancinsight/melinoe/commit/bbe4ac33c5cdba9e3fb2f40940eaa1c9bae21830) covers 2 package manifests. Default [`1b694948`](https://github.com/ryancinsight/melinoe/commit/1b6949483e3dab696dc456ff3fd9897d3617d7de) is a separate candidate (Merge pull request #110 from ryancinsight/build/device-contract-release). Compare its manifest changes before moving Atlas.

**Incoming package repos:** hephaestus. **Outgoing package repos:** apollo, CFDrs, gaia, mnemosyne, moirai, themis. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Branded partitions and atomic target matrix. Review F08 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Validate the supported no-std target gates through Mnemosyne and Moirai first. Run the separate private Hephaestus device fixture on the selected GPU graph.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/melinoe/blob/bbe4ac33c5cdba9e3fb2f40940eaa1c9bae21830/backlog.md) · [checklist.md](https://github.com/ryancinsight/melinoe/blob/bbe4ac33c5cdba9e3fb2f40940eaa1c9bae21830/checklist.md) · [docs/adr/0002-release-scope-1-0.md](https://github.com/ryancinsight/melinoe/blob/bbe4ac33c5cdba9e3fb2f40940eaa1c9bae21830/docs/adr/0002-release-scope-1-0.md)

## metis

Atlas pin [`6e67f4c2`](https://github.com/ryancinsight/metis/commit/6e67f4c261a16be045ac667b277b8ea667a4c567) covers 15 package manifests. Default [`6e67f4c2`](https://github.com/ryancinsight/metis/commit/6e67f4c261a16be045ac667b277b8ea667a4c567) matched the audited gitlink.

**Incoming package repos:** consus, eunomia, hermes, iris, moirai. **Outgoing package repos:** electra, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Host install, events, lifecycle, display and permission contracts. Review F03, F05, F11, F16 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Qualify Moirai WebView/PAL on Windows, Apple and wasm as selected. Run Metis rejected-frame readback and AsterSlice viewer/Electra readback as the dependents.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/metis/blob/6e67f4c261a16be045ac667b277b8ea667a4c567/backlog.md) · [docs/adr/0063-release-scope-1-0.md](https://github.com/ryancinsight/metis/blob/6e67f4c261a16be045ac667b277b8ea667a4c567/docs/adr/0063-release-scope-1-0.md)

## mnemosyne

Atlas pin [`789168ac`](https://github.com/ryancinsight/mnemosyne/commit/789168ace016a03adce4003e0360488f003918ce) covers 13 package manifests. **`1.0.0-rc.1` candidate [`b77a2f68`](https://github.com/ryancinsight/Mnemosyne/commit/b77a2f68f253a0e168fdd82d0c01ad0201606648)** ([PR #364](https://github.com/ryancinsight/Mnemosyne/pull/364)) promotes the 10-crate publishable cohort (`mnemosyne-memory`, `mnemosyne-memory-core`, `mnemosyne-backend`, `mnemosyne-prof`, `mnemosyne-hardened`, `mnemosyne-arena`, `mnemosyne-decay`, `mnemosyne-local`, `mnemosyne-heap`, `mnemosyne-c-shim`) to `1.0.0-rc.1` while keeping `mnemosyne-build-util` at `0.2.1` and `cohort-json: '{}'` at rest. Receipts: 14/14 active CI checks green (15 total incl. 1 skipped: `Determine verification scope`, `Miri`, `Loom`, `TSan`, `ASan`, `Native aarch64`, `Rust 1.95`, `Rust verification`, `Benchmark hygiene`, `SemVer`, `Bump guard`, `Lockfile`, `supply-chain`, `CI aggregate`), 0 files `> 500` LOC under `crates/`, 0 non-test `SeqCst`, `safety_ratchet.py` `0/0`, 3/3 lockfiles OK, and `atlas-conformance` `0` regressions / `3` tightenings (`manifest_implementation: 5 -> 1`, `missing_deny_docs: 1 -> 0`, `reexport_shims: 3 -> 0`).

Atlas gitlink advancement for `repos/mnemosyne` waits on downstream consumer migration across lagging Atlas members (tracked by Atlas PR `#968`). `docs/parity/repository-evidence.json` stays fail-closed pending final `1.0.0` blockers: `themis` (`0.11.x`) / `melinoe` (`0.10.x`) crates.io publication, native Windows/Apple hardware sign-off receipts, and upstream `rust-lang/miri#2686`.

**Incoming package repos:** eunomia, melinoe, themis. **Outgoing package repos:** apollo, coeus, gaia, helios, hermes, kwavers, leto, moirai, ritk. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Allocator ownership, alignment, failure recovery and task memory. Review F01, F03 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Replay Moirai task churn, Apollo scratch, Coeus buffers and Kwavers/RITK pool paths with local component package identity and memory evidence.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/mnemosyne/blob/789168ace016a03adce4003e0360488f003918ce/backlog.md) · [checklist.md](https://github.com/ryancinsight/mnemosyne/blob/789168ace016a03adce4003e0360488f003918ce/checklist.md) · [docs/adr/0014-release-scope-1-0.md](https://github.com/ryancinsight/mnemosyne/blob/789168ace016a03adce4003e0360488f003918ce/docs/adr/0014-release-scope-1-0.md)

## moirai

Atlas pin [`aae9ba6f`](https://github.com/ryancinsight/moirai/commit/aae9ba6f0e8279a288df04d7958ee53578cb40eb) covers 23 package manifests. **`1.0.0-rc.1` candidate [`1c22266e`](https://github.com/ryancinsight/Moirai/commit/1c22266e48f48a85272d5c02ec0ebf025fc4af59)** ([PR #883](https://github.com/ryancinsight/Moirai/pull/883)) promotes the 15-crate core/runtime/network cohort (`moirai-core`, `moirai-executor`, `moirai-scheduler`, `moirai-transport`, `moirai-sync`, `moirai-async`, `moirai-pal`, `moirai-iter`, `moirai-parallel`, `moirai-metrics`, `moirai-gpu`, `moirai-runtime`, `moirai-utils`, `moirai-tls`, `moirai-http`) to `1.0.0-rc.1` while keeping `moirai-quic` (`0.12.0`), `moirai-crypto` (`0.12.2`), `moirai-webview` (`0.12.0`), `moirai-stream` (`0.12.0`), `moirai-async-macros` (`0.12.0`), `mnemosyne-core` (`0.4.0`), `mnemosyne` (`0.12.0`), and `cohort-json: '{}'` untouched. Pre-existing open PRs (`#868`, `#833`, `#831`, `#813`, `#812`, `#789`, `#760`, `#758`) are preserved untouched for independent review/rebase. Receipts: 22/22 active CI checks green (25 total incl. 3 skipped: `QUIC profiles`, `QUIC ubuntu`/`windows`, `Win WebView2`, `Apple`, `Chrome WASM`, 3 Python wheels, `Rust binding checks`, `Workflows are valid`, `ADR index is current`, `Workspace`, `Rust 1.95`, `Loom`, `Miri PR gate`, `Fuzz`, `SemVer`, `Bump guard`, `Lockfile`, `Supply-chain`, `Verification result`), `safety_ratchet.py` `0/0`, 2/2 lockfiles OK, `0` splittable production files `> 500` LOC (only the single `ParallelIterator` trait file `moirai-iter/src/parallel/traits/iterator.rs` remains), and `atlas-conformance` `0` regressions / `2` tightenings (`manifest_implementation: 24 -> 22`, `sleep_synced_tests: 75 -> 74`).

Atlas gitlink advancement for `repos/moirai` waits on downstream consumer migration across 12 lagging Atlas members (tracked by Atlas PR `#968`). `docs/parity/repository-evidence.json` stays fail-closed pending final `1.0.0` blockers: `themis` (`0.11.x`) / `melinoe` (`0.10.x`) / `mnemosyne` (`1.0.0`) crates.io publication, native Windows WebView2 and Apple WKWebView hardware sign-off receipts, and upstream `rust-lang/miri#2686`.

**Incoming package repos:** melinoe, mnemosyne, themis. **Outgoing package repos:** apollo, CFDrs, coeus, consus, gaia, helios, hephaestus, kwavers, leto, metis, ritk, tyche. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Runtime cancellation, async/parallel/sync, transport and native host packages. Review F03 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Publish or otherwise qualify WebView identity separately. Replay Metis hosted IPC and lifecycle, Consus I/O, Coeus execution and the selected Apollo/Hephaestus/Kwavers paths.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/moirai/blob/aae9ba6f0e8279a288df04d7958ee53578cb40eb/backlog.md) · [docs/checklist.md](https://github.com/ryancinsight/moirai/blob/aae9ba6f0e8279a288df04d7958ee53578cb40eb/docs/checklist.md) · [docs/adr/0088-release-scope-1-0.md](https://github.com/ryancinsight/moirai/blob/aae9ba6f0e8279a288df04d7958ee53578cb40eb/docs/adr/0088-release-scope-1-0.md)

## prometheus

Atlas pin [`0832b48d`](https://github.com/ryancinsight/prometheus/commit/0832b48dc33fac83b6d9ef41b1558ff439abc317) covers 1 package manifests. Default [`f4220e96`](https://github.com/ryancinsight/prometheus/commit/f4220e96b5420c09502d6f91b4bb4ed20c600ea6) is a separate candidate (Merge pull request #111 from ryancinsight/feat/prometheus-error-traits). Compare its manifest changes before moving Atlas.

**Incoming package repos:** aequitas, eunomia, horae, leto. **Outgoing package repos:** None in this manifest class. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Typed reaction laws, conservation and integrator behavior. Review F01, F02, F06, F13 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Replay independently reviewed rates and mass accounting for each supported profile. Decide crate distribution and qualify Atlas scientific fixtures without assuming a direct product Cargo edge.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/prometheus/blob/0832b48dc33fac83b6d9ef41b1558ff439abc317/backlog.md) · [docs/adr/0003-release-scope-1-0.md](https://github.com/ryancinsight/prometheus/blob/0832b48dc33fac83b6d9ef41b1558ff439abc317/docs/adr/0003-release-scope-1-0.md)

## proteus

Atlas pin [`de7623d9`](https://github.com/ryancinsight/proteus/commit/de7623d92bb968fc81a81f396fcbe551d1b2a02c) covers 1 package manifests. Default [`de7623d9`](https://github.com/ryancinsight/proteus/commit/de7623d92bb968fc81a81f396fcbe551d1b2a02c) matched the audited gitlink.

**Incoming package repos:** aequitas, eunomia. **Outgoing package repos:** ares, CFDrs, helios, hyperion, kwavers. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Material validity and derived units/moduli. Review F01, F02, F03 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Prove an Ares elastic case, Hyperion optical inputs, Helios attenuation and the selected Kwavers/CFDrs typed material consumers.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/proteus/blob/de7623d92bb968fc81a81f396fcbe551d1b2a02c/backlog.md) · [backlog/milestones.md](https://github.com/ryancinsight/proteus/blob/de7623d92bb968fc81a81f396fcbe551d1b2a02c/backlog/milestones.md) · [docs/adr/0003-release-scope-1-0.md](https://github.com/ryancinsight/proteus/blob/de7623d92bb968fc81a81f396fcbe551d1b2a02c/docs/adr/0003-release-scope-1-0.md)

## ritk

Atlas pin [`fa8bd2e7`](https://github.com/ryancinsight/ritk/commit/fa8bd2e7dc0af31161e5042c83ea55902585f71c) covers 43 package manifests. Default [`fa8bd2e7`](https://github.com/ryancinsight/ritk/commit/fa8bd2e7dc0af31161e5042c83ea55902585f71c) matched the audited gitlink.

**Incoming package repos:** aequitas, apollo, coeus, consus, eunomia, gaia, horae, iris, leto, metis, mnemosyne, moirai. **Outgoing package repos:** CFDrs, helios, kwavers. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Native DICOM/geometry pipeline and installed viewer. Review F01, F02, F03, F04, F06, F09, F10, F11, F12, F13, F16, F17 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Qualify anonymization export/reopen and orientation/tool behavior on native/browser hosts. Run Helios and Kwavers on independently released geometry/I/O contracts before requiring the private viewer milestone.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/ritk/blob/fa8bd2e7dc0af31161e5042c83ea55902585f71c/backlog.md) · [backlog/ritk-stable-qualification.md](https://github.com/ryancinsight/ritk/blob/fa8bd2e7dc0af31161e5042c83ea55902585f71c/backlog/ritk-stable-qualification.md) · [docs/adr/0057-viewer-release-scope.md](https://github.com/ryancinsight/ritk/blob/fa8bd2e7dc0af31161e5042c83ea55902585f71c/docs/adr/0057-viewer-release-scope.md) · [docs/adr/0059-release-scope-1-0.md](https://github.com/ryancinsight/ritk/blob/fa8bd2e7dc0af31161e5042c83ea55902585f71c/docs/adr/0059-release-scope-1-0.md)

## themis

Atlas pin [`d756f143`](https://github.com/ryancinsight/themis/commit/d756f143fe16c48eb66e34850dc893a806eb20b9) covers 1 package manifests. Default [`d756f143`](https://github.com/ryancinsight/themis/commit/d756f143fe16c48eb66e34850dc893a806eb20b9) matched the audited gitlink.

**Incoming package repos:** melinoe. **Outgoing package repos:** apollo, CFDrs, coeus, consus, helios, hephaestus, hermes, kwavers, leto, mnemosyne, moirai. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Topology/affinity and no-affinity fallback. Review Independent entry on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Test hybrid and constrained hosts, the actual Rust floor and dispatch behavior through the Moirai, Hermes, Mnemosyne and Hephaestus callers.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/themis/blob/d756f143fe16c48eb66e34850dc893a806eb20b9/backlog.md) · [backlog/milestones.md](https://github.com/ryancinsight/themis/blob/d756f143fe16c48eb66e34850dc893a806eb20b9/backlog/milestones.md) · [docs/adr/0007-release-scope-1-0.md](https://github.com/ryancinsight/themis/blob/d756f143fe16c48eb66e34850dc893a806eb20b9/docs/adr/0007-release-scope-1-0.md)

## tyche

Atlas pin [`bd2354c2`](https://github.com/ryancinsight/tyche/commit/bd2354c2bea04b6421b2a4ab734413bacbe6fba7) covers 4 package manifests. Default [`7d0c3370`](https://github.com/ryancinsight/tyche/commit/7d0c3370e7cb3b847b5fe7bd84f73cb483364813) is a separate candidate (Merge pull request #159 from ryancinsight/test/tyche-correlation-range-002-evidence). Compare its manifest changes before moving Atlas.

**Incoming package repos:** consus, eunomia, moirai. **Outgoing package repos:** CFDrs, helios, kwavers. These lists include normal/build declarations for optional features and private fixtures.

- [ ] **Provider intake and next local patch.** Seeded state, correlations and durable study workflow. Review F01, F04, F11 on the candidate graph.
- [ ] **Consumer handoff and next compatible increment.** Replay seeded Helios/Kwavers/CFDrs cases plus Moirai scheduling and Consus restart. Qualify public Core independently of private storage and runtime adapters.
- [ ] **Stable candidate.** Record the selected artifacts and versions, test the full supported product paths and SemVer/format migrations, then repeat the handoffs at beta and RC.

[Backlog](https://github.com/ryancinsight/tyche/blob/bd2354c2bea04b6421b2a4ab734413bacbe6fba7/backlog.md) · [backlog/milestones.md](https://github.com/ryancinsight/tyche/blob/bd2354c2bea04b6421b2a4ab734413bacbe6fba7/backlog/milestones.md) · [docs/adr/0006-release-scope-1-0.md](https://github.com/ryancinsight/tyche/blob/bd2354c2bea04b6421b2a4ab734413bacbe6fba7/docs/adr/0006-release-scope-1-0.md)

## Atlas

- [ ] Qualify exact gitlink checkout, version guard, coherence and benchmark gate tools against their negative fixtures.
- [ ] Qualify Weberbrain transport and photomedicine verification against pinned Hyperion/Aequitas inputs.
- [ ] Run the full release verdict and integrate current member evidence on the selected exact graph.

[Atlas checklist](../../../backlog/atlas-stable-stack-001.md) · [Atlas patch sprints](sprints.md)
