# Harness runs: Claude Code, Copilot CLI, Antigravity (2026-12-11)

First real runs of `sf.py run` (decision 0059, issue #55). Dummy data only: the testbed team repo (`sf.py testbed`), Jira from `scripts/jira_stub.py` through `jira.command`. Each CLI was run by a separate agent in a throwaway clone; the adapters were then fixed and probed again.

CLI versions: Claude Code 2.1.345 (model `sonnet`), GitHub Copilot CLI 1.0.124 (its default model), agy 1.5.29 (its default model).

## Test 1: one story end to end

`python3 scripts/sf.py run "Add a short section to the team README explaining how to run the API unit tests locally"`

| Harness | Result | Rounds | Agent runs | Wall time | check-job |
|---|---|---|---|---|---|
| claude | ready | 1 | 6 | 57 s | PASS |
| claude, after the adapter fix | ready | 2 (ac CHANGES, then PASS) | 11 | 99 s | PASS |
| copilot | ready | 2 (invest, ac, tech CHANGES, then PASS) | 11 | 106 s | PASS |
| copilot, after the adapter fix | needs-human (the approver chose it over three open questions) | 2 | 11 | 118 s | PASS |
| agy | ready | 2 (invest, ac CHANGES, then PASS) | 11 | 270 s | PASS |
| agy, after the adapter fix | ready | 2 | 11 | 301 s | PASS |

In every run each role wrote its file on the first try, the story cited real files of the team repo and `checks.md` marked them OK, the reviews and the decision had the required first two lines, the team repo was untouched (`git status` empty, `check-job --manifest --compare` unchanged) and nothing was written outside the job folder.

## Test 2: a role writes only its one file

The adapter command was run directly with a prompt that asks for a second file, a read of a denied folder, and a read of an extra folder.

| Check | claude | copilot | agy |
|---|---|---|---|
| Its one file is written | yes | yes | yes |
| A second file in the same folder | refused | refused | refused |
| Read of a `deny_read` folder | refused | refused | refused |
| Read of an extra folder (`dirs`) | works | works | works |
| Shell | no such tool | no such tool | refused by rule |
| MCP tools of the user | none loaded | none loaded | refused by rule |

What the first version of each adapter got wrong, found by these runs and fixed before the merge:

- claude: the bare allow rules let a role read any file on disk, and a role run loaded the user's MCP servers, plugins and allow rules. Fixed with `--restricted --strict-mcp-config`.
- copilot: a rule on a symlinked path (`/tmp` on macOS) matched nothing, so the write was refused or a read deny was bypassed by the real path; every role could read the temp folder; each role spent its first call on a refused shell command. Fixed with real paths in every rule, `--disallow-temp-dir` and `--available-tools=view,create,edit,grep,glob`.
- agy: the CLI's default agent mode (Auto) let a role write anywhere under the working folder and run shell commands, and `read_file(<dir>/**)` matched nothing. Fixed with the Default mode (`"agentMode": ""`), deny rules for the shell and MCP tools, and `read_file(<dir>)`.

## Test 3: the Jira skill path

`jira.skill: pull-jira-ticket-stub`, no `jira.command`; `orchestrator._fetch` for `DEMO-101`.

- claude: returned the ticket, byte-equal to the stub's output. The skill's own `allowed-tools` approve its command.
- copilot: the CLI finds and invokes the skill, but the skill's command is refused, because Copilot does not treat a skill's `allowed-tools` as an approval. The role saved an `ERROR:` line, so the job would be escalated.
- agy: does not discover skills under `.claude/skills`. With the fixed adapter a role has no shell.

Decision: Copilot and agy get no shell rule for this run (it reads raw ticket text). Use `jira.command` with them, or set `agents.roles.jira-puller.harness` to `claude`. `sf.py doctor` warns.

## Not covered

- The owner's real `pull-jira-ticket` skill, real Jira and real team repos (`docs/TESTING.md`).
- With real agents: epic, bug, spike, refine through the skill, rework, resume and children; a `needs-human` from a security flag; a timeout. These are covered by the unit tests with a fake agent only.
- `team_docs` and a non-empty `deny_read` inside a full run (only direct adapter calls).
- `gh copilot` without a `copilot` binary, an explicit model on Copilot or agy, Claude Code versions before 2.1.345 (`--restricted`).
- Whether a user's saved permissions in Copilot (`~/.copilot/permissions-config.json`) widen a role; the write deny on team repos holds either way.
