<a id="atlas-root-scratch-bulk-001"></a>
## ATLAS-ROOT-SCRATCH-BULK-001 — Triage the meta-root scratch directories (.tmp, tmp, .scratch) [tightening] [patch] — todo
outcome: the meta repository root carries no scratch directories; every file is triaged (moved to the owner, or deleted as derived) and the conformance host-state rows `<meta>/root_sprawl_untracked` and `<meta>/second_output_root` return to zero.
open: measured 2026-12-04 — `.tmp/` holds 17 MB+ of previous-session debris (member test logs, one-off pin/bump scripts, benchmark configs); `tmp/` unmeasured; `.scratch/` holds `atlas-phase/` (15 MB, Nov 15) — the two `.scratch` patch files were disposed this session (one superseded by landed upstream content, one empty).
acceptance: `git status --porcelain --ignored` at the meta root lists no scratch directory outside the kept roots; the conformance host-state rows are zero.
basis: orientation sweep this session; priority: tightening; needs: none; scope: `.tmp/`, `tmp/`, `.scratch/`
Next step: classify per file (previous-session scratch deletes; anything unique moves to its owner), then delete the directories.
