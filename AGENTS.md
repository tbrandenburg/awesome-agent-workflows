# awesome-agent-workflows agent guidelines

## Introduction

This is a repository collecting valuable [DAGU](https://docs.dagu.sh) based agentic workflows.

## Guidelines

- Keep the structure of `README.md` - only add or update information in `README.md` if it fits into its structure
- Keep workflows self-contained, simple, portable and human readable - good example:
  ```yaml
    ...
    - id: merge_and_notify
      depends: [review_pr]
      action: harness.run
      with:
        prompt: |
          Work only in ${params.worktree_path} on ${params.branch}.
          Merge remotely; do not switch branches, use --delete-branch, or remove the worktree.
          Check GitHub issue #${params.issue_id} and its linked PR #${env.PR_ID} and its PR comments. Raise non-duplicate GitHub
          issues for unresolved high-priority review findings, failing CI, or merge blockers.
          Merge when required checks pass and no blocking findings remain.
  
    - id: worktree_head
      depends: [merge_and_notify]
      action: exec
      with:
        command: git
        args: [rev-parse, HEAD]
      output: WORKTREE_HEAD
    ...
  ```
- Always check DAGU latest best-practices before adding features or workflows
- When authoring, validating, or operating DAGU workflows, consider using the
  `dagu` skill for its current workflow-specific guidance.
- In case of changes: Do not make it more complicated, but try it simpler and smarter and in a state-of-the-art way - actively pursue elegant solutions instead of highly sophisticated and specific solutions - robustness and reliability through simplicity

## Language and portability policy

- Prefer declarative Dagu YAML for orchestration, dependencies, conditions,
  loops, retries, sub-DAGs, and outputs. Use native actions for processes,
  filesystem operations, Git, and other supported operations.
- Use `action: exec` with an explicit argument array rather than a shell
  command string when invoking external tools. Treat input values as data,
  not executable script text.
- Use Dagu's embedded `js.run` for small, deterministic transformations
  (JSON, lists, strings, dates). Keep input separate from script text.
  Do not require Node.js or external JavaScript packages.
- Avoid introducing Bash, PowerShell, external jq, sed, grep, or new
  programming languages into production workflows. Prefer native output
  capture and `outputs.write` to writing output files from scripts.
- Keep existing complex Python utilities where they are clearer or safer
  than a rewrite. Python remains supported for tests and validation tools.
  Platform-specific installation and test fixtures may use other languages
  when genuinely needed; keep these exceptions isolated and documented.
- Prefer Dagu's native YAML workflow tests for new declarative behavior,
  retaining real-runtime integration tests for end-to-end contracts.
- Run validation and all applicable tests on Linux and Windows. A passing
  definition validation alone does not establish runtime portability.
  Migrate existing shell-heavy workflows incrementally, preserving error
  handling, cleanup, and side-effect boundaries. Do not copy from legacy
  workflows without explicit permission.

## Privacy and repository portability

- Keep tracked documentation and workflows generic. Do not add personal names,
  account handles, email addresses, private repository names or URLs, local
  workspace/home paths, or other identifying details.
- Prefer parameters, environment variables, and placeholders over embedding
  repository-specific values. Keep operational examples portable; include
  server paths only when needed to explain the configured DAGU instance.
- Exception: the testing guidance may name `tbrandenburg/playground` as the
  designated repository for temporary test issues or pull requests.

## DAGU server registration and sub-workflows

- Keep each workflow's canonical YAML in this repository's `workflows/` directory.
- Register workflows in the shared server by symlinking each repository YAML
  into `/var/lib/dagu/dags/` (or the configured DAG directory). Use an absolute
  target so the server reads the canonical repository copy:
  ```sh
  repo_path=/absolute/path/to/repository
  dagu_dags_dir=/var/lib/dagu/dags
  name=example.yml
  test ! -e "$dagu_dags_dir/$name" && test ! -L "$dagu_dags_dir/$name"
  ln -s "$repo_path/workflows/$name" "$dagu_dags_dir/$name"
  ```
- If a workflow calls a sub-DAG, register that child YAML too, and ensure the
  `dag:` reference matches its server-visible DAG name. Edit only the repository
  copy; do not maintain a second independent YAML under the server DAG directory.
- Before creating a link, inspect the destination. Never overwrite an existing
  file or symlink without preserving it. Verify the link target with
  `readlink -f`, then use Dagu MCP `dagu_read` targets `dags` and `dag_spec` to
  confirm registration and inspect the loaded definition.
- A local Dagu CLI may point at a different DAG directory than the shared
  server. Check the CLI context/configuration before using `dagu ls` as evidence
  about the MCP-connected instance.
- Do not assume a valid YAML file or a registered parent proves that a
  symlinked sub-DAG resolves. Test the child call on the target server with a
  controlled, harmless input. If the parent skips the child because there is
  no eligible input, the sub-DAG call remains untested.
- Dagu server behavior can vary by configuration/version. Record observed
  results as evidence for the tested instance, not as a universal guarantee.
- Symlinked DAGs are only discovered when the server enables
  `dag_discovery.symlinks` in its config. Find the server's real home via its
  process `DAGU_HOME`; the local CLI may default to a different home.
- Keep instance-specific lists (for example repositories to iterate over) out of
  this repository: define them as a `consts:` entry in the server's base config
  (`$DAGU_HOME/base.yaml`, inherited by all DAGs) and reference them from a thin
  wrapper DAG via `${consts.NAME}`. Back up `base.yaml` before editing it.
  `dagu validate` with a different home warns that such a const is unknown;
  validate with `DAGU_HOME=<server home>` or verify through Dagu MCP.
- Multi-line const values can be passed to child DAGs as params. Pass them
  as structured action inputs instead of interpolating them into scripts.

## Multi-repository worktree runs

- Choose only repositories the user authorized and use a read-only prompt for
  smoke tests (for example, report repository, branch, HEAD, default branch, and
  worktree path; explicitly forbid file changes, commits, pushes, and PRs).
- Before running, inspect the workflow's clone/cache paths and check for an
  existing worktree or local branch with the requested branch name. Use a
  unique temporary branch; do not let stale-worktree cleanup remove unrelated
  user work.
- Verify each child run's `ensure_clone`, `default_branch`, `worktree`,
  `run_prompt`, and exit-handler results. After completion, inspect each clone
  to confirm the temporary worktree and branch were removed and no files were
  changed.

## Testing

Use native Dagu tests (`dagu test tests/`) as the default. Keep test cases
in `tests/*.test.yaml` referencing the canonical workflow file; mock external
actions and child DAGs explicitly. Run pure transformations for real and
assert resolved calls, outputs, failure paths and skipped steps. Do not use
catch-all mocks to hide newly introduced external actions.

Keep integration tests for real nested sub-DAG execution, exact parameter
round trips, CLI execution and actual deadlines that native mocks cannot
establish. Store reusable fixture workflows and synthetic command responses
under `tests/fixtures/`; stage them in isolated temporary directories. Do
not modify the production workflow to accommodate tests. Run both native and
integration suites on Linux and Windows.

For live smoke tests, use `tbrandenburg/playground` for temporary issues or
pull requests and clean them up after testing.
Before running billable inference perform DAGU validation and, where supported,
a workflow-specific dry-run.

After any repository change, running `make validate` is mandatory. This target
checks every `.yml` and `.yaml` workflow in `/workflows` using Dagu, continues
checking the remaining files after an error, and returns a
nonzero status if a workflow fails. Fix or explicitly report failures before
claiming completion; never skip a workflow or suppress errors to pass the gate.

## Lessons Learned

- 2026-12-21: Pitfall: A mocked `dagu test` and a subagent claim hid that `file.write` fails on an existing file; only the live run caught it. Prevention rule/countermeasure: Run one live playground smoke test before declaring a new action usage correct; check the action's docs for overwrite defaults.
- 2026-12-21: Pitfall: A Python test imported PyYAML, present locally but not on the Windows CI runner, so only CI failed. Prevention rule/countermeasure: Use only the standard library in tests, or declare the dependency in CI before adding an import.
- 2026-12-21: Pitfall: A spike judged agent stdout a clean report from runs that never narrated; the live run included pre-tool narration. Prevention rule/countermeasure: Spike with a tool-using task on the real workflow before converting a channel; keep agent deliverables in files.
- 2026-12-21: Pitfall: A test creating git commits passed locally but failed on CI, which has no git identity. Prevention rule/countermeasure: Pass `-c user.name -c user.email` to every git command that writes objects, and run the suite with `HOME=/nonexistent GIT_CONFIG_GLOBAL=/dev/null` before pushing.
