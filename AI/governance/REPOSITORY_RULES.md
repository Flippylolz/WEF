# Repository and Change Rules

## Repository

- Canonical repository: `https://github.com/Flippylolz/WEF`.
- Current visibility: public (verified through the GitHub repository API on 2026-08-26).
- Default branch: `main`.
- The repository is initialized and `main` is the active default branch.
- Raw exports, media, databases, generated import reports containing source data, Telegram sessions, and secrets must never be committed.

[ADR-023](../decisions/adr/ADR-023-enforce-main-branch-protection.md) supersedes the original private-plan limitation in ADR-017. GitHub branch protection was enabled on public repository branch `main` on 2026-09-02. The active [Protect main ruleset](https://github.com/Flippylolz/WEF/rules/22217876), verified through the GitHub API on 2026-09-05, now enforces the pull-request, conversation, strict-check, linear-history, force-push, and deletion gates, with an owner bypass. Squash merging remains repository policy even though GitHub currently allows all three merge methods.

## Branch policy

Every feature or independently reviewable change uses its own branch and pull request. Do not combine unrelated features in one branch.

Allowed branch patterns:

- `feat/<task-id>-<short-description>` for product features.
- `spike/<short-description>` for time-boxed architecture/dependency/research proofs with explicit exit criteria.
- `bugfix/<task-id>-<short-description>` for non-emergency defects.
- `hotfix/<short-description>` for production emergencies.
- `doc/<short-description>` for documentation-only changes.
- `chore/<short-description>` for tooling and maintenance.
- `dependabot/**` for GitHub-managed dependency updates.

Examples:

- `feat/E4-T1-map-geojson`
- `spike/backend-architecture-dependencies`
- `bugfix/E3-T3-geocode-bounds`
- `hotfix/api-startup`

Rules:

- Branch from the latest `main` when the task has no open dependency. Under [ADR-018](../decisions/adr/ADR-018-ordered-stacked-pull-requests.md), a dependent task branches from its immediate upstream task branch and targets that branch until the parent merges.
- Keep a branch scoped to one task/feature.
- Rebase or update from `main` before merge when required checks are strict.
- Merge through a pull request; do not push ordinary work directly to `main`.
- Use squash merge so one reviewed feature becomes one main-branch commit.
- Delete merged branches automatically.
- Never force-push `main`.

## Epic worktree cleanup

After an epic is marked `done` and its pull requests are merged, clean up every
worktree and local branch created for that epic. Before removal, verify that each
worktree has no uncommitted changes and that each branch has no unpushed or
unmerged work; preserve and hand off anything still needed instead of forcing its
deletion. Remove merged remote branches when automatic deletion did not do so,
prune stale worktree metadata, and leave the primary checkout on the latest
`main`.

## Ordered stacked pull requests

Do not pause approved implementation merely because an upstream pull request awaits review:

1. Verify the dependent task's spike and implementation-plan approvals.
2. Record a `stacked` dependency gate with each upstream task, branch, pull request, and head commit.
3. Branch from the immediate upstream task branch.
4. Open the child pull request against that branch so the diff contains only the child task.
5. Continue the stack in dependency order; never combine two task scopes in one branch.
6. When a parent merges, retarget/rebase its direct child to the parent's new base and rerun required checks.
7. Merge from the bottom/base of the stack upward. A child cannot be completed or merged while any dependency is not `done`.

Required CI and the repository's merge requirements apply to every PR in the stack. No separate per-PR owner merge request is needed under the standing authorization below. Stacking does not change acceptance or completion standards.

## `hotfix/` exception

`hotfix/*` is the emergency exception to the normal feature branch category and review timing, not an automatic way for any contributor to skip safety controls.

- Only the repository owner may authorize an emergency exception to the procedural policy.
- A hotfix still uses a `hotfix/*` branch and pull request whenever GitHub is operational.
- Run lint and relevant tests before merge whenever the production incident allows it.
- If the owner uses an administrator exception, record the incident/reason in the pull request, deploy the smallest possible change, and run the full pipeline immediately after merge.
- Any failed post-merge check requires an immediate follow-up fix or rollback.

`hotfix/**` is not excluded from CI with a workflow condition. The owner uses the separately audited manual deployment path when an emergency exception is genuinely required.

To keep administrator exceptions owner-only on a personal repository:

- Keep repository admin access limited to the owner.
- Give collaborators only the minimum read/triage/write/maintain role they need.
- Do not grant collaborators or GitHub Apps administrator/write authority unless a later decision names and justifies it.

## Enforced `main` policy and CI check names

GitHub's active `Protect main` ruleset enforces these controls under [ADR-023](../decisions/adr/ADR-023-enforce-main-branch-protection.md):

- Require changes through pull requests.
- Require zero approving reviews while the owner is the sole maintainer; revisit this setting before granting another maintainer write access.
- Require all review conversations to be resolved.
- Require strict status checks against the latest `main`.
- Block force pushes.
- Block branch deletion.
- Require linear history.

Procedural rules additionally require squash merges and an audit trail plus post-merge CI for owner emergency exceptions. GitHub currently allows squash, merge, and rebase methods; agents must select squash.

Expected CI check names must remain stable for scripts/manual review. Add them only after each workflow has run at least once:

- `Backend`
- `Frontend and contract`
- `Repository safety`
- `Runtime images`
- `Coverage badge`

Checks may be introduced incrementally while the applications are scaffolded, but no implemented component may merge without its lint/type/test/build checks.

## Pull-request rules

The owner grants standing merge authorization for every pull request, including feature, fix, documentation, tooling, and dependency PRs. Once all required CI checks have completed successfully on the current head and the merge requirements below are satisfied, an agent may merge without another owner request or confirmation. This supersedes the former per-PR explicit-merge-request rule; [AD-047](../workflow/AUTONOMOUS_DECISIONS.md#ad-047-authorize-every-pr-to-merge-after-green-ci) records the owner instruction.

Before merging:

- Confirm the PR is open, non-draft, conflict-free, and has no explicit owner hold.
- Verify every required check listed above exists on the current head and has completed with `success`. Pending, failing, cancelled, missing, skipped, or neutral required checks do not count as green CI.
- Ensure the head includes the latest target branch, all review conversations are resolved, and any platform-required reviews are satisfied. Zero approving reviews are currently required.
- Merge stacked PRs in dependency order after the task dependency gate is satisfied.
- Refetch the PR head and checks immediately before squash-merging with `gh pr merge <number> --squash --delete-branch --match-head-commit <verified-sha>`. If the head or base changes, revalidate before merging. Do not use `--admin` for an ordinary merge.

Standing merge authorization does not approve new implementation scope or replace spike, implementation-plan, acceptance, or deployment requirements. The Dependabot controller retains its additional eligibility rules below. Agent-managed dependency PRs may use the same standing merge authorization as other PRs.

GitHub native auto-merge is available and enabled for this repository (`allow_auto_merge: true`, verified through the GitHub API on 2026-09-05). For a PR that satisfies the scope, dependency, and owner-hold requirements, agents may opt in while CI is running:

```text
gh pr merge <number> --auto --squash --delete-branch --match-head-commit <head-sha>
```

This queues the PR; GitHub performs the merge only after its required checks and other merge gates pass. Enabling auto-merge needs no additional per-PR owner confirmation. Unattended Dependabot merges use the separate controller below.

Each pull request must:

- Reference one authoritative task in the [epic registry](../epics/README.md) or state why it is unplanned.
- Explain user impact and technical risk.
- Include a test plan and migration/deployment notes when relevant.
- Update affected documents under `AI/`.
- Contain no raw dataset, media, credentials, private session, or generated sensitive report.
- Pass every required check before ordinary merge.

Review should verify:

- Scope matches the branch/task.
- Tests cover behavior and failure cases.
- API/schema changes remain compatible or have a migration plan.
- Deployment changes preserve rollback and existing server workloads.
- Logs, fixtures, and public responses do not leak source contacts or secrets.

## CI and deployment event rules

CI runs for pull requests, including ordered stacks targeting an ancestor branch.
PR CI and the main release invoke the same exact-SHA verification workflow.
The release performs main-push verification; a second main-push CI run is omitted.
Coverage publishing follows a successful main-push release.

The suites run in separate jobs and Makefile targets. Backend branch-aware coverage requires pytest `--cov-fail-under=100` across the complete package and handwritten migrations, with independent 100% floors for every executable file. Frontend Vitest coverage requires 100% of lines, branches, functions and statements per file, including unimported runtime source. The frontend inventory also measures its build entry points and the backend-owned owner map asset. Generated contracts, test infrastructure and the narrowly documented unreachable React ref guards/initial no-op are excluded; runtime modules cannot be excluded to meet the target. `check_quality_gates.py` rejects weakened frontend metrics, removal of per-file enforcement, a narrowed source list or an expanded exclusion allowlist. The Coverage badge job requires a 100% minimum for each report and never uses a combined threshold; frontend verification and critical-file checks independently enforce 100%. See [coverage scope and progress](../quality/COVERAGE.md) for remaining operational and build scope toward repository-wide 100%.

Operational Python measures all handwritten behavior across `scripts`, omitting
only unit-test, proof and browser-runner drivers. `make quality-gates` invokes its
coverage target; global line/branch coverage and all 56 executable files independently
require 100% in Repository safety CI, including real subprocess entrypoints.
Policy faults reject lower/missing floors, a narrowed source/branch inventory or
expanded omissions. See [complete operational Python evidence](../quality/OPERATIONS_COMPLETE_COVERAGE.md).
Runtime shell independently requires 100% lines in every one of its eleven files,
including the sourced deployment helper and Certbot hook. `make quality-gates`
runs the isolated behavioral/coverage target, and Repository safety publishes its
report. Missing/ambiguous/unexecuted scripts, invalid counters, weakened floors
and source/exclusion drift fail validation. The owner's enforced repository-wide
goal is 100% across every included inventory. Documentation, generated/declarative
assets and test/proof drivers remain excluded as recorded in the
[runtime shell evidence](../quality/RUNTIME_SHELL_COVERAGE.md) and canonical scope.
The host collector and deployment payload semantics are measured Python helpers;
[embedded deployment evidence](../quality/EMBEDDED_DEPLOYMENT_COVERAGE.md) records
their contracts and the build/test infrastructure boundary.

Deployment does not run for:

- Feature, fix, docs, chore, hotfix, or Dependabot branch pushes.
- Pull-request events.
- Forks.
- Failed CI.

The release workflow listens for pushes to `main` and explicit workflow
dispatches. Its push filter is

```yaml
on:
  push:
    branches:
      - main
```

The deployment job's associated-PR check remains defense in depth for branch protection and fails closed after an administrator bypass or other direct push. An owner-authorized hotfix uses the separately audited manual path.

The deploy job additionally:

- Depends on complete shared verification, both inspected image builds, and the
  runtime proof for their exact digests, or validated equivalent evidence from a
  successful trusted exact-SHA main-push release.
- Reconstructs complete production configuration from GitHub Actions variables/secrets, transfers it to mode-0600 temporary files, validates it, and atomically activates it on every deploy; it does not depend on paid environment-review protection.
- Uses the `wef-production` concurrency group with `cancel-in-progress: false`
  for the entire deployment job. Different SHAs may verify/build concurrently;
  per-SHA workflow concurrency prevents duplicate preparation. Source ancestry
  and a host-locked current-state guard prevent stale activation.
- Builds/pulls images identified by commit SHA/digest.
- Receives no production secret in pull-request workflows.
- Verifies through the GitHub API that the pushed SHA is associated with a merged pull request targeting `main`; an unassociated direct push builds/tests but does not deploy automatically.

[E7-T4](../epics/E7-production-delivery/tasks/E7-T4-implement-health-verification-and-rollback.md) completed the health-gated rollback rehearsal. `AUTO_DEPLOY_ENABLED=true` was verified through the GitHub repository API on 2026-08-26, so a tested `main` commit associated with a merged pull request proceeds through automatic deployment; manual dispatch remains available for an explicit SHA.

## Dependabot

Add `.github/dependabot.yml` for every committed dependency ecosystem:

- npm in `apps/web`.
- Python/uv metadata and `uv.lock` in `apps/backend`.
- Docker images in their actual Dockerfile directories.
- Docker Compose images in `infra` and `infra/e2e`.
- GitHub Actions in `/`.

Policy:

- Check weekly.
- Open security updates as soon as GitHub provides them.
- Group compatible patch/minor development updates by ecosystem.
- Keep a bounded open-pull-request limit.
- Do not group major runtime/framework upgrades with routine updates.
- Group the Vitest runner and `@vitest/*` tooling together, including major
  upgrades, because the coverage provider must match the runner version.
- Pin GitHub Actions to full commit SHAs; Dependabot updates those pins through reviewed pull requests.

Dependabot creates update PRs. Under [AD-055](../workflow/AUTONOMOUS_DECISIONS.md#ad-055-record-automated-dependabot-merges-with-a-service-label),
the controller evaluates open Dependabot PRs into `main` without waiting for a label.
The `automerge` label is a service receipt. Its presence, absence and author have
no effect on eligibility. Agent-managed dependency PRs follow the standing
authorization and merge requirements above.

`.github/workflows/dependabot-merge.yml` runs after successful same-repository
Dependabot PR CI, on a 15-minute schedule and by manual dispatch on `main`.
All runs share one concurrency group with cancellation disabled. The controller
checks out only the default branch and reads fresh GitHub evidence. It never
checks out PR code, runs a dependency or consumes PR artifacts with write access.
Keep PR testing unprivileged. Scope controller permissions to the merge, receipt,
status checks and release handoff.

All of the following must hold for an unattended merge.

1. The PR is open, non-draft, from this repository into `main`. Its author is
   `dependabot[bot]` or the GitHub CLI form `app/dependabot` and the head branch
   starts with `dependabot/`.
2. The complete, nonempty commit list ends at the current head. Every commit has
   a verified signature, GitHub author `dependabot[bot]` and GitHub committer
   `dependabot[bot]` or `web-flow`. Display names cannot substitute for GitHub
   identities. A human-authored commit requires a clean Dependabot branch.
3. The structured `updated-dependencies` trailer in each verified commit classifies
   every update as a direct production or development patch/minor. Major,
   indirect, incomplete and unrecognized updates require manual review. PR text
   and branch names cannot authorize an update.
4. The head includes the current `main`. Stale or diverged branches must wait
   for Dependabot to rebase and rerun CI.
5. Every check in `.github/dependabot-required-checks.json` exists on the current
   head with explicit `SUCCESS`. Missing results, `SKIPPED` and `NEUTRAL` do not
   satisfy a required check. Pending, failed, cancelled, timed out, stale,
   action-required and unknown results on any check block merging.
6. GitHub reports clean mergeability, all review threads are resolved, required
   reviews are satisfied and there is no owner hold. Apply `hold` to pause
   unattended merging. The controller also respects `on-hold`, `blocked`,
   `do-not-merge`, `no-automerge` and `do-not-automerge`, ignoring case
   and treating spaces as hyphens.

Immediately before merging, refetch the full evidence and require the same base
and head. Use the protected squash command without an administrator override.

```text
gh pr merge <number> --squash --delete-branch --match-head-commit <verified-sha>
```

Record each evaluation in the workflow summary. After GitHub confirms the
Actions bot merged the expected head into `main`, add `automerge` to that PR and
emit the verified squash SHA for release. A receipt failure remains visible in
the summary. Stop after one confirmed merge so remaining branches can refresh.
Dry runs perform no writes. GitHub branch protection independently enforces the
strict pull-request, conversation and required-check gates under ADR-023.

GitHub suppresses push workflows for merges performed by `GITHUB_TOKEN`.
When automatic deployment is enabled, a separate job with only Actions write
permission dispatches the release workflow for the verified squash SHA with
`dependabot_merge=true`. That path rechecks the associated merged PR and
`AUTO_DEPLOY_ENABLED` through the same gate as a push to main.

## Ownership and administrator-exception audit

- The GitHub repository owner is the only intended administrator-exception authority.
- Exceptions are for production emergencies and repository bootstrap only.
- Every exception must leave a GitHub audit trail and a linked explanation.
- An exception does not waive post-merge CI, deployment health checks, or rollback requirements.
- Routine dependency updates, documentation, and “small” fixes are not emergencies.

## Completed bootstrap sequence

The repository was established in this order:

1. Initialize the local repository with the existing `AI/` documentation and safety ignore files.
2. Add `origin` as `git@github.com:Flippylolz/WEF.git`; SSH is the preferred Git transport.
3. Create and push the initial `main`.
4. Add CI workflows and follow branch/pull-request rules manually.
5. Enable squash merge, auto-delete branches, vulnerability alerts, and Dependabot version/security updates.
6. Add the scheduled label/check/commit-gated Dependabot merge controller.
7. Build the main-only GHCR/SSH deployment workflow, prove E7-T4 rollback, and enable automatic deployment.

Protection and native auto-merge are part of the current repository baseline. Auto-merge is opt-in per pull request and never bypasses the pull-request, conversation, strict-check, or linear-history gates. No approving review is required while the owner is the sole maintainer. The custom Dependabot controller remains authoritative for its unattended-merge eligibility and must satisfy the protected-branch rules. The cancelled workflow candidate remains recorded as historical traceability in [E1-T5](../epics/E1-repository-developer-foundation/proposed-tasks/E1-T5-configure-protected-main-governance.md); ADR-023 records the later unplanned owner-directed configuration.
