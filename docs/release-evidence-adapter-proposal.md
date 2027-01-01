# Exact native evidence adapter — source proposal, not activation

Isolated atop cutoff R3 tree 6389fd926813b4fdd7238599636482d8a938c82c.
Both existing trusted inventories and the new adapter inventory remain empty.
No workflow, token, deployment or release code is changed.

## Contract

The future pinned provider owns the evidence adapter selection. The generic
adapter does not reproduce the Hephaestus case parser: it supplies exact raw
bytes and immutable identities to that separately reviewed domain verifier.
WGPU supplies its default trace; Metal supplies no-default and default traces.
The latter verifier must validate exact source, lock, config, test registrations,
workflow and adapter/feature/case evidence rather than return a claimed digest.

1. Start from exact current successful run/attempt and complete job list
   already selected by cutoff R3. Repeat job/run binding. Use official exact
   job log endpoint, not run logs or a candidate URL.
2. Future pinned workflow: after reviewed actions/upload-artifact, a dedicated
   marker step prints exactly the upload action's artifact-id and artifact-digest
   outputs. Check adjacency and exact step success in the API, monotonic log timestamps and exact nanosecond bounds throughout
   the marker step interval, unique command group, and one exact line:
   Atlas qualification artifact ID <positive decimal> SHA-256 <lowercase hex>.
   Duplicate, outside-step, missing or failed markers stop. All nonempty raw log
   records must have valid UTC timestamps; no unframed continuation has been
   qualified. Malformed reserved markers cannot be silently ignored. This is a designed
   marker contract, not a claim existing action logs use it. Actual timestamps,
   fields, digest, action pin and group output need hosted qualification.
3. Resolve only official expected numeric artifact endpoint for current repo.
   Seal metadata before download. The injected downloader accepts only the
   constructed official ZIP endpoint, no candidate URL. A future official
   read-only transport must enforce response cap (32 MiB), timeout, secure
   redirect policy and authenticated origin before completion. No default
   downloader exists; test path uses no credentials.
4. Verify raw archive digest against the independent marker. ZIP inputs have
   flat exact lowercase ASCII names, bounded file count and expanded bytes,
   no symlink, directory, extras, comments, split/ZIP64, hidden records/data,
   mismatched local headers/size/CRC, duplicate aliases or malformed descriptor.
   Validate the actual central record count and byte boundaries before
   constructing the ZIP catalogue, not merely its claimed EOCD count. Read
   in memory, never extract. DEFLATE output capped; trailing content rejected.
5. Strict evidence.json binds repo/full name and numerical identity, branch,
   source, workflow/run/attempt/job, exact per-file hash map. Canonical JSON
   distinguishes integer/float/bool aliases. Header has no independent authority:
   authenticated marker, API and domain verification are mandatory. R3 seals
   official metadata again after all callbacks and at actual cutoffs.
6. Callable API/domain/transport are synthetic-only seams. A future immutable
   provider registry selects the reviewed policy and exact adapter.

## Actual current shared workflow insertion points

In inspected receipt-provider base tree665b1a06, crates-publish-pending.yml
publish needs plan and semver and holds existing repository concurrency and
environment. Token request follows toolchain verification, before "Publish
what is still pending". This action currently re-filters *after* the token.
Future shared revision must compute actual eligible pending set before token,
then recheck that set and exact source/native cutoff inside upload action
immediately before Cargo, not a caller-only gate. Preserve registry refilter
and idempotent completion/tagging after partial uploads; never gate truly empty
or unrelated scopes, never widen credential permissions.

crates-publish.yml publish only runs for release, after validation. Following
the existing exact crate-release-identity action and complete publication
decision, before "Request a short-lived crates.io token", verify selected
package-specific native cutoff; again directly before cargo publish --locked.
Validation-only workflow_dispatch cannot get token. Actual release-event
head_branch semantics remain unproved; fail closed until hosted event fixtures
establish them. Exact source/tag, workflow pins, current attempt and required
gate conditions remain mandatory. No shared route or owner scope changes here.

Saved public metadata: Hephaestus repo1265425270/master f88f726a, WGPU
workflow320576675 run53057058334 job164292777389 (14 steps), Metal workflow320020491
run53057058275 job164292777090 (13 steps), release53057059304. Those historic
metadata and official release logs lack new marker/artifacts; they cannot pass
this adapter. Future hosted tests must exercise ordinary push, rerun, newer red,
official upload/download bytes and release-tag event, prove no token/upload on
missing/changed evidence, and verify actual ZIP dialect. No native test or real
publication receipt claimed.

## First actual synthetic fixture observation

The first hosted PR fixture (run 53075807548 attempt 1; producer
164353794247 successful; verifier 164354655575 failed) proved that the
official raw job log starts with one UTF-8 BOM. It also reports REST step
timestamps at whole-second resolution while the group and marker occur
within that second at nanosecond precision. Accept a BOM only at byte zero,
and treat a whole-second completed_at as the upper inclusive second bucket
(next second excluded); any explicit fractional boundary remains exact.
The actual marker ID 18375527472 and ZIP SHA-256
873ea4041c9dab19e4fd448f39ef8b99cfc1e358145789802ef1e33f16202972
match the unexpired official artifact metadata and downloaded 568-byte ZIP.
The original strict ZIP parser accepted its two signed-descriptor entries.
This is partial synthetic evidence only, not a successful enclosing fixture,
native qualification, historical admission, or production release approval.
