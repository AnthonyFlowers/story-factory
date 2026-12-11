"""Antigravity CLI: `agy -p`."""
from __future__ import annotations

import json

BINS = ("agy",)


def argv(prompt, write, dirs, deny_read, model, skill):
    # Print mode cannot ask, so it denies every tool that no allow rule covers. It still exits 0
    # then: the orchestrator checks that the file was written.
    perms = {"allow": ["write_file(%s)" % write, "edit_file(%s)" % write],
             "deny": ["read_file(%s/**)" % d for d in deny_read]}
    a = ["agy", "-p", prompt, "--settings", json.dumps({"permissions": perms})]
    for d in dirs:
        a += ["--add-dir", d]
    if model:
        a += ["--model", model]
    return a
