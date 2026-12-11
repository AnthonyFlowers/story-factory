# 0059. Python orchestrator with one adapter per agent CLI

- Date: 2026-12-11
- Status: accepted
- By: owner (#55)

## Decision

1. `sf.py run` drives the loop in Python (`scripts/sflib/orchestrator.py`): intake and Jira pull, writer, four reviewers in parallel, at most one revision, approver, then the gate. `sf.py run` also takes `bug`, `spike`, `epic`, `refine`, `next`, `approve`, `rework`, `resume` and `children`, the words `/story` took.
2. Each role is one headless run of an agent CLI. An adapter in `scripts/sflib/harnesses/<name>.py` turns a role call into that CLI's command line: `claude` (Claude Code), `copilot` (GitHub Copilot CLI, also through `gh copilot`) and `agy` (Antigravity). Adding a CLI is adding one file with `BINS` and `argv(prompt, write, dirs, deny_read, model, skill)`.
3. The harness comes from `--harness`, else `agents.roles.<role>.harness` in the config, else the job's `harness` (set from `agents.harness` when the job is created). `agents.models.<harness>` and `agents.roles.<role>.model` pick the model; unset means the CLI's default. So one reviewer can run on another vendor's model.
4. Role prompts are in `agents/` at the repo root and name no harness. The prompt of a run is the role file, then `Job folder: <abs>. Repo root: <abs>.` and the task sentence. Agents keep no memory between runs: a revision or rework prompt tells the writer to read its current `story.json`.
5. Every run may write exactly one file, enforced by the CLI's own permission rules and not only by the prompt: Claude `--permission-mode dontAsk` with `Edit(<file>)` and `--restricted --strict-mcp-config` (no user settings, hooks, plugins or MCP servers; reads limited to the factory and the extra directories); Copilot `--allow-tool=write(<file>)`, file tools only, `--deny-tool=shell`, a write deny on each team repo and no temp folder; agy the Default agent mode with `permissions.allow: write_file(<file>)` and deny rules for the shell and MCP tools. Team repos are passed as read-only extra directories and `deny_read` paths as read deny rules; every path in a rule is the real path, because Copilot does not resolve a symlink in a rule. `sf.py settings` and `.claude/settings.local.json` are no longer needed and are removed. Role agents have no Skill tool, so `--add-dir` on a team repo cannot run a skill from it (0023's concern).
6. Jira: `jira.command` (an argv list with `{key}`) is run directly. Without it, `jira.skill` is invoked through the harness by the `jira-puller` role, which saves the raw output to a file. That works on Claude, where a skill carries its own allowed tools; Copilot and agy get no shell rule for it, because a shell for the one run that reads raw ticket text was judged too wide, so there the role needs `jira.command` or the `claude` harness. An output that is empty, starts with `ERROR:` or is Jira's REST error body, or a command that exits non-zero, is never saved as a ticket; the job is escalated.
7. The next review round is always the highest `round-N` folder plus 1, and `sf.py checks` refuses a round below an existing one. A rework puts the job back to `intake`, so a resumed run pulls any Jira key the note names; at `draft`, a job with rounds and `revisions_used` 0 gets the rework prompt. The approver must write `decision.md` in the current run.
8. `sf.py run` holds its claims as `<host>:<its own pid>`, so a run that died is taken over by the next one.
9. `/story` in Claude Code is a wrapper that starts `sf.py run`. The VS Code Copilot "lite" prompt is removed; Copilot is served by the `copilot` harness.

Supersedes 0044, 0045 and 0046 (the lite prompt), 0053 (rules for the skill as orchestrator), 0055 (the settings file) and the stage in 0039 (rework now resets to `intake`).

## Why

The owner wants the factory to run on GitHub Copilot CLI and Antigravity as well as Claude Code, and to take further agent CLIs without a redesign. An orchestrator written as a prompt depends on one tool's subagent features and repeats per tool; the 2026-12-11 review also found faults in that prompt logic (#37) and in what agents may write (#9, #38). A loop in code is the same for every CLI and is unit-tested with a fake harness.

## How to undo

Restore `.claude/skills/story/SKILL.md`, `.claude/agents/`, `scripts/sflib/settings.py` and `.github/prompts/story-lite.prompt.md` from the commit before this one, and delete `orchestrator.py`, `harnesses/` and `commands/run.py`.
