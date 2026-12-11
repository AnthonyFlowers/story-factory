from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import helpers
import test_gate
from sflib import claims
from test_jobs import JobsTestCase

# A long-lived "session" that runs each command line from stdin in its own short-lived shell,
# the way an agent's Bash tool does. `; echo` keeps sh from exec'ing sf.py in its place.
SESSION = r'''
import json, subprocess, sys
for line in sys.stdin:
    r = subprocess.run(["sh", "-c", line.strip() + "; echo rc=$?"], capture_output=True, text=True)
    print(json.dumps(r.stdout), flush=True)
'''


class DefaultLabelTests(JobsTestCase):
    def session(self):
        p = subprocess.Popen([sys.executable, "-c", SESSION], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             text=True, env=self.env)
        self.addCleanup(self.end, p)
        return p

    def end(self, p):
        p.stdin.close()
        p.wait()
        p.stdout.close()

    def call(self, p, *args):
        p.stdin.write(" ".join(shlex.quote(a) for a in (sys.executable, helpers.SF) + args) + "\n")
        p.stdin.flush()
        out, _, rc = json.loads(p.stdout.readline()).rpartition("rc=")
        return int(rc), out.strip()

    def test_default_label_outlives_the_one_call_shell(self):
        a, b = self.session(), self.session()
        rc, jid = self.call(a, "new-job", "--type", "story", "--idea", "session A job")
        self.assertEqual(rc, 0, jid)
        with open(os.path.join(self.jobs, jid, "job.json")) as f:
            self.assertEqual(json.load(f)["claimed_by"].rpartition(":")[2], str(a.pid))
        for s in (b, a):  # a second claim is BUSY for the holder too
            rc, out = self.call(s, "claim", jid)
            self.assertEqual(rc, 3, out)
            self.assertTrue(out.startswith("BUSY %s " % jid), out)

    def test_default_label_of_an_exited_session_is_taken_over(self):
        a, b = self.session(), self.session()
        rc, jid = self.call(a, "new-job", "--type", "story", "--idea", "session A job")
        self.assertEqual(rc, 0, jid)
        self.end(a)
        rc, out = self.call(b, "claim", jid)
        self.assertEqual(rc, 0, out)
        self.assertIn("took over a stale claim", out)


class DefaultWhoTests(unittest.TestCase):
    def pid(self, table, ppid=50):
        def ps(cmd, **kw):
            if cmd[-1] not in table:
                raise OSError("no ps")
            return subprocess.CompletedProcess(cmd, 0, stdout=table[cmd[-1]])

        with mock.patch.object(claims.subprocess, "run", ps), mock.patch.object(claims.os, "getppid", lambda: ppid):
            return int(claims.default_who().rpartition(":")[2])

    def test_walks_past_shells(self):
        self.assertEqual(self.pid({"50": "   40 /bin/zsh\n", "40": "   30 -zsh\n",
                                   "30": "    1 /Applications/My App/claude\n"}), 30)
        self.assertEqual(self.pid({"50": "   40 python3\n"}), 50)

    def test_falls_back_to_the_ppid(self):
        self.assertEqual(self.pid({}), 50)  # ps fails
        self.assertEqual(self.pid({"50": "   40 sh\n", "40": "\n"}), 50)  # ps prints nothing
        self.assertEqual(self.pid({"50": "    1 sh\n"}), 50)  # reached pid 1


class ClaimTests(JobsTestCase):
    def job(self, jid):
        with open(os.path.join(self.jobs, jid, "job.json")) as f:
            return json.load(f)

    def test_new_job_auto_claims(self):
        jid = self.new("claim me")
        self.assertTrue(os.path.isfile(os.path.join(self.jobs, jid, ".claim")))
        self.assertTrue(self.job(jid)["claimed_by"])
        r = self.sf("claim", jid, "--who", "other")
        self.assertEqual(r.returncode, 3)
        self.assertTrue(r.stdout.startswith("BUSY %s " % jid))

    def test_release_then_claim(self):
        jid = self.new("claim me")
        self.assertEqual(self.sf("release", jid).returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.jobs, jid, ".claim")))
        self.assertIsNone(self.job(jid)["claimed_by"])
        r = self.sf("claim", jid, "--who", "sess-a")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "CLAIMED " + jid))
        self.assertEqual(self.job(jid)["claimed_by"], "sess-a")

    def test_force(self):
        jid = self.new("claim me")
        self.assertEqual(self.sf("claim", jid, "--who", "b").returncode, 3)
        r = self.sf("claim", jid, "--who", "b", "--force")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.job(jid)["claimed_by"], "b")

    def test_dead_holder_is_taken_over(self):
        import socket
        jid = self.new("stale")
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        self.sf("claim", jid, "--who", "%s:%d" % (socket.gethostname(), dead.pid), "--force")
        r = self.sf("claim", jid, "--who", "sess-b")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("took over a stale claim", r.stdout)
        self.assertEqual(self.job(jid)["claimed_by"], "sess-b")

    def test_live_or_custom_holder_stays_busy(self):
        import socket
        jid = self.new("live")
        self.sf("claim", jid, "--who", "%s:%d" % (socket.gethostname(), os.getpid()), "--force")
        self.assertEqual(self.sf("claim", jid, "--who", "x").returncode, 3)
        self.sf("claim", jid, "--who", "custom-label", "--force")
        self.assertEqual(self.sf("claim", jid, "--who", "x").returncode, 3)
        self.sf("claim", jid, "--who", "otherhost:99999999", "--force")
        self.assertEqual(self.sf("claim", jid, "--who", "x").returncode, 3)

    def test_concurrent_claims_one_winner(self):
        jid = self.new("race")
        self.sf("release", jid)
        rcs = []

        def go(i):
            rcs.append(self.sf("claim", jid, "--who", "s%d" % i).returncode)

        ts = [threading.Thread(target=go, args=(i,)) for i in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(rcs), [0, 3, 3, 3])

    def test_escalate_releases(self):
        jid = self.new("esc")
        r = self.sf("escalate", jid, "--why", "test")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.jobs, jid, ".claim")))
        self.assertIsNone(self.job(jid)["claimed_by"])
        self.assertEqual(self.job(jid)["gate_reasons"], ["escalated: test"])


class GateReleaseTests(test_gate.GateTests):
    def test_gate_apply_releases_claim(self):
        self.assertEqual(self.sf("claim", "900-sample", "--who", "me").returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.job, ".claim")))
        r = self.sf("gate", "900-sample", "--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.job, ".claim")))
        with open(os.path.join(self.job, "job.json")) as f:
            self.assertIsNone(json.load(f)["claimed_by"])


# Do not re-run GateTests' own cases under this module.
for _n in [n for n in dir(GateReleaseTests) if n.startswith("test_") and n != "test_gate_apply_releases_claim"]:
    setattr(GateReleaseTests, _n, None)

if __name__ == "__main__":
    unittest.main()
