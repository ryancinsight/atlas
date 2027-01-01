# Migration audit policy

Atlas owns the rules under `src`. The independent member checkouts build
offline from verbatim snapshots. Helios and Kwavers deny unknown Git sources.
A path to a sibling checkout would break standalone builds. A published
dependency would require a release for each private tooling change.
These small Rust modules require neither a parser at build time nor
a new package. They add no public API or simulation dependency.

For [#953](https://github.com/ryancinsight/atlas/issues/953), update the
canonical files here first. From the Atlas root with clean member worktrees,
propagate a reviewed change and check all thirteen snapshots.

```sh
for member in CFDrs helios kwavers; do
    cp tools/xtask-policy/src/legacy.rs "repos/$member/xtask/src/migration_audit/"
done
for member in helios kwavers; do
    cp tools/xtask-policy/src/burn.rs "repos/$member/xtask/src/migration_audit/"
done
for member in CFDrs helios kwavers ritk; do
    cp tools/xtask-policy/src/tensor_graph.rs "repos/$member/xtask/src/"
    cp tools/xtask-policy/src/fixture.rs "repos/$member/xtask/src/"
done
RUSTUP_TOOLCHAIN=1.97.0 sh tools/xtask-policy/check.sh repos/CFDrs repos/kwavers repos/helios repos/ritk
```

The check also accepts isolated member worktrees in the same order. It
fails on missing files and byte differences. Check the consumer changes
before updating gitlinks. Run `cargo run --locked -p xtask -- legacy-migration-audit`
in CFDrs, Helios and Kwavers. Run `burn-migration-audit` in Helios and
Kwavers and `dependency-alignment` in RITK. Investigate findings before
changing an allowlist.

The key matcher compares literal assignment keys with an optional single
`.workspace` suffix. Stripping it once removes the old per-candidate string
allocation. This is a lexical migration inventory. It does not resolve
renamed dependencies or determine whether a token in a comment executes.
The shared graph check below resolves package names.

The const parameter preserves each member's treatment of NumPy re-exports
with one specialization per caller. CFDrs counts them. Kwavers and Helios
exclude them. Burn occurrences use the union of the two inventories.
Directory traversal, crate reporting and approved paths remain local.

The test-only fixture module uses exclusive directory creation in all four
worktrees. Retry only an occupied name. Parallel tests can otherwise
delete a peer's manifest when both read the same system time.

## Resolved tensor packages

[Issue 1038](https://github.com/ryancinsight/atlas/issues/1038) extends the
migration gate to the locked resolution. For each member run
`cargo run --locked -p xtask -- <command>` and `cargo test --locked -p xtask`.

| Member | Command |
| --- | --- |
| CFDrs | `legacy-migration-audit` |
| Helios and Kwavers | `burn-migration-audit` |
| RITK | `dependency-alignment` |

Use `cargo metadata --locked --all-features --format-version 1` without a
platform filter. The default tree omits optional and foreign-target edges.
Even the all-feature, all-target tree display omitted package versions in
the four trial workspaces. This check enforces the resolved inventory.
It makes no claim about what a particular executable links.

The reader decodes only package names, opaque IDs and resolved node IDs.
Reject duplicate nodes and remove exactly one node per package. A successful
removal for each package and an empty remainder prove a bijection.
Use the actual package name to deny each root (`burn`, `tch`) and its
hyphenated family, including renamed and transitive dependencies.
Source allowlists cannot exempt these packages. RITK separately checks
manifest inheritance by dependency kind and target.

The member tests create a local Cargo workspace with a renamed dependency
behind an optional WebAssembly edge and verify that a missing lock is
an error. The four source snapshots share these tests. No additional
public package or runtime dependency is required.
