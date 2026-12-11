# 0058. Work on the factory is tracked in GitHub issues

- Date: 2026-12-11
- Status: accepted
- By: owner

## Decision

1. Bugs, features, manual tests still to run and open owner decisions for story-factory itself are GitHub issues on `AnthonyFlowers/story-factory`. The rules are in `docs/agents/issue-tracker.md` and the "Working an issue" section of `AGENTS.md`; the triage labels are in `docs/agents/triage-labels.md`.
2. `docs/steps/` stays as the record of the initial build and gets no new files. The open items that sat in `README.md`, `docs/TESTING.md`, the smoke report and decisions 0043, 0047 and 0049 were filed as issues #1 to #6; `README.md` and `docs/TESTING.md` cite them by number.
3. Decision records stay: an issue says what to do, a decision says what was chosen and why.
4. The factory product is unchanged. Its backlog is still `factory/backlog.md`, and it writes to neither Jira nor GitHub.
5. No work data in issues, comments or PRs; problems seen on the target machine are described with the dummy `DEMO` data.

## Why

The build finished on 2026-10-13 and the remaining work was spread over the README, the test plan, the smoke report and the wiki log, so nothing showed what was open. Issues give one list, and the owner's other repos already work this way.

## How to undo

Delete `docs/agents/`, the "Working an issue" section of `AGENTS.md` and the README line, and move the open issues back into a list in the docs.
