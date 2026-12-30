"""Plain text, Markdown and JSON output."""

from __future__ import annotations

import re
from collections import Counter

from .check import FOUND, NEVER, NOT_THERE, SNIPPET, UNKNOWN, VERDICTS, Finding
from .transcript import Session

ORDER = [NOT_THERE, NEVER, SNIPPET, UNKNOWN, FOUND]
BY_MODEL = "a fetch tool's answer, which can be a summary written by another model and not the page itself"


def summary(findings: list[Finding]) -> dict[str, int]:
    n = Counter(f.verdict for f in findings)
    return {v: n[v] for v in ORDER}


def as_json(session: Session, findings: list[Finding], checked: list[str]) -> dict:
    return {
        "session": session.path.name,
        "transcripts": session.transcripts,
        "unreadable_lines": session.bad_lines,
        "checked": checked,
        "summary": summary(findings),
        "findings": [f.as_dict() for f in sorted(findings, key=lambda f: ORDER.index(f.verdict))],
    }


def _detail(f: Finding) -> list[tuple[str, str]]:
    seen = f.access + (f", {f.tool}" if f.tool else "") + (f", {f.seen_in}" if f.seen_in else "")
    rows = [("in", f.where), ("says", _short(f.sentence, 260))]
    if f.access:
        rows.append(("access", seen))
    if f.why:
        rows.append(("why", _short(f.why, 420)))
    if f.passage:
        label = "found" if f.verdict == FOUND else "text" if f.verdict != NOT_THERE else "closest"
        rows.append((label, _short(f.passage, 420)))
    if f.by_model:
        rows.append(("weaker", BY_MODEL))
    if f.marked:
        rows.append(("marked", "the sentence itself says the source was not read or not verified"))
    if f.online:
        rows.append(("online", f.online))
    return rows


def _short(s: str, n: int) -> str:
    s = "".join(c for c in " ".join(s.split()) if c.isprintable())  # no terminal codes from a page
    return s if len(s) <= n else s[: n - 4].rstrip() + " ..."


def head(session: Session, findings: list[Finding], checked: list[str]) -> str:
    n = summary(findings)
    subs = f" and {session.transcripts - 1} subagent transcript{'s' if session.transcripts != 2 else ''}" if session.transcripts > 1 else ""
    out = f"{len(findings)} citation{'' if len(findings) == 1 else 's'} in {len(checked)} text{'' if len(checked) == 1 else 's'}, compared with {session.path.name}{subs}"
    if findings:
        out += "\n" + ", ".join(f"{c} {v}" for v, c in n.items() if c)
    if marked := sum(f.marked for f in findings):
        out += f"\n{marked} of them say{'s' if marked == 1 else ''} in the sentence that the source was not read or not verified"
    if session.bad_lines:
        out += f"\n{session.bad_lines} lines of the transcript could not be read"
    return out


def as_text(session: Session, findings: list[Finding], checked: list[str]) -> str:
    out = [head(session, findings, checked)]
    for v in ORDER:
        for f in (f for f in findings if f.verdict == v):
            out.append(f"\n{v.upper()}  {_short(f.source, 300)}")
            out += [f"  {k:<8}{t}" for k, t in _detail(f)]
    if not findings:
        out.append("No citations or quotations were found.")
    return "\n".join(out)


def _md(s: str) -> str:
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", s)


def as_markdown(session: Session, findings: list[Finding], checked: list[str]) -> str:
    out = ["# Source check", "", _md(head(session, findings, checked)).replace("\n", "\n\n"), "", "| verdict | meaning | count |", "|---|---|---|"]
    out += [f"| {v} | {VERDICTS[v]} | {c} |" for v, c in summary(findings).items()]
    for v in ORDER:
        rows = [f for f in findings if f.verdict == v]
        if rows:
            out += ["", f"## {v.capitalize()}"]
        for f in rows:
            out += ["", f"### {_md(_short(f.source, 300))}", ""] + [f"- {k}: {_md(t)}" for k, t in _detail(f)]
    return "\n".join(out) + "\n"
