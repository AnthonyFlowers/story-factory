from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest

import helpers

from sflib import SFError, checks, config, harnesses, jobs, orchestrator
from sflib.harnesses import agy, claude, copilot

FAKE = os.path.join(helpers.TESTS, "fake_agent.py")


def install_fake():
    mod = types.ModuleType("sflib.harnesses.fake")
    mod.BINS = (sys.executable,)
    mod.argv = lambda prompt, write, dirs, deny_read, model, skill: [sys.executable, FAKE, write, prompt]
    sys.modules["sflib.harnesses.fake"] = mod


class RunTests(unittest.TestCase):
    def setUp(self):
        install_fake()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.jobs = os.path.join(self.tmp, "jobs")
        os.makedirs(self.jobs)
        with open(helpers.NOREPOS_CONFIG) as f:
            cfg = json.load(f)
        cfg["agents"] = {"harness": "fake"}
        self.cfg_path = os.path.join(self.tmp, "config.json")
        with open(self.cfg_path, "w") as f:
            json.dump(cfg, f)
        self.setenv(STORY_FACTORY_CONFIG=self.cfg_path, STORY_FACTORY_JOBS=self.jobs, FAKE_PLAN="{}")

    def setenv(self, **kv):
        for k, v in kv.items():
            old = os.environ.get(k)
            os.environ[k] = v
            self.addCleanup(lambda k=k, old=old: os.environ.pop(k, None) if old is None
                            else os.environ.__setitem__(k, old))

    def plan(self, **files):
        os.environ["FAKE_PLAN"] = json.dumps({k.replace("__", ".").replace("_", "-"): v for k, v in files.items()})

    def run_words(self, *words):
        with contextlib.redirect_stdout(io.StringIO()):
            return orchestrator.from_words(list(words))

    def calls(self, job_id):
        with open(os.path.join(self.jobs, job_id, ".fake-calls.log")) as f:
            return [tuple(line.rstrip("\n").split("\t", 1)) for line in f]

    def job(self, job_id):
        return jobs.load_job(job_id)

    def test_happy_path_reaches_ready(self):
        jid = self.run_words("refine", "DEMO-101")
        job = self.job(jid)
        self.assertEqual((job["stage"], job["round"], job["decision"], job["approved_by"]),
                         ("ready", 1, "READY", "agent"))
        self.assertEqual(job["harness"], "fake")
        self.assertIsNone(job["claimed_by"])
        jp = os.path.join(self.jobs, jid)
        self.assertTrue(os.path.isfile(os.path.join(jp, "story.md")))
        self.assertTrue(os.path.isfile(os.path.join(jp, "context", "jira", "DEMO-101.json")))
        names = [c[0] for c in self.calls(jid)]
        self.assertEqual(names[0], "story.json")
        self.assertEqual(sorted(names[1:5]), ["review-ac.md", "review-invest.md", "review-security.md",
                                              "review-tech.md"])
        self.assertEqual(names[5:], ["decision.md"])

    def test_changes_gives_one_revision_then_round_2(self):
        self.plan(review_ac__md=["CHANGES", "PASS"])
        jid = self.run_words("refine", "DEMO-101")
        job = self.job(jid)
        self.assertEqual((job["stage"], job["round"], job["revisions_used"]), ("ready", 2, 1))
        writer = [c[1] for c in self.calls(jid) if c[0] == "story.json"]
        self.assertEqual(writer[0], "Draft round 1.")
        self.assertTrue(writer[1].startswith("Round 1 reviews are in round-1/."), writer[1])

    def test_changes_twice_goes_to_the_approver_not_a_third_round(self):
        self.plan(review_ac__md=["CHANGES"])
        jid = self.run_words("refine", "DEMO-101")
        job = self.job(jid)
        self.assertEqual((job["stage"], job["round"]), ("needs-human", 2))
        self.assertIn("changes-left:ac", job["gate_reasons"])

    def test_security_flag_forces_needs_human(self):
        self.plan(review_security__md=["PASS:pii"])
        jid = self.run_words("refine", "DEMO-101")
        job = self.job(jid)
        self.assertEqual(job["stage"], "needs-human")
        self.assertIn("flag:pii", job["gate_reasons"])

    def test_reviewer_that_writes_nothing_escalates(self):
        self.plan(review_tech__md=["NONE"])
        jid = self.run_words("refine", "DEMO-101")
        job = self.job(jid)
        self.assertEqual(job["stage"], "needs-human")
        self.assertIn("reviewer tech produced no valid review", job["gate_reasons"][0])
        self.assertEqual(sum(1 for c in self.calls(jid) if c[0] == "review-tech.md"), 2)

    def test_jira_error_escalates_and_saves_no_ticket(self):
        jid = self.run_words("refine", "DEMO-999")
        job = self.job(jid)
        self.assertEqual(job["stage"], "needs-human")
        self.assertIn("Jira pull failed for DEMO-999", job["gate_reasons"][0])
        self.assertEqual(os.listdir(os.path.join(self.jobs, jid, "context", "jira")), [])

    def test_rework_runs_round_last_plus_1_with_the_note(self):
        jid = self.run_words("refine", "DEMO-101")
        self.run_words("rework", jid, "also", "return", "the", "currency")
        job = self.job(jid)
        self.assertEqual((job["stage"], job["round"]), ("ready", 2))
        writer = [c[1] for c in self.calls(jid) if c[0] == "story.json"]
        self.assertTrue(writer[-1].startswith("Rework: read rework-1.md"), writer[-1])
        self.assertIn("round 2", writer[-1])

    def test_resume_of_an_interrupted_rework_keeps_the_note_and_the_round(self):
        # Issue #37: the run died after the rework was recorded and before the writer ran.
        jid = self.run_words("refine", "DEMO-101")
        jp = os.path.join(self.jobs, jid)
        with open(os.path.join(jp, "round-1", "story.json")) as f:
            snapshot = f.read()
        jobs.atomic_write(os.path.join(jp, "rework-1.md"), "also return the full account number\n")
        jobs.update_job(jid, stage="intake", revisions_used=0, decision="null", approved_by="null",
                        sets=["gate_reasons=[]"])
        self.plan(review_security__md=["PASS:pii"])
        self.run_words("resume", jid)
        job = self.job(jid)
        self.assertEqual((job["stage"], job["round"]), ("needs-human", 2))  # the new review is the one judged
        self.assertIn("flag:pii", job["gate_reasons"])
        writer = [c[1] for c in self.calls(jid) if c[0] == "story.json"]
        self.assertTrue(writer[-1].startswith("Rework: read rework-1.md"), writer[-1])
        with open(os.path.join(jp, "round-1", "story.json")) as f:
            self.assertEqual(f.read(), snapshot)

    def test_checks_refuses_a_round_below_an_existing_one(self):
        jid = self.run_words("refine", "DEMO-101")
        self.run_words("rework", jid, "note")
        with self.assertRaises(SFError):
            checks.run_checks(jid, 1)

    def test_approve_after_needs_human(self):
        self.plan(decision__md=["NEEDS-HUMAN"])
        jid = self.run_words("refine", "DEMO-101")
        self.assertEqual(self.job(jid)["stage"], "needs-human")
        self.run_words("approve", jid)
        job = self.job(jid)
        self.assertEqual((job["stage"], job["approved_by"]), ("ready", "human"))
        with self.assertRaises(SFError):
            self.run_words("approve", jid)  # not needs-human any more
        self.assertIsNone(self.job(jid)["claimed_by"])

    def test_epic_spawns_children_and_children_run(self):
        jid = self.run_words("epic", "DEMO-100")
        epic = self.job(jid)
        self.assertEqual(epic["stage"], "children")
        self.assertEqual(len(epic["children"]), 3)
        for cid in epic["children"].values():
            self.assertEqual(self.job(cid)["harness"], "fake")
        self.run_words("children", jid)
        self.assertEqual(self.job(jid)["stage"], "ready")
        for cid in epic["children"].values():
            self.assertEqual(self.job(cid)["stage"], "ready")
            self.assertIsNone(self.job(cid)["claimed_by"])

    def set_jira_command(self, code):
        with open(self.cfg_path) as f:
            cfg = json.load(f)
        cfg["jira"]["command"] = [sys.executable, "-c", code, "{key}"]
        with open(self.cfg_path, "w") as f:
            json.dump(cfg, f)

    def test_writer_that_writes_nothing_on_a_rework_is_not_ready(self):
        jid = self.run_words("refine", "DEMO-101")
        self.plan(story__json=["OK", "NONE", "NONE"])
        self.run_words("rework", jid, "drop AC3")
        job = self.job(jid)
        self.assertEqual(job["stage"], "needs-human")
        self.assertIn("the writer wrote no story.json in this run", job["gate_reasons"][0])

    def test_rework_before_round_1_gets_the_note(self):
        self.plan(story__json=["NONE", "NONE", "OK"])
        jid = self.run_words("bug", "the", "login", "page", "fails")
        self.assertEqual((self.job(jid)["stage"], self.job(jid)["round"]), ("needs-human", 0))
        self.run_words("rework", jid, "scope", "it", "to", "the", "mobile", "app")
        writer = [c[1] for c in self.calls(jid) if c[0] == "story.json"]
        self.assertTrue(writer[-1].startswith("Rework: read rework-1.md"), writer[-1])
        self.assertIn("round 1", writer[-1])

    def test_second_rework_names_the_earlier_note(self):
        jid = self.run_words("refine", "DEMO-101")
        self.run_words("rework", jid, "first")
        self.run_words("rework", jid, "second")
        last = [c[1] for c in self.calls(jid) if c[0] == "story.json"][-1]
        self.assertTrue(last.startswith("Rework: read rework-2.md"), last)
        self.assertIn("rework-1.md still apply", last)
        self.assertEqual(self.job(jid)["round"], 3)

    def test_jira_rest_error_body_is_not_a_ticket(self):
        self.set_jira_command("print('{\"errorMessages\": [\"Issue does not exist\"]}')")
        jid = self.run_words("refine", "DEMO-555")
        self.assertEqual(self.job(jid)["stage"], "needs-human")
        self.assertIn("Jira pull failed for DEMO-555", self.job(jid)["gate_reasons"][0])
        self.assertEqual(os.listdir(os.path.join(self.jobs, jid, "context", "jira")), [])

    def test_jira_command_that_fails_with_text_on_stdout_is_not_a_ticket(self):
        self.set_jira_command("import sys; print('Error: 401 Unauthorized'); sys.exit(1)")
        jid = self.run_words("refine", "DEMO-555")
        self.assertEqual(self.job(jid)["stage"], "needs-human")
        self.assertEqual(os.listdir(os.path.join(self.jobs, jid, "context", "jira")), [])

    def test_refine_maps_the_type_of_a_markdown_ticket(self):
        self.set_jira_command("import sys; print('# %s: x\\n\\n**Type:** Bug\\n**Parent:** none\\n' % sys.argv[1])")
        jid = self.run_words("refine", "DEMO-555")
        self.assertEqual(self.job(jid)["type"], "bug")

    def test_refine_stops_for_an_epic_ticket(self):
        jid = self.run_words("refine", "DEMO-100")
        job = self.job(jid)
        self.assertEqual(job["stage"], "needs-human")
        self.assertIn("is an Epic", job["gate_reasons"][0])

    def test_refine_needs_one_key(self):
        jid = self.run_words("refine", "demo-101")
        self.assertEqual(self.job(jid)["jira_key"], "DEMO-101")
        for bad in (["refine", "DEMO-101", "please"], ["refine", "https://jira.example/browse/DEMO-101"],
                    ["approve"], ["rework", jid]):
            with self.assertRaises(SFError) as cm:
                self.run_words(*bad)
            self.assertEqual(cm.exception.code, 2)
        self.assertEqual(len(os.listdir(self.jobs)), 2)  # the one job and its number marker

    def test_error_in_a_run_gives_the_claim_back(self):
        real = orchestrator._review
        orchestrator._review = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
        self.addCleanup(setattr, orchestrator, "_review", real)
        with self.assertRaises(RuntimeError):
            self.run_words("refine", "DEMO-101")
        jid = sorted(x for x in os.listdir(self.jobs) if not x.startswith("."))[0]
        self.assertEqual(self.job(jid)["stage"], "review")
        self.assertIsNone(self.job(jid)["claimed_by"])
        self.assertFalse(os.path.exists(os.path.join(self.jobs, jid, ".claim")))
        orchestrator._review = real
        self.run_words("resume", jid)
        self.assertEqual(self.job(jid)["stage"], "ready")

    def test_next_records_the_job_on_the_backlog_line_even_when_the_run_fails(self):
        backlog_path = os.path.join(self.tmp, "backlog.md")
        with open(backlog_path, "w") as f:
            f.write("# Backlog\n\n- [ ] refine: DEMO-101\n- [ ] bug: login fails\n")
        self.setenv(STORY_FACTORY_BACKLOG=backlog_path)
        self.run_words("next")
        real = orchestrator._draft
        orchestrator._draft = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
        self.addCleanup(setattr, orchestrator, "_draft", real)
        with self.assertRaises(RuntimeError):
            self.run_words("next")
        with open(backlog_path) as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[2], "- [x] refine: DEMO-101 → 001-refine-demo-101")
        self.assertEqual(lines[3], "- [x] bug: login fails → 002-login-fails")

    def test_children_takes_over_a_child_whose_holder_died(self):
        import socket
        import subprocess
        from sflib import claims
        jid = self.run_words("epic", "DEMO-100")
        first = sorted(self.job(jid)["children"].values())[0]
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        claims.claim(first, who="%s:%d" % (socket.gethostname(), gone.pid))
        self.run_words("children", jid)
        self.assertEqual(self.job(first)["stage"], "ready")
        self.assertEqual(self.job(jid)["stage"], "ready")

    def test_bad_agents_config_is_a_config_error(self):
        for agents in ("claude", {"timeout": "1800"}, {"timeout": 0}, {"roles": {"writer": {}}},
                       {"roles": {"story-writer": "copilot"}}, {"harness": "__init__"},
                       {"roles": {"reviewer-tech": {"harness": "nosuch"}}}):
            with self.assertRaises(SFError, msg=repr(agents)) as cm:
                config._resolve({"agents": agents})
            self.assertEqual(cm.exception.code, 2)

    def test_unknown_harness_is_an_error_and_creates_no_job(self):
        with self.assertRaises(SFError) as cm:
            orchestrator.from_words(["an", "idea"], "nosuch")
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("available:", str(cm.exception))
        self.assertEqual(os.listdir(self.jobs), [])

    def test_pick_harness_and_model(self):
        cfg = config._resolve({"agents": {"harness": "claude", "models": {"claude": "opus", "agy": "g"},
                                          "roles": {"reviewer-security": {"harness": "agy", "model": "neon"}}}})
        job = {"harness": "copilot"}
        self.assertEqual(orchestrator.pick(cfg, "story-writer", job), ("copilot", None))
        self.assertEqual(orchestrator.pick(cfg, "reviewer-security", job), ("agy", "neon"))
        self.assertEqual(orchestrator.pick(cfg, "reviewer-security", job, "claude"), ("claude", "opus"))
        self.assertEqual(orchestrator.pick(cfg, "story-writer", {}), ("claude", "opus"))


class HarnessTests(unittest.TestCase):
    ARGS = dict(prompt="P", write="/jobs/001-x/story.json", dirs=["/team/repo"], deny_read=["/secret"],
                model=None, skill=None)

    def test_registry(self):
        for name in ("agy", "claude", "copilot"):
            self.assertIn(name, harnesses.names())
            self.assertTrue(harnesses.get(name).BINS)

    def test_claude_scopes_the_write_to_one_file(self):
        a = claude.argv(**self.ARGS)
        self.assertEqual(a[:5], ["claude", "-p", "P", "--permission-mode", "dontAsk"])
        self.assertIn("Edit(//jobs/001-x/story.json)", a)
        self.assertNotIn("Bash", a)
        self.assertEqual(a[a.index("--tools") + 1:a.index("--tools") + 5], ["Read", "Grep", "Glob", "Write"])
        self.assertIn("Read(//secret/**)", a)
        self.assertEqual(a[a.index("--add-dir") + 1], "/team/repo")
        self.assertNotIn("--model", a)
        self.assertIn("--restricted", a)
        self.assertIn("--strict-mcp-config", a)

    def test_claude_skill_run_gets_no_bare_read_rule_and_named_tools(self):
        a = claude.argv(**dict(self.ARGS, skill="pull-jira-ticket"))
        allowed = a[a.index("--allowedTools") + 1:a.index("--tools")]
        self.assertEqual(allowed, ["Skill(pull-jira-ticket)", "Edit(//jobs/001-x/story.json)"])
        self.assertNotIn("--restricted", a)

    def test_copilot_role_sees_file_tools_only_and_team_repos_are_write_denied(self):
        a = copilot.argv(**self.ARGS)
        self.assertIn("--available-tools=view,create,edit,grep,glob", a)
        self.assertIn("--disallow-temp-dir", a)
        self.assertIn("--deny-tool=write(/team/repo/**)", a)
        outside = copilot.argv(**dict(self.ARGS, dirs=["/team/repo", "/jobs/001-x"]))
        self.assertNotIn("--deny-tool=write(/jobs/001-x/**)", outside)  # the job folder holds the output file
        self.assertEqual(copilot.DROP_ENV, ("COPILOT_ALLOW_ALL", "COPILOT_ASSISTED_APPROVAL"))

    def test_copilot_scopes_the_write_to_one_file(self):
        a = copilot.argv(**dict(self.ARGS, model="m"))
        self.assertIn("--allow-tool=write(/jobs/001-x/story.json)", a)
        self.assertIn("--deny-tool=shell", a)
        self.assertIn("--deny-tool=read(/secret/**)", a)
        self.assertEqual(a[a.index("--add-dir") + 1], "/team/repo")
        self.assertEqual(a[a.index("--model") + 1], "m")

    def test_agy_scopes_the_write_to_one_file(self):
        a = agy.argv(**self.ARGS)
        settings = json.loads(a[a.index("--settings") + 1])
        perms = settings["permissions"]
        self.assertEqual(settings["agentMode"], "")  # Default mode: Auto mode does not ask before a write
        self.assertEqual(perms["allow"], ["write_file(/jobs/001-x/story.json)", "edit_file(/jobs/001-x/story.json)"])
        self.assertEqual(perms["deny"], ["read_file(/secret)", "command(*)", "mcp(*)"])

    def test_skill_run_names_the_skill(self):
        self.assertIn("Skill(pull-jira-ticket)", claude.argv(**dict(self.ARGS, skill="pull-jira-ticket")))
        self.assertNotIn("--deny-tool=shell", copilot.argv(**dict(self.ARGS, skill="pull-jira-ticket")))


if __name__ == "__main__":
    unittest.main()
