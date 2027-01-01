# Hephaestus #709/#713 — prospective read-only native receipt pilot

Atlas #1012/#1026 supplied exact revision/attempt/step/artifact verification.
Its synthetic hosted upload and completed-run replay qualified orchestration,
not Hephaestus physics/device results or a production publisher. This proposal
on Atlas 7dbbe551 changes no workflow, action, publisher permission, policy,
member source, registry state or trusted receipt inventory. Shared review
policy #1028 and owner #1004 are separate. No current Hephaestus release can
be admitted by the evidence below.

## Actual landed records and missing proof

Hephaestus repository 1265425270, default master, exact landed
f4f49c847de08d46895ac9887a332dce8be64c0c, tree
c380fe8a03e770842faa578a379aea8b1c80fa7f:

| Workflow | Run, attempt, successful job | Actual evidence |
|---|---|---|
| WGPU 320576675 | 53075590987, 1, 164353085127 | default outer nextest 203/203 in 81.824 s, 5 skipped; inner 241/241 contracts in 33.80 s (33.891 s wrapper); isolated QR 1/1 in 13.851 s |
| Metal 320020491 | 53075590906, 1, 164353084767 | no-default outer WGPU 192/192 in 138.479 s, 4 skipped; inner 192/192 in 25.59 s (25.902 s wrapper); default outer WGPU+Metal 310/310 in 148.401 s, 5 skipped; inner 241/241 in 36.99 s (37.136 s wrapper); isolated QR 1/1 in 11.428 s |
| Release 318585776 | 53075592043, 1, three nominal plan jobs | each plan succeeded; all publication and SemVer jobs skipped, no upload |

The official per-run artifact inventories of both native runs contain zero
artifacts. The original exact job logs (SHA-256
09d229c4fbf31761bb7c791ff7b04e872706c2be0ec3906bd476f6e5384bad9b
and 090b6a5d2388dfe8b6e6ac24d4a27f373d15443db7976104d26457578f99dd52)
have neither the Atlas authenticated artifact marker nor separate native
mode receipts. The WGPU progress harness includes synthetic timeout/failure
controls before the actual test command; those controls are not real native
results. Outer nextest totals are not inner contract-case counts or timings.
The Metal default command covers both crates, unlike the WGPU-only outer
suite. The current exact registration source
crates/hephaestus-wgpu/tests/contract_case_registry.rs (Git blob
a96e123224d436358fda281b54699bdd6b815035) contains 192 unconditional, 44
decomposition, 2 sparse, and 3 either-feature cases (241 total, distinct).
Independent replay of the two actual job logs matched every ordered inner
begin/end case name against that exact registry (241 Vulkan/default, 192
Metal/no-default, 241 Metal/default), with every case completed and
failed=false. All three inner aggregates met the mandatory 60-second rule;
these are valid landed native observations, not authenticated release
artifacts. Do not infer missing coverage or a timeout from the outer totals.
The #721 diagnostic branch remains separate; historic #713 and #721
qualification fixtures are not landed release receipts.

Exact same-revision provenance is essential. Compare old f88f726a to current
f4f49c84: root Cargo.toml blob stays 3faf60ed, release workflow stays e6ed479f,
but Cargo.lock changes 2dc4ef8e -> cc48c99c, nextest config fd19e1d1 -> ff58ba3c,
WGPU workflow 25761bdd -> fbb74c1b, Metal workflow 4af0c829 -> 8e7d1f71.
These are not identical covered inputs. Even a genuinely byte-identical
subset of files on a different revision is not native qualification for that
revision: compiler/features/target, lock/config, transitive source, generated
inputs, exact workflow and registration must all be bound. Atlas historical
archive receipt reuse is narrower and independently requires trusted prior
publication, ancestor proof, fresh Cargo-normalized archive and exact
unchanged payload, original source and registry checksum; it does not
transfer GPU evidence. Both production policy registries and the evidence
adapter registry are empty. Do not populate them from current green statuses.

## Current explicit release scope

The inspected exact workspace manifests have seven public Rust packages
and three intentionally non-publishable workspace members. Proposed routing
for this specific revision, not a hardcoded permanent version selector:

| Logical route | Manifest package and version | Direct local normal dependencies |
|---|---|---|
| Core | hephaestus-core 0.53.5 | none |
| IR | hephaestus-ir 0.1.10 | Core |
| Host/CUDA/ROCm | hephaestus-host 0.50.8; hephaestus-cuda 0.51.8; hephaestus-rocm 0.51.8 | Core |
| WGPU | hephaestus-wgpu 0.51.16 | Core, IR |
| Metal | hephaestus-metal 0.51.16 | Core, WGPU |

The private members are hephaestus-compute, hephaestus-conformance and
hephaestus-python. Future coherent dependency migration changes versions; the
real metadata must be regenerated. The caller still omits cohort-json on
all three automatic pending-publisher calls. In the older exact observed
release this caused the nominal Core job to upload all pending versions.
Neither its name nor a later caller-side GPU guard constrains that route.
Current calls are pinned to Atlas e8830407d and the explicit release path to
4c31dd753; a successful root synthetic fixture does not update those pins.

First future member change: independently review a literal disjoint route
partition, reuse Atlas crates_pending.parse_cohort/cohort_packages and
identity.py, bind exact publishable workspace membership and package versions
using actual Cargo metadata and lock at current source, then validate the
union covers all public members exactly once. Missing/omitted/foreign/private
or overlapping selectors fail before registry work. An explicitly empty
selector is disarmed, not whole-workspace fallback. Use dependency order
from the actual graph (including dev/target dependencies required by Cargo
packaging) rather than these illustrative direct edges. Keep Core/IR/other
eligible siblings independent of GPU failures. Both WGPU and Metal still
require the agreed WGPU and native Metal contract lanes if either is pending;
the Metal release additionally requires its actual specific features/tests.
No general all-workspace or sibling-wide GPU hold.

## Prospective non-production producer

Do not modify existing #713/#721 owner work. After the current provider
qualification and independent source review, add a separately reviewed,
read-only, manual exact-master qualification pilot (no publish, OIDC,
release environment, token request, or release tag). It should use the
existing #713 contract inventory and #721 adapter parser rather than a
duplicate parser, with the pending release source checked out exactly.
Keep the real current native workflows' ordinary jobs and correct route/
peer requirements intact; the pilot must be explicit before it becomes a
required release qualification workflow.

1. A reviewed per-mode contract defines source/workflow/ref, rustc/cargo
   toolchain/target, exact Cargo command/feature set, nextest configuration,
   required case inventory (ordered names and expected explicit skips),
   mandatory adapter/driver proof, timing deadline and independent numerical
   checks. The reviewed exact 241-case default and 192-case no-default inner
   aggregates, each with the 60-second rule, remain mandatory until an
   independently reviewed successor establishes equivalent coverage.
   Current outer nextest 203/310 totals, outer skip counts, synthetic
   progress controls or isolated QR runs cannot establish those inner
   guarantees; they are distinct required evidence surfaces. If the exact inventory is
   unavailable at this revision, the pilot fails, not silently lowers the
   count or changes timeout. Native Metal no-default and default modes must
   remain separately identifiable; do not conflate their output.
2. Authenticate exact own repository ID, current master ref, commit, workflow
   identity, run current attempt and exact job ID. Validate strict clean
   committed checkout, actual toolchain fingerprint and locked dependency
   graph; separate trusted dependency caches from external fresh build/target
   outputs. Record regular tracked original Cargo.toml/lock, relevant
   manifests, nextest configuration, all test registration and workflow,
   provider/parser pins and any build-affecting input identities. Compute
   separate exact raw trace bytes/digests in a private bounded output with
   supervised process deadline; no capture of credentials or entire unrelated
   logs. Exit status, actual adapter acquisition, exact per-mode case success
   and expected explicit skips, all timings and independent numerical
   controls must be valid before a native result is marked eligible.
3. Use the merged Atlas evidence.json manifest and strict flat ZIP format.
   Include exact per-mode trace names/hashes and a separate domain manifest
   identifying those reviewed source/config/toolchain/command/case contracts.
   Domain manifest is input, not authority. The future verifier independently
   reconstructs its expected source/blob, inventory and command identity
   from the reviewed immutable policy and checks raw traces using the
   pinned Hephaestus domain parser. The actual measured adapter and counts
   come from each trace, not its self-reported header. Required numerical,
   time and feature-mode controls must be included, not replaced by totals.
4. Upload an artifact per successful job with the reviewed action pin and
   exact atlas-qualification-workflow-run-attempt-job name. A successful
   dedicated following step prints the actual artifact ID and SHA-256
   outputs of that upload; authenticate its exact job log and REST metadata,
   verify bounded downloaded ZIP and per-file identity through the merged
   Atlas adapter. A read-only verifier uses exact full completed run/attempt
   job identity, no stale or newer failing run substitution. The successful
   synthetic fixture proved the actual log/ZIP transport, not these native
   mode traces. Any future transport remains read-only with fixed official
   origin and reviewed redirect/size behavior.
5. Re-check current default head and latest applicable run/attempt again
   after all lane evidence and artifact checks, with final official
   metadata reseal. A new applicable pending/failed run, expiry, missing
   marker or changed ref holds. Only an independently reviewed provider-owned
   immutable policy/adapter entry and successful actual prospective hosted
   proof can later enable production verification.

## Future shared publication cutoff, separate from pilot

Do not add a member-only early condition. The existing pending workflow
selects and verifies a plan, gates SemVer, requests OIDC, then command_publish
re-filters names using still_pending. The actual eligible set is therefore
not established at authentication. Existing explicit release workflow does
identity and a complete publish/no-publish decision before requesting OIDC;
dispatch is validate-only. Both actual publish routes must use the shared
cutoff at the real boundary and preserve the existing restricted
environment, branch/tag and SemVer checks.

A separate unprivileged read-only job (contents:read/actions:read, no
id-token, no registry credentials or release environment) should recompute
the actual exact scope/pending set with existing planner and identity
helpers, current source and package metadata. All candidate builds, tests,
dry-runs, Cargo package generation, code generation, dependency resolution,
and exact archive qualification occur only in unprivileged jobs. Bind a provider-owned
ephemeral plan seal to repository numeric identity, caller/reusable workflow
pin set and release invocation ID/attempt, default ref/peeled tag, explicit
route/cohort identity, all planned package/version pairs, actual eligible
subset, qualifying plan/SemVer job evidence and independently verified
exact Cargo package archive checksum/toolchain. The seal is not an unsigned
candidate assertion: rederive/check it from official exact job/log and
artifact evidence, and compare it at use. Registry errors, yanked/foreign
ownership, selector changes, unverified archive or newly eligible unplanned
packages are HOLD. Already-published identity requires exact registered
checksum/source receipt verification, not simply a version string. A
qualified predecessor archive must use the landed shared receipt provider;
never invent old receipts or reconstruct absent source.

Require both existing plan/SemVer and this read-only proof before the job
with id-token permission can start for a relevant pending package. The
privileged job must use only pinned independently reviewed provider code.
Job-level id-token permission is available to any executing step: no
candidate execution is allowed at any point in that credential-capable
job, before or after verification, token issuance or upload. This includes
candidate scripts, hooks, build.rs, procedural macros, dependency code,
compilation, testing, Cargo verification/dry-run and repackaging. Treat
candidate source, package archive and metadata only as inert, bounded data.
Do not assume that ordinary Cargo packaging or publish --no-verify is an
acceptable privileged uploader. Re-derive current actual eligible subset
using authenticated unprivileged plan and fresh read-only registry/source/
receipt evidence immediately before token request; if empty,
do not request a token. If a previously pending package disappeared because
a concurrent upload succeeded, validate exact registry identity before
excluding it. Never expand the previously qualified plan. Ref drift,
missing/expired evidence, or changed policy blocks. Keep partial-publish
recovery and tagging only independently verified published versions;
do not require GPU evidence solely for an already-published verified
package or an unrelated eligible scope.

Again immediately inside the shared uploader before transmitting any
package, require identical exact source/ref, complete plan/cohort/eligible
identities, unchanged native cutoff snapshots and independently authenticated
unprivileged archive checksum/receipt. Only the authoritative exact bytes of
the qualified archive may be transmitted using an independently reviewed
provider mechanism that does not run or rebuild candidate code. Post-upload
verify actual registry archive checksum/source/lock matches that exact
pre-upload archive. If the current provider cannot guarantee privileged
upload of those exact bytes without candidate execution or repackaging,
HOLD the route. Do not add a permissive fallback to cargo publish,
--no-verify, or any alternate publisher. For multiple uploads, recheck
at each real upload boundary; a new run/ref after the last authenticated
read cannot be made transactional by this protocol. Never persist a
token or publish a stale package. No widened registry permissions.

Explicit release tags: use shared crate-release-identity to determine actual
package/version, peel exact tag to current default source, apply identical
package-specific cutoff before OIDC and before transmitting the qualified
archive bytes. Actual GitHub release
event head_branch/tag semantics require read-only hosted tests; until proved,
hold that route, never broaden the supported branch by assumption.

Required hosted qualification before any production activation: real
read-only native producer/verification with existing 60-second/device/
case contracts; exact opaque artifact/step/attempt and source binding;
scope split and no empty/unrelated OIDC request; duplicate/foreign/unplanned
package, wrong version/archive/source/tag, missing/pending/failed/skipped
lane, expired artifact, drift at each cutoff, partial upload/idempotency,
manual validation-only and explicit release-event shape, and absence of
all candidate execution in the credential-capable job. Prove the existing
guard does not issue a token or invoke upload for failed evidence without
performing any actual publication in the pilot. Only then independently
review the production integration, exact shared pins and scoped policies.
