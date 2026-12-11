from __future__ import annotations

import json
import os

from . import SFError

DEFAULT_ALWAYS_HUMAN = ["pii", "auth", "payments", "regulatory"]


def root() -> str:
    """Repo root, found from the location of scripts/sf.py (this file is scripts/sflib/config.py)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def jobs_dir() -> str:
    return os.path.abspath(os.environ.get("STORY_FACTORY_JOBS") or os.path.join(root(), "factory", "jobs"))


def config_path() -> str:
    return os.environ.get("STORY_FACTORY_CONFIG") or os.path.join(root(), "factory.config.json")


def _abs(path: str) -> str:
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        path = os.path.join(root(), path)
    return os.path.normpath(path)


def _resolve(cfg: dict) -> dict:
    for key in ("repos", "team_docs"):
        for entry in cfg.get(key, []):
            if "path" in entry:
                entry["path"] = _abs(entry["path"])
    cfg["deny_read"] = [_abs(p) for p in cfg.get("deny_read", [])]
    esc = cfg.setdefault("escalation", {})
    esc.setdefault("always_human", list(DEFAULT_ALWAYS_HUMAN))
    esc.setdefault("extra_terms", [])
    cfg.setdefault("repos", [])
    cfg.setdefault("team_docs", [])
    cfg.setdefault("template", "default")
    agents = cfg.setdefault("agents", {})
    if not isinstance(agents, dict):
        raise SFError("config agents must be an object", 2)
    agents.setdefault("harness", "claude")  # a module name in sflib/harnesses/
    agents.setdefault("timeout", 1800)  # seconds for one agent run
    agents.setdefault("models", {})  # harness name -> model; unset means the CLI's default
    agents.setdefault("roles", {})  # role -> {"harness": ..., "model": ...}
    from . import harnesses
    t, roles = agents["timeout"], agents["roles"]
    if isinstance(t, bool) or not isinstance(t, (int, float)) or t <= 0:
        raise SFError("config agents.timeout must be a number of seconds above 0", 2)
    if not isinstance(agents["models"], dict) or not isinstance(roles, dict):
        raise SFError("config agents.models and agents.roles must be objects", 2)
    for role, rc in roles.items():
        if not isinstance(rc, dict) or not os.path.isfile(os.path.join(root(), "agents", "%s.md" % role)):
            raise SFError("config agents.roles.%s: no such role in agents/, or its value is not an object" % role, 2)
    for name in [agents["harness"]] + [rc["harness"] for rc in roles.values() if "harness" in rc]:
        harnesses.get(name)  # SFError for a name that is not an adapter
    return cfg


def try_load():
    """Return the resolved config, or None when there is no config file."""
    path = config_path()
    if not os.path.isfile(path):
        return None
    try:
        with open(path) as f:
            cfg = json.load(f)
    except ValueError as e:
        raise SFError("config %s is not valid JSON: %s" % (path, e), 2)
    return _resolve(cfg)


def load() -> dict:
    cfg = try_load()
    if cfg is None:
        raise SFError("no config; copy factory.config.example.json to factory.config.json", 2)
    return cfg
