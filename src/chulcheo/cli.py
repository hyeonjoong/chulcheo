"""Command line."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, hook
from .check import check, documents
from .online import look_up
from .report import as_json, as_markdown, as_text
from .transcript import SessionError, Written, locate, read


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="chulcheo", description="Did the agent open the sources it cites, and does the text it saw say that?")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    out = argparse.ArgumentParser(add_help=False)
    out.add_argument("--json", action="store_true", help="print JSON")
    out.add_argument("--markdown", metavar="FILE", help="write a Markdown report to a new file")
    out.add_argument("--online", action="store_true", help="also ask each address whether it answers (uses the network)")
    a = sub.add_parser("session", parents=[out], help="check the final messages of a session and the documents it wrote")
    a.add_argument("session", help="path to a session .jsonl file, or a session id")
    a.add_argument("--last", action="store_true", help="only the last turn")
    b = sub.add_parser("check", parents=[out], help="check one document against a session")
    b.add_argument("file")
    b.add_argument("--session", required=True, help="path to a session .jsonl file, or a session id")
    sub.add_parser("hook", help="answer a Claude Code Stop hook on standard input")
    sub.add_parser("hook-settings", help="print the settings that turn the hook on")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    if args.cmd == "hook":
        return hook.main()
    if args.cmd == "hook-settings":
        print(json.dumps(hook.settings(), indent=2))
        return 0
    try:
        session = read(locate(args.session))
        if args.cmd == "check":
            path = Path(args.file)
            text = path.read_text(encoding="utf-8-sig")
            docs = [Written(path.name, text, max((x.at for x in session.seen), default=0) + 1)]
        else:
            docs = documents(session, args.last)
        findings = [f for d in docs for f in check(session, d)]
        if args.online:
            look_up(findings)
        names = [d.name for d in docs]
        if args.markdown:
            with open(args.markdown, "x", encoding="utf-8", newline="\n") as f:
                f.write(as_markdown(session, findings, names))
            print(f"Report written to {args.markdown}", file=sys.stderr)
        if args.json:
            print(json.dumps(as_json(session, findings, names), ensure_ascii=False, indent=2))
        elif not args.markdown:
            print(as_text(session, findings, names))
    except FileExistsError:
        print(f"{args.markdown} exists already and was not changed. Give another name.", file=sys.stderr)
        return 2
    except UnicodeDecodeError:
        print(f"{args.file} is not a UTF-8 text file.", file=sys.stderr)
        return 2
    except (SessionError, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    return 0
