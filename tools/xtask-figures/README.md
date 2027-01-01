# Book figure checks

Atlas owns the shared Rust code under `src`. CFDrs and Helios keep their
own ordered figure catalogs in `xtask/src/prebook.rs`. Standalone checkouts
compile verbatim copies of the shared files without fetching a sibling
repository or adding a Git dependency. The copies require review at pin
updates. From a clean Atlas checkout, propagate reviewed changes with

```sh
for member in CFDrs helios; do
    cp ../xtask-policy/src/fixture.rs "../../repos/$member/xtask/src/"
    cp src/figures.rs "../../repos/$member/xtask/src/"
    cp src/figures/*.rs "../../repos/$member/xtask/src/figures/"
done
python3 check.py ../../repos/CFDrs ../../repos/helios
```

Run these commands from `tools/xtask-figures`. The checker also accepts
two isolated worktrees. It compares the snapshots byte for byte and
independently checks names, byte counts and full SHA-256 digests in Python.

In each member run `cargo test --locked -p xtask` and
`cargo run --locked -p xtask -- check-figures`. The latter runs in the
documentation job. The read-only manifest check and the writer use one
serializer. Only `prebook` without `--check` writes the manifest. The
private manifest format replaces `sha256_16` with `sha256`.

The catalog must contain unique top-level SVG names. Removing each regular
SVG once from the declared set proves equality when every removal succeeds
and the remainder is empty. Compare that same catalog to figure names in
SUMMARY.md and README.md. Borrow names from the indexes and read one SVG
at a time. Nested chapter graphics and execution of cited examples have
separate contracts. This check detects file drift, not scientific validity.
