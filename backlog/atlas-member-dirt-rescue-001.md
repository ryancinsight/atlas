<a id="atlas-member-dirt-rescue-001"></a>
## ATLAS-MEMBER-DIRT-RESCUE-001 — Rescue authored member dirt, then advance their stack pins [patch] — todo
outcome: every member with authored working-tree dirt has that dirt committed to an item branch with a PR, and the atlas gitlink advance for those members lands once their trees are clean.
open: 11 members hold authored dirt measured 2026-12-04 (CFDrs: dependency migration across 11 files; kwavers: manifest+ML code edits; ritk: board+DICO code; apollo: transform/NTT edits; athena: AMG VCycle; coeus, ares, gaia, tyche, prometheus, helios: mixed) — ares/gaia/prometheus/helios also carry leto path-dependency substitutions that violate the overlay identity rule and must be reverted to git+version, not committed.
acceptance: each member's dirt is rescued (committed to a branch with a PR) or proven superseded; `git status --porcelain` in every member main tree is empty or peer-leased; the ATLAS-STALE-CHECKOUT-FINDINGS-223 advance covers all members.
basis: member sweep and per-file diff classification this session; priority: correctness; needs: none; scope: `repos/*` working trees, `backlog/atlas-member-dirt-rescue-001.md`
Next step: rescue CFDrs first (largest coherent increment: the dependency migration), then kwavers and ritk; file path-dep reversion per member alongside.
