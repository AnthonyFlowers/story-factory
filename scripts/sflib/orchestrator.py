"""Drive a job through intake, draft, review and approval. Each role is one headless run of
an agent CLI (see harnesses/). All state is in the job folder, so any run can be resumed."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import socket
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from . import SFError, backlog, checks, claims, config, epics, gate, harnesses, jira, jobs, schema, verdicts
from .commands import escalate as escalate_cmd
from .commands import human as human_cmd
from .commands import render as render_cmd

WHO = "%s:%d" % (socket.gethostname(), os.getpid())  # this process holds the claims it takes
TERMINAL = ("ready", "needs-human")
NOT_WRITTEN = ["the writer wrote no story.json in this run"]
_STOP = threading.Event()  # set on Ctrl-C so reviewer threads do not start a second attempt
_LOG_LOCK = threading.Lock()


def say(job_id: str, msg: str) -> None:
    print("%s: %s" % (job_id, msg), flush=True)


def pick(cfg: dict, role: str, job: dict, override=None) -> tuple:
    """(harness name, model) for a role: --harness, else the role's config, else the job's harness."""
    a = cfg["agents"]
    rc = a["roles"].get(role) or {}
    name = override or rc.get("harness") or job.get("harness") or a["harness"]
    model = rc.get("model") if rc.get("harness", name) == name else None
    return name, model or a["models"].get(name)


def _stamp(path: str):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def run_agent(job_id, role, task, out, cfg, override=None, skill=None) -> bool:
    """Run one role with write access to `out` only. True when it wrote that file."""
    # Real paths throughout: some CLIs do not resolve symlinks in a permission rule, so a rule on
    # a symlinked path (/tmp on macOS) would match nothing.
    real = os.path.realpath
    jp, root, out = real(jobs.job_dir(job_id)), real(config.root()), real(out)
    name, model = pick(cfg, role, jobs.load_job(job_id), override)
    with open(os.path.join(root, "agents", role + ".md")) as f:
        body = re.sub(r"\A---\n.*?\n---\n", "", f.read(), flags=re.S).strip()
    prompt = "%s\n\n---\n\nJob folder: %s. Repo root: %s. %s" % (body, jp, root, task)
    dirs = [real(r["path"]) for r in cfg["repos"]] + [real(t["path"]) for t in cfg["team_docs"]]
    if os.path.commonpath([jp, root]) != root:
        dirs.append(jp)  # a jobs folder outside the factory (STORY_FACTORY_JOBS)
    h = harnesses.get(name)
    cmd = h.argv(prompt=prompt, write=out, dirs=dirs, deny_read=[real(d) for d in cfg["deny_read"]],
                 model=model, skill=skill)
    before = _stamp(out)
    env = {k: v for k, v in os.environ.items() if k not in getattr(h, "DROP_ENV", ())}
    try:
        p = subprocess.run(cmd, cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=cfg["agents"]["timeout"], env=env)
        rc, tail = p.returncode, (p.stdout + p.stderr)[-2000:]
    except FileNotFoundError:
        raise SFError("harness %s: %s is not installed" % (name, cmd[0]), 2)
    except subprocess.TimeoutExpired:
        rc, tail = -1, "timed out after %s s" % cfg["agents"]["timeout"]
    wrote = _stamp(out) not in (None, before)
    with _LOG_LOCK, open(os.path.join(jp, "agents.log"), "a") as f:
        f.write("== %s %s harness=%s exit=%s wrote=%s\n%s\n" % (
            jobs.now(), role, name, rc, wrote, tail.strip()))
    return wrote


def _escalate(job_id: str, why: str) -> None:
    escalate_cmd.escalate(job_id, why)
    say(job_id, "escalated: %s" % why)


def _render(job_id: str) -> None:
    with contextlib.redirect_stdout(io.StringIO()):
        render_cmd.run(SimpleNamespace(target=job_id, format="md", out=None))


def _story_errors(path: str) -> list:
    try:
        with open(path) as f:
            story = json.load(f)
    except OSError:
        return ["story.json was not written"]
    except ValueError as e:
        return ["not valid JSON: %s" % e]
    return schema.validate(story, schema.load_schema("story"))


def _fetch(job_id: str, key: str, cfg: dict, override) -> str:
    jcfg = cfg.get("jira") or {}
    cmd = jcfg.get("command")
    if cmd:
        cmd = shlex.split(cmd) if isinstance(cmd, str) else cmd
        try:
            p = subprocess.run([c.replace("{key}", key) for c in cmd], cwd=config.root(),
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as e:
            return "ERROR: jira.command failed: %s" % e
        if p.returncode != 0 or not p.stdout.strip():
            return "ERROR: jira.command exited %d: %s" % (p.returncode, (p.stderr or p.stdout).strip()[:200])
        return p.stdout
    skill = jcfg.get("skill")
    if not skill:
        raise SFError("the job names %s but the config has neither jira.command nor jira.skill" % key, 2)
    raw = os.path.join(jobs.job_dir(job_id), "context", "jira", key + ".raw")
    if not run_agent(job_id, "jira-puller", "Skill: %s. Issue key: %s. Output file: %s." % (skill, key, raw),
                     raw, cfg, override, skill=skill):
        return "ERROR: the %s skill wrote no output" % skill
    try:
        with open(raw) as f:
            text = f.read()
        os.unlink(raw)
    except OSError:
        return "ERROR: the %s skill wrote no output" % skill
    return text


def _pull(job_id: str, cfg: dict, override) -> bool:
    """The Jira pull loop. False when a pull failed and the job was escalated."""
    jp = jobs.job_dir(job_id)
    for _ in range(int((cfg.get("jira") or {}).get("max_tickets", 8)) + 1):
        keys = jira.keys_to_pull(jobs.load_job(job_id), jp, cfg)
        if not keys:
            break
        for key in keys:
            text = _fetch(job_id, key, cfg, override)
            if not text.strip() or jira.is_error(text):
                # An error is never saved as a ticket, so a later run pulls the key again.
                _escalate(job_id, "Jira pull failed for %s: %s" % (
                    key, (text.strip().splitlines() or ["no output"])[0]))
                return False
            try:
                json.loads(text)
                ext = ".json"
            except ValueError:
                ext = ".md"
            jobs.atomic_write(os.path.join(jp, "context", "jira", key + ext), text)
            say(job_id, "pulled %s" % key)
    else:
        _escalate(job_id, "Jira pull did not finish: still to pull %s" % ", ".join(keys))
        return False
    job = jobs.load_job(job_id)
    path = jira.pulled_files(jp).get(job.get("jira_key") or "")
    if job["mode"] == "refine" and path:
        with open(path) as f:
            kind = str(jira.normalize(f.read()).get("issue_type") or "").lower()
        if kind == "epic" and job["type"] != "epic":
            _escalate(job_id, "%s is an Epic: run `sf.py run epic %s`" % (job["jira_key"], job["jira_key"]))
            return False
        if kind in ("bug", "spike"):
            jobs.update_job(job_id, sets=["type=" + json.dumps(kind)])
    return True


def _draft(job_id: str, cfg: dict, override) -> None:
    jp = jobs.job_dir(job_id)
    job = jobs.load_job(job_id)
    n = gate.latest_round(jp)  # the next round is always the highest round folder plus 1
    reworks = sorted(int(m.group(1)) for m in (re.match(r"^rework-(\d+)\.md$", x) for x in os.listdir(jp)) if m)
    story = os.path.join(jp, "story.json")
    again = " Read your current story.json first." if os.path.isfile(story) else ""
    if job["revisions_used"] == 0 and reworks:  # a rework resets revisions_used; it may come before round 1
        older = "".join(" The earlier note%s %s still apply." % (
            "s" if len(reworks) > 2 else "", ", ".join("rework-%d.md" % k for k in reworks[:-1]))
            for _ in [0] if len(reworks) > 1)
        task = "Rework: read rework-%d.md and address it; write story.json for round %d.%s%s" % (
            reworks[-1], n + 1, older, again)
    elif n == 0:
        task = "Draft round 1."
    else:
        task = ("Round %d reviews are in round-%d/. Address every VERDICT: CHANGES finding, then rewrite "
                "story.json for round %d.%s" % (n, n, n + 1, again))
    say(job_id, "writer: %s" % task.split(".")[0].split(":")[0].lower())
    errs = []
    for _ in range(2):  # one retry: for a story that fails validation, or a run that wrote nothing
        fix = ("story.json fails validation: %s. Fix only these and rewrite story.json. Read your current "
               "story.json first." % "; ".join(errs[:10])) if errs and errs != NOT_WRITTEN else task
        # An old story.json is still on disk in a revision or rework, so the write itself is checked.
        errs = _story_errors(story) if run_agent(job_id, "story-writer", fix, story, cfg, override) else NOT_WRITTEN
        if not errs:
            break
    else:
        return _escalate(job_id, "no valid story.json after one retry: %s" % "; ".join(errs[:5]))
    with open(story) as f:
        blocked = (json.load(f).get("meta") or {}).get("blocked")
    if blocked:
        return _escalate(job_id, "Writer blocked: %s" % blocked)
    _render(job_id)
    jobs.update_job(job_id, stage="review", round_=n + 1, reset_reviews=True)


def _review(job_id: str, cfg: dict, override) -> None:
    job = jobs.load_job(job_id)
    rnd = job["round"]
    rd = os.path.join(jobs.job_dir(job_id), "round-%d" % rnd)
    if not os.path.isfile(os.path.join(rd, "checks.md")):
        checks.run_checks(job_id, rnd)

    def one(lens):
        path = os.path.join(rd, "review-%s.md" % lens)
        for attempt in range(3):  # a valid review from an interrupted run is kept; else two tries
            try:
                return verdicts.parse_file(path, "review")[0]
            except verdicts.Invalid:
                if attempt < 2 and not _STOP.is_set():
                    run_agent(job_id, "reviewer-" + lens, "Review round %d." % rnd, path, cfg, override)
        return "INVALID"

    with ThreadPoolExecutor(len(jobs.LENSES)) as ex:
        try:
            res = dict(zip(jobs.LENSES, ex.map(one, jobs.LENSES)))
        except BaseException:
            _STOP.set()
            raise
    jobs.update_job(job_id, reviews=["%s=%s" % kv for kv in res.items()])
    say(job_id, "round %d: %s" % (rnd, " ".join("%s=%s" % kv for kv in res.items())))
    bad = [lens for lens, v in res.items() if v == "INVALID"]
    if bad:
        return _escalate(job_id, "reviewer %s produced no valid review" % ", ".join(bad))
    if "CHANGES" in res.values() and job["revisions_used"] == 0:
        jobs.update_job(job_id, stage="draft", revisions_used=1)
    else:
        jobs.update_job(job_id, stage="approve")


def _approve(job_id: str, cfg: dict, override) -> None:
    job = jobs.load_job(job_id)
    path = os.path.join(jobs.job_dir(job_id), "decision.md")
    for _ in range(2):
        # The approver must write the file in this run: an older decision.md is stale after a rework.
        if run_agent(job_id, "story-approver", "Final round: %d." % job["round"], path, cfg, override):
            try:
                verdicts.parse_file(path, "decision")
                break
            except verdicts.Invalid:
                pass
    else:
        return _escalate(job_id, "approver produced no valid decision")
    stage = gate.apply(job_id, gate.evaluate(job_id))
    if stage == "ready" and job["type"] == "epic":
        epics.spawn_children(job_id)


def drive(job_id: str, cfg: dict, override=None) -> None:
    """Continue a job this process has claimed, from its recorded stage until it is terminal."""
    steps = {"draft": _draft, "review": _review, "approve": _approve}
    try:
        while True:
            stage = jobs.load_job(job_id)["stage"]
            if stage == "intake":
                if _pull(job_id, cfg, override):
                    jobs.write_brief(jobs.job_dir(job_id))
                    jobs.update_job(job_id, stage="draft")
            elif stage in steps:
                steps[stage](job_id, cfg, override)
            else:
                break
    except BaseException:  # an error or Ctrl-C: the job keeps its stage, and any run may resume it
        if (claims.read_claim(job_id) or {}).get("who") == WHO:
            claims.release(job_id)
        raise
    report(job_id)


def report(job_id: str) -> None:
    job = jobs.load_job(job_id)
    jp = jobs.job_dir(job_id)
    if job["stage"] == "children" or (job["type"] == "epic" and job["stage"] == "ready" and job.get("children")):
        say(job_id, "epic %s, %d child jobs:" % (job["stage"], len(job["children"])))
        for ref, cid in job["children"].items():
            print("  %s  %s  %s" % (ref, cid, jobs.load_job(cid)["stage"]))
        if job["stage"] == "children":
            print("Run the children with: python3 scripts/sf.py run children %s\n"
                  "Start it in several terminals to run them in parallel; each takes one child at a time." % job_id)
    elif job["stage"] == "ready":
        say(job_id, "ready  %s  (paste it into Jira by hand)" % os.path.join(jp, "story.md"))
    elif job["stage"] == "needs-human":
        say(job_id, "needs-human  reasons: %s" % (", ".join(job.get("gate_reasons") or []) or "none"))
        try:
            with open(os.path.join(jp, "decision.md")) as f:
                print(human_cmd.human_section(f.read()), end="")
        except OSError:
            pass
    else:
        say(job_id, "stage %s" % job["stage"])


def _claim(job_id: str) -> None:
    ok, info = claims.claim(job_id, who=WHO)
    if not ok:
        raise SFError("BUSY %s %s %s" % (job_id, info.get("who"), info.get("time")), 3)


def _stop(job_id: str, why: str):
    claims.release(job_id)
    raise SFError(why)


def start(job_type, idea, mode="new", jira_key=None, harness=None, on_created=None) -> str:
    cfg = config.load()
    name = harness or cfg["agents"]["harness"]
    harnesses.get(name)  # an unknown harness fails before a job is created
    job_id = jobs.new_job(job_type, idea, mode=mode, jira_key=jira_key, harness=name)
    _claim(job_id)
    if on_created:
        on_created(job_id)
    say(job_id, "created (%s, harness %s)" % (job_type, name))
    drive(job_id, cfg, harness)
    return job_id


def resume(job_id, harness=None) -> None:
    cfg = config.load()
    _claim(job_id)
    stage = jobs.load_job(job_id)["stage"]
    if stage in TERMINAL or stage == "children":
        claims.release(job_id)
        job = jobs.load_job(job_id)
        if stage == "ready" and job["type"] == "epic" and not job.get("children"):
            epics.spawn_children(job_id)
        return children(job_id, harness) if stage == "children" else report(job_id)
    drive(job_id, cfg, harness)


def approve(job_id) -> None:
    config.load()
    _claim(job_id)
    job = jobs.load_job(job_id)
    if job["stage"] != "needs-human":
        _stop(job_id, "%s is at stage %s, not needs-human" % (job_id, job["stage"]))
    errs = _story_errors(os.path.join(jobs.job_dir(job_id), "story.json"))  # the owner may have edited it
    if errs:
        _stop(job_id, "story.json is invalid: %s" % "; ".join(errs[:5]))
    jobs.update_job(job_id, stage="ready", decision="READY", approved_by="human")
    _render(job_id)
    claims.release(job_id)
    if job["type"] == "epic":
        epics.spawn_children(job_id)
    report(job_id)


def rework(job_id, note, harness=None) -> None:
    cfg = config.load()
    _claim(job_id)
    jp = jobs.job_dir(job_id)
    if jobs.load_job(job_id)["stage"] not in TERMINAL:
        _stop(job_id, "%s is not at ready or needs-human" % job_id)
    k = 1
    while os.path.exists(os.path.join(jp, "rework-%d.md" % k)):
        k += 1
    jobs.atomic_write(os.path.join(jp, "rework-%d.md" % k), note.rstrip() + "\n")
    # Back to intake, not draft: the note may name Jira keys, and a resumed run must pull them too.
    jobs.update_job(job_id, stage="intake", revisions_used=0, decision="null", approved_by="null",
                    sets=["gate_reasons=[]"])
    drive(job_id, cfg, harness)


def children(epic_id, harness=None) -> None:
    cfg = config.load()
    while True:
        cid = epics.next_child(epic_id, who=WHO)
        if not cid:
            break
        say(epic_id, "running child %s" % cid)
        drive(cid, cfg, harness)
    res = epics.epic_status(epic_id, apply=True)
    for ref, cid, stage, who in res["rows"]:
        print("  %s  %s  %s%s" % (ref, cid, stage, ("  claimed_by=%s" % who) if who else ""))
    say(epic_id, "epic %s" % res["stage"] if res["done"] else "RUNNING: other runs still hold children")


def next_item(harness=None) -> None:
    got = backlog.claim()
    if not got:
        print("the backlog is empty")
        return
    line, kind, text = got
    # The line gets the job id as soon as the job exists, so a failed run still leaves a pointer.
    from_words([text] if kind == "story" else [kind, text], harness, lambda job_id: backlog.done(line, job_id))


def from_words(words: list, harness=None, on_created=None):
    """`sf.py run WORDS`: the first word selects the action, as `/story` did; else it is a story idea."""
    head, rest = words[0], " ".join(words[1:]).strip()
    if head in ("approve", "resume", "children", "rework", "refine", "bug", "spike", "epic") and not rest:
        raise SFError("run %s needs an argument" % head, 2)
    if head == "next" and not rest:
        return next_item(harness)
    if head == "approve":
        return approve(rest)
    if head == "resume":
        return resume(rest, harness)
    if head == "children":
        return children(rest, harness)
    if head == "rework":
        job_id, _, note = rest.partition(" ")
        if not note.strip():
            raise SFError("run rework needs a job id and a note", 2)
        return rework(job_id, note.strip(), harness)
    if head == "refine":
        key = rest.upper()
        if not jira.KEY_RE.match(key):
            raise SFError("run refine needs one Jira key such as DEMO-101, got %r" % rest, 2)
        return start("story", key, mode="refine", jira_key=key, harness=harness, on_created=on_created)
    if head in ("bug", "spike"):
        return start(head, rest, harness=harness, on_created=on_created)
    if head == "epic":
        return start("epic", rest, jira_key=rest if jira.KEY_RE.match(rest) else None, harness=harness,
                     on_created=on_created)
    return start("story", " ".join(words).strip(), harness=harness, on_created=on_created)
