#!/usr/bin/env python3
"""Model and GitHub reader for the Atlas issue fleet.

Owns the canonical ``Ref``/``Issue``/``PullRequest``/``Fleet`` types, the
open-issue GraphQL inventory across atlas and every `.gitmodules` member, and
the JSON round trip. Graph analysis and the command line live in
`atlas-issue-fleet.py`, so each layer is reviewable on its own.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
OWNER = "ryancinsight"
REFERENCE = re.compile(r"^(?:(?P<owner>[A-Za-z0-9_.-]+)/)?(?P<repo>[A-Za-z0-9_.-]+)#(?P<number>[1-9][0-9]*)$")
BODY_REFERENCE = re.compile(r"\b([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)#([1-9][0-9]*)\b")
CLOSING = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b", re.IGNORECASE)

ISSUE_QUERY = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    name
    issues(states: OPEN, first: 50, after: $cursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number title url body createdAt updatedAt
        labels(first: 20) { nodes { name } }
        parent { number repository { name } }
        subIssues(first: 50) {
          nodes { number state repository { name } }
        }
        closedByPullRequestsReferences(first: 20) {
          nodes { number state url repository { name } }
        }
      }
    }
  }
}
"""

PR_QUERY = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    name
    pullRequests(states: OPEN, first: 50, after: $cursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number title url body isDraft headRefName
        closingIssuesReferences(first: 20) {
          nodes { number state repository { name } }
        }
      }
    }
  }
}
"""


class InvocationError(RuntimeError):
    """The graph cannot be read, so no linkage verdict is possible."""


@dataclass(frozen=True, order=True)
class Ref:
    """A fully qualified ``owner/repo#number`` issue or PR reference."""

    repo: str
    number: int

    @property
    def slug(self) -> str:
        return f"{OWNER}/{self.repo}#{self.number}"

    @classmethod
    def parse(cls, text: str) -> "Ref":
        match = REFERENCE.match(text.strip())
        if match is None:
            raise InvocationError(f"not an issue reference: {text!r}")
        owner = (match.group("owner") or OWNER).lower()
        if owner != OWNER:
            raise InvocationError(f"foreign owner in {text!r}; the fleet is {OWNER}")
        return cls(match.group("repo"), int(match.group("number")))

    @classmethod
    def from_api(cls, node: dict) -> "Ref":
        return cls(node["repository"]["name"], int(node["number"]))


def ref_key(repo: str, number: int) -> tuple[str, int]:
    return repo.lower(), int(number)


@dataclass
class Issue:
    repo: str
    number: int
    title: str
    url: str
    body: str = ""
    labels: tuple[str, ...] = ()
    parent: Ref | None = None
    children: list[tuple[Ref, str]] = field(default_factory=list)
    pull_requests: list[tuple[Ref, str, str]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    @property
    def ref(self) -> Ref:
        return Ref(self.repo, self.number)

    @classmethod
    def from_api(cls, repo: str, node: dict) -> "Issue":
        parent = node.get("parent")
        labels = node.get("labels") or []
        if isinstance(labels, dict):
            labels = labels.get("nodes", [])
        names = tuple(label if isinstance(label, str) else label["name"] for label in labels)
        return cls(
            repo=repo,
            number=int(node["number"]),
            title=node["title"],
            url=node["url"],
            body=node.get("body") or "",
            labels=names,
            parent=Ref.from_api(parent) if parent else None,
            children=[(Ref.from_api(child), child["state"]) for child in node.get("subIssues", {}).get("nodes", [])],
            pull_requests=[
                (Ref.from_api(pr), pr["state"], pr["url"])
                for pr in node.get("closedByPullRequestsReferences", {}).get("nodes", [])
            ],
            created_at=node.get("createdAt", ""),
            updated_at=node.get("updatedAt", ""),
        )


@dataclass
class PullRequest:
    repo: str
    number: int
    title: str
    url: str
    state: str
    body: str = ""
    draft: bool = False
    head: str = ""
    closing: list[tuple[Ref, str]] = field(default_factory=list)

    @property
    def ref(self) -> Ref:
        return Ref(self.repo, self.number)

    @classmethod
    def from_api(cls, repo: str, node: dict, state: str = "OPEN") -> "PullRequest":
        closing = node.get("closingIssuesReferences") or []
        if isinstance(closing, dict):
            closing = closing.get("nodes", [])
        return cls(
            repo=repo,
            number=int(node["number"]),
            title=node["title"],
            url=node["url"],
            state=state,
            body=node.get("body") or "",
            draft=bool(node.get("isDraft")),
            head=node.get("headRefName", ""),
            closing=[(Ref.from_api(issue), issue.get("state", "OPEN")) for issue in closing],
        )


@dataclass
class Fleet:
    issues: list[Issue]
    pull_requests: list[PullRequest]
    repos: list[str]

    def issue(self, ref: Ref) -> Issue | None:
        key = ref_key(ref.repo, ref.number)
        return next((issue for issue in self.issues if ref_key(issue.repo, issue.number) == key), None)

    def pr(self, ref: Ref) -> PullRequest | None:
        key = ref_key(ref.repo, ref.number)
        return next((pr for pr in self.pull_requests if ref_key(pr.repo, pr.number) == key), None)

    def to_json(self) -> dict:
        return {
            "repos": self.repos,
            "issues": [
                {
                    "repo": issue.repo,
                    "number": issue.number,
                    "title": issue.title,
                    "url": issue.url,
                    "body": issue.body,
                    "labels": list(issue.labels),
                    "createdAt": issue.created_at,
                    "updatedAt": issue.updated_at,
                    "parent": {"repository": {"name": issue.parent.repo}, "number": issue.parent.number}
                    if issue.parent
                    else None,
                    "subIssues": {"nodes": [
                        {"repository": {"name": child.repo}, "number": child.number, "state": state}
                        for child, state in issue.children
                    ]},
                    "closedByPullRequestsReferences": {"nodes": [
                        {"repository": {"name": pr.repo}, "number": pr.number, "state": state, "url": url}
                        for pr, state, url in issue.pull_requests
                    ]},
                }
                for issue in self.issues
            ],
            "pullRequests": [
                {
                    "repo": pr.repo,
                    "number": pr.number,
                    "title": pr.title,
                    "url": pr.url,
                    "state": pr.state,
                    "body": pr.body,
                    "isDraft": pr.draft,
                    "headRefName": pr.head,
                    "closingIssuesReferences": {"nodes": [
                        {"repository": {"name": issue.repo}, "number": issue.number, "state": state}
                        for issue, state in pr.closing
                    ]},
                }
                for pr in self.pull_requests
            ],
        }

    @classmethod
    def from_json(cls, payload: dict) -> "Fleet":
        return cls(
            issues=[Issue.from_api(node["repo"], node) for node in payload.get("issues", [])],
            pull_requests=[
                PullRequest.from_api(node["repo"], node, node.get("state", "OPEN"))
                for node in payload.get("pullRequests", [])
            ],
            repos=list(payload.get("repos", [])),
        )


def fleet_repos(root: Path = ROOT) -> list[str]:
    """Atlas plus every package recorded in `.gitmodules`."""
    text = (root / ".gitmodules").read_text(encoding="utf-8")
    members = re.findall(r"^\s*path\s*=\s*repos/([^/\s]+)\s*$", text, re.MULTILINE)
    return ["atlas", *members]


def _gh_graphql(query: str, variables: dict) -> dict:
    completed = subprocess.run(
        ["gh", "api", "graphql", "--input", "-"],
        input=json.dumps({"query": query, "variables": variables}),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        raise InvocationError(f"gh api graphql: {completed.stderr.strip()[-400:]}")
    payload = json.loads(completed.stdout)
    if payload.get("errors"):
        raise InvocationError(f"gh api graphql: {payload['errors'][0].get('message', payload['errors'])}")
    return payload["data"]["repository"]


def fetch_fleet(repos: Iterable[str] | None = None) -> Fleet:
    """Read every open issue and PR in the fleet with its relation edges."""
    names = list(repos or fleet_repos())
    issues: list[Issue] = []
    pull_requests: list[PullRequest] = []
    canonical: list[str] = []
    for requested in names:
        repository = _gh_graphql(ISSUE_QUERY, {"owner": OWNER, "name": requested, "cursor": None})
        canonical.append(repository["name"])
        for node in repository["issues"]["nodes"]:
            issues.append(Issue.from_api(repository["name"], node))
        cursor = repository["issues"]["pageInfo"]["endCursor"]
        while repository["issues"]["pageInfo"]["hasNextPage"]:
            repository = _gh_graphql(ISSUE_QUERY, {"owner": OWNER, "name": requested, "cursor": cursor})
            for node in repository["issues"]["nodes"]:
                issues.append(Issue.from_api(repository["name"], node))
            cursor = repository["issues"]["pageInfo"]["endCursor"]

        repository = _gh_graphql(PR_QUERY, {"owner": OWNER, "name": requested, "cursor": None})
        for node in repository["pullRequests"]["nodes"]:
            pull_requests.append(PullRequest.from_api(repository["name"], node))
        cursor = repository["pullRequests"]["pageInfo"]["endCursor"]
        while repository["pullRequests"]["pageInfo"]["hasNextPage"]:
            repository = _gh_graphql(PR_QUERY, {"owner": OWNER, "name": requested, "cursor": cursor})
            for node in repository["pullRequests"]["nodes"]:
                pull_requests.append(PullRequest.from_api(repository["name"], node))
            cursor = repository["pullRequests"]["pageInfo"]["endCursor"]
    return Fleet(issues=issues, pull_requests=pull_requests, repos=canonical)


