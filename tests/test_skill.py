from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest

import helpers

SKILL = os.path.join(helpers.REPO, ".claude", "skills", "story", "SKILL.md")


class SkillTests(unittest.TestCase):
    """The Claude Code `/story` skill is only a wrapper around `sf.py run`."""

    def setUp(self):
        with open(SKILL) as f:
            self.text = f.read()
        m = re.match(r"^---\n(.*?)\n---\n", self.text, re.S)
        self.assertIsNotNone(m, "no frontmatter")
        self.front = dict((k.strip(), v.strip()) for k, _, v in
                          (line.partition(":") for line in m.group(1).splitlines()))

    def test_frontmatter(self):
        self.assertEqual(self.front["name"], "story")
        self.assertEqual(self.front["disable-model-invocation"], "true")
        self.assertEqual(self.front["allowed-tools"], "Bash(python3 scripts/sf.py run *), Bash(python3 scripts/sf.py render *)")

    def test_every_action_is_one_the_cli_has(self):
        usage = subprocess.run([sys.executable, helpers.SF, "run", "--help"], capture_output=True, text=True).stdout
        for name in ("bug", "spike", "epic", "refine", "next", "approve", "rework", "resume", "children"):
            self.assertIn(name, self.front["argument-hint"])
            self.assertIn("`%s`" % name, self.text)
            self.assertRegex(usage, r"\b%s\b" % name)
        self.assertIn("--harness", usage)

    def test_sf_commands_exist(self):
        usage = subprocess.run([sys.executable, helpers.SF, "-h"], capture_output=True, text=True).stdout
        used = set(re.findall(r"sf\.py ([a-z-]+)", self.text))
        self.assertEqual(used, {"run", "render"})
        for name in used:
            self.assertRegex(usage, r"(?m)^\s+%s\s" % name)

    def test_it_does_not_orchestrate(self):
        self.assertLessEqual(len(self.text.splitlines()), 30)
        self.assertIn("never write to Jira", self.text)


if __name__ == "__main__":
    unittest.main()
