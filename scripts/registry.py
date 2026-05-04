"""
Project registry for claude-daily-logger.

Maps project roots to per-project daily log directories. Persisted at
~/.claude/memory-compiler/projects.json.

Resolution is by longest-ancestor match against the registry itself:
given a cwd, the resolver walks through all registered paths and returns
the longest one that is an ancestor of (or equal to) the cwd. If none
match, resolution returns None and the session-start hook bootstraps a
new registration.

This makes the registry a hierarchy, not a flat map: subdirectories of
a registered project inherit its daily log dir, but sibling sub-projects
inside the same git monorepo can each be registered as their own
boundary.

CLI:
  registry.py resolve <cwd>             Print resolved project key, or (none)
  registry.py get <project_key>         Print daily_log_dir or empty
  registry.py register <key> <dir>      Persist a mapping
  registry.py list                      Print all registered projects
  registry.py git-toplevel <cwd>        Print git toplevel or (none)
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from config import REGISTRY_FILE, ensure_global_state_dir


def find_git_toplevel(cwd: Path) -> str | None:
    """Return the git toplevel for a cwd, or None if not in a git repo."""
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return str(Path(result.stdout.strip()).resolve())
    except (subprocess.SubprocessError, FileNotFoundError):
        pass
    return None


def load_registry() -> dict:
    if not REGISTRY_FILE.exists():
        return {}
    try:
        return json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_registry(registry: dict) -> None:
    ensure_global_state_dir()
    REGISTRY_FILE.write_text(json.dumps(registry, indent=2), encoding="utf-8")


def resolve_project_key(cwd: Path) -> str | None:
    """Return the deepest registered ancestor of cwd, or None if none match."""
    cwd = cwd.resolve()
    registry = load_registry()

    best: str | None = None
    best_len = -1

    for key in registry.keys():
        try:
            key_path = Path(key).resolve()
        except (OSError, ValueError):
            continue
        if cwd == key_path or cwd.is_relative_to(key_path):
            depth = len(key_path.parts)
            if depth > best_len:
                best = str(key_path)
                best_len = depth

    return best


def get_daily_log_dir(project_key: str) -> str | None:
    entry = load_registry().get(project_key)
    if not entry:
        return None
    return entry.get("daily_log_dir")


def register_project(project_key: str, daily_log_dir: str) -> None:
    registry = load_registry()
    registry[project_key] = {
        "daily_log_dir": daily_log_dir,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    }
    save_registry(registry)


def main() -> int:
    if len(sys.argv) < 2:
        print(
            "Usage: registry.py {resolve|get|register|list|git-toplevel} ...",
            file=sys.stderr,
        )
        return 2

    cmd = sys.argv[1]

    if cmd == "resolve":
        if len(sys.argv) < 3:
            print("Usage: registry.py resolve <cwd>", file=sys.stderr)
            return 2
        result = resolve_project_key(Path(sys.argv[2]))
        print(result if result else "(none)")
        return 0

    if cmd == "get":
        if len(sys.argv) < 3:
            print("Usage: registry.py get <project_key>", file=sys.stderr)
            return 2
        result = get_daily_log_dir(sys.argv[2])
        if result:
            print(result)
        return 0

    if cmd == "register":
        if len(sys.argv) < 4:
            print(
                "Usage: registry.py register <project_key> <daily_log_dir>",
                file=sys.stderr,
            )
            return 2
        project_key = str(Path(sys.argv[2]).resolve())
        daily_log_dir = str(Path(sys.argv[3]).resolve())
        register_project(project_key, daily_log_dir)
        print(f"Registered: {project_key} -> {daily_log_dir}")
        return 0

    if cmd == "list":
        registry = load_registry()
        if not registry:
            print("(no projects registered)")
            return 0
        for key, entry in sorted(registry.items()):
            print(
                f"{key}\n  -> {entry.get('daily_log_dir')}\n"
                f"     (since {entry.get('created_at')})"
            )
        return 0

    if cmd == "git-toplevel":
        if len(sys.argv) < 3:
            print("Usage: registry.py git-toplevel <cwd>", file=sys.stderr)
            return 2
        result = find_git_toplevel(Path(sys.argv[2]))
        print(result if result else "(none)")
        return 0

    print(f"Unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
