"""
Memory flush for claude-daily-logger.

Spawned by session-end.py or pre-compact.py as a background process. Reads
pre-extracted conversation context from a .md file, uses the Claude Agent SDK
to decide what's worth saving, and appends the result to today's daily log
in the per-project daily_log_dir.

If the LLM returns FLUSH_OK (nothing worth saving), the daily log file is
NOT touched at all — bootstrap-only sessions leave no trace.

Usage:
    uv run python flush.py <context_file.md> <session_id> <daily_log_dir>
"""

from __future__ import annotations

import os

os.environ["CLAUDE_INVOKED_BY"] = "memory_flush"

import asyncio
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from config import FLUSH_LOG_FILE, LAST_FLUSH_FILE, ensure_global_state_dir

ensure_global_state_dir()

logging.basicConfig(
    filename=str(FLUSH_LOG_FILE),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [flush] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


def load_flush_state() -> dict:
    if LAST_FLUSH_FILE.exists():
        try:
            return json.loads(LAST_FLUSH_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_flush_state(state: dict) -> None:
    LAST_FLUSH_FILE.write_text(json.dumps(state), encoding="utf-8")


def append_to_daily_log(daily_log_dir: Path, content: str, section: str) -> None:
    """Append content to today's daily log.

    Creates the file with a header on first write of the day. Subsequent
    writes only append; existing entries are never touched.
    """
    today = datetime.now(timezone.utc).astimezone()
    daily_log_dir.mkdir(parents=True, exist_ok=True)
    log_path = daily_log_dir / f"{today.strftime('%Y-%m-%d')}.md"

    header = f"# Daily Log: {today.strftime('%Y-%m-%d')}\n\n## Sessions\n\n"
    try:
        with open(log_path, "x", encoding="utf-8") as f:
            f.write(header)
    except FileExistsError:
        pass

    entry = f"### {section} ({today.strftime('%H:%M')})\n\n{content}\n\n"
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(entry)


async def run_flush(context: str) -> str:
    from claude_agent_sdk import (
        AssistantMessage,
        ClaudeAgentOptions,
        ResultMessage,
        TextBlock,
        query,
    )

    prompt = f"""Review the conversation context below and respond with a concise summary
of important items that should be preserved in the daily log.
Do NOT use any tools — just return plain text.

Format your response as a structured daily log entry with these sections:

**Context:** [One line about what the user was working on]

**Key Exchanges:**
- [Important Q&A or discussions]

**Decisions Made:**
- [Any decisions with rationale]

**Lessons Learned:**
- [Gotchas, patterns, or insights discovered]

**Action Items:**
- [Follow-ups or TODOs mentioned]

Skip anything that is:
- Routine tool calls or file reads
- Content that's trivial or obvious
- Trivial back-and-forth or clarification exchanges
- Setup/registration flows for claude-daily-logger itself (the conversation
  may contain a "project not yet registered" bootstrap message and the user
  providing a daily log path — that is NOT worth saving on its own)

Only include sections that have actual content. If nothing is worth saving,
respond with exactly: FLUSH_OK

## Conversation Context

{context}"""

    response = ""

    try:
        async for message in query(
            prompt=prompt,
            options=ClaudeAgentOptions(
                cwd=str(ROOT),
                allowed_tools=[],
                max_turns=2,
            ),
        ):
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        response += block.text
            elif isinstance(message, ResultMessage):
                pass
    except Exception as e:
        import traceback

        logging.error("Agent SDK error: %s\n%s", e, traceback.format_exc())
        response = f"FLUSH_ERROR: {type(e).__name__}: {e}"

    return response


def main() -> None:
    if len(sys.argv) < 4:
        logging.error(
            "Usage: %s <context_file.md> <session_id> <daily_log_dir>", sys.argv[0]
        )
        sys.exit(1)

    context_file = Path(sys.argv[1])
    session_id = sys.argv[2]
    daily_log_dir = Path(sys.argv[3])

    logging.info(
        "flush.py started for session %s, context: %s, dir: %s",
        session_id,
        context_file,
        daily_log_dir,
    )

    if not context_file.exists():
        logging.error("Context file not found: %s", context_file)
        return

    state = load_flush_state()
    if (
        state.get("session_id") == session_id
        and time.time() - state.get("timestamp", 0) < 60
    ):
        logging.info("Skipping duplicate flush for session %s", session_id)
        context_file.unlink(missing_ok=True)
        return

    context = context_file.read_text(encoding="utf-8").strip()
    if not context:
        logging.info("Context file is empty, skipping")
        context_file.unlink(missing_ok=True)
        return

    logging.info("Flushing session %s: %d chars", session_id, len(context))

    response = asyncio.run(run_flush(context))

    if "FLUSH_OK" in response:
        logging.info("Result: FLUSH_OK — daily log untouched")
    elif "FLUSH_ERROR" in response:
        logging.error("Result: %s", response)
        append_to_daily_log(daily_log_dir, response, "Flush Error")
    else:
        logging.info("Result: appended %d chars to %s", len(response), daily_log_dir)
        append_to_daily_log(daily_log_dir, response, "Session")

    save_flush_state({"session_id": session_id, "timestamp": time.time()})

    context_file.unlink(missing_ok=True)

    logging.info("Flush complete for session %s", session_id)


if __name__ == "__main__":
    main()
