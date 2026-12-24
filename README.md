# Awesome Agent Workflows

Run a workflow from the repository root with locally installed Dagu, OpenCode,
and authenticated GitHub CLI:

```sh
make validate
make run WORKFLOW=workflows/latest-issue-resolution.yml
make run WORKFLOW=workflows/issue-resolution.yml DAGU_FLAGS='--params issue_id=42'
make run WORKFLOW=workflows/select-model-tiers.yml
```

`select-model-tiers` probes the configured OpenCode candidates in economy,
balanced, and premium order, then publishes the first usable model for each tier
as step outputs (`economy`, `balanced`, and `premium`).

`issue-resolution` resolves one given open issue. `latest-issue-resolution` is a
thin wrapper that picks the newest open issue and runs `issue-resolution` on it;
both run manually, without a schedule, in the target
checkout (this repository by default). The wrapper finds `issue-resolution.yml`
next to itself, so start it by file path (Dagu does not follow symlinks for sub-DAGs).
`issue-resolution` creates a sibling worktree named
`<checkout>-issue-<number>` on branch `issue/<number>`. Before fixing, a planning
step investigates the issue and publishes an `Implementation plan` issue comment
with background and goals, scope and constraints, a KISS approach, detailed tasks
for a junior fixer, risks, acceptance criteria, a Definition of Done, automated
validation commands, and a final manual E2E acceptance checklist. The fixing step
checks the plan against the code, runs automated checks followed by real-system
manual E2E acceptance without mocks, and records evidence, checklist results,
and deviations. Unmet criteria or missing test prerequisites block completion.
Plan, implementation, and CI issue comments carry hidden
`<!-- issue-resolution:plan -->`, `<!-- issue-resolution:implementation -->`, and
`<!-- issue-resolution:ci -->` markers; PR review comments use
`<!-- issue-resolution:review -->`. Downstream agents read raw comment bodies to
find these handoffs and check them against the current code and PR head.
The workflow removes the worktree and branch after
verifying the PR was merged. The checkout's parent directory
must be writable. Run it from the checkout you want to target.

To work on a GitHub repository instead, pass `repo`. The workflow first clones it
with `gh` (private repos work with your login) into the per-run Dagu work
directory and runs there (both workflows accept `repo`):

```sh
make run WORKFLOW=workflows/latest-issue-resolution.yml DAGU_FLAGS='--params repo=owner/name'
```

`issue-resolution-skillified` is an experimental, skill-driven alternative. It clones the
target repository into the per-run Dagu directory, uses Dagu's native
`git.worktree.add` to create a separate sibling Git worktree on a unique issue
branch from the repository's default branch, and
runs all five OpenCode stages (plan, implement, validate, review/repair and CI repair) in that
worktree, in that order; review and repair of the local diff happen before the PR is created. Each stage declares its skills natively through `with.skills` on
`harness.run`; Dagu installs the pinned upstream skills into the worktree's
`.agents/skills` (plus `.agents/.dagu-skill-*` metadata) and the workflow
excludes them from Git. It selects model tiers using `select-model-tiers.yml`
and opens a PR only after independent validation and review.
Start the workflow by file path so its sibling selector can be found.
Local Markdown reports remain the agent handoffs; the workflow publishes copies
as GitHub comments using `--body-file` with the existing plan, implementation,
CI and review markers and a new `<!-- issue-resolution:validation -->` marker.
Each comment identifies its run branch; validation and review comments include
the corresponding HEAD. Reports must exclude secrets and private host details.

Data flow: (1) Dagu outputs and params carry control values only (models,
branch, base, base commit, worktree path, `PR_URL`), produced by native or exec
steps, never by agents. (2) Agent deliverables are files in the per-run
`evidence/` directory, outside the worktree and never committed: `plan.md`,
`implementation.md`, `validation.md`, `review.md`, `ci-repair.md`, plus the
`issue.json` input snapshot. Each report must start with its heading
(`# Plan`, ...) and the plan and validate stages must leave the worktree clean.
An agent's chat reply is never used as data because it can contain narration.
(3) Verified facts: publishing requires `validated.sha` and `reviewed.sha` to equal git `HEAD`;
finishing requires `reviewed.sha` to be an ancestor of `HEAD` (later CI-fix commits are
covered by CI, not re-reviewed) and the last CI gate verdict (`ci-state.json`) to be
`ready` for the exact final `HEAD`. PR head, branch, base and merge state are re-checked via `gh`; gates never
trust report text. Handshake files are `ci-state.json`/`repair-blocked.md`
(`pr-gate`), `pr-url` (breadcrumb for the failure handler) and
`result.json`/`outcome.json`.

```sh
make run WORKFLOW=workflows/issue-resolution-skillified.yml DAGU_FLAGS='--params "repo=owner/name issue_id=42"'
```

Quote the whole `--params` value; unquoted, Dagu treats the workflow path as a parameter.

A CI gate (the `pr-gate` sub-DAG in the same file) waits up to two hours for the
PR's checks, runs the CI-repair agent when they fail (up to three rounds) and
fails the run when the PR is blocked. A repository with active Actions workflows
but no checks on the PR branch counts as blocked; one without any CI is accepted
once the PR is clean and mergeable.

The premium tier is unused. Stage assignments are fixed in the workflow, which takes the model for each
tier from the selector's published outputs. Skills are pinned to full commit SHAs
(PIV: `coleam00/skills`, Superpowers: `obra/superpowers`, Sentry's iterate-pr:
`getsentry/skills`); review upstream content before changing a revision, since
pinning makes downloads repeatable but does not establish trust. A missing skill
or unreachable revision fails the stage before the agent starts. Skills are
instructions in the prompt, not a permission allowlist.

| Stage | Model tier | Skills |
| --- | --- | --- |
| Plan | balanced | `piv-plan-implementation` |
| Implement | economy | `piv-implement`, `test-driven-development` |
| Validate | balanced | `piv-validate`, `verification-before-completion` |
| Review/repair | balanced | `piv-review-pr`, `verification-before-completion` |
| CI repair | balanced | `iterate-pr`, `systematic-debugging` |

Review/repair runs before the PR exists, on the local diff against the base, for at most
three rounds; a review repair invalidates previous attestations and requires a fresh
session to approve the unchanged HEAD. The review report is posted on the PR once it
is created. After the PR exists, Dagu owns the single CI loop (`repeat_policy`, at most
up to three re-checked repairs; the fourth gate run only checks, so a failure there is blocked and fails the run). Bot review
findings are out of scope.
A green, mergeable PR skips the repair agent. Pending CI is polled for up to
10 minutes per gate invocation, not treated as a code failure. Failed checks,
merge conflicts and a required base update are repairable. The gate checks the
exact remote HEAD, the PR rollup, paginated REST check runs and commit statuses.
When all three sources report no checks for two minutes, no CI was previously
observed during the run, and the repository has no active GitHub Actions
workflows, record `no-checks` rather than claiming green CI. Even then GitHub
must report MERGEABLE and CLEAN. Active workflows with missing checks, API
errors, unknown states, human approval gates and unresolved failures block
progress. CI agents distinguish introduced failures from inherited failures,
transient infrastructure issues and missing prerequisites; they report external
blockers rather than masking them. Terminal blockers end
repetition but fail the post-loop gate.

The default `auto_merge=false` leaves the reviewed PR open. Set
`auto_merge=true` to request squash merge only after the same live readiness
checks pass and the final HEAD matches the remote PR. Merge
queues are not supported by this conservative path. Successful runs verify the exact remote PR head,
remove their local worktree (with its installed skills) with `git.worktree.remove`,
and remove the disposable clone. An open PR keeps its remote branch;
a merged PR's remaining branch is deleted only with a lease against the verified
HEAD. Failed runs preserve their local checkout
and evidence under the run directory, subject to Dagu retention. The parent
records `outcome.json` (delivered, merged or blocked) with the PR URL and
available reason or head; consult Dagu logs for other failures.

Requires Dagu 2.31.1 or newer, Python 3.9+, Git, jq, gh, the local OpenCode CLI
and authenticated OpenCode providers. Dagu provisions the Node.js needed to
install GitHub skills itself (network access to GitHub and the npm registry is required).
Sentry's bundled scripts additionally use `uv`; the skill documents a `gh`
CLI fallback. The DAG's deterministic gate does not require `uv`. The
selector currently probes all three tiers. Validation and review SHA files are
agent attestations, not a substitute for independent CI. A worktree isolates
Git changes, not credentials or host access: use a trusted target repository,
reviewed skill revisions, restricted credentials and an isolated runner. The
workflow is experimental until validated with Dagu 2.31.1 and exercised on a
controlled issue; do not enable auto-merge until that succeeds. Existing linked
open PRs are rejected rather than overwritten; this version does not yet support
resuming them or guarantee same-issue exclusion across concurrent runs. Dagu enforces both iteration limits; prompts restrict each agent to one repair
batch per execution. Worktree isolation is not a security sandbox.

Run the offline readiness-gate tests (also run in GitHub Actions) with
`python3 -m unittest discover -s tests -v`. These exercise the embedded gate
using simulated Git/GitHub responses, without inference or repository changes.
They do not replace a controlled end-to-end run.

`multi-repo-prompt` runs any prompt in a fresh worktree of each listed repo, up to
two at a time. `repos` holds one `owner/name` per line; each repo is handled by
`repo-prompt`, which clones it into `~/.cache/repo-task/<owner>/<name>` if missing,
fetches, adds a worktree on `branch` off the default branch, runs the prompt with
OpenCode, and removes the worktree and local branch afterwards (success or
failure). Dagu runs no handlers on cancel, so a cancelled run leaves its worktree
until the next run on that repo and branch removes it first. Publish anything worth keeping (commit, push, PR) in the prompt.
The prompt is a plain Dagu param; `multi-repo-prompt` escapes quotes and backslashes
before handing it to `repo-prompt` (Dagu does not), so any prompt text survives intact. Start it by file path so the sibling
`repo-prompt.yml` is found (Dagu does not follow symlinks for sub-DAGs):

```sh
dagu start workflows/multi-repo-prompt.yml --params 'repos="owner/a
owner/b" prompt="Update all dependencies to latest and open a PR." branch=chore/update-deps'
```

Agent steps use OpenCode with the model configured in the workflow and normal
permission checks. Planning uses `github-copilot/gpt-6.1-sol`; implementation,
PR publication, CI repair, review, and merging use `openai/gpt-6-luna`.
Authenticate both model providers locally before running.
Prompts state their purpose, inputs, instructions, and output
after a brief worktree context. Markdown publication uses temporary UTF-8 files
with `gh --body-file`, not inline shell arguments. Agent timeouts are 1 hour for
planning and review, 4 hours for implementation, 2 hours for CI repair, and
15 minutes for PR publication and merging. Failed runs retain unfinished
worktrees for recovery. The enclosing runner must allow the required runtime;
the six agent-step limits total 8.5 hours before other steps or retries.


## Re-triaging issues awaiting information

Issues labeled `needs-info` are excluded from normal batch triage.
After providing the requested information, a human removes the
`needs-info` label to make the issue eligible again. Comments alone
do not trigger re-triage. Issues awaiting information must not retain
the `triaged` label.

The existing three-month `needs-info` expiry policy remains in effect.
