#!/bin/sh
# Run from any directory. Arguments are member worktrees, in documented order.
set -eu
if [ "$#" -ne 4 ]; then
    echo "usage: $0 CFDrs kwavers helios ritk" >&2
    exit 2
fi
src=$(cd "$(dirname "$0")/src" && pwd)
tmp=$(mktemp -d)
trap 'rm -f "$tmp/tests"; rmdir "$tmp"' EXIT
rustc --edition 2021 --test -D warnings "$src/tests.rs" -o "$tmp/tests"
"$tmp/tests"
for member in "$1" "$2" "$3"; do
    cmp "$src/legacy.rs" "$member/xtask/src/migration_audit/legacy.rs"
done
for member in "$2" "$3"; do
    cmp "$src/burn.rs" "$member/xtask/src/migration_audit/burn.rs"
done
for member in "$@"; do
    cmp "$src/tensor_graph.rs" "$member/xtask/src/tensor_graph.rs"
    cmp "$src/fixture.rs" "$member/xtask/src/fixture.rs"
done
