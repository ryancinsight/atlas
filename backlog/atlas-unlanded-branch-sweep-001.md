<a id="atlas-unlanded-branch-sweep-001"></a>
## ATLAS-UNLANDED-BRANCH-SWEEP-001 — Push or release the five unlanded member branches with no PRs [patch] — todo
outcome: every member branch with commits ahead of its default has a PR (live claim) or a rescue ref (released claim); no work lives only in a main-tree checkout.
open: measured 2026-12-04 — aequitas feat/rotational-typing-v4 (+6, clean), eunomia feat/bessel-k1 (+3, clean), electra docs/research-register-20261202-corrections (+9, diverged), consus tightening/consus-arch-008-vl-reference-spans (+1, diverged), moirai improvement/moirai-iter-contiguous-staging-20261130 (+10, diverged) — all days old with no PR; ritk chore/ritk-media-unify already rescued as ritk#1164.
acceptance: each branch is pushed under a draft PR (takeover) or released (labeled, closed, pull ref holds the work); the member's main-tree checkout returns to its recorded pin.
basis: member sweep and `gh pr list --state all --head` queries this session; priority: tightening; needs: none; scope: `repos/aequitas`, `repos/eunomia`, `repos/electra`, `repos/consus`, `repos/moirai`
Next step: rescue-push the two clean branches (aequitas, eunomia) first; the three diverged ones need a rebase-or-release decision against their moved defaults.
