# Issue tracker: GitHub

Work on story-factory itself (bugs, features, manual tests, open owner decisions) lives as GitHub
issues on `AnthonyFlowers/story-factory`. Use the `gh` CLI; inside a clone it infers the repo.
This is the factory's own development only: the stories the factory writes stay in `factory/jobs/`
and the factory never writes to Jira or GitHub.

Never put real company, customer, employee or work data in an issue, a comment or a PR: no ticket
text, no team repo names or paths, no job folder content from the target machine. Describe a problem
seen there with the dummy `DEMO` / `accounts-api` data.

## Conventions

- **Create an issue**: `gh issue create --title "..." --body "..." --label needs-triage`. Use a heredoc for a multi-line body.
- **Read an issue**: `gh issue view <number> --json number,title,body,labels,comments`.
- **List issues**: `gh issue list --state open --json number,title,labels` with `--label` filters.
- **Comment on an issue**: `gh issue comment <number> --body "..."`.
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`.
- **Close**: `gh issue close <number> --comment "..."`. A PR whose body starts with `Closes #N` closes it on merge.

Labels: the triage roles are in [triage-labels.md](triage-labels.md); `bug`, `enhancement`,
`documentation`, `security` and `question` say what kind of issue it is.

## Issue body

What is wrong or wanted, where (`path:line`), a failure scenario or the reason, and acceptance
criteria that can each be checked. An issue is `ready-for-agent` only when it has those criteria.

**PRs as a request surface: no.**

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Read it as in **Read an issue** above.
