#!/usr/bin/env python3
"""Quality ratchet: the number of suppressed lint and type errors may only go down.

Each threshold file holds the number of suppressions src/ contains today. Adding one
fails the check. Removing one also fails until the threshold is lowered, which locks
the improvement in.
"""

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
SUPPRESSIONS = {
    "type: ignore": (re.compile(r"#\s*type:\s*ignore"), ".type-ignore-threshold"),
    "noqa": (re.compile(r"#\s*noqa"), ".noqa-threshold"),
}


def count_matches(pattern: re.Pattern[str], source_dir: Path) -> int:
    """Count matches of a pattern in every Python file under a directory."""
    return sum(len(pattern.findall(path.read_text())) for path in source_dir.rglob("*.py"))


def compare(name: str, count: int, threshold: int, threshold_file: str) -> str | None:
    """Return what to do about a changed count, or None if it is unchanged."""
    if count > threshold:
        return f"{name}: {count} in src/, limit is {threshold}. Fix the cause instead of suppressing it."
    if count < threshold:
        return f"{name}: down to {count}. Lower {threshold_file} from {threshold} to {count}."
    return None


def main() -> int:
    """Check every suppression count against its threshold."""
    problems = []
    for name, (pattern, threshold_file) in SUPPRESSIONS.items():
        count = count_matches(pattern, PROJECT_ROOT / "src")
        threshold = int((PROJECT_ROOT / threshold_file).read_text())
        problems.append(compare(name, count, threshold, threshold_file))
        print(f"{name}: {count} (threshold {threshold})")
    failures = [problem for problem in problems if problem]
    print("\n".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
