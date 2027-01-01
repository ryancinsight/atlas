"""Read ordered system, user and process settings for isolated Git source views."""

from __future__ import annotations

from pathlib import Path

import lockfile

Pair = tuple[str, str]


def source_config(environment: dict[str, str], cwd: Path) -> tuple[list[Pair], list[Pair], list[Pair]]:
    """Let Git resolve optional files, includes and GIT_CONFIG_NOSYSTEM.

    An explicit --system or --global listing can fail for an absent file.
    An effective listing omits absent files. Scope labels distinguish the
    inherited layers from repository and worktree settings. Git expands
    includes from both numbered overrides and inherited command parameters.
    Replay the expanded values once so URL filtering remains effective.
    """
    probe = environment.copy()
    # GIT_CONFIG redirects the config command alone to a single file.
    probe.pop("GIT_CONFIG", None)
    result = lockfile.run_bounded(
        ["git", "config", "--show-scope", "--includes", "--null", "--list"],
        cwd=cwd, env=probe, deadline=lockfile.GIT_DEADLINE_SECONDS,
    )
    if result.returncode:
        raise ValueError("cannot read effective Git configuration")

    layers: dict[str, list[Pair]] = {"system": [], "global": [], "command": []}
    # With --null, each scope and record has a separate terminator. Only
    # the first newline separates key from value. No newline means true.
    fields = result.stdout.split("\0")
    if fields.pop() or len(fields) % 2:
        raise ValueError("incomplete scoped Git configuration")
    records = iter(fields)
    for scope, record in zip(records, records, strict=True):
        if scope not in layers:
            continue
        key, separator, value = record.partition("\n")
        if not key.lower().startswith(("include.", "includeif.")):
            layers[scope].append((key, value if separator else "true"))
    return layers["system"], layers["global"], layers["command"]
