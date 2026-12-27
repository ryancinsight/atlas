# Atlas v1.0.0 readiness audit and patch roadmap

Status: planning baseline, audited at `baff919` on 2026-12-13. Patch numbers are release tags in landing order; [sprints.md](sprints.md) keeps the row-level exits each patch cites.

## Where atlas stands

Atlas is at the start of its own v1 plan: 2 of 94 sprint exits are checked, and none of the 33 rows in the qualification register (32 members plus Atlas) has any qualification evidence yet. The plan already sequences nine 0.x minors before beta, RC and 1.0.0, and that spine is sound. This roadmap keeps it and breaks each minor into the patch releases that actually ship: 131 in all, each one reviewed, revised, merged and tagged on its own. That includes four that fix the Coeus and Leto gaps RITK was going to work around, and 14 that hunt down code duplicated between members on a schedule, and 8 that move Kwavers, CFDrs and the rest of the stack onto shared owners ([consolidation plan](consolidation-plan.md)). Thirteen decisions are listed below; six are recorded as settled on 2026-12-13 and decision 11 on 2026-12-20, decision 3 is withdrawn, and most of the remaining patches can run in parallel lanes.

Three things matter more than the remaining checklist rows:

- **The definition of v1 is unsigned.** [ADR 0072](../../adr/0072-stack-stability-qualification.md), which says what stack stability means, is still Proposed.
- **Atlas has never cut a version.** The repo has zero Git tags, and its CHANGELOG has one heading, Unreleased, over 1,270 lines. The sprint numbers (v0.1.8, v0.1.10) exist only as text. Members such as RITK call Atlas's reusable workflows pinned to nine different raw commit SHAs.
- **Full four-framework parity is in the 1.0 gate.** Of 38,096 NumPy, JAX, PyTorch and TensorFlow declarations, 37,998 are unmapped. Left as a gate, this alone puts 1.0 out of reach.

All repo facts in this doc come from Atlas main at `baff919` (Dec 12, 2026) and the open PR and issue pages read on Dec 13.

## The v1.0.0 bar for atlas

Atlas is a meta-repo, so its public API is not a crate. It is what 32 members consume: the reusable workflows, the git hooks, the conformance and board schemas, the version-guard tools and the pinned stack manifest. V1 means those are versioned and stable, and that the pinned stack passes its critical-feature acceptance end to end.

| # | Criterion | Status today | Evidence |
| --- | --- | --- | --- |
| 1 | V1 definition accepted | Not met | ADR 0072 is Proposed; ADR 0073 too |
| 2 | Atlas releases are tagged and changelogged | Not met | 0 tags; CHANGELOG has only Unreleased |
| 3 | Reusable workflows have a versioned contract (for example `@v1`) | Not met | RITK calls 8 Atlas workflows at 9 raw SHAs; two different SHAs for `semver-gate.yml` |
| 4 | Member set frozen | Withdrawn | There is no member freeze (decision 3). Atlas has 32 members, with Daedalus the proposed newest registration |
| 5 | Every member qualified in the register | Not met | 33 rows, all `not_qualified`, 0 evidence records |
| 6 | Critical features pass end to end | Not met | 75 feature IDs registered; no receipts |
| 7 | Pins coherent and current | Partly | Stack overlay aligned; pin-drift blocks PRs over 10 members' drift |
| 8 | One GPU and provider version per stack | Pending | #956 adds the guard and reaches zero mismatches; not merged |
| 9 | Debt ratchets at or near zero for release-blocking classes | Not met | 339 production unwraps, 446 allow sites, 213 type-suffixed clones (totals in the conformance baseline) |
| 10 | Atlas CI reliable | Partly | 19 workflows; #950 shared conformance job times out before reporting success |
| 11 | Distribution channels decided | Not met | Harmonia private edge (F15); Python floor and changelog generator undecided |
| 12 | Parity scoped to what 1.0 ships | Not met | 37,998 of 38,096 declarations unmapped; full parity is in v0.8 |

Criteria 1 to 4 are cheap and unblock everything else, so they belong in the current minor.

## Component audit

The whole stack is no closer to 1.0 than its slowest required handoff, and the slowest ones are the private or unpublished edges (Harmonia, Hyperion) and the viewer chain (Moirai to Metis to AsterSlice). The table judges the components that set the pace. Versions are the release lines recorded in the member plan; debt counts are from `scripts/conformance-baseline.json` at `baff919`.

| Component | Line now | Wave | What gates its 1.0 | Debt worth fixing before freeze |
| --- | --- | --- | --- | --- |
| Atlas tools (version-guard, gitlink-coherence, criterion-regression, checkout-path-dependencies) | 0.1.0 each, untagged | n/a | F24: reject stale or partial inputs; versioned workflow contract | #950 conformance timeout; #957 Windows spawn length; ATLAS-CHANGELOG-GENERATOR |
| Gaia (`gaia-mesh`, `gaia-cartesian`) | mesh 0.8.x, cartesian 0.1.8 | 7 | F12 clipping and topology; ADR 0075 makes Gaia the owner of Cartesian grids | 16 scattered containers, 21 oversized files, 3 crate-level allows; board lint had schema findings |
| RITK and AsterSlice | `ritk-snap` 0.3.x, private viewer | 8 | F18 geometry/DICOM; F17 viewer lifecycle in v0.5.7 and v0.6.0 | 44 type-suffixed clones, 50 scattered containers, 33 missing deny-docs, 22 production unwraps |
| Kwavers | facade 5.x, Physics/Solver 5.2.0, Driver 0.5.0 | 9 | F09/F19/F20/F21; depends on almost everything | 297 allow sites, 177 production unwraps, 45 scattered containers |
| Coeus | CPU cohort 0.15.0; 7 packages unreleased | 6 | F10 physical autodiff; consumers on 0.14 vs 0.15 | ADR 0073 (vertical consolidation) still Proposed |
| Harmonia | 0.1.4, `publish = false` | 6 | F15: a real Ares window and CFDrs 2D replay, then a publish decision | Blocks registry releases of `ares-coupling` and `cfd-2d` |
| Hyperion | 0.1.x, Git only | 4 | F19 channel decision for Photon MC | 0.2 pin vs 0.3 work on default |
| Moirai and Metis | runtime 0.12.x, `metis-ui` 0.5.x | 3 and 7 | F04/F05/F17 installed WebView lifecycle on Windows and Apple | Moirai: 112 production unwraps, 44 SeqCst sites stack-wide |
| Eunomia and Hermes | 0.12.x and 0.10.x | 1 and 2 | F01/F03 scalar and SIMD contracts | 34 and 26 type-suffixed clones in the two lowest providers |
| Panacea | 0.6.x, joined Dec 8 | n/a | Two critical features added; register row open | #949 pin not merged |

Atlas itself has 75 ADRs (0001 to 0076, 0052 unused), 19 workflows, about 140 backlog items and a 947-line gap audit. The planning is thorough. What is missing is execution evidence: every register row is `not_qualified`, and the checked sprint rows (v0.1.8, v0.1.9) are planning steps, not qualification.

The Atlas repo does not show whether the AsterSlice Enhanced per-frame windows still wait on a `ritk-io` change. That check belongs to RITK's own plan.

## How atlas 1.0 and ritk 1.0 depend on each other

The dependency runs both ways, and neither 1.0 needs the other's 1.0. Under ADR 0072, members keep their own version lines. Atlas 1.0 needs RITK's three critical features qualified at the pinned revision, not a RITK 1.0.

- **Atlas needs from RITK:** `dicom-admission-and-export`, `geometry-and-registration` and `asterslice-viewer-lifecycle` passing at the Atlas pin (F17/F18, sprints v0.5.8 and v0.6.0). RITK is in wave 8, so it qualifies after about 20 providers.
- **RITK needs from Atlas:** the reusable workflows it calls (`semver-gate`, `crates-publish`, `crates-publish-pending`, `python-wheels`, `lockfile-guard`, `artifact-budget`, `book-pages`, `adr-index-guard`), the git hooks and the conformance ratchet. RITK pins those at raw SHAs today, so a RITK 1.0 has no stable Atlas contract to point at until Atlas tags its workflows.
- **Shared providers:** RITK consumes Gaia, Consus, Coeus, Hephaestus, Metis and Moirai through Atlas's pins. The GPU guard in #956 fixes RITK's wgpu and Hephaestus versions to the stack's, and Gaia's grid ownership (ADR 0075) decides where RITK's Cartesian grid types come from.

The practical rule: Atlas should tag a `v1` workflow contract before RITK freezes its release pipeline, and RITK's F18 work can run ahead of the viewer chain because it does not wait on Moirai or Metis.

RITK also depends on atlas members for four operations that it planned to write itself: 3-D resize, f64-accumulated reductions (the precision problem RITK fixed locally in #1176), morphology, and distance maps with level sets. The roadmap now fixes these in Leto and Coeus at patches 0.3.12 to 0.3.15. RITK's 0.8.0 should pin the Coeus and Leto releases those patches produce and remove its workarounds, rather than carry them.

## Monomorphization chances and overlapping PRs

Six other PRs are open. #968 advances 23 drifted member pins (RITK to `2c8b80e`) and covers most of the pin moves in #949, #955 and #956; two of those three (#949 at `233057f`, #956 at `85f8f25`) would also move RITK's pin backwards from main's `8bc8717`. So #968 lands first, and the other three keep only their non-pin content.

| PR | What it does | Overlap or problem | Suggested action |
| --- | --- | --- | --- |
| #968 | Advances all 23 drifted member pins to their default tips | Supersedes the pin moves in #949, #955, #956; also edits `verification/panacea-reference/*` | Land first (0.1.1) |
| #965 | Draft preflight for RITK #1358 pin and ARCH-008 ratchet | Superseded by merged #967; author left it open to close | Close |
| #956 | One GPU dependency stack; pins Athena, CFDrs, Helios, RITK | RITK pin older than main; pin moves overlap #968 | Rebase onto #968 and keep the version-guard change; it closes #954 |
| #955 | Pins Gaia `gaia-cartesian` 0.1.8 and Kwavers grid consumers | Gaia and Kwavers pin moves overlap #968 | Rebase onto #968 and keep the ADR 0075 entry and workflow changes |
| #949 | Pins Panacea 0.6.1, Mnemosyne, RITK | RITK pin older than main; overlaps #968's Panacea pin and reference files | Rebase onto #968 and keep the Panacea reference qualification |
| #957 | Batches pre-push cargo gates for Windows | Draft; hook-only; no overlap found | Review and merge |

The pin-drift gate is the systemic problem. It blocks any PR that moves a few pins whenever other members have drifted, so small patch PRs stall. Scoping it to the changed members on PRs, and running whole-stack drift on a schedule with a weekly pin train, keeps pins current without blocking every patch.

**Monomorphization.** The conformance check already counts type-suffixed clones (functions copied per type, such as `_f32` and `_f64`). They total 213 across the stack, and most sit in low-wave providers whose contracts freeze early:

| Member | Type-suffixed clones | Wave | Freeze sprint |
| --- | --: | --: | --- |
| RITK | 44 | 8 | v0.5.8 |
| CFDrs | 41 | 8 | v0.3.8 and v0.6.4 |
| Consus | 39 | 6 | v0.4.2 |
| Eunomia | 34 | 1 | v0.2.1 |
| Hermes | 26 | 2 | v0.2.6 |
| Apollo | 14 | 5 | v0.3.4 |
| Kwavers | 5 | 9 | v0.6.x |
| Gaia | 4 | 7 | v0.3.9 |

Helios (4) and Leto (2) hold the other six. The count matches names only, so some entries will be legitimate, such as byte readers like `read_u16` in file-format code in Consus and RITK. Each one needs a look before it is called a clone.

Collapsing a provider's clones into one generic is a breaking change, so it costs least in the same minor that freezes that provider's contract. After the freeze it becomes a major on that package line. The roadmap puts each cleanup in the minor where its provider freezes. Scattered containers (146 total, ARCH-008) follow the same rule for RITK, Kwavers and Gaia.

Related duplication: #953 asks to merge the xtask tooling copied across CFDrs, Kwavers and Helios into one shared crate.

## Roadmap to 1.0.0

The roadmap runs nine minors and 131 patch releases before beta, RC and 1.0.0, including a scheduled cross-repo hunt lane for duplicates, monomorphization and modularity. Each minor opens with its x.0 tag, then patches x.1, x.2 and so on, one reviewed, merged PR each. The dependency order is Atlas's own: foundation providers, numerical, runtime and data, the blocked edges, products, distribution, hardware, freeze.

**How patches are numbered.** Atlas's [sprints.md](sprints.md) pre-assigns ten slots per minor (x.0 to x.9), so v0.1.8 and v0.1.9 closed before v0.1.0 and nothing was tagged. Here a patch number is given when the PR merges, in landing order, and the tag goes on that merge. The planned numbers below are the expected order; if two land the other way round, swap their numbers at tag time. Sprint-row IDs from sprints.md are kept in brackets, such as (row 0.1.4), so the two documents stay linked.

**The review loop every patch goes through.** A patch is one Atlas PR that moves pins and records evidence. Before merge: CI green on the pinned overlay, version guard, conformance ratchet and the scoped pin-drift check; then a subagent judge checks it for overlap with other open PRs and for monomorphization chances; findings are fixed in the same PR and re-judged. After merge: tag `v0.x.y` and cut its CHANGELOG section. The tables list only review beyond this loop.

**Reading the tables.** "Parallel" means review can run alongside other patches; merges still go one at a time, because each moves the stack pin. "After" names the patch it waits for. "Ryan: D#" means it waits on that decision in the last section.

### Redundancy, monomorphization and modularity hunts

Today the conformance ratchet only looks inside one repo at a time. The same primitive written again in four members never shows up. This lane adds a cross-repo hunt that runs on a schedule, a rule for which member owns each shared primitive, and consolidation patches in every minor. A minor doesn't close until its hunt targets are met.

**What the first cross-repo scan found.** The scan covered the Rust sources of all 30 members on their default branches on Dec 13. Name matches are leads to confirm, not proof. Identical bodies are exact clones of 8 or more lines after stripping whitespace and comments.

| Area | Where the copies are | Owner it belongs in |
| --- | --- | --- |
| Grid types | `*Grid*` structs: Kwavers 34, RITK 20, Gaia 14, Apollo 4, CFDrs 4, Consus 3, plus Electra and Hyperion; Electra has no Gaia dependency | Gaia |
| Trilinear sampling | Functions: RITK 25 in 11 files, Kwavers 20 in 12, Helios 6, Leto 6 (leto #546 covers RITK only) | Leto |
| Small geometry | `cross3` and `normalize3` in Helios, Kwavers, Leto, RITK; `lerp` and `determinant` in 5 members each; 3×3 symmetric eigen solvers (leto #545); vector and point types (leto #527) | Leto |
| CPU feature detection | `has_avx2` and `has_f16c` are identical in Eunomia and Hermes; Moirai has its own; `SimdOps` traits in CFDrs, Kwavers, Moirai | Hermes |
| Activations and op types | `HardsigmoidOp`, `HardswishOp`, `SoftsignOp` in Coeus, Hephaestus, Leto; `stable_sigmoid` identical in Hephaestus and Leto; `AddOp` and `BinaryOp` in 3 to 4 members | Decisions 10 and 11 |
| Special functions and quadrature | `erf` in Eunomia, Leto, Coeus with different accuracy (leto #528); Gauss–Legendre in Kwavers, Apollo, Leto | Decision 10 |
| Tooling | Legacy-migration audit functions identical in CFDrs, Helios, Kwavers; `assert_rejects` identical in 4 members; `require_contiguous` identical in Apollo and Leto | Shared xtask (#953), Leto |

FFT is the counter-example: Kwavers, RITK and Coeus already call Apollo instead of keeping their own butterflies.

**The schedule.**

- **Every PR:** the conformance ratchet fails on any new cross-repo duplicate or type-suffixed clone, and the judge subagent checks the PR against the ownership map.
- **Weekly:** a scheduled job runs the full cross-repo scan at the current pins and updates one tracking issue per owning member.
- **Each minor's opening:** the hunt report sets that minor's consolidation targets, which become the patches below.
- **Each minor's close:** the minor isn't tagged until its targets are met or carry a written waiver.

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.1.15 | Add cross-repo classes to the conformance ratchet: same-named primitives outside their owner, identical bodies, duplicate public types; record the ownership map and baselines | Judge subagent confirms each class on a sample of hits | Baseline committed; new duplicates fail CI | Ryan: D10 |
| 0.1.16 | Weekly scheduled hunt across all 32 members; a modularity report (crate sizes, dependency cycles, public surface) alongside it | none | First weekly report and tracking issues exist | After 0.1.15 |
| 0.2.13 | CPU feature detection lives only in Hermes, through a `hermes-cpu` leaf crate below Eunomia; Eunomia and Apollo call it (Moirai's detector and SIMD traits move in 0.2.12; CFDrs in 0.3.21 and Kwavers in 0.5.12) | Each copy deleted, not wrapped | No `has_avx2`-style detector outside Hermes, CFDrs and Kwavers | After 0.2.12 |
| 0.2.14 | Small geometry in Leto: `cross3`, `normalize3`, `lerp`, `determinant`, 3×3 eigen, vector and point types (#545, #527); Helios and RITK switch, Kwavers in 0.5.12 | One generic implementation per primitive, no per-type clones | Consumer copies at zero outside Kwavers | After 0.2.12 |
| 0.2.15 | One owner for activation ops and `stable_sigmoid` | Gradient parity across the old copies | Activation op types defined once in Leto, device kernels in Hephaestus | Parallel |
| 0.3.16 | Trilinear and B-spline sampling in Leto; RITK and Helios switch, Kwavers in 0.5.12 (#546) | Boundary and axis-order parity with each old copy | Consumer samplers at zero outside Kwavers | Parallel |
| 0.3.17 | One `erf` and one Gauss–Legendre implementation (#528) | Accuracy against libm and reference tables | One definition each | Ryan: D10 |
| 0.3.18 | Identical helper bodies: `require_contiguous`, `clamp`, `assert_rejects` | none | Identical-body class at zero for helpers | Parallel |
| 0.4.12 | Tensor op types and storage: Coeus, Hephaestus, Leto overlap on `AddOp`, `BinaryOp`, `Storage`, `Layout` | Follows the ADR 0073 decision | One definition per op type, or a written reason | After 0.4.0 |
| 0.4.13 | Monomorphization sweep of Hermes (26) and Eunomia (34) type-suffixed functions | Benchmarks show generic versions keep their speed | Both at their justified floor | Parallel |
| 0.5.12 | Remaining grids onto Gaia: Kwavers, Electra and Hyperion adopt `gaia-cartesian` (RITK and CFDrs moved in 0.3.9) | Spacing and origin parity tests | Grid structs outside Gaia at their justified floor | After 0.5.0 |
| 0.6.10 | Monomorphization sweep of RITK (44), CFDrs (41) and Apollo (14) | Benchmarks per collapsed family | Each at its justified floor | Parallel |
| 0.7.11 | Modularity: split oversized crates, break dependency cycles, trim public surface the report flags | SemVer check per package | Modularity report has no open finding | Parallel |
| 0.8.10 | Final hunt: every cross-repo and type-suffixed class at zero or waived | Independent judge review of each waiver | Ratchet baseline at its floor | Last in v0.8 |

These 14 patches add to the minors' own numbering. With the consolidation patches below, v0.1 ends at 0.1.18 (0.1.17 is the pin-drift scope change, moved behind #968), v0.2 at 0.2.15, v0.3 at 0.3.21, v0.4 at 0.4.16, and so on, for 131 patches in all.

### Shared-component consolidation

The [consolidation plan](consolidation-plan.md) (2026-12-19) gives every shared component one owner, lists each copy that moves onto it, and orders the releases. It fills in hunt patches 0.2.13 to 0.2.15, 0.3.16 to 0.3.18, 0.4.10, 0.5.12 and 0.6.10, the Coeus gap patches 0.3.14 and 0.3.15, the grid patch 0.3.9, and turns 0.4.9 into Métis taking Moirai's window and webview code ([ADR 0077](../../adr/0077-rendering-and-presentation-ownership.md)). It adds these patches, and the cohort takes 0.2.12, moving the three v0.2 hunt patches up one:

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.1.18 | ADR 0077 accepted; ownership map rows from this plan added to the ratchet's map | Judge checks each row against the owner's code | Map committed | Parallel |
| 0.2.12 | Wave 0 provider cohort: `hermes-cpu`, the wave-0 Moirai cohort on Aequitas 0.12 with Hermes SIMD traits and detection, all of Consus, and Métis 0.6.0 | Lock duplicates checked per member | No two lines of Aequitas, Eunomia, Leto, Moirai, Gaia or Iris in a provider's, Métis's or a step-0.6 member's lock | After the Moirai 0.13 cohort |
| 0.3.19 | Gaia and Leto owner gaps: `cell_range`, `IndexBox`, cylindrical grid, implicit domains, 2-D polylines, face geometry, VTK mesh I/O, tridiagonal solve, parallel COO assembly; RITK marching cubes and `ritk-vtk` mesh code move | Parity against each consumer's copy | Releases out; no marching cubes or mesh normals left in RITK | After 0.2.12 |
| 0.3.20 | Horae IMEX, Runge–Kutta–Chebyshev, exponential and Crank–Nicolson integrators | Order-of-accuracy tests | Horae-time release out | Parallel |
| 0.3.21 | CFDrs 0.5.0: meshes, time stacks, sparse, Krylov, CPU detection and SIMD onto their owners | Replays from 0.3.10 still green | CFDrs 0.5.0 out; no CFDrs mesh, controller, Krylov or detector copy left | After 0.3.19, 0.3.20 |
| 0.4.14 | Hephaestus render and present seam and browser WebGPU; all of RITK's viewer rendering and Métis's GPU canvas move | `canvas_recovery` WebDriver gate; device-loss replay | No raw wgpu render code outside Hephaestus | After 0.4.9 |
| 0.4.15 | Iris SVG and raster backends, Consus PNG and CSV; CFDrs 0.6.0, Kwavers plotters, RITK colormaps and PNG, Métis and Moirai PNG move | Pixel and SVG golden files | No plotters and no PNG decoder outside Consus | Parallel |
| 0.4.16 | The next Moirai cohort, without the presentation code, with Métis 0.8.0 and every member on `moirai-runtime` taking its minor in the same pin train | SemVer and version-guard check per crate | `moirai-pal` has no window, webview or DOM code; one Moirai line in every lock | After 0.4.9, 0.4.14, 0.4.15 |

### v0.1.x · Baseline, release mechanics and the v1 definition

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.1.0 | Tag current main; move the Unreleased CHANGELOG into 0.1.0; adopt landing-order numbering | none | Tag `v0.1.0` exists; CHANGELOG has a 0.1.0 section | First |
| 0.1.1 | Land #968: advance the 23 drifted member pins to their default tips | Judge checks each pin is a descendant of main's; overlap with #949, #955, #956 resolved in favour of the newer pin | Nightly pin-drift green; no pin older than main | After 0.1.0 |
| 0.1.2 | Land #956 rebased onto #968: GPU stack guard only | No pin moves left in the diff; 106 guard tests | Version guard reports 0 GPU mismatches on main; #954 closed | After 0.1.1 |
| 0.1.3 | Land #955 rebased onto #968: ADR 0075 entry and Kwavers grid workflows | ADR 0075 entry matches the #968 pins | Gaia and Kwavers pins on main; Kwavers UST workflows pass | After 0.1.1; parallel with 0.1.2 |
| 0.1.4 | Land #949 rebased onto #968: Panacea reference qualification | Panacea reference suite passes at the #968 pin | Panacea row in register at the new pin | After 0.1.1; parallel |
| 0.1.5 | Land #957: batch pre-push cargo gates for Windows | Run the hook on a Windows host | Long pushes no longer exceed spawn length | Parallel |
| 0.1.6 | Fix #950: conformance job records success before it expires | Job time measured against its bound | Three consecutive green scheduled runs | Parallel |
| 0.1.7 | Hosted receipt for the pin-deadline repair (row 0.1.10) | Reviewer named in backlog | Scheduled run log attached | Parallel |
| 0.1.8 | Accept ADR 0072 with the 1.0 parity scope written in | Ryan signs off the ADR text | ADR 0072 status Accepted | Ryan: D1, D2 |
| 0.1.9 | Record the #959 Astrape decision; name maintainers per handoff (row 0.1.0) | Register and `.gitmodules` agree | One register row per member plus Atlas; #959 resolved | Ryan: #959 |
| 0.1.10 | Manifest sources, default-branch drift, artifact lines (rows 0.1.1 to 0.1.3) | Drift classified per member | Drift table current at the new pins | After 0.1.9 |
| 0.1.11 | Critical-feature inventory review with owners (row 0.1.4) | Independent reviewer per feature | 75 features each have an owner and reviewer | After 0.1.9 |
| 0.1.12 | WP-001 and WP-002 against the scoped parity denominator (rows 0.1.5, 0.1.6) | Parity check passes | Denominator matches the D2 scope | After 0.1.8 |
| 0.1.13 | Package and feature baselines vs runtime records (row 0.1.7) | none | Lock replay covers all members | After 0.1.10 |
| 0.1.14 | Finish or retire #938's 25 held items | Each item closed or moved to a minor | #938 closed | Parallel |
| 0.1.17 | Scope pin-drift to changed members on PRs; keep a scheduled whole-stack drift run and a weekly pin train (decision 4) | Test that a 2-pin PR passes while other members drift | Small pin PRs no longer blocked by unrelated drift | After 0.1.1 |

0.1.15 and 0.1.16 are hunt patches and sit in the hunt table above. v0.2.0 opens when 0.1.0 to 0.1.17 are all tagged.

### v0.2.x · Foundation contracts (waves 1 and 2)

Each provider's type-suffixed clones are collapsed in the patch before its contract freezes, because after the freeze the same change is a breaking release on that package.

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.2.0 | WP-003/004 first consumer slice (row 0.2.0); tag reusable workflows `v1-beta` | Members' callers tested against the tag | At least one member calls `@v1-beta` | Ryan: D5 |
| 0.2.1 | Eunomia: collapse or justify its 34 type-suffixed clones | Judge checks each for a real generic | Eunomia count at its justified floor | Parallel |
| 0.2.2 | Eunomia subnormal powers and scalar layout (F01, row 0.2.1); adopt eunomia #253's candidate | Independent oracle replay | Clean-consumer receipt at the Rust floor | After 0.2.1 |
| 0.2.3 | Aequitas dimension algebra and affine units (F02, row 0.2.2) | Old consumers have a migration note | Typed rejection tests pass in Electra, RITK, Kwavers | After 0.2.2 |
| 0.2.4 | #951: Aequitas quantity-identity migration across the Kwavers graph | One Aequitas identity in every lock | Kwavers resolves a single Aequitas | After 0.2.3 |
| 0.2.5 | Themis topology fallback and affinity (F03, row 0.2.3) | Run at the declared Rust floor | Fallback path exercised | Parallel |
| 0.2.6 | Melinoe branded partitions and atomic floor (F03, row 0.2.4) | Restricted-target run | Alias rejection proven | Parallel |
| 0.2.7 | Mnemosyne alignment, ownership and rollback (F03, row 0.2.5) | Real callers in Moirai and Apollo | Failure-rollback test passes | Parallel |
| 0.2.8 | Hermes: collapse or justify its 26 type-suffixed clones | Judge per clone | Count at its justified floor | Parallel |
| 0.2.9 | Hermes scaled CSR dispatch (F03, row 0.2.6) | Scalar reference and fallback compared | ISA dispatch matches scalar | After 0.2.8 |
| 0.2.10 | Replay Aequitas, Hermes, Leto, Moirai, Apollo on the new foundation (rows 0.2.7, 0.2.8) | none | All replays green at the pins | After 0.2.2 to 0.2.9 |
| 0.2.11 | Foundation artifact and clean-consumer receipts (row 0.2.9) | Fresh external project, no overrides | Register rows for the six providers move to qualified | Last sprint row |

### v0.3.x · Numerical and scientific providers (waves 3 to 5, plus Gaia)

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.3.0 | Select provider candidates and workload inputs (row 0.3.0); make the GPU guard a required check | none | Guard fails a PR that splits the GPU stack | First |
| 0.3.1 | Leto sparse ownership, pivots, bounded memory (F06, row 0.3.1) | Memory measured, not estimated | One sparse representation owner | Parallel |
| 0.3.2 | Athena LSQR, MINRES, rectangular operators (F07, row 0.3.2) | Residuals compared, not iteration counts | Nonconvergence reported as an error | After 0.3.1 |
| 0.3.3 | Hephaestus core and host queue, ownership, adapters (F08, row 0.3.3) | Per-backend run | Host seam covers every conformance seam | Parallel |
| 0.3.4 | Apollo: collapse or justify its 14 type-suffixed clones | Judge per clone | Count at its justified floor | Parallel |
| 0.3.5 | Apollo FFT, DCT/DST, NUFFT, SHT against references (F09, row 0.3.4) | Independent reference per transform | DCT/DST fast-vs-direct board item closed | After 0.3.3, 0.3.4 |
| 0.3.6 | Horae rejection, order, civil time (F13, row 0.3.5) | none | Order tests pass | Parallel |
| 0.3.7 | Proteus ranges, Prometheus rates and conservation (F14/F23, row 0.3.6) | none | Dimensioned rates enforced | Parallel |
| 0.3.8 | Gaia: 16 scattered containers flattened; clipping and topology (F12, row 0.3.7) | Plane-segment midpoint case reproduced | Gaia ratchet lowered | Parallel |
| 0.3.9 | Gaia Cartesian grids adopted by CFDrs and RITK (ADR 0075) | No second grid type left in CFDrs or RITK | CFDrs and RITK use Gaia grids | After 0.3.8 |
| 0.3.10 | Electra, Ares, CFDrs solver replays on these providers (row 0.3.8) | none | Replays green | After 0.3.2, 0.3.7 |
| 0.3.11 | Baseline science and viewer smoke outputs; file regressions (row 0.3.9) | none | Every regression has an issue | Last sprint row |

**Coeus and Leto root fixes for RITK.** The RITK plan found four gaps that it was going to work around locally. These patches fix them in the provider instead, and they land before Coeus is qualified in 0.4.4, so RITK's 0.8.0 can pin them and drop its workarounds. Each gap was checked at the pinned commits: Coeus has `resize_1d` and `resize_2d` but no 3-D resize; Leto's `SumAxis` and `MeanAxis` fold in the element type, so an f32 volume sums in f32; and Coeus has no morphology, distance-map or level-set ops.

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.3.12 | Leto: give `AxisReduction` an accumulator type, so f32 sums and means fold in f64 (and the Hermes `sum_slice` path with them); Coeus inherits it with no change of its own | Precision oracle against an f64 or compensated sum on a large volume; benchmark that the SIMD path keeps its speed; one generic path, no `_f32`/`_f64` clones | f32 sum and mean of a 512³ volume within tolerance of the f64 reference | Parallel; first in this lane |
| 0.3.13 | Coeus: 3-D resize, forward, backward and autograd, nearest and trilinear | Fold `resize_1d`, `resize_2d` and the new 3-D path into one rank-generic kernel rather than a third copy; gradcheck | 3-D matches a reference; 1-D and 2-D results unchanged | Parallel |
| 0.3.14 | Coeus: binary and grayscale morphology (erode, dilate, open, close) on N-D tensors with a structuring element | Oracle against scipy.ndimage fixtures in 2-D and 3-D | Fixtures match | Ryan: D9 |
| 0.3.15 | Coeus: exact Euclidean and signed distance maps, and level-set primitives (reinitialisation, upwind gradient on a narrow band), honouring voxel spacing | Oracle against distance-transform fixtures with anisotropic spacing | Fixtures match; RITK can delete its local copies | After 0.3.14; Ryan: D9 |

v0.4.0 opens once all of v0.3.x is tagged, including these four and the hunt patches 0.3.16 to 0.3.18, so Coeus is qualified with the fixes in.

Tracked as leto #553 (0.3.12) and coeus #756, #757 and #758 (0.3.13 to 0.3.15), filed Dec 13.

### v0.4.x · Runtime, data and tensor

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.4.0 | Select Moirai runtime and host cohorts (F04/F05, row 0.4.0); record the ADR 0073 decision | none | ADR 0073 Accepted or Rejected | Ryan: D6 |
| 0.4.1 | Moirai cancellation, shutdown, wakeups under load (row 0.4.1) | Loom or loaded-worker run | Bounded teardown proven | After 0.4.0 |
| 0.4.2 | Consus: collapse or justify its 39 type-suffixed clones | Byte readers like `read_u16` kept where justified | Count at its justified floor | Parallel |
| 0.4.3 | Consus filter order and malformed input (F11, row 0.4.2) | Independent reader per format | Corruption errors, not panics | After 0.4.2 |
| 0.4.4 | Coeus CPU spine, autograd, physical typed migration (F10, row 0.4.3); one Coeus cohort per consumer | 0.14 vs 0.15 consumers reconciled | No consumer on two Coeus lines | After 0.4.0 |
| 0.4.5 | Coeus device lanes and mixed precision (row 0.4.4) | Native device run per lane | Each lane has hashed device evidence | After 0.4.4 |
| 0.4.6 | Asclepius laws and Coeus adapter (F21, row 0.4.5) | Gradient oracle | Adapter gradients match | After 0.4.4 |
| 0.4.7 | Helios, RITK, Kwavers replays on their Consus lines (row 0.4.6) | none | Replays green | After 0.4.3 |
| 0.4.8 | Tyche stream and state replay (F22, row 0.4.7) | Independent distribution checks | Checkpoint restore matches | Parallel |
| 0.4.9 | Moirai WebView into Métis host events and IPC (F05/F17, row 0.4.8); Métis takes Moirai's window, webview and DOM code with the UI-thread hook (ADR 0077) | Windows and Apple installed runs | Remount and focus receipts | After 0.4.1 |
| 0.4.10 | #953: one shared xtask crate for CFDrs, Kwavers, Helios | No copied xtask left | Three members call the shared crate | Parallel |
| 0.4.11 | Lock and feature deltas; remove duplicate type-bearing provider identities (row 0.4.9) | none | Lock duplicates class at zero for providers | Last sprint row |

### v0.5.x · Release the blocked edges

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.5.0 | Full Harmonia window with Ares and a CFDrs 2D restart (F15, row 0.5.0) | Work balance and rollback checked | Coupled window receipt | First |
| 0.5.1 | Implement the Harmonia channel decision (row 0.5.1) | none | `harmonia-coupling` on its chosen channel | After 0.5.0; Ryan: D7 |
| 0.5.2 | Ares Coupling and CFDrs 2D from clean external projects (row 0.5.2) | No path overrides | Both resolve | After 0.5.1 |
| 0.5.3 | Electra 0.9.4 identity, Windows capacity, CFDrs 1D (F20, row 0.5.3) | Windows host run | Capacity case recorded | Parallel |
| 0.5.4 | Kwavers Driver on the same Electra artifact (row 0.5.4) | none | Driver load and drive checks pass | After 0.5.3 |
| 0.5.5 | Hyperion Photon MC 0.2 vs 0.3 and its channel (F19, row 0.5.5) | Energy balance fixture | One Photon MC line pinned | Parallel |
| 0.5.6 | Iris coordinates and unit readback in Metis, RITK, Electra (F16, row 0.5.6) | none | Readback matches | Parallel |
| 0.5.7 | Metis installed host lifecycle on real OS and devices (F17, row 0.5.7) | Installed, not dev-server, runs | Lifecycle receipts per host | After 0.4.9 |
| 0.5.8 | RITK: 44 type-suffixed clones and 50 scattered containers | Judge per clone; flat storage per ARCH-008 | RITK ratchets lowered | Parallel |
| 0.5.9 | RITK geometry, DICOM I/O, registration as separate artifacts (F18, row 0.5.8) | Asymmetric landmark fixtures | Each artifact qualified on its own | After 0.5.8 |
| 0.5.10 | AsterSlice Enhanced per-frame windows, if the `ritk-io` change is still open | Confirm status with the RITK plan first | Per-frame windows open in the viewer | After 0.5.7 |
| 0.5.11 | Collect accepted handoff receipts (row 0.5.9) | none | F15 to F20 receipts in the register | Last sprint row |

### v0.6.x · Assembled product paths

Most of these run in parallel, since each product owns its own workflow. They share one rule: a receipt counts only at the candidate pins, with rejection and recovery cases, not only the happy path.

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.6.0 | AsterSlice multi-series open, orientation, measurement, de-identification, export and reopen (row 0.6.0) | De-identification on test data only | `asterslice-viewer-lifecycle` receipt | After 0.5.7, 0.5.9 |
| 0.6.1 | Helios geometry to reconstruction, dose and archive (row 0.6.1) | Independent numerical reference | Helios's three features pass | Parallel |
| 0.6.2 | Kwavers acoustic and spectral oracles, Python units, optical deposition (row 0.6.2) | none | Kwavers features 1 and 2 pass | Parallel |
| 0.6.3 | Kwavers Driver planning and Electra board export readback (row 0.6.3) | none | Driver feature passes | Parallel |
| 0.6.4 | CFDrs recovery, typed networks, coupled restart, archive and mesh (row 0.6.4) | none | CFDrs features pass | Parallel |
| 0.6.5 | Ares conservation and transfer work across coupled windows (row 0.6.5) | none | Ares features pass | Parallel |
| 0.6.6 | Native CUDA, Metal, ROCm, WGPU lanes for selected products (row 0.6.6) | Device identity in each receipt | Every required lane has hashed evidence | Parallel |
| 0.6.7 | AMD ROCm Laplacian on an identified device (row 0.6.7) | Needs AMD hardware | `rocm-laplacian` receipt | Parallel |
| 0.6.8 | Atlas optical and photomedicine workflows (row 0.6.8) | none | `multiphysics-verification` passes | Parallel |
| 0.6.9 | Per-product rejection, checkpoint recovery and oracle review (row 0.6.9) | Independent reviewer | All 75 critical features have receipts | Last sprint row |

### v0.7.x · Distribution

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.7.0 | Crate, feature and target ordering at candidate pins (row 0.7.0) | none | Publish-order planner: 0 cycles, 0 missing | First |
| 0.7.1 | Registry dry run of the exact cohort (row 0.7.1) | Versions unused on crates.io | Dry run clean | After 0.7.0 |
| 0.7.2 | Rebuild source-only artifacts from clean directories (row 0.7.2) | none | Byte-identical rebuilds | Parallel |
| 0.7.3 | Decide the Python floor; build and install wheels and desktop installers (row 0.7.3) | Install on each supported platform | Wheels install at the chosen floor | Ryan: D8 |
| 0.7.4 | Cross-version file, checkpoint and data exchange on real fixtures (row 0.7.4) | none | Old fixtures read back | Parallel |
| 0.7.5 | Binding semantics and language floors (row 0.7.5) | none | Python matches Rust product paths | After 0.7.3 |
| 0.7.6 | Checksums, consumer locks, rollback to the prior graph (row 0.7.6) | Rollback actually exercised | Restore receipt | Parallel |
| 0.7.7 | Migration and packaging decisions for held packages (row 0.7.7) | none | No package left undecided | After 0.7.1 |
| 0.7.8 | Adopt the changelog generator (ATLAS-CHANGELOG-GENERATOR) | Generated output matches the hand-cut tags | Generator writes the next tag's section | Ryan: D8 |
| 0.7.9 | Recheck drift between defaults, pins and published artifacts (row 0.7.8) | none | Drift table current | Parallel |
| 0.7.10 | Approve the distribution rehearsal (row 0.7.9) | Ryan approves | Clean external install of every declared artifact | Last sprint row |

### v0.8.x · Hardware, performance and recovery

The debt patches (0.8.4 to 0.8.6) can start in any earlier minor in leaf members; this minor is where they must reach zero or a reasoned waiver.

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.8.0 | Remaining device and backend acceptance with native evidence (row 0.8.4) | Device identity per run | No required lane unexecuted | First |
| 0.8.1 | Pin baselines, fixtures and latency, memory, error budgets per product (row 0.8.5) | Criterion gate's four paired reports | Budgets committed | Parallel |
| 0.8.2 | Release-mode multi-repo matrix and regression triage (row 0.8.6) | none | Regressions assigned to owners | After 0.8.1 |
| 0.8.3 | Portability, fuzz, Miri, Loom and domain gates (row 0.8.7) | none | Applicable gates green | Parallel |
| 0.8.4 | Production unwraps to zero (339 total; Kwavers 177, Moirai 112) | Each replaced with a typed error | `unwrap_production` at 0 | Parallel |
| 0.8.5 | Crate-level allows (37) and allow sites (446; Kwavers 297) | Each kept allow has a reason | Crate-level allows at 0 | Parallel |
| 0.8.6 | SeqCst audit, 44 sites (ATLAS-MOIRAI-SEQCST-002) | Weakest correct ordering, Loom where needed | Each site justified or weakened | Parallel |
| 0.8.7 | Storage and format exchange, old checkpoints, failure diagnostics (row 0.8.3) | none | Old checkpoints load | Parallel |
| 0.8.8 | Failure and evidence-budget bounds in shared gate tooling (F24, row 0.8.8) | none | Gates fail closed on partial input | Parallel |
| 0.8.9 | Parity review against the scoped denominator (row 0.8.9) | Independent reviewer | Definition and release gates pass | Last sprint row; decision 2 |

If full four-framework parity stayed in the 1.0 gate, rows 0.8.0 to 0.8.2 of sprints.md (WP-014 to WP-029) come back as roughly three more patches each, and this minor becomes the critical path.

### v0.9.x · Candidate freeze

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.9.0 | Freeze supported products and critical features per member (row 0.9.0) | Owners sign off | Inventory frozen | First |
| 0.9.1 | Exhaustive feature and target matrix on proposed gitlinks (row 0.9.1) | none | Matrix green | After 0.9.0 |
| 0.9.2 | Differential oracles and performance budgets on the same graph (row 0.9.2) | none | Within budgets | Parallel with 0.9.1 |
| 0.9.3 | Public API, format and migration comparison (row 0.9.3) | SemVer gate per package | No unplanned breaks | After 0.9.1 |
| 0.9.4 | Every archive, tag, wheel, installer and clean consumer resolved (row 0.9.4) | none | All resolve | After 0.9.3 |
| 0.9.5 | Docs, compatibility notes, provenance review (row 0.9.5) | none | Reviewed | Parallel |
| 0.9.6 | Release-order rehearsal with mixed versions and rollback (row 0.9.6) | none | Rollback receipt | After 0.9.4 |
| 0.9.7 | Branch, board, definition and release gates on the proposed graph (row 0.9.7) | none | All gates green | After 0.9.6 |
| 0.9.8 | Tag reusable workflows `v1`; regenerate the stack manifest (row 0.9.8) | Members switch from `@v1-beta` | Every member calls `@v1` | After 0.9.7 |
| 0.9.9 | Beta readiness (row 0.9.9) | Ryan approves | Readiness recorded | Last |

Then v1.0.0-beta.1, v1.0.0-rc.1 and v1.0.0 as sprints.md already defines. After 1.0.0, v1.0.1 and later carry compatible fixes; new capability is a v1.y minor; a breaking change is a new major on that package line.

## Decisions

#969 recorded on 2026-12-13 that Ryan adopted the suggested answer for decisions 1 to 5, 9 and 10. Decision 3 is withdrawn: Ryan said on 2026-12-25 that there is no member freeze. Decisions 6 to 8 stay open until the patch named. Decision 1 still needs Ryan's sign-off on the ADR 0072 text at 0.1.8.

| # | Decision | Options | Adopted or suggested | Needed by |
| --- | --- | --- | --- | --- |
| 1 | Accept ADR 0072 as the definition of v1 | Accept; revise; replace | Accept, with decision 2's parity scope written in | 0.1.8 |
| 2 | Full four-framework parity as a 1.0 gate | Gate 1.0 on full parity; gate on critical features only and move full parity to 1.x | Critical features for 1.0; full parity as a 1.x track | 0.1.8 (and 0.8.9) |
| 3 | Freeze the member set | Freeze now at 30; allow new members until v0.9.0; allow anytime | Withdrawn: there is no freeze. Members enter through the promotion gate, as before | n/a |
| 4 | Pin-drift gate scope | Whole stack on every PR (today); changed members on PRs plus a scheduled whole-stack check and weekly pin train | Changed members on PRs plus the weekly train, which keeps every pin current | 0.1.17 |
| 5 | Versioned workflow contract | Tags such as `@v1` on reusable workflows; keep raw SHAs | Tags, starting as `v1-beta` in v0.2 | 0.2.0 |
| 6 | ADR 0073 (Eunomia, Leto, Coeus vertical consolidation) | Accept; reject | Decide before Coeus freezes | 0.4.0 |
| 7 | Harmonia distribution (F15) | Publish `harmonia-coupling`; change how Ares and CFDrs expose it | Decide after the real coupled window runs | 0.5.1 |
| 8 | Python floor and changelog generator | Per ATLAS-PYTHON-39-FLOOR and ATLAS-CHANGELOG-GENERATOR | Decide with the distribution work | 0.7.3 and 0.7.8 |

**9. Where morphology, distance maps and level sets live.** The options are Coeus ops on tensors, or Gaia, which owns grids and spacing. Adopted: the kernels go in Coeus, taking Gaia's grid spacing as input, so there is one implementation and RITK, Kwavers and CFDrs all call it. This is needed by 0.3.14.

**10. Ownership map for shared primitives.** Each shared primitive needs one owning member, so the ratchet knows which copies are duplicates. Grids to Gaia, SIMD and CPU detection to Hermes, linear algebra, geometry and sampling to Leto, and FFT to Apollo are clear from what each member already is. The open calls are activations (Hephaestus or Leto), special functions and quadrature (Leto or Eunomia), and time-step controllers (Horae, which CFDrs and Kwavers also define). Adopted: Hephaestus, Leto and Horae; decision 11 later moved the activation op types to Leto. This is needed by 0.1.15.

**11. Activations.** Decision 10 gave activations to Hephaestus, but Hephaestus depends on Leto, so Leto's CPU activations can't delegate to it. Adopted on 2026-12-20: the activation op types and scalar math are defined once in Leto, and Hephaestus provides device kernels for those types. This replaces decision 10's answer for activations and changes 0.2.15.

**12. The order of Kleio's admission (open).** Kleio is being integrated, as Ryan said on 2026-12-25, and is the 31st member (#991). [ADR 0078](../../adr/0078-kleio-relational-storage-admission.md) admits its transactional profile before Kleio #64 and #65 are closed, although Kleio #94 asks for them first. Ryan has not commented on that order yet.

**13. Nonlinear optimization ownership (proposed).** [ADR 0079](../../adr/0079-optimization-ownership-daedalus.md) registers the founding Daedalus L-BFGS slice. Explicit publication approval, consumer rebinds, numerical and allocation qualification, and removal of Leto and Coeus copies remain gates.

With decision 2 adopted, v0.8 shrinks to hardware, performance and recovery, and the critical path becomes the viewer chain and the Harmonia edge rather than parity.
