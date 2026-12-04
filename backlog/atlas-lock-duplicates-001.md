<a id="atlas-lock-duplicates-001"></a>
## ATLAS-LOCK-DUPLICATES-001 — Unify duplicate crate versions across member locks [tightening] [patch] — todo
outcome: every member `Cargo.lock` pins at most one version per crate name; `scripts/atlas-lock-duplicates.py` reports zero rows stack-wide.
acceptance: `python scripts/atlas-lock-duplicates.py <lock> --json` exits 0 for every member lock, and the measured baseline is reduced through requirement unification at the consumer manifests, never lock hand-edits.
open: the leto working tree measured 2026-12-04 with 3 duplicate crates (getrandom 0.2.17+0.4.3, syn 2.0.119+3.0.9, windows-sys 0.52.0+0.61.2); the remaining member locks are unswept.
basis: leto lock measured this session via the committed tool; priority: tightening; needs: none; scope: `scripts/atlas-lock-duplicates.py`, `scripts/tests_atlas_lock_duplicates.py`, member `Cargo.lock`s
Next step: sweep all member locks with `--json`, file the per-member unification increments, and decide whether the scan joins the conformance ratchet or stays advisory.
