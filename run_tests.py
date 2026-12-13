#!/usr/bin/env python3
"""Run the desktop and Android unit-test suites for a local pre-push check."""

import os
from pathlib import Path
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parent


def check_android_reports(report_dir):
    reports = sorted(report_dir.glob("TEST-*.xml"))
    if not reports:
        print("No Android unit-test reports found.", file=sys.stderr)
        return False
    count = 0
    try:
        for report in reports:
            suite = ET.parse(report).getroot()
            count += int(suite.attrib["tests"])
            if any(int(suite.attrib.get(field, "0")) for field in ("failures", "errors", "skipped")):
                print(f"Android tests failed or were skipped: {report}", file=sys.stderr)
                return False
    except (OSError, ET.ParseError, KeyError, ValueError) as error:
        print(f"Could not read Android test reports: {error}", file=sys.stderr)
        return False
    if not count:
        print("No Android unit tests ran.", file=sys.stderr)
        return False
    return True


def run_python_tests():
    suite = unittest.defaultTestLoader.discover(str(ROOT), pattern="test_*.py", top_level_dir=str(ROOT))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.testsRun == 0 or result.skipped:
        print("Python tests must run without skips, including Tkinter tests.", file=sys.stderr)
        return False
    return result.wasSuccessful()


def run_android_tests():
    android = ROOT / "android"
    wrapper = android / ("gradlew.bat" if os.name == "nt" else "gradlew")
    if not wrapper.is_file():
        print(f"Android Gradle wrapper not found: {wrapper}", file=sys.stderr)
        return False
    environment = os.environ.copy()
    if not environment.get("ANDROID_HOME") and not environment.get("ANDROID_SDK_ROOT"):
        if os.name == "nt":
            local_app_data = environment.get("LOCALAPPDATA")
            default_sdk = Path(local_app_data) / "Android" / "Sdk" if local_app_data else None
        elif sys.platform == "darwin":
            default_sdk = Path.home() / "Library" / "Android" / "sdk"
        else:
            default_sdk = Path.home() / "Android" / "Sdk"
        if default_sdk is not None and default_sdk.is_dir():
            environment["ANDROID_HOME"] = str(default_sdk)
    try:
        result = subprocess.run(
            [str(wrapper), ":app:cleanTestDebugUnitTest", ":app:testDebugUnitTest",
             "--no-daemon", "--rerun-tasks"],
            cwd=android,
            check=False,
            stdin=subprocess.DEVNULL,
            env=environment,
        )
    except OSError as error:
        print(f"Could not run Android tests: {error}", file=sys.stderr)
        return False
    return result.returncode == 0 and check_android_reports(
        android / "app" / "build" / "test-results" / "testDebugUnitTest"
    )


def main():
    print("Running Python unit tests...", flush=True)
    if not run_python_tests():
        return 1
    print("Running Android unit tests...", flush=True)
    if not run_android_tests():
        return 1
    print("All unit tests passed.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
