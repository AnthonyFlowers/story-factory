# AGENTS.md: working on story-factory itself

story-factory is a "factory" that writes Jira stories. `sf.py run` drives it and calls an
agent CLI (Claude Code, GitHub Copilot CLI or Antigravity) for each role. This file covers
changing the factory, not running it.

## Rules

- Tests: `python3 -m unittest discover -s tests -v`.
- Python 3.9 stdlib only. No pip installs, no network, no `match` statement, and
  use `from __future__ import annotations`.
- The CLI is `python3 scripts/sf.py`. It is a thin dispatcher; each subcommand lives
  in `scripts/sflib/commands/<name>.py` and exposes `register(subparsers)`.
- Each agent CLI adapter lives in `scripts/sflib/harnesses/<name>.py` and exposes `BINS`
  and `argv`.
- Role prompts live in `agents/`. They must not name a harness, its tools or its models.
- Never commit anything under `factory/jobs/` (except `.gitkeep`), nor
  `factory/backlog.md`, `factory.config.json` or `templates/local/` (except `.gitkeep`).
- Fixtures are dummy data only, using the project key `DEMO` and the repo name
  `accounts-api`. Never put real company, customer, employee or work data in this repo.
- Every agent writes exactly one file.
- Install the pre-commit hook with `git config core.hooksPath scripts/hooks`.

## Working an issue

Work on the factory is tracked as GitHub issues (`docs/agents/issue-tracker.md`, labels in
`docs/agents/triage-labels.md`). Open work lives nowhere else: no TODO lists in the docs.

1. Read the issue. Done when every acceptance criterion is something you can verify; if one
   is not, ask on the issue and stop.
2. Work in your own git worktree beside the repo (`../story-factory-wt-N`), on a branch
   `N-short-slug` off `origin/main`. Several agents can then work on different issues at once.
3. Build it, failing test first wherever logic changes. Done when every acceptance criterion
   holds and has a test or a recorded manual check, and the tests pass.
4. A choice the issue did not settle gets a decision record in `docs/decisions/` (next number,
   plus a line in its README).
5. Commit with `Closes #N` in the message. Rebase on `origin/main`, run the tests on the
   result, merge into `main` (fast-forward) and push. Then remove the worktree and the branch.
   Open a pull request instead only when the owner asks for one.

Cite issues as `#N` in commits. `docs/steps/` holds the specs of the finished initial build
(steps 01 to 08); new work is an issue, not a new step file.
