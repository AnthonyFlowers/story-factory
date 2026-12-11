# story-factory

A "factory" that writes Jira stories. A Python command, `sf.py run`, calls a writer
agent that produces a `story.json`, four reviewers that check it, and an approver that
marks it READY or NEEDS-HUMAN. Each agent is one headless run of an agent CLI: Claude
Code, GitHub Copilot CLI or Antigravity. Nothing is ever written to Jira. This repo holds
dummy data only (Jira project `DEMO`, repo `accounts-api`); config, backlog, jobs and
local templates are gitignored.

Python 3.9+ standard library only.

## Setup

```bash
cp factory.config.example.json factory.config.json   # then edit paths and set agents.harness
git config core.hooksPath scripts/hooks              # pre-commit guard
python3 scripts/sf.py doctor                         # should print OK
```

`agents.harness` is `claude`, `copilot` or `agy`. `doctor` prints a `WARN:` line when a configured agent CLI is not on PATH.

## Running

```bash
python3 scripts/sf.py run "<idea>"              # new story
python3 scripts/sf.py run bug "<text>"          # new bug
python3 scripts/sf.py run spike "<question>"    # new spike
python3 scripts/sf.py run refine DEMO-101       # rewrite an existing ticket as a reviewed story
python3 scripts/sf.py run epic "<idea or KEY>"  # epic breakdown, then child jobs (see Epics)
python3 scripts/sf.py run next                  # first unchecked item of factory/backlog.md
python3 scripts/sf.py run approve ID            # owner signs off a needs-human job
python3 scripts/sf.py run rework ID "<note>"    # send a finished job back to the writer
python3 scripts/sf.py run resume ID             # continue a job from its recorded stage
python3 scripts/sf.py run children EPIC_ID      # run the children of an epic
```

`--harness NAME` after `run` uses another agent CLI for every role of that run.

A run takes several minutes: it calls the writer, four reviewers in parallel, the writer again at most once, and the approver. It prints one line per step, each starting with the job id: `created`, `pulled KEY`, `writer: ...`, `round N: invest=PASS ac=CHANGES ...`. The last line is `ready` with the path of `story.md` (pasting it into Jira is manual) or `needs-human` with the gate reasons and the questions for the owner. `BUSY ID <who> <time>` and exit 3 mean another run holds the job. Each agent run is logged in `agents.log` in the job folder.

In Claude Code, `/story ...` (`.claude/skills/story/SKILL.md`) is a wrapper that starts the same command; `/story render ID` starts `sf.py render ID`.

## Harnesses

| Name | CLI it needs on PATH |
|---|---|
| `claude` | Claude Code (`claude`) |
| `copilot` | GitHub Copilot CLI (`copilot`, or `gh` with `gh copilot`) |
| `agy` | Antigravity (`agy`) |

The harness of an agent run is the first of: `--harness`, `agents.roles.<role>.harness`, the job's `harness` (set from `agents.harness` when the job is created), `agents.harness`. The model is `agents.roles.<role>.model`, else `agents.models.<harness>`, else the CLI's default. So one reviewer can run on another CLI: `"roles": {"reviewer-security": {"harness": "copilot"}}`.

Every agent run may write exactly one file. The CLI's own permission rules enforce it:

- `claude`: `--permission-mode dontAsk` with the allow rules Read, Grep, Glob and `Edit(<file>)`, plus `--restricted --strict-mcp-config`, so the run reads only the factory folder and the team repos and loads none of the user's settings, hooks, plugins or MCP servers.
- `copilot`: `--allow-tool=write(<file>)`, file tools only (`--available-tools`), `--deny-tool=shell`, a write deny on every team repo, and no access to the temp folder.
- `agy`: `--settings` with the Default agent mode, `permissions.allow` of `write_file(<file>)` and `edit_file(<file>)`, and deny rules for the shell and MCP tools.

Team repos and team docs are passed as extra read-only folders, and `deny_read` paths as read deny rules. All three were checked with real runs on 2026-12-11 ([report](docs/test-reports/2026-12-11-harness-runs.md)).

Team repos and team docs are passed as extra directories (`--add-dir`), and `deny_read` paths as read deny rules. `sf.py run` also checks that the file was written.

To add a harness, add one file `scripts/sflib/harnesses/<name>.py`. Its name is then a valid `--harness` value. The CLI `mycli` and its flags below are made up:

```python
BINS = ("mycli",)   # the harness is installed when one of these is on PATH


def argv(prompt, write, dirs, deny_read, model, skill):
    """The command for one headless run that may write only the file `write`."""
    a = ["mycli", "--print", prompt, "--allow-write", write]
    for d in dirs:
        a += ["--add-dir", d]
    for d in deny_read:
        a += ["--deny-read", d]
    if model:
        a += ["--model", model]
    return a   # `skill` is None for a role agent; for the Jira pull it names the skill to allow
```

## Jira

The factory only reads Jira. There are two ways to pull a ticket:

- `jira.command`: an argv list with `{key}`, for example `["python3", "scripts/jira_stub.py", "{key}"]`. `sf.py run` runs it and reads the ticket from its output. When it is set, `jira.skill` is not used.
- `jira.skill`: the name of the owner's skill, `pull-jira-ticket`. The `jira-puller` role invokes it through the agent CLI as `pull-jira-ticket <ISSUE-KEY>` and saves the output unchanged. This works with the `claude` harness, where a skill brings its own allowed tools. Copilot CLI and agy do not approve a command that a skill runs, so with those use `jira.command`, or run only this role on Claude: `"roles": {"jira-puller": {"harness": "claude"}}`. `sf.py doctor` warns about this.

`scripts/jira_stub.py` and the `pull-jira-ticket-stub` skill are test doubles that serve dummy `DEMO` tickets from `tests/fixtures/jira`.

- **Key:** matches `^[A-Z][A-Z0-9_]+-[0-9]+$`.
- **Success:** the issue as JSON or markdown. All three shapes are accepted:
  the factory's own JSON (`schemas/jira-ticket.schema.json`), raw Jira REST JSON
  (`{"key": ..., "fields": {...}}`, ADF descriptions flattened), or markdown.
- **Failure:** an output that is empty or starts with `ERROR:` is never saved as a ticket; the job goes to `needs-human`. A saved file that starts with `ERROR:` does not count as pulled.
- **Saved as:** `context/jira/<KEY>.json` when the output parses as JSON, else `.md`.
- **Factory side:** `sflib.jira.normalize()` maps the three shapes. The factory reads
  `key`, `issue_type`, `summary`, `description`, `acceptance_criteria`, `parent_key` and
  `links[].key`; the rest is passed through to the writer as context.

```bash
python3 scripts/jira_stub.py DEMO-101 [--format json|md]
python3 scripts/sf.py jira-keys ID    # keys still to pull for a job
```

`jira-keys` seeds from `job.jira_key` and keys in the idea and `rework-*.md`, follows
parent and links up to `jira.follow_links` hops, and never exceeds `jira.max_tickets`.
A key found in free text counts only when its project is `jira.project_key` or in
`jira.projects`; when neither is set, every key in free text counts.

## Agents, checks and gate

Seven role prompts live in `agents/`: `story-writer`, `reviewer-invest`, `reviewer-ac`, `reviewer-tech`, `reviewer-security`, `story-approver` and `jira-puller`. They name no harness. The prompt of a run is the role file, then `Job folder: <abs job dir>. Repo root: <abs factory root>.` and a task sentence. Agents keep no memory between runs.

```bash
python3 scripts/sf.py checks ID --round N     # snapshot story.json to round-N/, write round-N/checks.md
python3 scripts/sf.py verdict FILE            # parse a review or decision: "PASS flags=pii,auth" or "INVALID <reason>"
python3 scripts/sf.py gate ID [--apply]       # escalation floor: "OK" or "HUMAN: <reasons>"
python3 scripts/sf.py escalate ID --why TEXT  # write a NEEDS-HUMAN decision.md and set the stage
python3 scripts/sf.py human ID                # print the "## For the human" section of decision.md
```

Only flags in `escalation.always_human` (default `pii`, `auth`, `payments`, `regulatory`) that the security reviewer puts on its `FLAGS:` line force NEEDS-HUMAN; the writer's flags are hints, and open questions and assumptions are rendered, not blocking. The gate reads the round recorded in `job.json` and adds the reason `round-mismatch` when it is 0 or differs from the highest `round-N` folder. When no repos or team docs are configured, source and API existence checks are SKIPPED.

## Lower-level commands

`sf.py run` uses these itself. They are for inspection and repair.

```bash
python3 scripts/sf.py new-job --type story --idea "..."   # prints the job id
python3 scripts/sf.py job ID --stage review --round 1
python3 scripts/sf.py list
python3 scripts/sf.py validate path/to/story.json
python3 scripts/sf.py render ID_OR_PATH
python3 scripts/sf.py brief ID                            # (re)write brief.md
python3 scripts/sf.py config                              # print the resolved config as JSON
python3 scripts/sf.py claim ID [--force] [--who TEXT]     # CLAIMED ID, or BUSY ID <who> <time> and exit 3
python3 scripts/sf.py release ID
python3 scripts/sf.py backlog claim                       # LINE<TAB>TYPE<TAB>TEXT of the first "- [ ]" item, or nothing
python3 scripts/sf.py backlog done LINE ID
```

A claim keeps two runs off one job. `sf.py run` holds its claims as `<host>:<its own pid>`; `new-job` and `claim` default to the nearest ancestor process that is not a shell. A claim whose process on this host is gone is taken over by the next run. `gate --apply` and `escalate` release the claim. The backlog is `factory/backlog.md` (gitignored, copied from `factory/backlog.example.md` on first use) and is locked with `flock`.

## Dashboard

```bash
python3 scripts/sf.py dashboard [--port 8765]   # http://127.0.0.1:8765/dashboard.html, loopback only
```

Read-only board of `factory/jobs/` that polls every 2 s. It needs no network. `--jobs-dir DIR` serves a
folder holding `dashboard.html` and `jobs/`; `python3 tests/make_demo_jobs.py DIR` builds one with fake jobs.

## Epics

`python3 scripts/sf.py run epic "<idea or KEY>"` drafts and reviews an epic breakdown like any other job. When it is READY (or after `run approve EPIC_ID`), `sf.py run` runs `spawn-children` itself, prints the child jobs and stops. Then run the children with `python3 scripts/sf.py run children EPIC_ID`. Start it in several terminals for parallel runs: each run claims one child at a time with `next-child` until none are left. Or run a single child with `run resume CHILD_ID`.

```bash
python3 scripts/sf.py spawn-children EPIC_ID        # REF<TAB>JOB_ID per child, in dependency order; idempotent; leaves children unclaimed
python3 scripts/sf.py next-child EPIC_ID [--who T]  # claim and print the next child id, or print nothing when none is left
python3 scripts/sf.py epic-status EPIC_ID [--apply] # one line per child, then ALL-DONE ready=N needs-human=M, or RUNNING
```

`spawn-children` needs the epic at stage `ready`, or `needs-human` with `approved_by` `human`; it rejects unknown `depends_on` refs and cycles. `next-child` prefers children whose siblings are all done, then the lowest `order`. `epic-status --apply` sets the epic to `ready`, or to `needs-human` with `gate_reasons: ["children-need-human:<ids>"]`, once every child is terminal; it is safe to run from several runs. A child's `brief.md` gets a `## Parent epic` section.

## Testing

`docs/TESTING.md` is the manual test plan for the target machine (real Jira, real team repos). After each test, check the job with `sf.py check-job`:

```bash
python3 scripts/sf.py check-job ID [--allow-running]   # OK / FAIL lines, then RESULT: PASS|FAIL (exit 0|1)
python3 scripts/sf.py check-job --manifest             # before testing: hash every configured repo and team-docs file
python3 scripts/sf.py check-job --manifest --compare   # after testing: OK manifest unchanged
```

The unit tests need no agent CLI:

```bash
python3 -m unittest discover -s tests -v
```

## Docs

- [docs/design.md](docs/design.md): architecture, schemas, state machine, agents, escalation rules.
- [agents/](agents/): the role prompts, one file per role.
- [docs/steps/](docs/steps/): the steps 01 to 08 of the finished initial build, each a standalone spec.
- [docs/decisions/](docs/decisions/README.md): one file per decision, numbered, with why and how to undo.
- Open work is tracked in [GitHub issues](https://github.com/AnthonyFlowers/story-factory/issues); the rules are in [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md) and `AGENTS.md`.
