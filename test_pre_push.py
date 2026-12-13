from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import install_hooks
import run_tests


class TestRunnerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))

    def test_python_success_and_failure_and_skips(self):
        for successful, count, skips, expected in (
            (True, 1, [], True),
            (False, 1, [], False),
            (True, 0, [], False),
            (True, 1, [("test", "reason")], False),
        ):
            result = SimpleNamespace(
                testsRun=count, skipped=skips, wasSuccessful=lambda: successful
            )
            with self.subTest(successful=successful, count=count, skips=skips), \
                    patch("run_tests.unittest.defaultTestLoader.discover"), \
                    patch("run_tests.unittest.TextTestRunner") as runner:
                runner.return_value.run.return_value = result
                self.assertEqual(run_tests.run_python_tests(), expected)

    def test_android_exit_code_and_invocation_error(self):
        for returncode, expected in ((0, True), (1, False)):
            with self.subTest(returncode=returncode), \
                    patch("run_tests.subprocess.run", return_value=SimpleNamespace(returncode=returncode)) as run, \
                    patch("run_tests.check_android_reports", return_value=True):
                self.assertEqual(run_tests.run_android_tests(), expected)
                self.assertIn(":app:cleanTestDebugUnitTest", run.call_args.args[0])
                self.assertIn(":app:testDebugUnitTest", run.call_args.args[0])
                self.assertIn("--rerun-tasks", run.call_args.args[0])
        with patch("run_tests.subprocess.run", side_effect=OSError("unavailable")):
            self.assertFalse(run_tests.run_android_tests())

    def test_android_preserves_explicit_sdk_location(self):
        environment = os.environ.copy()
        environment["ANDROID_HOME"] = "explicit-sdk"
        with patch.dict(os.environ, environment, clear=True), \
                patch("run_tests.subprocess.run", return_value=SimpleNamespace(returncode=0)) as run, \
                patch("run_tests.check_android_reports", return_value=True):
            self.assertTrue(run_tests.run_android_tests())
            self.assertEqual(run.call_args.kwargs["env"]["ANDROID_HOME"], "explicit-sdk")

    def test_android_reports_require_executed_non_skipped_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            self.assertFalse(run_tests.check_android_reports(path))
            report = path / "TEST-example.xml"
            for content, expected in (
                ('<testsuite tests="2" failures="0" errors="0" skipped="0"/>', True),
                ('<testsuite tests="2" failures="1" errors="0" skipped="0"/>', False),
                ('<testsuite tests="2" failures="0" errors="0" skipped="1"/>', False),
                ('<testsuite tests="0"/>', False),
                ('<testsuite/>', False),
                ('invalid', False),
            ):
                with self.subTest(content=content):
                    report.write_text(content, encoding="utf-8")
                    self.assertEqual(run_tests.check_android_reports(path), expected)

    def test_main_stops_on_failure(self):
        with patch("run_tests.run_python_tests", return_value=False), \
                patch("run_tests.run_android_tests") as android:
            self.assertEqual(run_tests.main(), 1)
            android.assert_not_called()
        with patch("run_tests.run_python_tests", return_value=True), \
                patch("run_tests.run_android_tests", return_value=False):
            self.assertEqual(run_tests.main(), 1)
        with patch("run_tests.run_python_tests", return_value=True), \
                patch("run_tests.run_android_tests", return_value=True):
            self.assertEqual(run_tests.main(), 0)


class HookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="hook test ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repository with spaces"
        self.remote = self.root / "remote.git"
        self.env = os.environ.copy()
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR"):
            self.env.pop(key, None)
        self.repo.mkdir()
        self.git("init", "--quiet")
        subprocess.run(["git", "init", "--bare", "--quiet", str(self.remote)], check=True, env=self.env)
        (self.repo / "scripts").mkdir()
        (self.repo / "scripts" / "pre-push").write_bytes(
            (install_hooks.ROOT / "scripts" / "pre-push").read_bytes()
        )

    def git(self, *args, check=True):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], check=check,
            text=True, capture_output=True, env=self.env,
        )

    def test_install_is_idempotent_and_preserves_existing_hook(self):
        with patch.dict(os.environ, self.env, clear=True):
            destination = install_hooks.install(self.repo)
            self.assertEqual(destination.read_bytes(), (self.repo / "scripts" / "pre-push").read_bytes())
            self.assertEqual(install_hooks.install(self.repo), destination)
            destination.write_text("# existing hook\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "not overwritten"):
                install_hooks.install(self.repo)
        self.assertEqual(destination.read_text(encoding="utf-8"), "# existing hook\n")

    def test_custom_hooks_path_is_respected(self):
        self.git("config", "core.hooksPath", "custom-hooks")
        with patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(install_hooks.install(self.repo), self.repo / "custom-hooks" / "pre-push")

    def test_git_push_is_blocked_on_failure_and_allowed_on_success(self):
        with patch.dict(os.environ, self.env, clear=True):
            install_hooks.install(self.repo)
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(self.repo / ".venv")], check=True)
        (self.repo / "tracked.txt").write_text("test\n", encoding="utf-8")
        self.git("add", "tracked.txt")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "--quiet", "-m", "test")
        self.git("remote", "add", "origin", str(self.remote))
        runner = self.repo / "run_tests.py"
        runner.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        failed = self.git("push", "origin", "HEAD:refs/heads/test", check=False)
        self.assertNotEqual(failed.returncode, 0, failed.stderr)
        refs = subprocess.run(
            ["git", "--git-dir", str(self.remote), "show-ref", "--verify", "refs/heads/test"],
            capture_output=True, env=self.env,
        )
        self.assertNotEqual(refs.returncode, 0)
        runner.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        success = self.git("push", "origin", "HEAD:refs/heads/test", check=False)
        self.assertEqual(success.returncode, 0, success.stderr)


if __name__ == "__main__":
    unittest.main()
