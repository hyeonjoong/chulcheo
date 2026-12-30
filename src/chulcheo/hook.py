"""Stop hook: ask the agent once to open or mark the sources it never opened."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .check import CITING, NEVER, SNIPPET, Finding, check, documents
from .refs import find
from .transcript import Session, SessionError, Written, read

SHOW = 8
LIMIT = 10  # seconds for the whole check; after that the hook lets the agent stop and says nothing
INNER = "CHULCHEO_HOOK_INNER"
PROJECT_FILES = re.compile(r"(?:^|[/\\])(?:readme|changelog|contributing|claude|agents|license|security)(?:\.[\w-]{1,20}){0,3}$", re.I)
WORK_PAGES = re.compile(r"^https?://(?:www\.)?(?:github|gitlab|bitbucket)\.[a-z]+/.*/(?:pulls?|pull-requests|merge_requests|compare|commits?|actions|runs|releases|issues)\b", re.I)


def needs_asking(f: Finding) -> bool:
    """Only sources on the web and papers. File names, own pull requests and addresses to visit are normal in messages about code."""
    if f.marked or f.kind not in ("url", "doi", "arxiv", "pmid"):
        return False
    if f.kind == "url":
        if not f.asked or WORK_PAGES.match(f.source):
            return False
        if not re.search(rf"(?:{CITING}|[.!?]\s+){re.escape(f.source)}", f.sentence, re.I) and not any(q.startswith('"') for q in f.asked):
            return False  # "the app runs at ..." is not a citation
    if f.verdict == NEVER:
        return bool(f.asked) or f.access != "given by the user"
    if f.verdict == SNIPPET:
        return bool(f.asked) and re.search(r"appears in a (?:search result|subagent|link)", f.why) is not None
    return False


def _texts(session: Session, event: dict) -> list[Written]:
    """What the agent wrote in this turn: documents, except a project's own files, and the answer."""
    end = max((x.at for x in session.seen), default=0) + 1
    docs = [d for d in documents(session, last_only=True) if not d.name.startswith("final message") and not PROJECT_FILES.search(d.name)]
    if last := event.get("last_assistant_message"):
        docs.append(Written("your answer", str(last), end, session.turns))
    return docs


def answer(event: dict) -> dict:
    """The hook's reply. Empty means: let the agent stop."""
    if event.get("hook_event_name") != "Stop" or event.get("stop_hook_active"):
        return {}
    path = Path(str(event.get("transcript_path", ""))).expanduser()
    if not path.is_file():
        return {}  # nothing to compare with
    session = read(path, subagents=False)
    if not any(find(d.text, paths=False) for d in _texts(session, event)):
        return {}  # nothing cited, so the subagents' transcripts, which can be large, are not needed
    session = read(path)
    found = [f for d in _texts(session, event) for f in check(session, d) if needs_asking(f)]
    if not found:
        return {}
    rows = list(dict.fromkeys(f"- {f.source[:300]} ({f.where}): {f.why[:300]}" for f in found))
    more = f"\n- and {len(rows) - SHOW} more" if len(rows) > SHOW else ""
    return {
        "decision": "block",
        "reason": "chulcheo compared the sources you cite with what this session received. These were not opened:\n"
        + "\n".join(rows[:SHOW])
        + more
        + "\nFor each one, open it and check that it says what you wrote, or say next to it that you did not open it, or remove it. Do not guess. This is asked once.",
    }


def main() -> int:
    """Run the check in a second process, since only that can be stopped in the middle of a slow search."""
    data = sys.stdin.buffer.read()
    if not os.environ.get(INNER):
        try:
            r = subprocess.run([sys.executable, "-P", "-m", "chulcheo", "hook"], input=data, capture_output=True, timeout=LIMIT, env=os.environ | {INNER: "1"})
        except (subprocess.TimeoutExpired, OSError):
            return 0
        sys.stdout.buffer.write(r.stdout)
        sys.stderr.buffer.write(r.stderr)
        return min(r.returncode, 1) if r.returncode >= 0 else 0
    try:
        event = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):  # empty, broken or not UTF-8: nothing that the person could act on
        return 0
    try:
        out = answer(event if isinstance(event, dict) else {})
    except (SessionError, ValueError, OSError) as e:
        print(f"chulcheo did not check this answer: {e}", file=sys.stderr)
        return 1  # shown to the user, does not block
    if out:
        sys.stdout.buffer.write((json.dumps(out) + "\n").encode("utf-8"))
    return 0


def settings() -> dict:
    # -P keeps Python from importing files of the project it runs in, such as a planted json.py.
    command = f'"{Path(sys.executable).as_posix()}" -P -m chulcheo hook'
    return {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": command, "timeout": 30}]}]}}
