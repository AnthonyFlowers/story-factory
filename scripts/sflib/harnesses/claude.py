"""Claude Code: `claude -p`."""
from __future__ import annotations

BINS = ("claude",)


def argv(prompt, write, dirs, deny_read, model, skill):
    # dontAsk denies every tool call that no allow rule covers; `Edit(//abs)` also covers Write.
    a = ["claude", "-p", prompt, "--permission-mode", "dontAsk",
         "--allowedTools", "Read", "Grep", "Glob", "Edit(/%s)" % write]
    if skill:
        a.append("Skill(%s)" % skill)
    else:
        a += ["--tools", "Read", "Grep", "Glob", "Write"]
    if deny_read:
        a += ["--disallowedTools"] + ["Read(/%s/**)" % d for d in deny_read]
    if dirs:
        a += ["--add-dir"] + list(dirs)
    if model:
        a += ["--model", model]
    return a
