#!/usr/bin/env python3
"""Install this repository's pre-push hook without overwriting an existing hook."""

from pathlib import Path
import stat
import subprocess
import sys


ROOT = Path(__file__).resolve().parent


def install(root=ROOT):
    source = root / "scripts" / "pre-push"
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-path", "hooks"],
            cwd=root, check=True, capture_output=True, text=True,
        )
        hook_dir = Path(result.stdout.strip())
        if not hook_dir.is_absolute():
            hook_dir = root / hook_dir
        hook_dir.mkdir(parents=True, exist_ok=True)
        destination = hook_dir / "pre-push"
        content = source.read_bytes()
        try:
            with destination.open("xb") as target:
                target.write(content)
        except FileExistsError:
            if not destination.is_file() or destination.read_bytes() != content:
                raise RuntimeError(f"Existing pre-push hook was not overwritten: {destination}")
        destination.chmod(destination.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return destination
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(f"Could not install pre-push hook: {error}") from error


def main():
    try:
        destination = install()
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Installed pre-push hook: {destination}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
