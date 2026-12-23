"""Run either distributable package tests or the repository integration suite."""

from __future__ import annotations

import argparse
import os
import sys
import unittest
from pathlib import Path


def iter_cases(suite: unittest.TestSuite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from iter_cases(item)
        else:
            yield item


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=("package", "repository"), required=True)
    args = parser.parse_args()
    tests_dir = Path(__file__).resolve().parent
    os.environ.setdefault("PYTHON", sys.executable)
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.path.insert(0, str(tests_dir))
    loader = unittest.TestLoader()
    suite = loader.discover(str(tests_dir), pattern="test_*.py")
    if args.suite == "repository":
        extra = tests_dir / "integration"
        if not (extra / "test_workspace.py").is_file():
            parser.error("Workspace fixtures are unavailable. Run --suite package in a standalone installation.")
        suite.addTests(unittest.TestLoader().discover(str(extra), pattern="test_*.py"))
    chosen = list(iter_cases(suite))
    if not chosen or loader.errors:
        parser.error(f"Could not discover tests: {loader.errors}")
    print(f"suite={args.suite} selected={len(chosen)}", flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(chosen))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
