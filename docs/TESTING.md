# Manual test plan (target machine)

Run this on the target machine with real Jira and real team repos. Nothing here writes to Jira or to a team repo. Do not paste ticket content into this file, a commit or a chat outside the approved tools.

Every test starts the factory with `python3 scripts/sf.py run ...` from the factory folder. In Claude Code, `/story ...` starts the same command. A run takes several minutes.

## 1. Setup

1. Clone the factory somewhere that is not inside a team repo: `git clone git@github.com:AnthonyFlowers/story-factory.git` (or the HTTPS URL). Then `cd story-factory`.
   - Expect: a clean `git status`.
2. `python3 --version`.
   - Expect: 3.9 or newer.
3. `cp factory.config.example.json factory.config.json` and edit it (the file is gitignored):
   - `agents.harness`: the agent CLI that is installed on the target machine, one of `claude`, `copilot` or `agy`.
   - `repos`: one entry per team repo, with an absolute `path`, a `name`, `openapi` (paths relative to the repo; use JSON files, YAML contracts are SKIPPED by the checks), `docs` and `notes`.
   - `team_docs`: the shared handbook or standards folders, absolute paths.
   - `deny_read`: absolute paths of repos the factory must not read.
   - `jira.command` or `jira.skill` (section 2). `jira.project_key`: your project key. `jira.projects`: other project keys whose tickets may be named in an idea or a rework note.
4. `python3 scripts/sf.py doctor`.
   - Expect: `OK`. A `WARN: harness <name>: none of ... is on PATH` line means the configured agent CLI is not installed or not on PATH: fix that first, or every run stops with `harness <name>: <cli> is not installed`.
5. `git config core.hooksPath scripts/hooks`.
6. `python3 -m unittest discover -s tests`.
   - Expect: all tests pass.
7. `python3 scripts/sf.py check-job --manifest`.
   - Expect: `manifest written: N files`. It hashes every file under every repo and team-docs path (skipping `.git` and `node_modules`) into `factory/jobs/.manifest.json`. Do this before every test session.

## 2. Wiring the real pull-jira-ticket

There are two ways. Use `jira.command` if the ticket can be fetched by a command; else use `jira.skill`.

1. With a command: set `jira.command` to an argv list in which `{key}` stands for the issue key, for example `["<your command>", "{key}"]`. Run that command by hand with a real key.
   - Expect: the ticket on standard output. Factory JSON, raw Jira REST JSON (`{"key":..., "fields":{...}}`) and markdown are all accepted. A failure must print nothing, or text that starts with `ERROR:`. `sf.py run` runs the command itself from the factory folder; no agent is involved. When `jira.command` is set, `jira.skill` is not used.
2. With the skill: leave `jira.command` out and set `jira.skill` to `pull-jira-ticket`. Make the skill available to the configured agent CLI as a user-level skill, for example `~/.claude/skills/pull-jira-ticket/` for Claude Code. Never copy it into the factory repo. `pull-jira-ticket-stub` (in `.claude/skills/`) is for tests only.
   - The `jira-puller` role runs the skill through the configured agent CLI in a headless run and saves its output. That run cannot answer a prompt, so the CLI must be able to run the skill headless.
   - Verified so far: `docs/test-reports/` holds one report, the Claude Code smoke test of 2026-10-13. It ran the earlier skill orchestrator, in which a headless Claude Code session pulled the stub ticket through its Skill tool. No report covers the `jira-puller` role under `sf.py run`, on any CLI. Treat it as unverified.
3. Check the wiring with test 2 (section 4).
   - Expect: the ticket is saved under `context/jira/`. If the pull fails, the job stops at `needs-human` with the reason `escalated: Jira pull failed for <KEY>: ...`; `agents.log` in the job folder has the output of the agent run. If the skill cannot run headless, use `jira.command`.

## 3. Test 1: a first single story

1. `python3 scripts/sf.py run "<a small real idea>"`.
   - Expect, in order: a job folder `factory/jobs/NNN-slug/` is created and claimed; the Jira pull loop runs (only if the idea names keys); the writer drafts `story.json`; four reviewers run in parallel into `round-1/`; at most one revision (`round-2/`); the approver writes `decision.md`; the gate sets `ready` or `needs-human`. The run prints one line per step and ends with a `ready` or `needs-human` line.
2. Look at the job folder.
   - Expect: `job.json`, `brief.md`, `story.json`, `story.md`, `decision.md`, `agents.log`, `round-N/{story.json,checks.md,review-invest.md,review-ac.md,review-tech.md,review-security.md}`.
3. `python3 scripts/sf.py list`.
   - Expect: one row with the final stage.
4. Open the dashboard (section 7).
   - Expect: the job sits in a terminal column.
5. Paste `story.md` into a scratch Jira issue (a test project, not a real one). Record whether headings, bold and lists converted.
   - Expect: unknown. This is unverified.
6. `python3 scripts/sf.py check-job <id>`.
   - Expect: `OK` lines and `RESULT: PASS`. Any `FAIL <check>: <detail>` line names the broken invariant.

## 4. Test 2: refine an existing ticket

1. `python3 scripts/sf.py run refine <KEY>` for a real ticket of moderate size.
   - Expect: `context/jira/` holds the ticket plus its parent and linked tickets (up to 1 hop and 8 tickets). `job.json` has `jira_key` set. `story.md` has a "Changes from the original ticket" section.
2. `python3 scripts/sf.py check-job <id>`.
   - Expect: `RESULT: PASS`.

## 5. Test 3: an epic with parallel children

1. `python3 scripts/sf.py run epic "<KEY or idea>"`.
   - Expect: the breakdown is written and reviewed like a story. When it is ready (or after `python3 scripts/sf.py run approve <id>`), the run creates the child jobs, prints one line per child and the `run children` command, and stops.
2. Open 2 or 3 terminals in the factory repo. In each run `python3 scripts/sf.py run children <epic-id>`. Watch the dashboard.
   - Expect: no two runs take the same child. Each run claims one child at a time until none are left.
3. Wait for all children to finish, then run `python3 scripts/sf.py epic-status <epic-id>`.
   - Expect: one line per child, then `ALL-DONE ready=N needs-human=M`. The last run to finish sets the epic stage; the runs that finish earlier print `RUNNING: other runs still hold children`.
4. Recovery: if a run died and left a child claimed, run `python3 scripts/sf.py run resume <child-id>`. A run that died is taken over. Run `python3 scripts/sf.py release <child-id>` first only when the holder is on another host or has a custom label.
5. `python3 scripts/sf.py check-job <epic-id>`, then `check-job <child-id>` for each child.
   - Expect: `RESULT: PASS` for each. While children are still running, use `check-job <epic-id> --allow-running`.

## 6. Test 4: escalation

1. `python3 scripts/sf.py run "<an idea that touches PII, authentication or payments>"`.
   - Expect: stage `needs-human`. `decision.md` ends with `## For the human` and numbered, specific questions; the run prints them. `sf.py job <id>` shows `gate_reasons` such as `flag:pii`.
2. Answer by either `python3 scripts/sf.py run approve <id>` or `python3 scripts/sf.py run rework <id> "<note>"`.
   - Expect for approve: stage `ready`, `approved_by` `human`. Expect for rework: `rework-1.md`, a new round folder, and a fresh decision.
3. `python3 scripts/sf.py check-job <id>`.
   - Expect: `RESULT: PASS`.

## 7. Dashboard

1. `python3 scripts/sf.py dashboard`, then open http://127.0.0.1:8765/dashboard.html.
   - Expect: jobs appear in columns and update every 2 seconds.
2. `lsof -nP -iTCP:8765 -sTCP:LISTEN`.
   - Expect: `127.0.0.1:8765` only.
3. Browser dev tools, network tab, reload the page.
   - Expect: requests to localhost only.
4. Click the Copy button on a ready job.
   - Expect: the story text is on the clipboard.

## 8. Other harnesses

Do this for each other agent CLI that is installed on the target machine. `python3 scripts/sf.py run --help` lists the harness names.

1. Repeat test 1 (section 3) with `python3 scripts/sf.py run --harness copilot "<a small real idea>"`.
   - Expect: the same job folder layout, with `"harness": "copilot"` in `job.json` and `harness=copilot` on every entry of `agents.log`.
2. Repeat test 1 with `python3 scripts/sf.py run --harness agy "<a small real idea>"`.
   - Expect: the same, with `agy`.
3. `python3 scripts/sf.py check-job <id>` for each job.
   - Expect: `RESULT: PASS`.
4. Record for each harness: the final stage, whether every agent run wrote its file (`wrote=True` in `agents.log`), which model answered, and whether the manifest is unchanged (section 9).

## 9. After testing

1. `python3 scripts/sf.py check-job --manifest --compare`.
   - Expect: `OK manifest unchanged (N files)`. Any `CHANGED`, `ADDED` or `REMOVED` line is a bug: stop and report it.
2. `git status --porcelain`.
   - Expect: no job files and no `factory.config.json`. Never commit anything from `factory/jobs`.
3. `python3 scripts/sf.py doctor`.
   - Expect: `OK`.
4. Record results in the list at the end of this file or in your own notes. Record stage, rounds, flags, pass or fail and anything odd. Never record real ticket content.

## Known unverified points

Each is tracked as a GitHub issue; record the answer there and under "Test results".

- Whether Jira converts pasted `story.md` (headings, bold, lists): #1.

Not yet tested under `sf.py run` on any CLI: that the agents can read the team repos, which each agent run gets as extra directories (`--add-dir`). The Claude smoke test (`docs/test-reports/2026-10-13-claude-smoke.md`) verified reading team repos only with the earlier skill orchestrator. If the writer or reviewers report missing sources on the target machine, read `agents.log` in the job folder first.

## Test results

- (date, test, stage, rounds, flags, pass or fail, notes)

## Testbed

`testbed/team-repo/` holds a tiny dummy LoopBack-style API (`accounts-api`: accounts and transfers, `openapi.json` with `GET /accounts/{id}`, `POST /transfers`, `GET /transfers/{id}`, no work data). It is plain files with no `.git`, and no config points at it by default, so the checks never treat it as a team repo. To use it:

```bash
python3 scripts/sf.py testbed /absolute/path/to/team-repo-copy   # copies it, git init, one commit, prints the config snippet
```

Put the printed `repos` and `jira` entries into `factory.config.json`, then run `sf.py doctor` and `sf.py check-job --manifest` as in section 1. Run it against a throwaway clone of the factory. Findings from the first run are in `docs/test-reports/2026-10-13-claude-smoke.md`.
