<a id="atlas-pub-explicit-cohort-001"></a>
## ATLAS-PUB-EXPLICIT-COHORT-001 — Preserve approved release scope [patch] — todo
- outcome: keep explicit subsets and empty maps intact. Omitted maps remain legacy. Review scope changes separately under ADR 0068.
- next: install the read-only identity action in the five #1002 pilots. Require a hosted result on nested-manifest and unrelated PRs before enforcing the check.
- oracle: stale declarations fail, excluded packages stay excluded, no publishing permissions are added and privileged triggers remain unchanged.

### Historical inventory before #1002
- state (basis 1412e1f9502c, 28 members fetched): 26 members call `crates-publish-pending.yml@`; 11 pass `cohort-json` (apollo, asclepius, athena, coeus, consus, helios, kwavers, leto, moirai, ritk, tyche) and 15 omit it and keep the unbounded legacy selection (CFDrs, aequitas, ares, eunomia, gaia, hephaestus, hermes, horae, iris, melinoe, metis, mnemosyne, prometheus, proteus, themis). ritk#836, which selected 29 owned pending versions, closed unmerged; its finite-inverse correctness defect is carried by ATLAS-RITK-SPATIAL-FINITE-INVERSE.
