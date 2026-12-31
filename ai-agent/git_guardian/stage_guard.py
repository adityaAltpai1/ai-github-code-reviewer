"""Reject staged paths outside the active developer's assigned file scope."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ASSIGNMENTS_PATH = Path(__file__).resolve().with_name("assignments.json")
REENTRANT_ENV = "GIT_GUARDIAN_UNSTAGING"


class GuardianConfigurationError(ValueError):
    """Raised when the local developer assignment config is missing or invalid."""


def _run_git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=check,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _load_active_assignment(config_path: Path) -> tuple[str, dict[str, Any], dict[str, Any]]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise GuardianConfigurationError(
            f"Local assignment config is missing: {config_path}. Copy assignments.example.json to assignments.json and set active_developer."
        ) from error
    except (OSError, json.JSONDecodeError) as error:
        raise GuardianConfigurationError(f"Could not read local assignment config: {error}") from error

    if not isinstance(config, dict):
        raise GuardianConfigurationError("Assignment config must be a JSON object.")
    active = config.get("active_developer")
    developers = config.get("developers")
    if not isinstance(active, str) or not active.strip() or active.startswith("SET_"):
        raise GuardianConfigurationError("Set active_developer to a configured GitHub username.")
    if not isinstance(developers, dict):
        raise GuardianConfigurationError("Assignment config must contain a developers object.")
    assignment = developers.get(active)
    if not isinstance(assignment, dict):
        raise GuardianConfigurationError(
            f"active_developer {active!r} has no assignment in the developers object."
        )

    module = assignment.get("module")
    allowed_files = assignment.get("allowed_files")
    if not isinstance(module, str) or not module.strip():
        raise GuardianConfigurationError(f"Assignment for {active!r} needs a module name.")
    if (
        not isinstance(allowed_files, list)
        or not allowed_files
        or any(not isinstance(path, str) or not path.strip() for path in allowed_files)
    ):
        raise GuardianConfigurationError(
            f"Assignment for {active!r} needs a non-empty allowed_files list."
        )

    normalized = {_normalize_path(path) for path in allowed_files}
    if len(normalized) != len(allowed_files):
        raise GuardianConfigurationError(
            f"Assignment for {active!r} has duplicate or invalid allowed file paths."
        )
    return active, assignment, developers


def _normalize_path(path: str) -> str:
    normalized = path.replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    parts = normalized.split("/")
    if not normalized or normalized.startswith("/") or any(part in {"", ".", ".."} for part in parts):
        raise GuardianConfigurationError(f"Invalid repository-relative path in assignment: {path!r}.")
    return "/".join(parts).casefold()


def _staged_paths(root: Path) -> list[str]:
    result = _run_git(root, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACDMRT")
    return [os.fsdecode(path) for path in result.stdout.split(b"\0") if path]


def _find_owner(path: str, developers: dict[str, Any]) -> tuple[str, str] | None:
    normalized = _normalize_path(path)
    for username, assignment in developers.items():
        allowed_files = assignment.get("allowed_files", []) if isinstance(assignment, dict) else []
        if any(
            isinstance(allowed, str) and _normalize_path(allowed) == normalized
            for allowed in allowed_files
        ):
            return username, str(assignment.get("module", "Unassigned"))
    return None


def _unstage_paths(root: Path, paths: list[str]) -> None:
    if not paths:
        return
    environment = os.environ.copy()
    environment[REENTRANT_ENV] = "1"
    completed = subprocess.run(
        ["git", "-C", str(root), "reset", "--quiet", "--", *paths],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
        check=False,
    )
    if completed.returncode != 0:
        detail = os.fsdecode(completed.stderr).strip()
        raise RuntimeError(detail or "Git could not remove unauthorized paths from the index.")


def check_staged_paths(
    root: Path = REPOSITORY_ROOT,
    config_path: Path = DEFAULT_ASSIGNMENTS_PATH,
) -> list[str]:
    """Unstage out-of-scope paths and return them; leave their working files intact."""
    if os.environ.get(REENTRANT_ENV) == "1":
        return []

    staged = _staged_paths(root)
    if not staged:
        return []

    try:
        active, assignment, developers = _load_active_assignment(config_path)
    except GuardianConfigurationError:
        # Unknown identity means the Guardian cannot establish permission. Leave
        # the working tree intact but clear the index to fail closed.
        _unstage_paths(root, staged)
        raise

    allowed = {_normalize_path(path) for path in assignment["allowed_files"]}
    rejected = [path for path in staged if _normalize_path(path) not in allowed]
    if not rejected:
        return []

    _unstage_paths(root, rejected)
    for path in rejected:
        owner = _find_owner(path, developers)
        if owner and owner[0] != active:
            print(
                f"Git Guardian: unstaged {path!r}; it belongs to {owner[1]} "
                f"(assigned to {owner[0]}), outside your {assignment['module']} module.",
                file=sys.stderr,
            )
        else:
            print(
                f"Git Guardian: unstaged {path!r}; it is outside your "
                f"{assignment['module']} module's allowed file list.",
                file=sys.stderr,
            )
    print("The file remains in your working tree. Only its staged copy was removed.", file=sys.stderr)
    return rejected


def main() -> int:
    if os.environ.get(REENTRANT_ENV) == "1":
        return 0
    root = Path(os.environ.get("GIT_WORK_TREE", REPOSITORY_ROOT)).resolve()
    try:
        rejected = check_staged_paths(root=root)
    except (GuardianConfigurationError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Git Guardian stage check failed closed: {error}", file=sys.stderr)
        return 1
    return 1 if rejected else 0


if __name__ == "__main__":
    raise SystemExit(main())
