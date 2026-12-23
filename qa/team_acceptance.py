"""Compatibility for release consoles started before dedicated team acceptance was added."""
import os
from pathlib import Path
import sys


def legacy_team_checks(group):
    # Only a full release run provides the staged Caddy, browser and Node environment.
    if os.environ.get("LAB_QA_TEAM_SEPARATE") == "1" or not all(
        os.environ.get(k) for k in ("LAB_QA_CADDY", "LAB_QA_NODE", "PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    ):
        return
    tree = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(tree / "deploy"))
    try:
        from release_pipeline import run_team_tests
    finally:
        sys.path.pop(0)
    print(f"Running team acceptance from staged release tools: {group}", flush=True)
    run_team_tests(sys.executable, tree, os.environ.copy(), sys.stdout.buffer, group=group)
