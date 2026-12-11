"""GitHub Copilot CLI: `copilot -p`, or `gh copilot -- -p` when only gh is installed."""
from __future__ import annotations

import shutil

BINS = ("copilot", "gh")
DROP_ENV = ("COPILOT_ALLOW_ALL", "COPILOT_ASSISTED_APPROVAL")  # either one would approve more than the rules below


def argv(prompt, write, dirs, deny_read, model, skill):
    exe = ["copilot"] if shutil.which("copilot") or not shutil.which("gh") else ["gh", "copilot", "--"]
    # Prompt mode cannot ask, so it denies every tool request that no allow rule approves.
    # --disallow-temp-dir: without it every run may also read the system temp folder.
    a = exe + ["-p", prompt, "-s", "--no-ask-user", "--no-custom-instructions", "--disallow-temp-dir",
               "--allow-tool=write(%s)" % write]
    if not skill:
        # The role sees file tools only, so it does not spend its first turn on a denied shell call.
        a += ["--deny-tool=shell", "--available-tools=view,create,edit,grep,glob", "--disable-builtin-mcps"]
    # A skill run gets no shell rule: Copilot does not read a skill's `allowed-tools`, so a skill that
    # runs a command is denied here. Use jira.command, or give the jira-puller role another harness.
    a += ["--deny-tool=read(%s/**)" % d for d in deny_read]
    # Deny rules win over every allow: team repos stay read-only whatever the user has approved before.
    a += ["--deny-tool=write(%s/**)" % d for d in dirs if not write.startswith(d + "/")]
    for d in dirs:
        a += ["--add-dir", d]
    if model:
        a += ["--model", model]
    return a
