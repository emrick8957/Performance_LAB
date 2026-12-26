"""Compatibility for release consoles started before dedicated team acceptance was added."""
import os
from pathlib import Path
import sys


def _staged_checks(flag):
    # Only a full release run provides the staged Caddy, browser and Node environment.
    return os.environ.get(flag) != "1" and all(
        os.environ.get(k) for k in ("LAB_QA_CADDY", "LAB_QA_NODE", "PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    )


def legacy_version_checks():
    if not _staged_checks("LAB_QA_VERSION_SEPARATE"):
        return
    tree = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(tree / "deploy"))
    try:
        from release_pipeline import run_version_checks
    finally:
        sys.path.pop(0)
    print("Running version checks from staged release tools", flush=True)
    run_version_checks(sys.executable, tree, os.environ.copy(), sys.stdout.buffer, browser=True)


def legacy_team_checks(group):
    if not _staged_checks("LAB_QA_TEAM_SEPARATE"):
        return
    tree = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(tree / "deploy"))
    try:
        from release_pipeline import run_team_tests
    finally:
        sys.path.pop(0)
    print(f"Running team acceptance from staged release tools: {group}", flush=True)
    run_team_tests(sys.executable, tree, os.environ.copy(), sys.stdout.buffer, group=group)
