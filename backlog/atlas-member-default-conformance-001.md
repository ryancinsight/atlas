<a id="atlas-member-default-conformance-001"></a>
## ATLAS-MEMBER-DEFAULT-CONFORMANCE-001 — Cure the five member defaults that regress the conformance ratchet [patch] — todo
outcome: hephaestus, hermes, hyperion, mnemosyne and themis default branches carry no conformance regressions, so their stack pins advance without a ratchet violation.
open: measured 2026-12-04 against the atlas baseline — hephaestus: oversized_files, toolchain_request_overridden, pm_lines_over_budget 229, unresolved_references, board_items_outside_status_set 18, board_checklist_files; hermes: existence_only_assertions, type_suffixed_fns 29, board_items_outside_status_set 7, board_items_without_priority; hyperion: oversized_files 2, board_checklist_files; mnemosyne + themis: board_items_outside_status_set.
acceptance: `atlas-conformance.py check` at each member's default tip regresses no class; the blocked half of the stack advance then lands.
basis: pre-push conformance run against the session stack-advance commit, 2026-12-04; priority: verification; needs: none; scope: `repos/hephaestus`, `repos/hermes`, `repos/hyperion`, `repos/mnemosyne`, `repos/themis`
Next step: board-hygiene fixes (status set, priorities, checklist files) are mechanical member PRs; hephaestus pm_lines_over_budget and oversized files need compaction first.
