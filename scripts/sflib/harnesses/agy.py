"""Antigravity CLI: `agy -p`."""
from __future__ import annotations

import json

BINS = ("agy",)


def argv(prompt, write, dirs, deny_read, model, skill):
    # "agentMode": "" is the CLI's Default mode. Its own default, Auto, lets the file tools write
    # anywhere under the working folder and runs shell commands unasked. In Default mode print mode
    # cannot ask: a tool that no rule covers ends the run at once (exit 0, "jetski: no output
    # produced"), and the orchestrator sees that the file was not written. A deny rule gives the
    # agent an error and the run goes on, so a role is denied the shell and MCP tools by rule.
    # A deny path is the folder itself: `read_file(<dir>/**)` matches nothing.
    deny = ["read_file(%s)" % d for d in deny_read]
    if not skill:
        deny += ["command(*)", "mcp(*)"]
    # A skill run gets no command rule either way: agy does not load a skill's own allowed tools, so
    # a skill that runs a command needs jira.command, or another harness for the jira-puller role.
    perms = {"allow": ["write_file(%s)" % write, "edit_file(%s)" % write], "deny": deny}
    a = ["agy", "-p", prompt, "--settings", json.dumps({"agentMode": "", "permissions": perms})]
    for d in dirs:
        a += ["--add-dir", d]
    if model:
        a += ["--model", model]
    return a
