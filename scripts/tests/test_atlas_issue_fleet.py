#!/usr/bin/env python3
"""Tests for the cross-repository issue fleet and linkage checks."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "atlas-issue-fleet.py"
sys.path.insert(0, str(SCRIPT.parent))
_SPEC = importlib.util.spec_from_file_location("atlas_issue_fleet_cli", SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_fleet = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _fleet
_SPEC.loader.exec_module(_fleet)


def issue(repo, number, title, body="", children=(), parent=None, prs=()):
    return _fleet.Issue.from_api(
        repo,
        {
            "number": number,
            "title": title,
            "url": f"https://github.com/ryancinsight/{repo}/issues/{number}",
            "body": body,
            "labels": {"nodes": []},
            "parent": {"number": parent[1], "repository": {"name": parent[0]}} if parent else None,
            "subIssues": {
                "nodes": [
                    {"number": child, "state": state, "repository": {"name": child_repo}}
                    for child_repo, child, state in children
                ]
            },
            "closedByPullRequestsReferences": {
                "nodes": [
                    {"number": number_, "state": state, "url": f"https://github.com/ryancinsight/{repo}/pull/{number_}",
                     "repository": {"name": repo}}
                    for number_, state in prs
                ]
            },
            "createdAt": "2026-12-01T00:00:00Z",
            "updatedAt": "2026-12-02T00:00:00Z",
        },
    )


def pull_request(repo, number, closing=(), state="OPEN", body=""):
    return _fleet.PullRequest.from_api(
        repo,
        {
            "number": number,
            "title": f"PR {number}",
            "url": f"https://github.com/ryancinsight/{repo}/pull/{number}",
            "body": body,
            "isDraft": False,
            "headRefName": f"fix/{number}",
            "closingIssuesReferences": {
                "nodes": [
                    {"number": number_, "state": linked_state, "repository": {"name": linked_repo}}
                    for linked_repo, number_, linked_state in closing
                ]
            },
        },
        state,
    )


class ReferenceTest(unittest.TestCase):
    def test_bare_reference_uses_the_fleet_owner(self):
        self.assertEqual(_fleet.Ref.parse("atlas#952"), _fleet.Ref("atlas", 952))

    def test_qualified_reference_and_case_are_canonicalized(self):
        self.assertEqual(_fleet.Ref.parse("ryancinsight/Moirai#785"), _fleet.Ref("Moirai", 785))

    def test_foreign_owner_is_refused(self):
        with self.assertRaises(_fleet.InvocationError):
            _fleet.Ref.parse("other/repo#1")

    def test_malformed_reference_is_refused(self):
        for text in ("952", "atlas#0", "atlas", "atlas#" + "x"):
            with self.subTest(text=text), self.assertRaises(_fleet.InvocationError):
                _fleet.Ref.parse(text)


class PullRequestShapeTest(unittest.TestCase):
    def test_gh_pr_view_list_shape_is_accepted(self):
        pr = _fleet.PullRequest.from_api(
            "atlas",
            {
                "number": 963,
                "title": "fix",
                "url": "https://github.com/ryancinsight/atlas/pull/963",
                "state": "OPEN",
                "body": "",
                "isDraft": False,
                "headRefName": "fix/952",
                "closingIssuesReferences": [
                    {
                        "number": 952,
                        "url": "https://github.com/ryancinsight/atlas/issues/952",
                        "repository": {"name": "atlas"},
                    }
                ],
            },
        )
        self.assertEqual(pr.closing, [(_fleet.Ref("atlas", 952), "OPEN")])


class ClosingBlockTest(unittest.TestCase):
    def test_every_issue_is_linked_once_and_sorted(self):
        block = _fleet.closing_block(
            [_fleet.Ref("moirai", 786), _fleet.Ref("atlas", 952), _fleet.Ref("Moirai", 786)]
        )
        self.assertEqual(
            block,
            "Closes ryancinsight/atlas#952\nCloses ryancinsight/moirai#786",
        )


class GraphReportTest(unittest.TestCase):
    def setUp(self):
        self.fleet = _fleet.Fleet(
            issues=[
                issue("atlas", 1, "parent", children=[("atlas", 2, "CLOSED")]),
                issue("atlas", 2, "child", parent=("atlas", 1)),
                issue("moirai", 3, "merged but open", prs=[(9, "MERGED")]),
                issue("moirai", 4, "unlinked"),
                issue("ritk", 5, "orphan", parent=("ritk", 99)),
                issue("gaia", 6, "same title"),
                issue("gaia", 7, "same title!"),
            ],
            pull_requests=[
                pull_request("moirai", 10, body="Fixes #4 without a keyword"),
                pull_request("moirai", 11, closing=[("moirai", 4, "OPEN")]),
                pull_request("moirai", 12),
            ],
            repos=["atlas", "moirai", "ritk", "gaia"],
        )

    def test_merged_reference_is_an_acceptance_queue_not_a_closure(self):
        self.assertEqual([i.ref for i in _fleet.merged_reference_gaps(self.fleet)], [_fleet.Ref("moirai", 3)])

    def test_parent_with_all_children_closed_is_reported(self):
        self.assertEqual([i.ref for i in _fleet.completed_parents(self.fleet)], [_fleet.Ref("atlas", 1)])

    def test_children_of_absent_parents_are_orphans(self):
        self.assertEqual([i.ref for i in _fleet.orphan_children(self.fleet)], [_fleet.Ref("ritk", 5)])

    def test_pr_without_a_closing_reference_is_reported(self):
        unlinked = {pr.number for pr in _fleet.unlinked_prs(self.fleet)}
        self.assertEqual(unlinked, {10, 12})

    def test_duplicate_titles_are_normalized_within_a_repository(self):
        groups = _fleet.duplicate_title_groups(self.fleet)
        self.assertEqual([[i.number for i in group] for group in groups], [[6, 7]])

    def test_parent_and_child_form_one_cohort(self):
        self.assertEqual(
            _fleet.cohorts(self.fleet),
            [[_fleet.Ref("atlas", 1), _fleet.Ref("atlas", 2)]],
        )


class LinkageCheckTest(unittest.TestCase):
    def test_missing_expected_issue_fails_the_pr(self):
        pr = pull_request("moirai", 20, closing=[("moirai", 785, "OPEN")])
        failures = _fleet.check_linkage(pr, [_fleet.Ref("moirai", 785), _fleet.Ref("moirai", 786)], {})
        self.assertEqual(failures, ["moirai#20 does not link ryancinsight/moirai#786"])

    def test_multi_issue_pr_links_every_issue(self):
        pr = pull_request("moirai", 20, closing=[("moirai", 785, "OPEN"), ("moirai", 786, "OPEN")])
        self.assertEqual(
            _fleet.check_linkage(pr, [_fleet.Ref("moirai", 785), _fleet.Ref("moirai", 786)], {}),
            [],
        )

    def test_merged_pr_must_have_closed_every_linked_issue(self):
        pr = pull_request("moirai", 20, closing=[("moirai", 785, "OPEN")], state="MERGED")
        self.assertEqual(
            _fleet.check_linkage(pr, [_fleet.Ref("moirai", 785)], {("moirai", 785): "OPEN"}),
            ["moirai#20 merged but ryancinsight/moirai#785 is OPEN"],
        )


if __name__ == "__main__":
    unittest.main()
