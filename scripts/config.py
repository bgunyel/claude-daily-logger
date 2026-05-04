"""Path constants for claude-daily-logger."""

from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
HOOKS_DIR = ROOT_DIR / "hooks"

GLOBAL_STATE_DIR = Path.home() / ".claude" / "memory-compiler"
REGISTRY_FILE = GLOBAL_STATE_DIR / "projects.json"
LAST_FLUSH_FILE = GLOBAL_STATE_DIR / "last-flush.json"
FLUSH_LOG_FILE = GLOBAL_STATE_DIR / "flush.log"


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def today_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")


def ensure_global_state_dir() -> None:
    GLOBAL_STATE_DIR.mkdir(parents=True, exist_ok=True)
