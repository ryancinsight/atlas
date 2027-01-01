# Migration audit policy

Atlas owns the rules under `src`. The independent member checkouts build
offline from verbatim snapshots. Helios and Kwavers deny unknown Git sources.
A path to a sibling checkout would break standalone builds. A published
dependency would require a release for each private tooling change.
These small Rust modules require neither a parser at build time nor
a new package. They add no public API or simulation dependency.

For [#953](https://github.com/ryancinsight/atlas/issues/953), update the
canonical files here first. From the Atlas root with clean member worktrees,
propagate a reviewed change and check all eight snapshots.

```sh
for member in CFDrs helios kwavers; do
    cp tools/xtask-policy/src/legacy.rs "repos/$member/xtask/src/migration_audit/"
done
for member in helios kwavers; do
    cp tools/xtask-policy/src/burn.rs "repos/$member/xtask/src/migration_audit/"
done
cp tools/xtask-policy/src/fixture.rs repos/kwavers/xtask/src/migration_audit/
for member in CFDrs helios; do
    cp tools/xtask-policy/src/fixture.rs "repos/$member/xtask/src/"
done
RUSTUP_TOOLCHAIN=1.97.0 sh tools/xtask-policy/check.sh repos/CFDrs repos/kwavers repos/helios
```

The check also accepts isolated member worktrees in the same order. It
fails on missing files and byte differences. Check the consumer changes
before updating gitlinks. Run `cargo run --locked -p xtask -- legacy-migration-audit`
in each checkout and `burn-migration-audit` in Helios and Kwavers. Investigate
findings before changing an allowlist.

The key matcher compares literal assignment keys with an optional single
`.workspace` suffix. Stripping it once removes the old per-candidate string
allocation. This is a lexical migration inventory. It does not resolve
renamed dependencies or determine whether a token in a comment executes.
The separate Kwavers graph gate still rejects resolved Burn and tch packages.

The const parameter preserves each member's treatment of NumPy re-exports
with one specialization per caller. CFDrs counts them. Kwavers and Helios
exclude them. Burn occurrences use the union of the two inventories.
Directory traversal, crate reporting and approved paths remain local.

The test-only fixture module uses exclusive directory creation in all three
worktrees. Retry only an occupied name. Parallel tests can otherwise
delete a peer's manifest when both read the same system time.
