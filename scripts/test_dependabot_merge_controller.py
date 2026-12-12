"""Pure eligibility tests for the Dependabot merge controller."""

# ruff: noqa: D101, D102, PT009, PT027

from __future__ import annotations

import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from scripts.dependabot_merge_controller import (
    AUTOMERGE_LABEL,
    DEPENDABOT_LOGIN,
    PullRequestSnapshot,
    evaluate_candidate,
    load_required_checks,
)

if TYPE_CHECKING:
    from scripts.dependabot_merge_controller import Decision

REQUIRED = (
    "Backend",
    "Frontend and contract",
    "Repository safety",
    "Runtime images",
    "Coverage badge",
)
BASE = "a" * 40
HEAD = "b" * 40
REPOSITORY = "fixture/repo"
MESSAGE = """Bump a synthetic group with two updates

This release note mentions a major change from 1.0.0 to 2.0.0.

---
updated-dependencies:
- dependency-name: example/fixture
  dependency-version: 2.0.1
  dependency-type: direct:production
  update-type: version-update:semver-patch
  dependency-group: actions-patch-minor
- dependency-name: "@fixture/dev"
  dependency-version: '2.1'
  dependency-type: direct:development
  update-type: version-update:semver-minor
  dependency-group: actions-patch-minor
...

Signed-off-by: dependabot[bot] <support@github.com>"""


def _pr() -> PullRequestSnapshot:
    return PullRequestSnapshot(
        state="OPEN",
        is_draft=False,
        base_ref="main",
        base_oid=BASE,
        head_ref="dependabot/github_actions/actions-patch-minor-deadbeef",
        head_oid=HEAD,
        same_repository=True,
        author_login=DEPENDABOT_LOGIN,
        labels=frozenset(),
        mergeable="MERGEABLE",
        merge_state="CLEAN",
        reviews_clear=True,
        commits=(
            {
                "sha": HEAD,
                "author_login": DEPENDABOT_LOGIN,
                "committer_login": DEPENDABOT_LOGIN,
                "verified": True,
                "message": MESSAGE,
            },
        ),
        current_base=True,
        checks=tuple({"name": name, "state": "SUCCESS"} for name in REQUIRED),
    )


def _decision(pr: PullRequestSnapshot) -> Decision:
    return evaluate_candidate(pr, required_checks=REQUIRED, repository=REPOSITORY)


class DependabotMergeControllerTests(unittest.TestCase):
    def test_load_required_checks(self) -> None:
        self.assertEqual(
            load_required_checks(Path(".github/dependabot-required-checks.json")), REQUIRED
        )
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "checks.json"
            payload: object
            for payload in (
                [],
                {},
                {"required_check_names": []},
                {"required_check_names": [""]},
                {"required_check_names": [1]},
            ):
                path.write_text(json.dumps(payload), encoding="utf-8")
                with self.subTest(payload=payload), self.assertRaises(ValueError):
                    load_required_checks(path)

    def test_direct_group_is_eligible_regardless_of_receipt_label(self) -> None:
        for labels in (frozenset(), frozenset({AUTOMERGE_LABEL})):
            for login in (DEPENDABOT_LOGIN, "app/dependabot"):
                with self.subTest(labels=labels, login=login):
                    pr = replace(_pr(), labels=labels, author_login=login)
                    self.assertEqual(_decision(pr).action, "merge")

    def test_receipt_label_cannot_override_identity_or_merge_requirements(self) -> None:
        original = replace(_pr(), labels=frozenset({AUTOMERGE_LABEL}))
        for invalid in (
            replace(original, state="CLOSED"),
            replace(original, is_draft=True),
            replace(original, base_ref="develop"),
            replace(original, same_repository=False),
            replace(original, author_login="human"),
            replace(original, head_ref="feature/example"),
            replace(original, labels=frozenset({AUTOMERGE_LABEL, "Do Not Merge"})),
            replace(original, labels=frozenset({"hold"})),
            replace(original, reviews_clear=False),
            replace(original, current_base=False),
            replace(original, mergeable="CONFLICTING"),
            replace(original, mergeable="UNKNOWN"),
            replace(original, merge_state="BLOCKED"),
            replace(original, merge_state="BEHIND"),
            replace(original, commits=()),
            replace(original, head_oid="c" * 40),
        ):
            with self.subTest(invalid=invalid):
                self.assertNotEqual(_decision(invalid).action, "merge")

    def test_every_commit_needs_verified_bot_identity_and_complete_trailer(self) -> None:
        original = _pr()
        commit = original.commits[0]
        for field, value in (
            ("author_login", "human"),
            ("committer_login", "human"),
            ("verified", False),
            ("message", "Bump a package from 1.2.3 to 1.2.4"),
            ("message", MESSAGE.replace("semver-minor", "semver-major")),
            ("message", MESSAGE.replace("direct:development", "indirect")),
            ("message", MESSAGE.replace("  update-type: version-update:semver-minor\n", "")),
            ("message", MESSAGE.replace("  dependency-type: direct:production\n", "")),
            ("message", MESSAGE + "\n" + MESSAGE),
        ):
            with self.subTest(field=field, value=value):
                bad = {**commit, "sha": "c" * 40, field: value}
                result = _decision(replace(original, commits=(bad, commit)))
                self.assertEqual(result.action, "reject")

    def test_unclassified_dependency_on_patch_minor_branch_is_rejected(self) -> None:
        original = _pr()
        message = MESSAGE.replace("  dependency-group: actions-patch-minor\n", "")
        first = {**original.commits[0], "message": message}
        self.assertEqual(_decision(replace(original, commits=(first,))).action, "merge")
        first["message"] = message.replace("direct:development", "unknown")
        self.assertEqual(_decision(replace(original, commits=(first,))).action, "reject")

    def test_missing_and_incomplete_checks_defer_even_with_same_name_success(self) -> None:
        original = _pr()
        self.assertEqual(_decision(replace(original, checks=original.checks[:3])).action, "defer")
        for state in ("PENDING", "FAILURE", "COMPLETED", "SKIPPED", "NEUTRAL", "CANCELLED"):
            with self.subTest(state=state):
                checks: tuple[dict[str, object], ...] = (
                    {"name": "Backend", "state": state},
                    *original.checks,
                )
                self.assertEqual(_decision(replace(original, checks=checks)).action, "defer")

    def test_unhealthy_or_unknown_optional_checks_also_defer(self) -> None:
        original = _pr()
        for state in ("unexpected", "", "TIMED_OUT", "FAILURE", "QUEUED", "IN_PROGRESS"):
            with self.subTest(state=state):
                checks: tuple[dict[str, object], ...] = (
                    *original.checks,
                    {"name": "Optional", "status": state},
                )
                self.assertEqual(_decision(replace(original, checks=checks)).action, "defer")
        checks = (*original.checks, {"name": "Optional", "conclusion": "SKIPPED"})
        self.assertEqual(_decision(replace(original, checks=checks)).action, "merge")


if __name__ == "__main__":
    unittest.main()
