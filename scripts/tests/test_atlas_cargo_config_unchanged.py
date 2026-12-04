"""Whether Cargo reads the same root config from two exported trees.

The pre-push gate skips the nested `tools/` workspaces for a `.cargo/config.toml`
edit only when `cargo_config_unchanged` holds: the identity checker strips the
path-only `[patch]` entries under empty registered gitlinks from an export, and
Cargo loads every entry that survives for every workspace.
"""

from __future__ import annotations

import pathlib

import pytest

import atlas_build_source as source

LETO = "https://github.com/ryancinsight/leto"
GAIA = "https://github.com/ryancinsight/gaia"
OPEN = "# >>> atlas stack development overlay (generated) >>>\n"
CLOSE = "# <<< atlas stack development overlay (generated) <<<\n"
SHARED = '[build]\ntarget-dir = "target"\n\n[profile.dev]\ndebug = "line-tables-only"\n\n'


def table(url: str, *entries: str) -> str:
    return f'[patch."{url}"]\n' + "".join(f"{entry}\n" for entry in entries) + "\n"


def config(patch: str, before: str = SHARED, after: str = "") -> str:
    return before + OPEN + patch + CLOSE + after


def only(name: str, member: str | None = None) -> str:
    """A path-only entry, as the generated overlay writes it."""
    return f'{name} = {{ path = "repos/{member or name}" }}'


def export(
    root: pathlib.Path,
    text: str | bytes,
    registered: tuple[str, ...] = ("leto", "gaia"),
    populated: tuple[str, ...] = (),
) -> pathlib.Path:
    """A tree as the gate exports it: registered gitlinks are empty directories."""
    (root / ".cargo").mkdir(parents=True)
    (root / ".gitmodules").write_text(
        "".join(f'[submodule "{n}"]\n\tpath = repos/{n}\n\turl = ./{n}\n' for n in registered),
        encoding="utf-8",
    )
    for name in registered:
        (root / "repos" / name).mkdir(parents=True, exist_ok=True)
    for name in populated:
        (root / "repos" / name / "Cargo.toml").write_text("[workspace]\n", encoding="utf-8")
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    (root / ".cargo" / "config.toml").write_bytes(data)
    return root


BASE_PATCH = table(LETO, only("leto")) + table(f"{LETO}.git", only("leto"))
BASE = config(BASE_PATCH)

# Every entry that differs between base and tip is one the export strips.
UNCHANGED = {
    "entry_added_under_a_registered_gitlink": config(
        table(LETO, only("leto"), only("leto-ops", "leto")) + table(f"{LETO}.git", only("leto"))
    ),
    "new_table_under_another_registered_gitlink": config(BASE_PATCH + table(GAIA, only("gaia"))),
    "entries_and_tables_removed": config(""),
    "stripped_table_under_a_key_that_is_not_a_url": config(
        BASE_PATCH + table("not a url://x", only("x", "leto"))
    ),
    "stripped_table_under_a_mixed_case_url": config(
        table(LETO, only("leto")) + table("https://GitHub.com/RyanCinsight/Leto.git", only("leto"))
    ),
    "comment_reworded": "# reworded\n" + BASE,
    "key_order_and_quoting": config(
        table(f"{LETO}.git", only("leto")) + table(LETO, "leto = { path = 'repos/leto' }")
    ),
    "byte_order_mark_added": "﻿" + BASE,
    "crlf_line_endings": BASE.replace("\n", "\r\n"),
    "dotted_key_spelling": config(
        BASE_PATCH, before='profile.dev.debug = "line-tables-only"\n\n[build]\ntarget-dir = "target"\n\n'
    ),
}

# Some entry that differs survives the strip, or the rest of the file differs.
CHANGED = {
    "c10_package_key_beside_path": config(
        table(LETO, only("leto"), 'leto-ops = { path = "repos/leto", package = "leto-core" }')
        + table(f"{LETO}.git", only("leto"))
    ),
    "c11_unregistered_path": config(
        BASE_PATCH + table("https://github.com/ryancinsight/newmember", only("newmember"))
    ),
    "c12_git_source": config(
        table(LETO, f'leto = {{ git = "{LETO}", branch = "next" }}') + table(f"{LETO}.git", only("leto"))
    ),
    "c13_in_tree_path": config(
        BASE_PATCH + table("https://github.com/ryancinsight/horae", 'horae = { path = "tools/version-guard" }')
    ),
    "c14_key_that_is_not_a_url": config(
        BASE_PATCH + table("not a url://x", 'x = { git = "https://example.invalid/x.git" }')
    ),
    "c15_key_without_a_host": config(BASE_PATCH + table("https://", 'x = { path = "tools/version-guard" }')),
    "c18_surviving_table_after_the_closing_marker": config(
        BASE_PATCH, after=table("https://github.com/ryancinsight/newmember", only("newmember"))
    ),
    "c19_path_typo_inside_the_block": config(
        table(LETO, 'leto = { path = "repos/lteo" }') + table(f"{LETO}.git", only("leto"))
    ),
    "mixed_case_url_with_a_git_source": config(
        BASE_PATCH
        + table(
            "https://github.com/ryancinsight/Moirai",
            'moirai = { git = "https://github.com/ryancinsight/moirai", branch = "next" }',
        )
    ),
    "registry_patch": config(BASE_PATCH + '[patch.crates-io]\nserde = { path = "serde" }\n\n'),
    "build_key_beside_a_stripped_edit": config(
        table(LETO, only("leto"), only("leto-ops", "leto")) + table(f"{LETO}.git", only("leto")),
        before=SHARED.replace('target-dir = "target"', 'target-dir = "target"\njobs = 2'),
    ),
    "table_after_the_overlay": config(
        BASE_PATCH, after='[target.x86_64-pc-windows-msvc]\nrustflags = ["-Ctarget-cpu=native"]\n'
    ),
    "stripped_and_surviving_edits_together": config(
        table(LETO, only("leto"), only("leto-ops", "leto"), 'x = { path = "repos/lteo" }')
        + table(f"{LETO}.git", only("leto"))
    ),
}


@pytest.mark.parametrize("name", sorted(UNCHANGED))
def test_a_change_confined_to_stripped_entries_is_unchanged(tmp_path: pathlib.Path, name: str) -> None:
    assert source.cargo_config_unchanged(
        export(tmp_path / "base", BASE), export(tmp_path / "tip", UNCHANGED[name])
    )


@pytest.mark.parametrize("name", sorted(CHANGED))
def test_a_change_that_reaches_cargo_is_a_change(tmp_path: pathlib.Path, name: str) -> None:
    assert not source.cargo_config_unchanged(
        export(tmp_path / "base", BASE), export(tmp_path / "tip", CHANGED[name])
    )


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("a = true", "a = 1"),
        ("a = 4", "a = 4.0"),
        ("a = true", "a = 1.0"),
        ("[profile.dev]\ndebug = true", "[profile.dev]\ndebug = 1"),
        ("[profile.dev]\nopt-level = 0", "[profile.dev]\nopt-level = false"),
        ("[target.x]\nrustflags = [true]", "[target.x]\nrustflags = [1]"),
        ("a = [{ b = [4] }]", "a = [{ b = [4.0] }]"),
    ],
    ids=["bool_int", "int_float", "bool_float", "nested_table", "nested_bool_int", "array", "table_in_array"],
)
def test_a_value_that_changes_only_its_type_is_a_change(
    tmp_path: pathlib.Path, before: str, after: str
) -> None:
    """Python equates `True` with `1` and `4` with `4.0`; Cargo reads `debug = true` and `1` differently."""
    base, tip = export(tmp_path / "base", before + "\n"), export(tmp_path / "tip", after + "\n")

    assert not source.cargo_config_unchanged(base, tip)


def test_the_motivating_range_shape_is_unchanged(tmp_path: pathlib.Path) -> None:
    """Entries dropped and one added, all path-only under gitlinks (a7c85d55f..a60ffb6eb)."""
    dropped = ("moirai-sync", "harmonia", "hephaestus-core")
    base_patch = "".join(table(f"https://github.com/ryancinsight/{n}", only(n)) for n in dropped)
    base = export(tmp_path / "base", config(base_patch), registered=(*dropped, "gaia"))
    tip = export(tmp_path / "tip", config(table(GAIA, only("gaia-mesh", "gaia"))), registered=("gaia",))

    assert source.cargo_config_unchanged(base, tip)


@pytest.mark.parametrize(
    ("tip_options", "why"),
    [
        ({"registered": ("gaia",)}, "the tip no longer registers the gitlink"),
        ({"populated": ("leto",)}, "the gitlink directory is populated"),
    ],
)
def test_strip_eligibility_is_judged_against_the_tree_carrying_the_entry(
    tmp_path: pathlib.Path, tip_options: dict[str, tuple[str, ...]], why: str
) -> None:
    base = export(tmp_path / "base", BASE)

    assert not source.cargo_config_unchanged(base, export(tmp_path / "tip", BASE, **tip_options)), why


def test_an_empty_directory_nobody_registered_is_not_a_gitlink(tmp_path: pathlib.Path) -> None:
    base = export(tmp_path / "base", config(BASE_PATCH), registered=("leto",))
    tip = export(tmp_path / "tip", config(BASE_PATCH + table(GAIA, only("gaia"))), registered=("leto",))
    (tip / "repos" / "gaia").mkdir(parents=True)

    assert not source.cargo_config_unchanged(base, tip)


def test_the_export_strip_keeps_every_other_entry(tmp_path: pathlib.Path) -> None:
    survivor = 'leto-ops = { path = "repos/leto", package = "leto-core" }'
    tree = export(tmp_path / "tree", config(table(LETO, only("leto"), survivor)))

    assert source.exported_cargo_config(tree) == {
        "build": {"target-dir": "target"},
        "profile": {"dev": {"debug": "line-tables-only"}},
        "patch": {LETO: {"leto-ops": {"path": "repos/leto", "package": "leto-core"}}},
    }


@pytest.mark.parametrize(
    "content",
    [b"[patch\n", b"\xff\xfe not utf-8", b'include = "other.toml"\n'],
    ids=["not_toml", "not_utf8", "include"],
)
def test_a_side_that_cannot_be_judged_is_a_change_even_beside_itself(
    tmp_path: pathlib.Path, content: bytes
) -> None:
    """Identical bytes on both sides still gate: Cargo's reading of them is unknown."""
    base, tip = export(tmp_path / "base", content), export(tmp_path / "tip", content)

    assert source.exported_cargo_config(base) is None
    assert not source.cargo_config_unchanged(base, tip)


@pytest.mark.parametrize("missing", ["base", "tip"])
def test_a_missing_config_on_either_side_is_a_change(tmp_path: pathlib.Path, missing: str) -> None:
    present, absent = export(tmp_path / "present", BASE), tmp_path / "absent"
    absent.mkdir()

    assert not source.cargo_config_unchanged(*((absent, present) if missing == "base" else (present, absent)))


def test_a_linked_config_is_a_change(tmp_path: pathlib.Path) -> None:
    """A link whose target holds the base's text is still not the file the base held."""
    base, tip = export(tmp_path / "base", "a = 1\n"), export(tmp_path / "tip", "a = 2\n")
    link = tip / ".cargo" / "config.toml"
    link.with_name("target.toml").write_text("a = 1\n", encoding="utf-8")
    link.unlink()
    try:
        link.symlink_to("target.toml")
    except OSError:
        pytest.skip("this host cannot create symbolic links")

    assert not source.cargo_config_unchanged(base, tip)
