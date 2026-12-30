# Release identity checks (Atlas #1002, ADR 0068)

From a clean checkout of the reviewed Atlas commit run
`python3 scripts/release-identity-patch.py`. Apply that new-file diff in
Electra, Consus, RITK, Hyperion and Hephaestus only after reviewing the pin.
Check that the release caller, its permissions and triggers remain unchanged.
Require the identity job after seeing it report on a hosted PR. Protect the
check and workflow sources through repository rules. A workflow alone cannot
make itself mandatory. Validate both a nested manifest change and a docs PR.

Enable automatic only for reviewed default-branch publishers with a literal
branch or a schedule. This is a structural presence check. It cannot prove
a job condition or path filter will run. Leave automatic off for manual and
maintenance-only routes. The template assumes explicit callers. For legacy callers, omit the
require-explicit input after confirming historical omission. Never delete
a release map to fix a mismatch. An explicit empty object stays unarmed.
This check reads every pending job in rust-release.yml. Dynamic cohorts
require separate review. It does not validate manual or release-event routes.

From the member root, run
`python3 -I /path/to/atlas/.github/actions/crates-pending/identity.py --diff --require-explicit`
with PyYAML and the pinned Cargo installed. Review the resulting diff with
the bump. It proposes current versions only for previously named packages.
If the bump was accidental, correct the manifest instead. Check shared YAML
anchors and downstream consumers. Re-run without --diff to verify.

Matching identities give no assurance of ownership, archive correctness,
compatibility, registry availability or publication. Retain all release checks.
Do not add the publisher to satisfy a CI audit. First publication and
Trusted Publisher setup remain separate from ongoing version updates.
