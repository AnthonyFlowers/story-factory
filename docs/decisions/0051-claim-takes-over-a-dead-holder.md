# 0051. claim takes over a claim whose holder process is dead

- Date: 2026-10-13
- Status: accepted
- By: coordinator (smoke test bug 3)
- Amended: 2026-12-11 (#22): the default label's pid is the nearest ancestor of `sf.py` that is not a shell, not its parent.

## Decision

`sf.py claim` takes over an existing claim without `--force` when its `who` is the default `<this hostname>:<pid>` label and `kill(pid, 0)` says that process is gone. The default label's pid is the nearest ancestor of `sf.py` that is not a shell (`sh`, `bash`, `zsh`, `dash`, `fish`, also as a login shell such as `-zsh`), found with `ps -o ppid=,comm= -p PID`; in Claude Code that is the long-lived session process, so it is a real liveness signal. The parent itself is not: Claude Code runs each Bash call in a fresh shell that exits when the call returns, so with the parent's pid every claim looked stale and any session took any job over (#22). When `ps` fails or the walk reaches pid 1 the label falls back to the parent's pid. Sessions that share one non-shell ancestor (panes of one tmux server) get the same label; a second claim is BUSY whatever the label, so this only delays the takeover of a stale claim until that ancestor exits. Custom `--who` labels, other hosts and live pids stay BUSY. The check and the takeover run under an exclusive `flock` on the job directory. Output is `CLAIMED ID (took over a stale claim from WHO, its process is gone)`.

## Why

After a crashed headless run, `/story resume` printed BUSY for a dead pid and the session could not check liveness (`ps` is not allowed in its Bash tool; `sf.py` runs it itself), so the user had to run `claim --force` by hand. Decision 0036 left liveness to the human.

## How to undo

Remove `holder_is_dead` and the takeover branch in `claims.claim`; `--force` still works.
