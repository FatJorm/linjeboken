#!/usr/bin/env python3
"""Create a virtual environment and install the GUI's dependencies."""

import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
MIN_PYTHON = (3, 10)


def run(command, failure_message):
    try:
        subprocess.run(command, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(f"{failure_message}: {error}") from error


def setup(root=ROOT):
    if sys.version_info < MIN_PYTHON:
        raise RuntimeError("Python 3.10 or later is required.")

    requirements = root / "requirements.txt"
    if not requirements.is_file():
        raise RuntimeError(f"Cannot find {requirements}.")

    environment = root / ".venv"
    if os.name == "nt":
        python = environment / "Scripts" / "python.exe"
    else:
        python = environment / "bin" / "python"

    if environment.exists():
        if not (environment / "pyvenv.cfg").is_file() or not python.is_file():
            raise RuntimeError(
                f"{environment} is not a valid virtual environment for this platform. "
                "Inspect it before trying again."
            )
        print(f"Using existing virtual environment: {environment}", flush=True)
    else:
        print(f"Creating virtual environment: {environment}", flush=True)
        run(
            [sys.executable, "-m", "venv", str(environment)],
            "Could not create the virtual environment. Ensure Python's venv module is installed",
        )

    run(
        [str(python), "-c", "import sys; sys.exit(sys.version_info < (3, 10))"],
        "The virtual environment requires Python 3.10 or later",
    )
    run(
        [str(python), "-c", "import tkinter; from tkinter import ttk"],
        "Tkinter is unavailable. Install Python with Tcl/Tk support, then recreate the virtual environment if necessary",
    )
    print("Installing dependencies...", flush=True)
    run(
        [str(python), "-m", "pip", "install", "-r", str(requirements)],
        "Could not install dependencies",
    )
    run([str(python), "-c", "import pypdf, tkinter"], "Dependency verification failed")

    print("\nSetup complete. Start the GUI from the repository folder with:")
    if os.name == "nt":
        print(r"  .\.venv\Scripts\python.exe .\linjebok_gui.py")
    else:
        print("  .venv/bin/python linjebok_gui.py")


def main():
    try:
        setup()
    except RuntimeError as error:
        print(f"Setup failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
