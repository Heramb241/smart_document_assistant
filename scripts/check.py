"""Run lint, format check, type check and tests. Usage: python scripts/check.py

Ends with a summary of each step and the test counts. Fails if any step fails, or
if any test was skipped or marked xfail, so every test has to really pass.
"""

import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).parent.parent
STEPS = (
    ("Lint", ["ruff", "check", "."]),
    ("Format", ["ruff", "format", "--check", "."]),
    ("Types", ["mypy"]),
)


def run(command: list[str]) -> bool:
    """Run one tool with this Python. Return True if it passed."""
    return subprocess.run([sys.executable, "-m", *command], cwd=ROOT).returncode == 0


def read_test_counts(report: Path) -> dict[str, int]:
    """Read the passed, failed, error and skipped counts from a JUnit XML report.

    JUnit counts xfailed and xpassed tests as skipped, so they show up there.
    """
    if not report.exists():
        return {}
    root = ElementTree.parse(report).getroot()
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    if suite is None:
        return {}
    counts = {key: int(suite.get(key, "0")) for key in ("failures", "errors")}
    counts["skipped"] = int(suite.get("skipped", "0"))
    counts["total"] = int(suite.get("tests", "0"))
    counts["passed"] = (
        counts["total"] - counts["failures"] - counts["errors"] - counts["skipped"]
    )
    return counts


def main() -> int:
    """Run every step, print the summary and return the exit code."""
    results = [(name, run(command)) for name, command in STEPS]
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "pytest.xml"
        tests_ran = run(["pytest", f"--junitxml={report}"])
        counts = read_test_counts(report)
    all_passed = tests_ran and counts.get("skipped", 0) == 0
    results.append(("Tests", all_passed))

    lines = ["", "Summary"]
    lines += [f"  {name:<7} {'passed' if ok else 'FAILED'}" for name, ok in results]
    if counts:
        lines.append(
            f"  {counts['passed']} of {counts['total']} tests passed, "
            f"{counts['failures']} failed, {counts['errors']} errors, "
            f"{counts['skipped']} skipped or xfailed"
        )
    if counts.get("skipped"):
        lines.append("  Skipped and xfailed tests count as failures.")
    sys.stdout.write("\n".join(lines) + "\n")
    return 0 if all(ok for _, ok in results) else 1


if __name__ == "__main__":
    sys.exit(main())
