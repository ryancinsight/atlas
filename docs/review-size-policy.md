# Atlas review size policy

These are different measures, not a single budget:

| Measure | Policy | Enforcement |
| --- | --- | --- |
| Source file | Fewer than 400 physical lines | Changed-path final-tree ratchet |
| Commit | Fewer than 2,000 changed lines | Blocking existing cadence gate |
| Pull request | Aim below 10,000 changed lines | Advisory; prefer coherent multi-commit PRs |

Physical source lines are newline-delimited, including a final unterminated
line. The ratchet checks changed regular tracked source files with the
language extensions listed in `scripts/atlas-review-budget.py`, including native
shaders and Python stubs, known build-system file names and extensions, known
hook paths, and any remaining regular blob recognized by a bounded two-byte
shebang check, even with an unusual suffix or without execute permission. Ordinary text
documents and compiled binary executables are not source code. It does not
require splitting unrelated existing oversized files just to submit a repair.
Existing oversized paths cannot grow; a new path must satisfy the limit.
A series of small commits cannot leave a newly oversized source file. Changes
are compared with the merge base of the fetched default branch, or the remote
push base if there is no default. The existing strict current-base requirement
means final merge qualification uses the current base.

The review count retains its established added-plus-deleted Git semantics,
trusted-base generated-source exclusions, lockfile/snapshot exclusions, moved
line treatment, and the independently governed artifact budgets. The existing
reviewed mechanical-transform and board-only exceptions apply to the changed
line count, not the final source-file ratchet. A candidate's own generated
marker cannot hide a source file. The local rescue convention does not bypass
pull request checks.

The pull request target is guidance: exceeding it calls for a reasoned review
of scope, not an automatic rejection of otherwise coherent work. A counting
error or file/commit failure is still blocking. This sizing policy does not
relax required review, current-base freshness, regression, performance,
security, artifact, dependency, SemVer, or publication gates. The existing
conformance detector and historical debt baseline remain unchanged; the new
changed-path check addresses the tighter source-file policy without resetting
that baseline.

## Adoption

The canonical root and member hooks invoke the checker using the existing
command interface. Older copied member hooks that lack this step must be
updated separately, without installing hooks or changing their permissions
implicitly. The Atlas root hosted conformance workflow currently checks
boards and images but does not invoke this review checker; add a separately
reviewed exact-base hosted review step before claiming root CI enforcement.
The shared artifact-budget workflow invokes the pinned checker for
both individual commits and the complete pull request. Its pinned revision
must be advanced after the policy is independently reviewed and qualified;
existing callers retain their prior behavior until then. Preserve the
existing `judge-required` reviewer requirement for a change to the checker,
and requalify the exact caller revision. Do not change consumers or release
authorization merely to silence a size warning.
