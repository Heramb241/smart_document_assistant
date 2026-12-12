"""Run lint, format check, type check and tests. Usage: python scripts/check.py"""

import subprocess
import sys
from pathlib import Path

COMMANDS = (
    ["ruff", "check", "."],
    ["ruff", "format", "--check", "."],
    ["mypy"],
    ["pytest"],
)

root = Path(__file__).parent.parent
codes = [
    subprocess.run([sys.executable, "-m", *c], cwd=root).returncode for c in COMMANDS
]
sys.exit(any(codes))
