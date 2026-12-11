"""Agent CLI adapters, one module per harness. To add a harness, add `<name>.py` here with

    BINS = ("<executable>", ...)   # the harness is installed when one of them is on PATH
    def argv(prompt, write, dirs, deny_read, model, skill) -> list

Optional: `DROP_ENV = (...)`, environment variables that must not reach the CLI.

`argv` returns the command for one headless run that may read the factory folder and `dirs`,
must not read `deny_read`, and may write only the file `write` (all absolute paths). `model`
is None for the CLI's default. `skill` is None for a role agent, which gets file tools only;
for the Jira pull it names the skill the run must be able to invoke."""
from __future__ import annotations

import importlib
import pkgutil
import sys

from .. import SFError


def names() -> list:
    return sorted(m.name for m in pkgutil.iter_modules(__path__))


def get(name: str):
    if name not in names() and "%s.%s" % (__name__, name) not in sys.modules:
        raise SFError("unknown harness %r; available: %s" % (name, ", ".join(names())), 2)
    return importlib.import_module("%s.%s" % (__name__, name))
