# Rehearse a local Cargo archive

Only use **trusted, reviewed** archives and dependencies. The command runs
build scripts and tests on your machine. It does not sandbox them.

Choose one standard Rust integration test target. Take its full list of
qualified test names from the reviewed source and the expected commit from
Git. Deriving the list from the executable under test could accept an old
binary. Select the member's Rust toolchain in the environment before running
the command outside its checkout.

For example, the Gaia Mesh 0.18.1 candidate at revision `a60c7777` uses
the following invocation from the Atlas root. Set `ARCHIVE` to the path
of the clean, locked Cargo package.

```sh
RUSTUP_TOOLCHAIN=1.97.0 python3 scripts/atlas_archive_tests.py "$ARCHIVE" \
  --package gaia-mesh --version 0.18.1 \
  --revision a60c7777c1a0a0b2a79bdf39c1893b04ae17cfaa \
  --test normal_range --expect \
  angle_product_outside_storage_range area_weighted_disk_keeps_center_direction \
  cancellation_boundary_includes_equality every_binary_scale_preserves_orientation \
  finite_components_with_unrepresentable_length nonfinite_inputs_have_no_direction \
  weighted_stream_rescales_both_orders
```

For a nested package, supply its Git-relative directory with
`--package-path crates/member`. The default is the repository root.
The archive must include Cargo's clean VCS metadata, normalized manifest,
original manifest and standalone version-four lock with registry dependencies.

The command validates the archive using the release reader, extracts the
same bytes, then assigns fresh target and intermediate build directories.
Registry downloads remain reusable. Compilation has a ten-minute limit.
The test run has a separate 60-second limit. The complete target must pass
without ignored or filtered tests. A missing, extra, repeated or failing
case invalidates the result.

On success, keep the JSON report with the reviewed source revision and
compare its SHA-256 with the artifact being qualified. The revision is
checked against the archive's own declaration. The report establishes
local execution only. Publication requires independent source verification,
release approval and fresh registry consumer checks.
