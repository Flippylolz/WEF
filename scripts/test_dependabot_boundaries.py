"""Synthetic GitHub snapshots and controller receipts. No live operations."""

# ruff: noqa: D102, PT009, PT027

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from scripts import dependabot_merge_controller as controller
from scripts.test_dependabot_merge_controller import BASE, HEAD, MESSAGE, REPOSITORY, REQUIRED

RELEASE = "c" * 40
CANDIDATES = json.dumps(
    [
        {"number": 6, "author": {"login": "human"}},
        {"number": 7, "author": {"login": "app/dependabot"}},
        {"number": 8, "author": None},
    ]
)
VIEW = {
    "number": 7,
    "state": "OPEN",
    "isDraft": False,
    "isCrossRepository": False,
    "baseRefName": "main",
    "baseRefOid": BASE,
    "headRefName": "dependabot/npm_and_yarn/npm-patch-minor-deadbeef",
    "headRefOid": HEAD,
    "author": {"login": "app/dependabot"},
    "labels": [{"name": "dependencies"}],
    "mergeable": "MERGEABLE",
    "mergeStateStatus": "CLEAN",
    "reviewDecision": None,
    "statusCheckRollup": [
        {"name": name, "status": "COMPLETED", "conclusion": "SUCCESS"} for name in REQUIRED
    ],
}
COMMIT = {
    "sha": HEAD,
    "author": {"login": controller.DEPENDABOT_LOGIN},
    "committer": {"login": "web-flow"},
    "commit": {
        "verification": {"verified": True},
        "message": MESSAGE,
        "author": {"name": controller.DEPENDABOT_LOGIN},
        "committer": {"name": "web-flow"},
    },
}
COMPARE = {"base_commit": {"sha": BASE}, "behind_by": 0, "ahead_by": 1}
RECEIPT = {
    "merged": True,
    "head": {"sha": HEAD},
    "base": {"ref": "main"},
    "merged_by": {"login": "github-actions[bot]"},
    "merge_commit_sha": RELEASE,
}


def _reviews(*, resolved: bool = True, more: bool = False, head: str = HEAD) -> str:
    threads = {"nodes": [{"isResolved": resolved}], "pageInfo": {"hasNextPage": more}}
    pull = {"headRefOid": head, "reviewThreads": threads}
    return json.dumps({"data": {"repository": {"pullRequest": pull}}})


def _snapshot(**overrides: object) -> list[str]:
    return [
        json.dumps({**VIEW, **overrides}),
        json.dumps([COMMIT]),
        _reviews(),
        json.dumps(COMPARE),
    ]


def _process(runner: mock.Mock, *, dry_run: bool = False) -> controller.Decision:
    result = controller.process_repository(
        repository=REPOSITORY,
        required_checks=REQUIRED,
        runner=runner,
        dry_run=dry_run,
    )
    return result[0][1]


class DependabotEvidenceRegressionTests(unittest.TestCase):
    """Use deterministic GitHub CLI replies including controller races and failures."""

    def test_successful_merge_refetches_head_and_appends_receipt_after_confirmation(self) -> None:
        runner = mock.Mock(
            side_effect=[
                CANDIDATES,
                *_snapshot(),
                *_snapshot(),
                "",
                json.dumps(RECEIPT),
                "[]",
            ]
        )
        result = _process(runner)
        self.assertEqual(result.release_sha, RELEASE)
        commands = [call.args[0] for call in runner.call_args_list]
        self.assertNotIn("--label", commands[0])
        self.assertEqual(commands[1:5], commands[5:9])
        self.assertEqual(commands[1][:4], ["gh", "pr", "view", "7"])
        self.assertIn("pulls/7/commits", commands[2][2])
        self.assertIn("reviewThreads", commands[3][4])
        self.assertIn(f"compare/main...{HEAD}", commands[4][2])
        self.assertEqual(
            commands[9],
            [
                "gh",
                "pr",
                "merge",
                "7",
                "--repo",
                REPOSITORY,
                "--squash",
                "--delete-branch",
                "--match-head-commit",
                HEAD,
            ],
        )
        self.assertEqual(commands[10], ["gh", "api", f"repos/{REPOSITORY}/pulls/7"])
        self.assertEqual(
            commands[11],
            [
                "gh",
                "api",
                "--method",
                "POST",
                f"repos/{REPOSITORY}/issues/7/labels",
                "-f",
                "labels[]=automerge",
            ],
        )

    def test_partial_or_stale_evidence_prevents_merge(self) -> None:
        original = _snapshot()
        for evidence in (
            [json.dumps({"number": 7})],
            [json.dumps({**VIEW, "headRefOid": "bad"})],
            [
                original[0],
                json.dumps([{**COMMIT, "author": None, "committer": None}]),
                *original[2:],
            ],
            [*original[:2], _reviews(more=True), original[3]],
            [*original[:2], _reviews(resolved=False), original[3]],
            [*original[:2], _reviews(head=BASE), original[3]],
            [*original[:3], json.dumps({**COMPARE, "behind_by": 1})],
            [*original[:3], json.dumps({**COMPARE, "ahead_by": 2})],
            [*original[:3], json.dumps({**COMPARE, "base_commit": {"sha": RELEASE}})],
            [*original[:3], "{}"],
            [json.dumps({**VIEW, "reviewDecision": "CHANGES_REQUESTED"}), original[1], original[3]],
            _snapshot(statusCheckRollup=[{"name": "Backend", "status": "COMPLETED"}]),
            _snapshot(isCrossRepository=True),
        ):
            with self.subTest(evidence=evidence):
                runner = mock.Mock(side_effect=[CANDIDATES, *evidence])
                self.assertNotEqual(_process(runner).action, "merge")

    def test_second_snapshot_can_stop_a_previously_eligible_merge(self) -> None:
        for changed in (
            _snapshot(headRefOid=RELEASE),
            _snapshot(baseRefOid=RELEASE),
            _snapshot(labels=[{"name": "hold"}]),
            _snapshot(statusCheckRollup=[]),
            _snapshot(mergeStateStatus="BLOCKED"),
        ):
            runner = mock.Mock(side_effect=[CANDIDATES, *_snapshot(), *changed])
            self.assertNotEqual(_process(runner).action, "merge")
            self.assertEqual(runner.call_count, 9)

    def test_dry_run_and_merge_refusal_never_label_or_publish_release(self) -> None:
        runner = mock.Mock(side_effect=[CANDIDATES, *_snapshot(), *_snapshot()])
        result = _process(runner, dry_run=True)
        self.assertEqual(result.action, "merge")
        self.assertIsNone(result.release_sha)
        self.assertEqual(runner.call_count, 9)
        runner.side_effect = [CANDIDATES, *_snapshot(), *_snapshot(), RuntimeError("head mismatch")]
        self.assertEqual(_process(runner).action, "defer")

    def test_only_confirmed_automated_merges_of_the_expected_head_get_receipts(self) -> None:
        for changed in (
            {"merged": False},
            {"head": {"sha": BASE}},
            {"base": {"ref": "other"}},
            {"merged_by": {"login": "human"}},
            {"merge_commit_sha": "bad\noutput=bad"},
        ):
            runner = mock.Mock(
                side_effect=[
                    CANDIDATES,
                    *_snapshot(),
                    *_snapshot(),
                    "",
                    json.dumps({**RECEIPT, **changed}),
                ]
            )
            result = _process(runner)
            self.assertEqual(result.action, "defer")
            self.assertIsNone(result.release_sha)

    def test_failed_label_does_not_hide_merge_or_lose_release_sha(self) -> None:
        runner = mock.Mock(
            side_effect=[
                CANDIDATES,
                *_snapshot(),
                *_snapshot(),
                "",
                json.dumps(RECEIPT),
                RuntimeError("label"),
            ]
        )
        result = _process(runner)
        self.assertEqual(result.release_sha, RELEASE)
        self.assertIn("label failed", result.reason)

    def test_incomplete_candidate_does_not_block_others_and_merge_ends_pass(self) -> None:
        candidates = json.dumps(
            [{"number": n, "author": {"login": "dependabot[bot]"}} for n in (6, 7, 8)]
        )
        runner = mock.Mock(
            side_effect=[
                candidates,
                RuntimeError("unavailable"),
                *_snapshot(),
                *_snapshot(),
                "",
                json.dumps(RECEIPT),
                "[]",
            ]
        )
        results = controller.process_repository(
            repository=REPOSITORY,
            required_checks=REQUIRED,
            runner=runner,
        )
        self.assertEqual([(n, d.action) for n, d in results], [(6, "defer"), (7, "merge")])

    def test_gh_process_errors_keep_diagnostics_without_a_real_command(self) -> None:
        with mock.patch("scripts.dependabot_merge_controller.subprocess.run") as run:
            for stdout, stderr, detail in (
                ("", "synthetic denial", "synthetic denial"),
                ("synthetic output", "", "synthetic output"),
                ("", "", "exit 1"),
            ):
                run.return_value = subprocess.CompletedProcess([], 1, stdout, stderr)
                with self.subTest(detail=detail), self.assertRaisesRegex(RuntimeError, detail):
                    controller.list_automerge_pull_numbers(repository=REPOSITORY)
            run.return_value = subprocess.CompletedProcess([], 0, CANDIDATES, "")
            self.assertEqual(controller.list_automerge_pull_numbers(repository=REPOSITORY), [7])

    def test_cli_writes_only_confirmed_squash_sha_and_redacted_summary(self) -> None:
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / "outputs"
            summary = Path(temporary) / "summary.md"
            with (
                mock.patch.dict(
                    os.environ,
                    {
                        "GITHUB_REPOSITORY": REPOSITORY,
                        "GITHUB_STEP_SUMMARY": str(summary),
                        "GITHUB_OUTPUT": str(output),
                    },
                ),
                mock.patch.object(controller, "process_repository") as process,
                mock.patch("sys.stdout", new_callable=StringIO),
            ):
                process.return_value = [(7, controller.Decision("merge", "dry-run"))]
                self.assertEqual(controller.main(["--dry-run"]), 0)
                self.assertTrue(process.call_args.kwargs["dry_run"])
                self.assertFalse(output.exists())
                process.return_value = [(7, controller.Decision("merge", "confirmed", RELEASE))]
                self.assertEqual(controller.main([]), 0)
                self.assertEqual(output.read_text(), f"release_sha={RELEASE}\n")
                self.assertIn("confirmed", summary.read_text())
                process.return_value = []
                os.environ["GITHUB_STEP_SUMMARY"] = ""
                self.assertEqual(controller.main([]), 0)

    def test_invalid_repo_rejected_before_github_access(self) -> None:
        with (
            mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": ""}),
            mock.patch("sys.stderr", new_callable=StringIO),
        ):
            self.assertEqual(controller.main([]), 2)
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.dependabot_merge_controller",
                "--repository",
                "invalid",
            ],
            cwd=Path(controller.__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("owner/name", result.stderr)
