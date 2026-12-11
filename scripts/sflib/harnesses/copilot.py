"""GitHub Copilot CLI: `copilot -p`, or `gh copilot -- -p` when only gh is installed."""
from __future__ import annotations

import shutil

BINS = ("copilot", "gh")


def argv(prompt, write, dirs, deny_read, model, skill):
    exe = ["copilot"] if shutil.which("copilot") or not shutil.which("gh") else ["gh", "copilot", "--"]
    # Prompt mode cannot ask, so it denies every tool request that no allow rule approves.
    a = exe + ["-p", prompt, "-s", "--no-ask-user", "--no-custom-instructions",
               "--allow-tool=write(%s)" % write]
    if not skill:
        a += ["--deny-tool=shell", "--disable-builtin-mcps"]
    a += ["--deny-tool=read(%s/**)" % d for d in deny_read]
    for d in dirs:
        a += ["--add-dir", d]
    if model:
        a += ["--model", model]
    return a
