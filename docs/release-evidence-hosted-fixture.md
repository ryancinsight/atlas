# Synthetic hosted upload and artifact transport qualification

This independent fixture follows reviewed adapter R3 tree
f57d3313031a1e5fb749cd622b5461236cd51429. It does not authorize a
publisher or admit a historical/production receipt. Trust inventories remain
empty. No existing shared workflow or protected publisher route is modified.

The dedicated workflow runs only on scoped pull requests from the same
Atlas repository, or manual dispatch. Both jobs use contents:read and
actions:read only; no id-token, registry token, environment, secrets, release
or install/build commands. Checkout's exact PR head/manual SHA and branch
are validated against the official run, and the local checkout HEAD must
match. If GitHub uses distinct merge/SHA or head metadata, qualification must
fail and the event fixture needs explicit review; do not generalize the
production validator to accept an ambiguous SHA.

The first job reads exact official current run, workflow metadata, current
attempt and paginated job inventory, selects its exact running job ID, writes
two tiny files, uploads with the reviewed pinned actions/upload-artifact,
then prints the action's output ID and digest through the dedicated marker
step. The second job uses official run/attempt/jobs and exact completed
producer log. It requires the ordered reviewed successful producer step names,
strict positive increasing actual step slots, exact adjacent upload/marker
steps, and raw log structure. It reads official artifact metadata, downloads
through the fixed repository's exact numeric artifact ZIP endpoint using
fixed github.com host and bounded gh subprocess output/deadline, then uses the shared exact artifact
byte verifier, strict ZIP parser and strict raw manifest verifier (no duplicate
parser). Finally it rechecks exact run, workflow, attempt and complete two-job
identity/status; a running verifier may progress but cannot change its stable
identity/status/conclusion. Completed replay also requires unchanged full
verifier metadata. The final artifact metadata is resealed.
The domain check accepts only the known synthetic text.

The same-run verifier necessarily observes an in-progress enclosing workflow
but only a completed successful *producer*. It cannot treat that run's state
as a successful qualification. An optional later manual dispatch supplies
a completed prior manual run ID at the same exact source/ref; it must be the
latest attempt of that exact fixture run, with both producer and verifier
completed successfully. This is still synthetic fixture evidence, never a
production policy or release input. No caller uses a fixture receipt for
publication or treats a historical release as admitted. Actual active
release/tag/default-head cutoffs remain separately unqualified.

Known unproved service conventions include raw step group spelling, official
step API second versus nanosecond precision, exact GitHub PR run head identity,
upload artifact digest/ID output formats and ZIP archive dialect, and read-only
artifact endpoint download behavior. Hosted qualification must prove these
using real GitHub output. If they fail, inspect actual evidence and make a
narrow reviewed correction; do not infer acceptance from source tests or
weaken exact evidence rules. The fixture has not been posted or run.

The source deadline budget includes bounded Git and gh subprocess calls plus
process-tree cleanup. The optional completed replay doubles inspection,
log, metadata and artifact reads. It asserts no hosted performance number.
