"""Claude Code: `claude -p`."""
from __future__ import annotations

BINS = ("claude",)


def argv(prompt, write, dirs, deny_read, model, skill):
    # dontAsk denies every tool call that no allow rule covers; `Edit(//abs)` also covers Write.
    a = ["claude", "-p", prompt, "--permission-mode", "dontAsk"]
    if skill:
        # The Jira pull: the skill brings its own allowed-tools, and the user's settings and MCP
        # servers stay loaded because the skill may need them.
        a += ["--allowedTools", "Skill(%s)" % skill, "Edit(/%s)" % write,
              "--tools", "Read", "Write", "Skill", "Bash"]
    else:
        # --restricted confines the file tools to the working folder and --add-dir, and ignores the
        # user, project and local settings (allow rules, hooks, plugins); --strict-mcp-config with no
        # --mcp-config loads no MCP server.
        a += ["--allowedTools", "Read", "Grep", "Glob", "Edit(/%s)" % write,
              "--tools", "Read", "Grep", "Glob", "Write", "--restricted", "--strict-mcp-config"]
    if deny_read:
        a += ["--disallowedTools"] + ["Read(/%s/**)" % d for d in deny_read]
    if dirs:
        a += ["--add-dir"] + list(dirs)
    if model:
        a += ["--model", model]
    return a
