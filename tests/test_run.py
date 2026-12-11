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
        self.assertIn(self.job(jid)["stage"], ("ready", "needs-human"))
        for cid in epic["children"].values():
            self.assertIn(self.job(cid)["stage"], ("ready", "needs-human"))
            self.assertIsNone(self.job(cid)["claimed_by"])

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

    def test_copilot_scopes_the_write_to_one_file(self):
        a = copilot.argv(**dict(self.ARGS, model="m"))
        self.assertIn("--allow-tool=write(/jobs/001-x/story.json)", a)
        self.assertIn("--deny-tool=shell", a)
        self.assertIn("--deny-tool=read(/secret/**)", a)
        self.assertEqual(a[a.index("--add-dir") + 1], "/team/repo")
        self.assertEqual(a[a.index("--model") + 1], "m")

    def test_agy_scopes_the_write_to_one_file(self):
        a = agy.argv(**self.ARGS)
        perms = json.loads(a[a.index("--settings") + 1])["permissions"]
        self.assertEqual(perms["allow"], ["write_file(/jobs/001-x/story.json)", "edit_file(/jobs/001-x/story.json)"])
        self.assertEqual(perms["deny"], ["read_file(/secret/**)"])

    def test_skill_run_names_the_skill(self):
        self.assertIn("Skill(pull-jira-ticket)", claude.argv(**dict(self.ARGS, skill="pull-jira-ticket")))
        self.assertNotIn("--deny-tool=shell", copilot.argv(**dict(self.ARGS, skill="pull-jira-ticket")))


if __name__ == "__main__":
    unittest.main()
