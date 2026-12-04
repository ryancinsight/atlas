<a id="atlas-lock-duplicates-001"></a>
## ATLAS-LOCK-DUPLICATES-001 — Unify duplicate crate versions across member locks [tightening] [patch] — todo
outcome: every member `Cargo.lock` pins at most one version per crate name; `scripts/atlas-lock-duplicates.py` reports zero rows stack-wide.
acceptance: `python scripts/atlas-lock-duplicates.py <lock> --json` exits 0 for every member lock, and the measured baseline is reduced through requirement unification at the consumer manifests, never lock hand-edits.
baseline: The 29 root locks at Atlas [`6c1b7204`](https://github.com/ryancinsight/atlas/commit/6c1b720414659bba7913805e167f54da1ba43aa5) contain 6,667 package records. The stack report finds 209 crate names with multiple versions. The single-lock reports find 316 duplicate rows across 28 locks. The largest counts are RITK (87), Kwavers (29), Moirai (22), Helios (21), and CFDrs (20).
basis: The baseline uses the lockfile blobs at the 29 recorded gitlinks. Run `python scripts/atlas-lock-duplicates.py --stack --json` to read the registered member worktrees and see the versions, sources, and members for each crate. Use the single-lock command to verify each member's reduction.
priority: tightening; needs: none; scope: `scripts/atlas-lock-duplicates.py`, `scripts/tests/test_atlas_lock_duplicates.py`, member `Cargo.lock`s
Next step: Use the baseline to sequence the consumer requirement changes, then compare regenerated locks. Keep the scan advisory until the repository owners decide which version splits belong in a ratchet.
