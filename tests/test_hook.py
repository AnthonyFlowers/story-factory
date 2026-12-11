from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

import helpers

HOOK = os.path.join(helpers.REPO, "scripts", "hooks", "pre-commit")


class PreCommitHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q"], cwd=self.tmp, check=True, capture_output=True)

    def run_hook(self, *paths):
        """Force-add the paths (created empty) and run the hook; stderr stays bytes."""
        for p in paths:
            full = os.path.join(self.tmp, p)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, "w").close()
        subprocess.run(["git", "add", "-f", "--"] + list(paths), cwd=self.tmp, check=True, capture_output=True)
        return subprocess.run(["sh", HOOK], cwd=self.tmp, capture_output=True)

    def assert_blocked(self, path, shown=None):
        r = self.run_hook(path)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn((shown or path).encode("utf-8"), r.stderr)

    def test_non_ascii_name_blocks(self):
        self.assert_blocked("factory/jobs/001-x/context/jira/Zahlungsänderung.md")

    def test_double_quote_name_blocks(self):
        self.assert_blocked('factory/jobs/001-x/say "hi".md')

    def test_backslash_name_blocks(self):
        self.assert_blocked("factory/jobs/001-x/a\\nb.md")

    def test_space_name_blocks(self):
        self.assert_blocked("factory/jobs/001-x/two words.md")

    def test_newline_name_blocks(self):
        # Split on the newline, this name would read as the allowed .gitkeep plus a harmless "secret".
        self.assert_blocked("factory/jobs/.gitkeep\nsecret", shown="factory/jobs/.gitkeep?secret")

    def test_allowed_gitkeep_passes(self):
        r = self.run_hook("factory/jobs/.gitkeep", "notes/Änderung \"x\".md")
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
