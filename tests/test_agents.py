from __future__ import annotations

import os
import re
import unittest

import helpers

AGENTS = os.path.join(helpers.REPO, "agents")
SPEC = {
    "story-writer": "story.json",
    "reviewer-invest": "round-<N>/review-invest.md",
    "reviewer-ac": "round-<N>/review-ac.md",
    "reviewer-tech": "round-<N>/review-tech.md",
    "reviewer-security": "round-<N>/review-security.md",
    "story-approver": "decision.md",
}
# Role prompts are shared by every agent CLI: no tool names or model names of one harness.
HARNESS_WORDS = ("Claude", "Copilot", "SendMessage", "subagent", "Write tool", "Read, Grep")


def parse(name):
    with open(os.path.join(AGENTS, name + ".md")) as f:
        text = f.read()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    assert m, "no frontmatter in %s" % name
    fm = {}
    for line in m.group(1).splitlines():
        k, v = line.split(":", 1)
        fm[k.strip()] = v.strip().strip('"')
    return fm, m.group(2)


class AgentTests(unittest.TestCase):
    def test_agents(self):
        for name, out in SPEC.items():
            with self.subTest(agent=name):
                fm, body = parse(name)
                self.assertEqual(sorted(fm), ["description", "name"])
                self.assertEqual(fm["name"], name)
                self.assertIn(out, body)
                self.assertIn("exactly one file", body)
                self.assertIn("Job folder: <abs job dir>. Repo root: <abs factory root>.", body)
                self.assertIn("No estimates", body)
                if name.startswith("reviewer-"):
                    self.assertIn("VERDICT: PASS", body)
                    self.assertIn("FLAGS:", body)
                if name == "story-approver":
                    self.assertIn("NEEDS-HUMAN", body)
                    self.assertIn("## Escalation", body)

    def test_prompts_name_no_harness(self):
        for name in list(SPEC) + ["jira-puller"]:
            with self.subTest(agent=name):
                fm, body = parse(name)
                for word in HARNESS_WORDS:
                    self.assertNotIn(word, body + fm["description"])

    def test_no_stray_agent_files(self):
        self.assertEqual(sorted(f[:-3] for f in os.listdir(AGENTS) if f.endswith(".md")),
                         sorted(list(SPEC) + ["jira-puller"]))
        self.assertFalse(os.path.exists(os.path.join(helpers.REPO, ".claude", "agents")))


class ReviewerWriteRuleTests(unittest.TestCase):
    def test_reviewers_must_write_the_file(self):
        for name in ("reviewer-invest", "reviewer-ac", "reviewer-tech", "reviewer-security"):
            with self.subTest(agent=name):
                self.assertIn("Never return the review as your reply", parse(name)[1])


if __name__ == "__main__":
    unittest.main()
