#!/usr/bin/env python3
"""pilot_framework.py : checks pilots/ and scripts/play.py with a pretend table, pretend models and pretend agents.

Runs each file of tests/pilot/ in a process of its own, so that none can change what another one sees. Needs no
container, no packages and no keys."""

import subprocess
import sys
from pathlib import Path

files = sorted((Path(__file__).resolve().parent / "pilot").glob("test_*.py"))
failed = []
for file in files:
    print(f"--- {file.name}", flush=True)
    if subprocess.run([sys.executable, str(file)]).returncode:
        failed.append(file.name)
print("FAIL: " + ", ".join(failed) if failed or not files else "PASS")
sys.exit(bool(failed) or not files)
