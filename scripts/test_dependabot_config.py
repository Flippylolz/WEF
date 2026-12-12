"""Structural checks for committed Dependabot configuration."""

# ruff: noqa: D101, D102, PT009

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEPENDABOT = REPOSITORY_ROOT / ".github" / "dependabot.yml"


class DependabotConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = DEPENDABOT.read_text(encoding="utf-8")

    def test_version_and_required_ecosystems(self) -> None:
        self.assertRegex(self.raw, r"(?m)^version:\s*2\s*$")
        required = (
            ("package-ecosystem: npm", "directory: /"),
            ("package-ecosystem: uv", "directory: /apps/backend"),
            ("package-ecosystem: docker", "directory: /apps/backend"),
            ("package-ecosystem: docker", "directory: /apps/web"),
            ("package-ecosystem: docker", "directory: /infra/shell-coverage"),
            ("package-ecosystem: github-actions", "directory: /"),
            ("package-ecosystem: docker-compose", "directory: /infra"),
            ("package-ecosystem: docker-compose", "directory: /infra/e2e"),
        )
        for ecosystem, directory in required:
            pattern = rf"{re.escape(ecosystem)}\n\s+{re.escape(directory)}"
            self.assertRegex(self.raw, pattern, msg=f"missing {ecosystem} @ {directory}")

    def test_weekly_schedule_and_bounded_open_prs(self) -> None:
        self.assertEqual(self.raw.count("interval: weekly"), 8)
        self.assertEqual(self.raw.count("open-pull-requests-limit: 5"), 8)

    def test_patch_minor_groups_exclude_major(self) -> None:
        self.assertGreaterEqual(self.raw.count("applies-to: version-updates"), 5)
        self.assertGreaterEqual(self.raw.count("- minor"), 5)
        self.assertGreaterEqual(self.raw.count("- patch"), 5)
        self.assertNotRegex(self.raw, r"(?m)^\s*- major\s*$")

    def test_merge_controller_workflow_present_with_no_pr_checkout_of_head(self) -> None:
        workflow = REPOSITORY_ROOT / ".github" / "workflows" / "dependabot-merge.yml"
        self.assertTrue(workflow.is_file())
        text = workflow.read_text(encoding="utf-8")
        self.assertIn("ref: ${{ github.event.repository.default_branch }}", text)
        self.assertIn('workflows: ["CI"]', text)
        self.assertIn("types: [completed]", text)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", text)
        self.assertIn(
            "github.event.workflow_run.head_repository.full_name == github.repository", text
        )
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn("persist-credentials: false", text)
        self.assertNotIn("download-artifact", text)
        self.assertNotIn("pull_request_target", text)
        self.assertIn("cancel-in-progress: false", text)

    def test_controller_releases_only_confirmed_merges_through_automatic_gate(self) -> None:
        workflows = REPOSITORY_ROOT / ".github" / "workflows"
        controller = (workflows / "dependabot-merge.yml").read_text(encoding="utf-8")
        merge, release = controller.split("\n  release:\n")
        self.assertNotIn("actions: write", merge)
        self.assertIn("steps.controller.outputs.release_sha", merge)
        self.assertIn("needs.merge.outputs.release_sha != ''", release)
        self.assertIn("vars.AUTO_DEPLOY_ENABLED == 'true'", release)
        self.assertIn("actions: write", release)
        self.assertNotIn("checkout", release)
        self.assertIn("gh workflow run deploy-production.yml --ref main", release)
        self.assertIn('-f release_sha="$RELEASE_SHA" -f dependabot_merge=true', release)
        deploy = (workflows / "deploy-production.yml").read_text(encoding="utf-8")
        self.assertIn("\"${{ inputs.dependabot_merge }}\" == 'true'", deploy)
        self.assertIn("inputs.dependabot_merge && 'push' || github.event_name", deploy)


if __name__ == "__main__":
    unittest.main()
