"""Merge verified Dependabot updates using default-branch policy and GitHub evidence."""

from __future__ import annotations

# ruff: noqa: C901, D101, D103, PLR0911, PLR0912, T201, TRY004
import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CHECKS_PATH = REPOSITORY_ROOT / ".github" / "dependabot-required-checks.json"
AUTOMERGE_LABEL = "automerge"
DEPENDABOT_LOGIN = "dependabot[bot]"
# gh GraphQL author.login uses app/dependabot. REST commit identities are GitHub logins.
DEPENDABOT_AUTHOR_LOGINS = frozenset({DEPENDABOT_LOGIN, "app/dependabot"})
ALLOWED_COMMITTERS = frozenset({DEPENDABOT_LOGIN, "web-flow"})
HOLD_LABELS = frozenset(
    {"hold", "on-hold", "blocked", "do-not-merge", "no-automerge", "do-not-automerge"}
)
SUCCESS_CHECK_STATES = frozenset({"SUCCESS", "SKIPPED", "NEUTRAL"})
SHA = re.compile(r"[0-9a-f]{40}")
# Match the entire machine-generated trailer. A new format requires manual review.
DEPENDENCY_TRAILER = re.compile(
    r"(?:- dependency-name: [^\n]+\n"
    r"  dependency-version: [^\n]+\n"
    r"  dependency-type: direct:(?:production|development)\n"
    r"  update-type: version-update:semver-(?:patch|minor)\n"
    r"(?:  dependency-group: [^\n]+\n)?)+"
    r"\.\.\.\n\nSigned-off-by: dependabot\[bot\] <support@github\.com>"
)
REVIEW_QUERY = """
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      headRefOid
      reviewThreads(first: 100) {
        nodes { isResolved }
        pageInfo { hasNextPage }
      }
    }
  }
}
"""
CommandRunner = Callable[[Sequence[str]], str]
DecisionAction = Literal["merge", "defer", "reject"]


@dataclass(frozen=True, slots=True)
class Decision:
    action: DecisionAction
    reason: str
    release_sha: str | None = None


@dataclass(frozen=True, slots=True)
class PullRequestSnapshot:
    state: str
    is_draft: bool
    base_ref: str
    base_oid: str
    head_ref: str
    head_oid: str
    same_repository: bool
    author_login: str
    labels: frozenset[str]
    mergeable: str
    merge_state: str
    reviews_clear: bool
    commits: tuple[dict[str, object], ...]
    checks: tuple[dict[str, object], ...]
    current_base: bool


def load_required_checks(path: Path) -> tuple[str, ...]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        msg = f"expected object in {path}"
        raise ValueError(msg)
    names = payload.get("required_check_names")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names):
        msg = f"required_check_names must be a non-empty string list in {path}"
        raise ValueError(msg)
    return tuple(names)


def _run_gh(args: Sequence[str], *, runner: CommandRunner | None = None) -> str:
    command = ["gh", *args]
    if runner is not None:
        return runner(command)
    completed = subprocess.run(command, check=False, capture_output=True, text=True)  # noqa: S603
    if completed.returncode != 0:
        detail = (
            completed.stderr.strip() or completed.stdout.strip() or f"exit {completed.returncode}"
        )
        msg = f"gh command failed: {' '.join(command)} ({detail})"
        raise RuntimeError(msg)
    return completed.stdout


def _direct_patch_minor(message: str) -> bool:
    """Require a single Dependabot trailer covering every dependency in the commit."""
    _, _, trailer = message.strip().partition("\n---\nupdated-dependencies:\n")
    return DEPENDENCY_TRAILER.fullmatch(trailer) is not None


def evaluate_candidate(
    pr: PullRequestSnapshot,
    *,
    required_checks: Sequence[str],
    repository: str,
) -> Decision:
    if pr.state != "OPEN":
        return Decision("reject", "pull request is not open")
    if pr.is_draft:
        return Decision("reject", "pull request is draft")
    if pr.base_ref != "main" or not pr.same_repository:
        return Decision("reject", "expected a same-repository pull request into main")
    if pr.author_login not in DEPENDABOT_AUTHOR_LOGINS:
        return Decision("reject", "author is not dependabot[bot]")
    if not pr.head_ref.startswith("dependabot/"):
        return Decision("reject", "head branch does not start with dependabot/")
    if HOLD_LABELS.intersection(label.casefold().replace(" ", "-") for label in pr.labels):
        return Decision("defer", "merge is on hold")
    if not pr.reviews_clear:
        return Decision("defer", "review or conversation resolution is outstanding")

    if not pr.commits or pr.commits[-1].get("sha") != pr.head_oid:
        return Decision("reject", "commit evidence does not cover the current head")
    for commit in pr.commits:
        if commit["author_login"] != DEPENDABOT_LOGIN:
            return Decision("reject", "commit author is not dependabot[bot]")
        if commit["committer_login"] not in ALLOWED_COMMITTERS or not commit["verified"]:
            return Decision("reject", "commit is not verified from an allowed bot")
        if not _direct_patch_minor(str(commit["message"])):
            return Decision("reject", "missing or ineligible direct patch/minor metadata")

    if not pr.current_base:
        return Decision(
            "defer", "head does not include current main; waiting for Dependabot rebase"
        )

    for required in required_checks:
        matches = [check for check in pr.checks if check.get("name") == required]
        if not matches:
            return Decision("defer", f"required check {required!r} is missing on head")
        for check in matches:
            state = _status_state(check)
            if state != "SUCCESS":
                return Decision("defer", f"required check {required!r} is {state}")
    for check in pr.checks:
        state = _status_state(check)
        if state not in SUCCESS_CHECK_STATES:
            return Decision("defer", f"check {check.get('name')!r} is {state}")

    if pr.mergeable != "MERGEABLE" or pr.merge_state != "CLEAN":
        return Decision("defer", "mergeability is not clean")
    return Decision("merge", f"eligible to squash-merge into {repository}@main")


def _status_state(check: Mapping[str, object]) -> str:
    return str(
        check.get("conclusion") or check.get("state") or check.get("status") or "PENDING"
    ).upper()


def _as_mapping(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return {str(key): item for key, item in value.items()}
    return {}


def _reviews_clear(repository: str, number: int, head: str, runner: CommandRunner | None) -> bool:
    owner, _, repo = repository.partition("/")
    response = json.loads(
        _run_gh(
            [
                "api",
                "graphql",
                "-f",
                f"query={REVIEW_QUERY}",
                "-f",
                f"owner={owner}",
                "-f",
                f"repo={repo}",
                "-F",
                f"number={number}",
            ],
            runner=runner,
        )
    )
    pull = response["data"]["repository"]["pullRequest"]
    threads = pull["reviewThreads"]
    return (
        pull["headRefOid"] == head
        and threads["pageInfo"]["hasNextPage"] is False
        and all(thread["isResolved"] is True for thread in threads["nodes"])
    )


def fetch_pull_request(
    number: int,
    *,
    repository: str,
    runner: CommandRunner | None = None,
) -> PullRequestSnapshot:
    view_raw = _run_gh(
        [
            "pr",
            "view",
            str(number),
            "--repo",
            repository,
            "--json",
            (
                "number,state,isDraft,isCrossRepository,baseRefName,baseRefOid,headRefName,headRefOid,"
                "author,labels,mergeable,mergeStateStatus,reviewDecision,statusCheckRollup"
            ),
        ],
        runner=runner,
    )
    view = json.loads(view_raw)
    head = view["headRefOid"]
    base = view["baseRefOid"]
    if view["number"] != number or not SHA.fullmatch(head) or not SHA.fullmatch(base):
        msg = "invalid pull request identity"
        raise ValueError(msg)
    commits_payload = json.loads(
        _run_gh(
            ["api", f"repos/{repository}/pulls/{number}/commits?per_page=100"],
            runner=runner,
        )
    )
    commits: tuple[dict[str, object], ...] = tuple(
        {
            "sha": item["sha"],
            "author_login": _as_mapping(item["author"]).get("login"),
            "committer_login": _as_mapping(item["committer"]).get("login"),
            "verified": item["commit"]["verification"]["verified"] is True,
            "message": item["commit"]["message"],
        }
        for item in commits_payload
    )
    reviews_clear = view["reviewDecision"] in (None, "", "APPROVED") and _reviews_clear(
        repository, number, head, runner
    )
    compare = json.loads(
        _run_gh(
            ["api", f"repos/{repository}/compare/main...{head}"],
            runner=runner,
        )
    )
    return PullRequestSnapshot(
        state=view["state"],
        is_draft=view["isDraft"] is not False,
        base_ref=view["baseRefName"],
        base_oid=base,
        head_ref=view["headRefName"],
        head_oid=head,
        same_repository=view["isCrossRepository"] is False,
        author_login=str(_as_mapping(view["author"]).get("login")),
        labels=frozenset(item["name"] for item in view["labels"]),
        mergeable=view["mergeable"],
        merge_state=view["mergeStateStatus"],
        reviews_clear=reviews_clear,
        commits=commits,
        checks=tuple(_as_mapping(check) for check in view["statusCheckRollup"]),
        current_base=(
            compare["base_commit"]["sha"] == base
            and compare["behind_by"] == 0
            and compare["ahead_by"] == len(commits)
        ),
    )


def list_automerge_pull_numbers(
    *, repository: str, runner: CommandRunner | None = None
) -> list[int]:
    raw = _run_gh(
        [
            "pr",
            "list",
            "--repo",
            repository,
            "--base",
            "main",
            "--state",
            "open",
            "--limit",
            "1000",
            "--json",
            "number,author",
        ],
        runner=runner,
    )
    return [
        int(item["number"])
        for item in json.loads(raw)
        if _as_mapping(item.get("author")).get("login") in DEPENDABOT_AUTHOR_LOGINS
    ]


def merge_pull_request(
    number: int,
    *,
    head_oid: str,
    repository: str,
    runner: CommandRunner | None = None,
) -> Decision:
    _run_gh(
        [
            "pr",
            "merge",
            str(number),
            "--repo",
            repository,
            "--squash",
            "--delete-branch",
            "--match-head-commit",
            head_oid,
        ],
        runner=runner,
    )
    receipt = json.loads(_run_gh(["api", f"repos/{repository}/pulls/{number}"], runner=runner))
    sha = receipt["merge_commit_sha"]
    if (
        receipt["merged"] is not True
        or receipt["head"]["sha"] != head_oid
        or receipt["base"]["ref"] != "main"
        or _as_mapping(receipt["merged_by"]).get("login") != "github-actions[bot]"
        or not SHA.fullmatch(sha)
    ):
        return Decision("defer", "could not confirm an automated merge of the verified head")
    try:
        _run_gh(
            [
                "api",
                "--method",
                "POST",
                f"repos/{repository}/issues/{number}/labels",
                "-f",
                f"labels[]={AUTOMERGE_LABEL}",
            ],
            runner=runner,
        )
    except RuntimeError:
        return Decision("merge", f"squash-merged at {sha}, receipt label failed", sha)
    return Decision("merge", f"squash-merged at {sha}", sha)


def _process_candidate(
    number: int,
    *,
    repository: str,
    required_checks: Sequence[str],
    runner: CommandRunner | None,
    dry_run: bool,
) -> Decision:
    first = fetch_pull_request(number, repository=repository, runner=runner)
    decision = evaluate_candidate(first, required_checks=required_checks, repository=repository)
    if decision.action != "merge":
        return decision

    # Refetch eligibility after every potentially slow validation call.
    second = fetch_pull_request(number, repository=repository, runner=runner)
    if (second.head_oid, second.base_oid) != (first.head_oid, first.base_oid):
        return Decision("reject", "head or base SHA changed before merge")
    decision = evaluate_candidate(second, required_checks=required_checks, repository=repository)
    if decision.action != "merge":
        return decision
    if dry_run:
        return Decision("merge", f"dry-run would merge at {second.head_oid}")
    return merge_pull_request(
        number, head_oid=second.head_oid, repository=repository, runner=runner
    )


def process_repository(
    *,
    repository: str,
    required_checks: Sequence[str],
    runner: CommandRunner | None = None,
    dry_run: bool = False,
) -> list[tuple[int, Decision]]:
    results: list[tuple[int, Decision]] = []
    for number in list_automerge_pull_numbers(repository=repository, runner=runner):
        try:
            decision = _process_candidate(
                number,
                repository=repository,
                required_checks=required_checks,
                runner=runner,
                dry_run=dry_run,
            )
        except (RuntimeError, ValueError, KeyError, TypeError):
            decision = Decision("defer", "GitHub refused the operation or evidence was incomplete")
        results.append((number, decision))
        if decision.release_sha:
            # main has moved. Wait for fresh Dependabot heads before the next merge.
            break
    return results


def write_step_summary(results: Sequence[tuple[int, Decision]], path: Path | None) -> None:
    lines = ["## Dependabot merge controller", ""]
    if not results:
        lines.append("No open Dependabot pull requests into main.")
    for number, decision in results:
        lines.append(f"- PR #{number}: **{decision.action}** — {decision.reason}")
    text = "\n".join(lines) + "\n"
    print(text)
    if path is not None:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repository",
        default="",
        help="owner/name repository (defaults to GITHUB_REPOSITORY)",
    )
    parser.add_argument(
        "--checks-file",
        type=Path,
        default=DEFAULT_CHECKS_PATH,
        help="path to required check-name allowlist JSON",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    repository = args.repository or os.environ.get("GITHUB_REPOSITORY", "")
    if not repository or "/" not in repository:
        print("repository must be set as owner/name", file=sys.stderr)
        return 2

    required = load_required_checks(args.checks_file)
    results = process_repository(
        repository=repository,
        required_checks=required,
        dry_run=args.dry_run,
    )
    summary = (
        Path(os.environ["GITHUB_STEP_SUMMARY"]) if os.environ.get("GITHUB_STEP_SUMMARY") else None
    )
    write_step_summary(results, summary)
    for _, decision in results:
        if decision.release_sha and (output := os.environ.get("GITHUB_OUTPUT")):
            with Path(output).open("a", encoding="utf-8") as handle:
                handle.write(f"release_sha={decision.release_sha}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
