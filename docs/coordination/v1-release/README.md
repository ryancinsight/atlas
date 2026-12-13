# Atlas v1.0.0 release coordination

| Field | Value |
| --- | --- |
| Date | 2026-12-02 |
| Driver | Atlas integration and the maintainers of the provider and consumer named on each handoff |
| Status | Proposed |
| Relates to | [ADR 0072](../../adr/0072-stack-stability-qualification.md), [ADR 0060](../../adr/0060-publish-order-optional-dependencies.md), [parity work packages](../../parity/execution.md) |
| Index reference | [Coordination index](../INDEX.md) |

Start independent foundation work together. Let each consumer advance when its actual dependency and product-path evidence are ready. The [sprint checklist](sprints.md) gives Atlas a separate exit at every patch through v0.9.9, followed by beta, RC and v1.0.0. The [patch roadmap](roadmap.md) turns those exits into 122 tagged patch releases, each one reviewed and merged on its own, and adds a scheduled cross-repository hunt for duplicated code, monomorphization and modularity. The [member and crate plan](members.md) assigns the same handoffs to each owner. [Atlas's execution backlog](../../../backlog/atlas-stable-stack-001.md) tracks the open decisions and final promotion.

## Review baseline

The manifest baseline is Atlas [`e9b0cca6`](https://github.com/ryancinsight/atlas/commit/e9b0cca63b8d2a8de92bb7a4e413c389eb1192dc). Default HEAD [`90750c9a`](https://github.com/ryancinsight/atlas/commit/90750c9a90bdcb080d92278c42cfeb96e039fbf9) adds Apollo board evidence and carries the same member pins. All 29 gitlinks, including Electra, were available at their exact Git revisions. The audit covers 272 tracked Cargo package manifests across those members and Atlas's tools and verification projects, including test, benchmark and experimental packages. The [crate inventory](packages.tsv) gives each manifest's path, declared version, publication setting and local required dependencies. The [cross-repo dependency inventory](dependencies.tsv) records 874 manifest declarations across 172 directed repo pairs, including build, optional, target-specific and dev edges. A provider revision calculated from a gitlink and a provider version resolved by a consumer lockfile can differ.

The historical [gap audit](../../../gap_audit.md#incremental-releases-toward-the-first-stable-stack) preserves earlier verified cohorts. A newer default branch or registry archive reaches Atlas only after a scoped consumer replay. The [member plan](members.md) records default-branch drift observed during this audit. Manifest facts are inventory evidence. Registry availability, MSRV, feature activation, package contents, CI and product acceptance require their own evidence.

## What determines release order

1. Sequence crate artifacts by required normal and build edges. For a target-specific dependency, apply the ordering to that target. An optional edge gates a product lane when that lane enables the feature. A dev edge gates the test or qualification work using it. Use the canonical [publish-order planner](../../../scripts/publish-order.py) at the candidate gitlinks and dry-run the exact package cohort. Check the published manifest's resulting registry requirements, even when source builds resolve Git successfully.
2. Deliver each provider increment against the latest compatible already-qualified dependency graph. Its consumer then switches the minimum requirement or pin, refreshes the lock, and proves the contract on its normal product path. Record provider archive or exact Git commit, source provenance, both lock resolutions and enabled features. Run a new external consumer with the same declared features and without checkout patches or path overrides.
3. Freeze each package on its own release line. Existing higher majors such as Kwavers stay on their supported majors. Independently versioned packages, Git-only releases, private tools, Python wheels and desktop installers follow their own distribution channel and compatibility baseline. Package, app and Atlas integration versions are separate. A completed evidence-only sprint can use an existing artifact. Confirm that a proposed release version is unused and appropriate before any publish action.
4. Rerun affected consumers after a provider's API, source, feature, toolchain or artifact changes. First validate the changed edge and its reverse dependencies. Then repeat all required gates on the complete candidate graph before stable promotion.

## Provider changes and consumer acceptance

| ID | Provider work and package boundary | Consumer and release gate |
| --- | --- | --- |
| F01 | **Eunomia** `eunomia-derive → eunomia`. Complete the subnormal integer-power oracle, verify f16/bfloat/f32/f64 and any supported complex representations, and document scalar trait and layout guarantees before consumers rely on them. | **Aequitas** unit/dimension arithmetic, **Hermes** dispatch and **Leto** scalar promotion each run typed or numerical differential cases. **Apollo**, **Hephaestus**, **Coeus** and the domain consumers exercise the variants they actually select. Preserve compatibility for the consumers listed in the manifest inventory. |
| F02 | **Aequitas** `aequitas`, runtime and Python. Qualify native dimension algebra, affine absolute/delta semantics and strict boundaries for units, serialized values and typed conversions. Split an incompatible type migration from a compatible repair and document how an old consumer moves. | **Electra** voltage/current/resistance and hydraulic sign/unit checks. **RITK** DICOM spacing/rescale/PET timing, **Helios** geometry and dose, **Kwavers** pressure and Celsius/Kelvin boundaries, **CFDrs** flow and residuals. **Coeus** separately gates physical autodiff with its enabled typed feature. |
| F03 | **Themis**, **Melinoe**, **Mnemosyne**, **Hermes**. Qualify topology fallback and affinity, branded disjoint partitions and unsupported atomics, allocator ownership/rollback and alignment, and SIMD scaled CSR dispatch. | **Moirai** runtime scheduling and task memory, **Apollo** scratch reuse and ISA results, **Leto** CSR/promotion and **Coeus** CPU execution. `melinoe-atlas-device-contract` is a private Hephaestus integration fixture. Execute it after the relevant provider artifacts are ready. |
| F04 | **Moirai** `runtime/async/parallel/sync`. Prove cancellation, bounded shutdown, wakeups and execution order under real worker load and platform differences. | **Consus** async I/O and recovery, **Apollo** FFT parallelism, **Hephaestus** sync, **Coeus** scheduling and **Kwavers** parallel simulation replay with the locked features. |
| F05 | **Moirai** `pal/webview/core/executor/async/crypto/http/quic/transport`. Reconcile WebView distribution and prove platform event, executor teardown and controlled transport behaviors for the selected versions. The audited Metis lock resolves WebView 0.12.0 from Git. | **Metis** selects the coherent provider set, exercises WebView2, WKWebView and the browser target, and proves remount, focus/menu, malformed reply recovery and supported camera/microphone denials. **RITK Snap** then exercises the actual viewer lifecycle. |
| F06 | **Leto** `leto` and `leto-ops`. Resolve sparse storage ownership and the pivot cases that currently need bounded fallback. Supply correct permutation/factorization results, singular diagnostics and measured memory for the supported layouts. | **Athena** operator adapters and **Apollo** interop qualify views/strides. **Electra** qualifies original KCL and residuals on the pivot corpus and upgrades its exact private fixture pins together. **Coeus** checks sparse tensor and CPU forwarding. |
| F07 | **Athena** `core/leto/krylov/hephaestus`. Prove scaled LSQR and MINRES behaviors, rectangular operators for supported devices and the convergence/nonconvergence interface. | **Electra** GMRES DC reference and error classification, **Harmonia** coupled residuals, **Ares** structural solve, **CFDrs** pressure/recovery, and **Kwavers** supported iterative paths. Compare residuals and per-product acceptance independently of an iteration count. |
| F08 | **Hephaestus** `core/host/wgpu/cuda/metal/rocm`. Qualify adapter boundary, typed layout, transfer/ownership, queue completion and error propagation per supported backend. Preserve the existing 0.32.0 receipts as a baseline. | **Apollo** transform plans, **Coeus** dtype/stride/copy and CPU-device backward parity, **Helios** and **Kwavers** solver outputs, **CFDrs** real AMD ROCm Laplacian. Each required native lane needs device identity and hashed evidence. A compile or adapterless run covers a different gate. |
| F09 | **Apollo** `fft`, `dctdst-core`, `nufft`, `sht` and related crates. Qualify axes, strides, normalization, Bluestein reuse, fast-vs-direct DCT/DST and selected transform plans against independent references. Track the [DCT/DST board item](../../../backlog/atlas-apollo-dctdst-fast-kinds.md). | **Coeus** FFT/AD, **CFDrs** FFT and NUFFT, **Consus** DCT/DST transform, **Helios** reconstruction, **Kwavers** spectral solvers and **RITK** Fourier/spherical operations. Require the product caller's precision, plan and feature selection. |
| F10 | **Coeus** `core → tensor/ops/cpu → autograd/nn/optim`, plus FFT, accelerator adapters and bindings as selected. Reconcile package identity by cohort, qualify physical AD and mixed-precision reductions, and prove documented backward rules and checkpoint behavior. | **Asclepius** chooses a single coherent CPU source for its adapter. Audit pin 0.15.0 Git and newer default alignment to 0.16.0 as separate observations. **RITK** and **Helios** still declare 0.14 at this pin. **CFDrs** and **Kwavers** validate the actual optimizer or ML feature. Update only cohorts whose evidence passes. |
| F11 | **Consus** `core/compression/io/hdf5/raster/mat/npy/zarr/zip/onnx` as selected. Finish format identity, reverse filter/decode order, malformed-input rejection, and independent byte/array readback. | **Helios** uses optional HDF5 0.6 in `helios-domain`, **RITK** has 0.5 HDF5 and Git Raster 0.5.1, **Metis** loads raster, **Kwavers** ingests MAT/NPY/HDF5, **Gaia** reads ZIP meshes, **Tyche** restores Zarr, **CFDrs** exercises archive features. Reuse Helios #239 evidence for the tested profile and rerun product fixtures on candidate changes. |
| F12 | **Gaia** `gaia-mesh`. Close geometry and scalar boundary findings, including plane/segment clipping and malformed topology, then record units, orientation and boundary IDs. | **CFDrs** schematic and 3D mesh handoffs, **RITK** spatial/segmentation mesh round trip, **Kwavers** mesh/grid conversion and **Helios** enabled geometry routes. |
| F13 | **Horae** `horae-time`, `horae-civil-time`. Verify integrator order, rejected-step recovery and civil/elapsed time conversion separately. | **Harmonia** interval and rollback, **Helios** time stepping, **Prometheus** enabled kinetics integration, **RITK** time metadata and **CFDrs/Kwavers** civil timestamps. `horae-time 0.4.0` resolves in the audited CFDrs lock via Harmonia's closure. |
| F14 | **Proteus** `proteus-mat`. Prove valid ranges, elastic moduli and optical/material quantities under the supported scalar and temperature regimes. | **Ares** constitutive/tangent check, **Hyperion** diffusion/optical input fixtures, **Helios** material attenuation, **Kwavers** and **CFDrs** typed physical material paths. |
| F15 | **Harmonia** `harmonia-coupling` is `publish = false` at 0.1.4. Complete a real Ares structural window and a CFDrs 2D replay with transfer/work balance, reject/rollback/restart. Decide whether to publish that supported contract or change how the dependent packages expose it. Reconcile the consumer pin `0e2f7f05` with the Atlas gitlink before promotion. | **Ares Coupling** and **CFDrs 2D** both declare a required version-plus-Git edge. Source qualification can run now. A registry release of those artifacts needs a resolvable approved package; validate the packaged dependency outside Atlas. Ares Solid/Operator and unrelated CFD work can qualify independently where their resolved package graph permits. |
| F16 | **Iris** `iris-viz`. Verify zero-extent views, stride/order, sample/cursor coordinate transforms and data/legend unit agreement. | **Metis** frame readback, **RITK** three-plane orientation, **Electra** Bode/PSD and board probe units, **CFDrs** plot coordinates and **Kwavers** enabled render paths. |
| F17 | **Metis** `core/platform/ui-lang/web` plus selected host, app and IPC artifacts. Deliver cancellable host lifecycle, rejected-frame/readback, platform-specific permissions and installed desktop event behavior. | **RITK Snap/AsterSlice** exercises real multi-series open, denied/failed read recovery, orientation/tools, DICOM export/reopen and remount on declared browser/desktop hosts. **Electra** checks native board probe and save/reopen flows using the qualified Iris readback. |
| F18 | **RITK** `core/image/spatial/registration` and `dicom/io/image-io/codecs`. Freeze orientation, geometry, bit depth, registration/transform and native DICOM contracts independently of its private viewer. | **Kwavers** probe registration and acoustic model import, **Helios** imaging/dose geometry, **CFDrs** VTK when enabled. For the viewer path carry known orientation/asymmetric landmarks and export/reopen, with de-identification and standard-required fields proven on test data. |
| F19 | **Hyperion** `hyperion` (source-only manifest) and `hyperion-photon-mc` (manifest permits publishing). Reconcile 0.2.0/pin `584de508` with the 0.3.0 work on default. Prove transport energy, scattering/refraction, seeded reproducibility and deposition grid mapping. Confirm intended Photon MC channel and artifact before switching. | **Atlas** optical and photomedicine verification and **Kwavers** thermal source integration run slab/interface/geometry fixtures and compare deposited, escaped and absorbed energy. Source products may qualify a pinned Git candidate. Registry-dependent Kwavers release needs the required compatible archive, if retained in that cohort. |
| F20 | **Electra** `electra-network` and `electra-board` and their respective solver/package closures. CFDrs and Kwavers both pin Electra 0.9.4 at `b17666d8`. Reconcile both published package/consumer identities, run missing Windows board-capacity evidence and qualify a compatible successor without breaking units, node identity or board geometry. | **CFDrs 1D** proves signed branch flows, residual and recovery on the published/pinned network. **Kwavers Driver** proves routed-pair/UUID, circuit stamping and load/drive checks. The reverse Driver edge belongs to private `electra-place-study`, which runs after adoption and does not order Electra's public artifacts. |
| F21 | **Asclepius** `asclepius` laws and `asclepius-coeus` adapter. Qualify typed thermal/biophysical laws and range errors, then the adapter gradients against the selected Coeus cohort. | **Kwavers** runs its law-dependent thermal workflows. **Helios** validates domain laws; Coeus/Asclepius AD gates the enabled planning feature separately. |
| F22 | **Tyche** `tyche-core` stream/state schema and internal study runners. Compare stream checkpoints, retained samples and correlations with independent references. | **Kwavers**, **Helios** and **CFDrs** run deterministic/seeded uncertainty or source sampling. Prove study persistence and scheduling separately via the **Consus** and **Moirai** integrations. |
| F23 | **Prometheus** `prometheus-kinetics`. Qualify dimensions, conservation and enabled integrator error semantics. **Ares**, **CFDrs**, **Helios** and **Kwavers** own their end-product candidates and acceptance fixtures. | **Atlas** reviews Prometheus release scope, binds scientific consumer evidence, and runs the multi-repo workflows. Where the manifest audit records no direct Prometheus product edge, registration is an Atlas qualification obligation. |
| F24 | **Atlas** `atlas-provider-checkout`, `atlas-version-guard`, `atlas-gitlink-coherence-gate`, `atlas-criterion-gate`, `weberbrain-transport`, `photomedicine-verification`. Qualify checker behavior and reject stale/partial inputs, include Electra in the release register, and verify exact pinned workloads. | **Atlas** commits a reproducible stack receipt after member and cross-consumer gates. Tool revisions and verification binaries use the integrated source channel. Member projects implement and approve their own changes. |

## Dependency and qualification checks

The canonical `publish-order.py --json --exact-gitlinks` completed with no missing manifests, contested names or unresolved required cycles. It reported two publish-enabled packages with a private provider. Both require `harmonia-coupling`. The planner reads the 29 member trees, while the crate inventory also includes Atlas’s six package manifests and retains separate rows for private tools with the same name.

The parity structural check passed. Definition and release qualification remain open. The run reported 16 definition blocker entries and 131 release blocker entries, including inherited definition gaps, on the audited baseline with Electra’s new register row. Member builds, device tests and artifact publishing belong to the numbered sprint exits.

### v0.1.7 lock and feature reconciliation

The lock audit replayed 93 Cargo manifests and 13 committed locks across the Atlas gitlinks for Ares, CFDrs, Electra, Kwavers, Metis and Moirai. All six repositories kept identical workspace ownership, declared Git edges, standalone lock verdicts and fixture exemptions. The feature column records manifest requests. Product runtime acceptance remains attached to the individual handoffs.

| Handoff | Manifest and committed lock evidence | Runtime or board record |
| --- | --- | --- |
| F05 · Moirai → Metis | Metis `6e67f4c2` declares the WebView edge for CLI and for the macOS/iOS host target. Its lock selects Moirai WebView 0.12.0 from Git `e3840319`. The WebView manifest blob matches the one at Atlas’s Moirai gitlink `aae9ba6f`. | Installed Windows lifecycle cases are tracked by METIS-WEBVIEW-RUST-001. [Metis #614](https://github.com/ryancinsight/metis/pull/614) records the remaining native Windows acceptance after the page migration. |
| F15 · Harmonia → Ares and CFDrs | Both consumer locks select `harmonia-coupling` 0.1.4 from Git `0e2f7f05`. Both disable defaults. `cfd-2d` explicitly requests `std`. Atlas carries Harmonia `373e19dc`, whose manifest disables publication. | [CFDrs #612](https://github.com/ryancinsight/CFDrs/pull/612) records a packaging replay that reached the Harmonia registry dependency after resolving the internal paths. Structural transfer and restart replay remain F15 exits. |
| F20 · Electra → CFDrs and Kwavers | `cfd-1d` and `kwavers-driver` lock `electra-network` 0.9.4 to the same Git source `b17666d8` as the Atlas Electra gitlink. Both use default settings with no additional features declared on that edge. | [CFDrs #612](https://github.com/ryancinsight/CFDrs/pull/612) records the normalized registry archive used during packaging. [Atlas #887](https://github.com/ryancinsight/atlas/pull/887) tracks adoption of the reviewed consumer pins. |

## v0.1.8 evidence slots

The [execution backlog](../../../backlog/atlas-stable-stack-001.md) holds the handoff record. Use the existing [repository evidence ledger](../../parity/repository-evidence.json) for qualifying receipts. These open slots identify what each owner needs to arrange and attach.

| Slot | Handoffs and owners | Evidence to attach |
| --- | --- | --- |
| Native hardware | F05/F08/F17. Moirai, Hephaestus, Metis and the affected downstream maintainers | Identified OS, device and driver; exact provider and consumer revisions; enabled backend and feature set; native runtime output. Include installed Windows lifecycle, Apple host and required native accelerator cases where the handoff calls for them. |
| Independent oracle | F01/F07/F09/F18/F19. Provider maintainers and an independent consumer or reference owner | Pinned reference implementation or analytical solution; fixture digest, units, precision and tolerances; reproducible comparison command and results. For timing, retain the measured inputs and the four paired reports accepted by the [Criterion gate](../../../tools/criterion-regression/README.md). |
| Registry visibility | F15/F19/F20. Artifact publisher and each affected consumer maintainer | Selected public or private channel; exact version, checksum and source identity; clean external resolution on the declared features. Keep Git and registry receipts tied to their own source identities. |
| Reviewer capacity | F01–F24. Atlas integration and the named provider and consumer owners | Record a reviewer and their availability for the selected candidate. Attach approval of the exact revisions, artifact digests, feature selection and consumer results when review completes. |

## v0.1.9 scope review

The Atlas release register, member plan and frozen package inventory cover the same 30 repositories: Atlas and its 29 registered members. The inventory covers 272 Cargo package manifests and 874 cross-repository dependency declarations. The register assigns 69 critical feature IDs and keeps all 30 repositories open for qualification. The [member plan](members.md) records each starting release line, incoming dependencies and next verifiable outcome. The [sprint checklist](sprints.md#v02x--freeze-the-first-provider-contracts) records the next Atlas increments.

| Work entering the next increments | Evidence still required |
| --- | --- |
| v0.2.0 and the first consumer paths | The four frozen framework inventories still have public-surface gaps. WP-001 and WP-002 evidence remains open. Qualify semantic variants, provider ownership and prerequisite versions for the selected WP-003/004 paths. |
| v0.2.1–v0.2.9 and the foundation-provider patches | Exercise F01–F03 on the selected exact source and locked graph. Carry scalar, dimensional, topology, atomic, allocator and sparse-kernel evidence through the named consumer paths. |
| Independent runtime and distribution work | Collect the v0.1.8 receipts as the owners run F05/F08/F17 and qualify F15/F19/F20 artifacts and consumers. |

The existing release lines and candidate evidence govern member promotion. Reconcile the register and handoff inventory when a separate member registration lands.

## Work that can start now

- Run F01–F03 root cases, secure native hardware and collect clean consumer manifests while owner/release decisions proceed.
- Run F15 source fixtures before settling the distribution route. Split the registry decision from the independent Ares and CFD solver workloads.
- Verify the installed F05/F17 host chain, the F20 0.9.4 consumer pair and the F19 optical migration in parallel. Keep each as its own promotion gate.
- Run F06–F11 against explicitly selected numerical cohorts. The repo-level graph contains feedback from fixtures and optional integrations across release lines. Determine executable order from the crate, target, feature and channel selected for that sprint.

A handoff closes when the provider is usable from its declared source, the consumer adopts it in its normal entry point, and its result and failure behavior meet the referenced contract at the exact candidate. If the current artifact already passes, record its receipt and compatibility verdict. If a gate is blocked, record the missing provider change or evidence and the independent work that can proceed. The [sprint checklist](sprints.md) places each decision and proof in a concrete Atlas increment.

## Member backlog and checklist drafts

Each draft links the existing backlog to its release handoffs and crate inventory. Where the member already has a separate release checklist, the draft links that checklist as well.

| Repository | Draft |
| --- | --- |
| aequitas | [#195](https://github.com/ryancinsight/aequitas/pull/195) |
| apollo | [#750](https://github.com/ryancinsight/apollo/pull/750) |
| ares | [#115](https://github.com/ryancinsight/ares/pull/115) |
| asclepius | [#139](https://github.com/ryancinsight/asclepius/pull/139) |
| athena | [#215](https://github.com/ryancinsight/athena/pull/215) |
| CFDrs | [#610](https://github.com/ryancinsight/CFDrs/pull/610) |
| coeus | [#710](https://github.com/ryancinsight/Coeus/pull/710) |
| consus | [#261](https://github.com/ryancinsight/consus/pull/261) |
| electra | [#114](https://github.com/ryancinsight/electra/pull/114) |
| eunomia | [#243](https://github.com/ryancinsight/eunomia/pull/243) |
| gaia | [#257](https://github.com/ryancinsight/gaia/pull/257) |
| harmonia | [#112](https://github.com/ryancinsight/harmonia/pull/112) |
| helios | [#243](https://github.com/ryancinsight/helios/pull/243) |
| hephaestus | [#567](https://github.com/ryancinsight/hephaestus/pull/567) |
| hermes | [#328](https://github.com/ryancinsight/hermes/pull/328) |
| horae | [#156](https://github.com/ryancinsight/horae/pull/156) |
| hyperion | [#139](https://github.com/ryancinsight/hyperion/pull/139) |
| iris | [#114](https://github.com/ryancinsight/iris/pull/114) |
| kwavers | [#1210](https://github.com/ryancinsight/kwavers/pull/1210) |
| leto | [#453](https://github.com/ryancinsight/leto/pull/453) |
| melinoe | [#112](https://github.com/ryancinsight/melinoe/pull/112) |
| metis | [#619](https://github.com/ryancinsight/metis/pull/619) |
| mnemosyne | [#290](https://github.com/ryancinsight/Mnemosyne/pull/290) |
| moirai | [#742](https://github.com/ryancinsight/Moirai/pull/742) |
| prometheus | [#113](https://github.com/ryancinsight/prometheus/pull/113) |
| proteus | [#136](https://github.com/ryancinsight/proteus/pull/136) |
| ritk | [#1160](https://github.com/ryancinsight/ritk/pull/1160) |
| themis | [#161](https://github.com/ryancinsight/themis/pull/161) |
| tyche | [#162](https://github.com/ryancinsight/tyche/pull/162) |
