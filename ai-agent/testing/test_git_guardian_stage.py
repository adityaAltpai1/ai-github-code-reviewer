"""Tests for Git Guardian's immediate staged-file scope check."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from git_guardian.stage_guard import check_staged_paths


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
ASSIGNMENTS = {
    "active_developer": "adityaAltpai1",
    "developers": {
        "adityaAltpai1": {
            "display_name": "Aditya",
            "module": "Login",
            "branch": "feature/login",
            "allowed_files": [
                "taskboard-frontend/src/pages/LoginPage.jsx",
                "taskboard-frontend/src/context/AuthContext.jsx",
                "taskboard-frontend/src/components/PrivateRoute.jsx",
            ],
        },
        "singhaditya4743": {
            "display_name": "Aditya Singh",
            "module": "Dashboard",
            "branch": "feature/dashboard",
            "allowed_files": [
                "taskboard-frontend/src/pages/BoardPage.jsx",
                "taskboard-frontend/src/components/Header.jsx",
            ],
        },
    },
}


class GitGuardianStageGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self._git("init", "--quiet")
        self._git("config", "user.name", "Test Developer")
        self._git("config", "user.email", "test@example.invalid")
        (self.root / "taskboard-frontend/src/pages").mkdir(parents=True)
        (self.root / "taskboard-frontend/src/components").mkdir(parents=True)
        (self.root / "taskboard-frontend/src/pages/LoginPage.jsx").write_text("base\n")
        (self.root / "taskboard-frontend/src/pages/BoardPage.jsx").write_text("base\n")
        (self.root / ".gitignore").write_text("assignments.json\n")
        self._git("add", ".")
        self._git("commit", "--quiet", "-m", "initial")
        self.config_path = self.root / "assignments.json"
        self.config_path.write_text(json.dumps(ASSIGNMENTS), encoding="utf-8")

    def tearDown(self):
        self.temp_dir.cleanup()

    def _git(self, *args, env=None):
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )

    def _staged_paths(self):
        result = self._git("diff", "--cached", "--name-only", "-z")
        return [item.decode() for item in result.stdout.split(b"\0") if item]

    def test_login_file_remains_staged_for_developer_one(self):
        login_file = self.root / "taskboard-frontend/src/pages/LoginPage.jsx"
        login_file.write_text("updated login\n")
        self._git("add", "taskboard-frontend/src/pages/LoginPage.jsx")

        rejected = check_staged_paths(self.root, self.config_path)

        self.assertEqual(rejected, [])
        self.assertEqual(self._staged_paths(), ["taskboard-frontend/src/pages/LoginPage.jsx"])

    def test_dashboard_file_is_immediately_unstaged_for_developer_one(self):
        dashboard_file = self.root / "taskboard-frontend/src/pages/BoardPage.jsx"
        dashboard_file.write_text("updated dashboard\n")
        self._git("add", "taskboard-frontend/src/pages/BoardPage.jsx")
        output = io.StringIO()

        with contextlib.redirect_stderr(output):
            rejected = check_staged_paths(self.root, self.config_path)

        self.assertEqual(rejected, ["taskboard-frontend/src/pages/BoardPage.jsx"])
        self.assertEqual(self._staged_paths(), [])
        self.assertEqual(dashboard_file.read_text(), "updated dashboard\n")
        self.assertIn("belongs to Dashboard", output.getvalue())
        self.assertIn("singhaditya4743", output.getvalue())
        self.assertIn("working tree", output.getvalue())

    def test_mixed_add_keeps_allowed_file_and_unstages_only_dashboard_file(self):
        login_file = self.root / "taskboard-frontend/src/pages/LoginPage.jsx"
        dashboard_file = self.root / "taskboard-frontend/src/pages/BoardPage.jsx"
        login_file.write_text("updated login\n")
        dashboard_file.write_text("updated dashboard\n")
        self._git("add", ".")

        rejected = check_staged_paths(self.root, self.config_path)

        self.assertEqual(rejected, ["taskboard-frontend/src/pages/BoardPage.jsx"])
        self.assertEqual(self._staged_paths(), ["taskboard-frontend/src/pages/LoginPage.jsx"])

    def test_missing_identity_config_unstages_all_staged_files(self):
        login_file = self.root / "taskboard-frontend/src/pages/LoginPage.jsx"
        login_file.write_text("updated login\n")
        self._git("add", "taskboard-frontend/src/pages/LoginPage.jsx")
        missing_path = self.root / "missing-assignments.json"
        output = io.StringIO()

        with contextlib.redirect_stderr(output):
            with self.assertRaisesRegex(ValueError, "Local assignment config is missing"):
                check_staged_paths(self.root, missing_path)

        self.assertEqual(self._staged_paths(), [])
        self.assertEqual(login_file.read_text(), "updated login\n")

    def test_developer_two_keeps_dashboard_file_and_unstages_login_file(self):
        config = dict(ASSIGNMENTS)
        config["active_developer"] = "singhaditya4743"
        self.config_path.write_text(json.dumps(config), encoding="utf-8")
        login_file = self.root / "taskboard-frontend/src/pages/LoginPage.jsx"
        dashboard_file = self.root / "taskboard-frontend/src/pages/BoardPage.jsx"
        login_file.write_text("updated login\n")
        dashboard_file.write_text("updated dashboard\n")
        self._git("add", ".")
        output = io.StringIO()

        with contextlib.redirect_stderr(output):
            rejected = check_staged_paths(self.root, self.config_path)

        self.assertEqual(rejected, ["taskboard-frontend/src/pages/LoginPage.jsx"])
        self.assertEqual(self._staged_paths(), ["taskboard-frontend/src/pages/BoardPage.jsx"])
        self.assertIn("belongs to Login", output.getvalue())
        self.assertIn("adityaAltpai1", output.getvalue())

    def test_post_index_hook_unstages_wrong_file_during_git_add(self):
        guardian_dir = self.root / "ai-agent/git_guardian"
        (guardian_dir / "hooks").mkdir(parents=True)
        (guardian_dir / "stage_guard.py").write_bytes(
            (REPOSITORY_ROOT / "ai-agent/git_guardian/stage_guard.py").read_bytes()
        )
        (guardian_dir / "assignments.json").write_text(json.dumps(ASSIGNMENTS), encoding="utf-8")
        hook_source = REPOSITORY_ROOT / "ai-agent/git_guardian/hooks/post-index-change"
        hook_target = self.root / ".git/hooks/post-index-change"
        hook_target.write_bytes(hook_source.read_bytes())
        if os.name != "nt":
            hook_target.chmod(0o755)
        dashboard_file = self.root / "taskboard-frontend/src/pages/BoardPage.jsx"
        dashboard_file.write_text("updated dashboard\n")
        environment = os.environ.copy()
        environment["GIT_GUARDIAN_PYTHON"] = sys.executable

        self._git("add", "taskboard-frontend/src/pages/BoardPage.jsx", env=environment)

        self.assertEqual(self._staged_paths(), [])
        self.assertEqual(dashboard_file.read_text(), "updated dashboard\n")


if __name__ == "__main__":
    unittest.main()
