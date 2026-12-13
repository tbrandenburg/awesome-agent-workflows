"""Validate every workflow with Dagu, reporting all failures."""

from pathlib import Path
import subprocess
import sys


def main():
    root = Path(__file__).resolve().parents[1]
    command = sys.argv[1:] or ["dagu", "validate"]
    workflows = sorted(
        path.relative_to(root)
        for path in (root / "workflows").iterdir()
        if path.is_file() and path.suffix in (".yaml", ".yml")
    )
    if not workflows:
        sys.exit("No workflows found")

    failed = False
    for workflow in workflows:
        print(f"\nValidating {workflow}", flush=True)
        if subprocess.run([*command, str(workflow)], cwd=root).returncode:
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
