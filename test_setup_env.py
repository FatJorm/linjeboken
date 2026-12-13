import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import setup_env


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "requirements.txt").write_text("pypdf>=5.0\n", encoding="utf-8")
        self.environment = self.root / ".venv"
        if os.name == "nt":
            self.python = self.environment / "Scripts" / "python.exe"
        else:
            self.python = self.environment / "bin" / "python"

    @patch("setup_env.subprocess.run")
    def test_creates_environment_and_installs_dependencies(self, run):
        setup_env.setup(self.root)

        calls = [call.args[0] for call in run.call_args_list]
        self.assertEqual(calls[0][1:3], ["-m", "venv"])
        self.assertEqual(calls[0][-1], str(self.environment))
        self.assertEqual(calls[1][0], str(self.python))
        self.assertEqual(calls[3], [
            str(self.python), "-m", "pip", "install", "-r",
            str(self.root / "requirements.txt"),
        ])

    @patch("setup_env.subprocess.run")
    def test_reuses_existing_environment(self, run):
        self.python.parent.mkdir(parents=True)
        self.python.touch()
        (self.environment / "pyvenv.cfg").touch()

        setup_env.setup(self.root)

        self.assertEqual(len(run.call_args_list), 4)
        self.assertEqual(run.call_args_list[0].args[0][0], str(self.python))

    @patch("setup_env.subprocess.run")
    def test_invalid_existing_environment_is_not_overwritten(self, run):
        self.environment.mkdir()
        with self.assertRaisesRegex(RuntimeError, "not a valid virtual environment"):
            setup_env.setup(self.root)
        run.assert_not_called()

    @patch("setup_env.subprocess.run")
    def test_tkinter_failure_stops_installation(self, run):
        run.side_effect = [
            None,
            None,
            subprocess.CalledProcessError(1, ["python", "-c", "import tkinter"]),
        ]
        with self.assertRaisesRegex(RuntimeError, "Tkinter is unavailable"):
            setup_env.setup(self.root)
        self.assertEqual(run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
