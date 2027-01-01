# Proposed exact qualification cutoff (Atlas #1012, Hephaestus #709)

**Source proposal only.** The merged receipt provider is qualified with real
Git/Cargo fixtures and synthetic registry/qualification evidence. Its historical
trust inventory is empty, as is the proposed cutoff policy inventory. Neither
this module nor its tests authorize publishing, enable an action, add a trusted
historical source, create an admission, or alter an environment.

## Measured historical limitation, not an admission

Hephaestus repository id 1265425270, release workflow id 318585776, historical
source `f88f726adb34dee8e8bcd3805657e9d7f47a247a` on `master`, push run
53057059304 attempt 1, was inspected through official GitHub Actions metadata.
The nominal **Publish Core** route's job 164292779378 planned the release and
job 164295002139 requested a token, published IR 0.1.10, WGPU 0.51.16 and Metal
0.51.16, and tagged the publications. The later nominal backend/Metal routes
had nothing left to publish. The three reusable calls omitted an explicit
cohort. The release used exact reusable Atlas references
e8830407d7086bcb142a0cfa309041555a1faced,
4c31dd753f06dd93b4c04798cf781df253e3e532 and
616a118991c3b833d8bd0c7abc0db4f6fbf82c15 (the latter nested SemVer reference).
The plan and publication logs did **not** contain the qualification toolchain
fingerprint or package-specific verified archive marker required by
`atlas_release_admission`. A successful upload is not proof of that receipt.
The historical policy loader also currently restricts branch to main; the
future reviewed invocation policy must explicitly bind Hephaestus's master,
rather than globally permitting arbitrary branches.

For the same source, WGPU workflow 320576675 (`.github/workflows/wgpu.yml`)
run 53057058334 attempt 1/job 164292777389 and Metal workflow 320020491
(`.github/workflows/metal.yml`) run 53057058275 attempt 1/job 164292777090
were successful. Their exact run metadata had no nested reusable workflows;
their successful feature/contract steps did not emit the proposed new
authenticated native evidence artifacts. Historical native job success does
not substitute for the new artifact proof or the corrected Leto/Hephaestus
source. Current production historical policy remains empty.

## Proposed provider boundary

- A reviewed immutable Atlas policy binds numerical repository identity and
  exact owner/name, strict positive integer workflow ID/path and canonical same-owner referenced workflow pin set,
  current default branch, complete declared ordered numbered job/step inventories (including
  exact post-job slots and justified skipped-step exceptions), applicable landed event set, package,
  version, source SHA, release event/route and exact tag where applicable.
  An active publication run and its current attempt are independently checked.
  Candidate input cannot select a new gate list. The first proposal only
  supports current-default-head releases. Maintenance branches and actual
  release-event head-branch/tag semantics need separate qualification.
- `atlas_release_cutoff` queries exact workflow, source, branch and event
  pages, refuses inconsistent/truncated or ambiguous results, and uses the
  latest run number and its latest current attempt. A pending/failed new run
  cannot be replaced by an older success. Exact attempt and completed
  successful jobs/steps are read again. The default-head and explicit release
  tag (lightweight or one annotated level) are rechecked.
- A separately reviewed, pinned evidence adapter must authenticate the very
  job's successful artifact-upload step and its actual exact artifact ID and
  SHA-256 marker from the official job log, not from the artifact's own JSON.
  The generic proposed `verify_artifact_bytes` binds that ID/name/digest to
  repository, head repository, source, native run, attempt and job naming
  contract, checks expiry and byte budget, and hashes actual downloaded bytes.
  GitHub's artifact metadata contains run identity but does not by itself
  establish job/attempt; the authenticated upload-step evidence is mandatory.
  Current real workflows have no such artifact; the new source function is
  exercised only on synthetic data, and actual upload log schema, archive
  size/digest convention, safe bounded archive extraction, and cross-run
  artifact lifecycle require hosted qualification. No parser or download path
  is activated here.
- The domain adapter belongs with Hephaestus's existing reviewed proposed
  case-trace parser rather than duplicating it in Atlas. It must verify exact
  raw trace bytes, source/workspace lock/config/registration/workflow identity,
  WGPU required llvmpipe Vulkan default 241 cases, and Metal required GPU
  no-default 192 and default 241 cases, exact case identities/completion,
  required step and actual backend acquisition. Logs/fixtures from a prior
  source or the synthetic timeout controls cannot authorize a release.
- Only an immutable provider-owned adapter registry can drive production
  verification. The injectable evidence callback in this pure proposal is a
  synthetic-test boundary, not a production entry point. An arbitrary digest
  or successful job metadata does not establish an artifact receipt. The callback must return one authenticated artifact
  receipt per exact job as well as the domain-evidence digest; cross-lane job
  and artifact identities cannot be reused.
- The shared publisher must derive an exact, non-overlapping cohort from
  actual metadata using the existing Atlas planner and validate its actual
  pending set. Apply the native guard only when that eligible set includes
  WGPU/Metal, never on an unrelated or empty route. A mere caller-side guard
  before planning is insufficient. Both automatic and explicit release-tag
  upload routes must use it, after exact plan/SemVer and immediately before
  the existing token request and again just before upload. Validation-only
  dispatch cannot request a token. Separate read-only Actions access is
  needed; never widen registry credential access or log secret material.
- After verifying each native evidence payload, the proposed snapshot rereads
  all latest run/attempt/job identities and seals each authenticated artifact
  against freshly read official metadata (existence, expiry, ID, digest, size,
  run/source identity), then rereads the active publisher invocation and exact
  current ref/tag. Recheck at each actual token/upload cutoff and require the
  identical immutable policy and initial verified snapshot. This bounds the last
  authenticated observation; it does not lock GitHub or eliminate a race
  after the final read. New failures, new attempts, revisions, moved tags,
  missing/changed artifacts or expired evidence stop publication.
- Historical registry receipt admission remains independently governed by
  `atlas_release_admission`. A future shared revision must reuse this
  numeric workflow/invocation identity validator for its independently
  reviewed historical policies, preserve event-specific skipped jobs, and
  require the same exact normalized archive/source/toolchain evidence. Do
  not admit older release logs merely because a new native gate succeeds.

The current branch alters no release or token code. A later separately
authorized, independently reviewed hosted positive-and-negative integration
must prove that the actual pending package cannot reach the token or upload
step when qualification is missing or changes. Existing scope, branch and
environment restrictions, independent correctness and SemVer remain mandatory.
