"""Read a Claude Code session: what the agent received, and what it wrote."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .match import Text
from .refs import find, overlap, path_key, url_keys

DOCS = (".md", ".markdown", ".txt", ".rst", ".tex", ".html", ".htm", ".bib", ".org", ".adoc")
FETCHERS = {"curl", "wget", "http", "https", "lynx", "w3m", "links"}
READERS = {"cat", "head", "tail", "sed", "less", "more", "nl", "grep", "rg", "awk", "pdftotext", "bat", "jq", "cut", "type", "strings", "textutil"}
CUT = re.compile(
    r"\[\d[\d,]* (?:characters|lines|chars) (?:truncated|omitted)\]|<persisted-output>|\[Content truncated|were not read|Output too large|\[Truncated|PARTIAL view",
    re.I,
)


MACHINE = ("Stop hook feedback:", "[Request interrupted", "<local-command", "<command-", "Caveat: The messages below")  # user records no user typed

BROWSE = re.compile(r"navigate|goto|open_url|preview_start", re.I)
PAGE_TEXT = re.compile(r"get_page_text|read_page|snapshot|page_content", re.I)


WALL = re.compile(
    r"\b(?:404|403|401|410|429|50[0-4])\b.{0,20}\b(?:not found|forbidden|error|unauthori[sz]ed|unavailable|too many|gone|bad gateway)|\berror (?:404|403|401|410|429|50[0-4])\b"
    r"|\bpage (?:(?:was |could |can)?not (?:be )?found|does not exist|isn.t available)|\baccess (?:is |was )?denied\b"
    r"|\b(?:log|sign) ?in to (?:continue|read|view|access|see)|\b(?:must|need to|have to|asks? .{0,20}to|please) (?:log|sign) ?in\b|\b(?:login|sign-?in) (?:page|wall|required|form)\b"
    r"|\bsubscribe to (?:continue|read)|\bsubscribers only\b|\bbehind a paywall\b"
    r"|\bverify (?:that )?you are (?:a )?human|\bchecking your browser|\bjust a moment\.\.\.|\bcaptcha\b|\benable javascript\b|\bunusual traffic\b"
    r"|\ub85c\uadf8\uc778(?:\uc774|\uc744|\ud574\uc57c| \ud6c4)|\ud68c\uc6d0\ub9cc|\ud398\uc774\uc9c0\ub97c \ucc3e\uc744 \uc218 \uc5c6|\uc874\uc7ac\ud558\uc9c0 \uc54a\ub294 \ud398\uc774\uc9c0|\uc811\uadfc\uc774 (?:\uac70\ubd80|\uc81c\ud55c|\ucc28\ub2e8)|\uc790\ub3d9 ?\uc785\ub825 ?\ubc29\uc9c0",
    re.I,
)
JSON_ERROR = re.compile(r"\s*\{.{0,300}?\"(?:status|code|statusCode|error|message)\"\s*:\s*\"?(?:[45]\d\d\b|not found|forbidden|unauthorized)", re.I | re.S)


def no_page(text: str) -> str:
    """An error page or a login wall is not the source, even when the tool reports success. Only short answers count: a long page may mention a login."""
    if len(text) > 20_000:
        return ""
    status = re.findall(r"(?m)^HTTP/[\d.]+ (\d{3})", text)
    visible = " ".join(re.sub(r"<(script|style)\b.*?</\1>|<[^<>]*>|\[WebFetch note:[^\[\]]*\]", " ", text, flags=re.S | re.I).split())
    if status and int(status[-1]) >= 400 or JSON_ERROR.match(text[:600]) or len(visible) <= 600 and WALL.search(visible):
        return f"an error page or a login wall came back: {visible[:100]}"
    return ""


class SessionError(Exception):
    pass


@dataclass
class Seen:
    """One piece of text the session received, and the source it came from."""

    keys: frozenset[str]
    level: str  # opened, mentioned, user, failed
    text: Text
    tool: str
    where: str
    at: int
    whole: bool = False
    by_model: bool = False  # the fetch tool answers through another model
    lines: tuple[int, int, int] | None = None  # first, last, total
    note: str = ""
    readable: bool = True
    shared: bool = False  # one command printed this together with other sources


@dataclass
class Written:
    """Text the agent produced: a final message or a document."""

    name: str
    text: str
    at: int
    turn: int = 0


@dataclass
class Session:
    path: Path
    seen: list[Seen] = field(default_factory=list)
    messages: list[Written] = field(default_factory=list)
    files: dict[str, Written] = field(default_factory=dict)
    aliases: list[tuple[frozenset[str], frozenset[str]]] = field(default_factory=list)
    wrote: dict[str, int] = field(default_factory=dict)
    pages: dict[str, frozenset[str]] = field(default_factory=dict)  # the page a browser tool has open, by transcript
    turns: int = 0
    transcripts: int = 1
    bad_lines: int = 0


def locate(name: str, home: Path | None = None) -> Path:
    """A path to a session file, or a session id (or its beginning) under ~/.claude/projects."""
    p = Path(name).expanduser()
    if p.is_file():
        return p
    if p.is_dir() or "/" in name or "\\" in name or not re.fullmatch(r"[\w-]+", name):
        raise SessionError(f"No session file at {name}.")
    root = (home or Path.home()) / ".claude" / "projects"
    hits = sorted(root.glob(f"*/{name}*.jsonl"))
    if not hits:
        raise SessionError(f"No session starting with {name} under {root}.")
    if len(hits) > 1:
        raise SessionError(f"{len(hits)} sessions start with {name}. Give more of the id, or a path.")
    return hits[0]


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return ""


def _no_reminders(text: str) -> str:
    out, at = [], 0
    while (a := text.find("<system-reminder>", at)) >= 0 and (b := text.find("</system-reminder>", a)) >= 0:
        out.append(text[at:a])
        at = b + len("</system-reminder>")
    return "".join(out) + text[at:]


def _strings(v: Any) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return [s for x in v.values() for s in _strings(x)]
    if isinstance(v, list):
        return [s for x in v for s in _strings(x)]
    return []


def _load(path: Path, session: Session, label: str) -> list[tuple[str, dict, str]]:
    out = []
    last = ""
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    session.bad_lines += 1
                    continue
                if isinstance(d, dict):
                    last = d["timestamp"] if isinstance(d.get("timestamp"), str) else last
                    out.append((last, d, f"{label}:{n}"))
    except OSError as e:
        raise SessionError(f"Cannot read {path}: {e.strerror or e}") from e
    return out


def read(path: Path, subagents: bool = True) -> Session:
    s = Session(path)
    rows = [(*r, True) for r in _load(path, s, path.name)]
    subs = sorted((path.parent / path.stem / "subagents").rglob("*.jsonl")) if subagents else []
    for sub in subs:
        rows += [(*r, False) for r in _load(sub, s, sub.relative_to(path.parent).as_posix())]
    s.transcripts += len(subs)
    if not rows:
        raise SessionError(f"{path} holds no session records.")
    if subs:
        rows.sort(key=lambda r: r[0])  # stable: the order inside one file stays
    calls: dict[str, tuple[str, dict]] = {}
    pending: Written | None = None
    known = False
    for at, (_, d, where, main) in enumerate(rows):
        main = main and not d.get("isSidechain") and not d.get("parent_tool_use_id")
        if d.get("type") == "attachment" and isinstance(d.get("attachment"), dict):
            _attachment(s, d["attachment"], where, at)
            continue
        msg = d.get("message")
        if d.get("type") not in ("user", "assistant") or not isinstance(msg, dict):
            continue
        known = True
        content = msg.get("content")
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if d["type"] == "assistant":
            if main and (t := _text(content)).strip():
                same = pending and pending.at >= 0 and msg.get("id") and pending.name == f"message {msg['id']}"
                pending = Written(f"message {msg.get('id', '')}", f"{pending.text}\n{t}" if same and pending else t, at, s.turns)
            for b in blocks:
                if b.get("type") == "tool_use" and isinstance(b.get("input"), dict):
                    calls[str(b.get("id"))] = (str(b.get("name")), b["input"])
                    if main:
                        pending = None  # text before a tool call is not the final message
            continue
        results = [b for b in blocks if b.get("type") == "tool_result"]
        for b in results:
            name, given = calls.get(str(b.get("tool_use_id")), ("", {}))
            extra = d.get("toolUseResult", d.get("tool_use_result"))
            _result(s, name, given, b, extra if isinstance(extra, dict) else {}, where, at)
        if results or not main or d.get("isMeta") or d.get("isCompactSummary"):
            continue
        t = _no_reminders(_text(content))
        if t.lstrip().startswith("<task-notification>"):
            _mentions(s, t, frozenset(), "a subagent's report", where, at)
        elif t.strip() and not t.lstrip().startswith(MACHINE):
            if pending:
                s.messages.append(pending)
                pending = None
            s.turns += 1
            keys = frozenset(k for r in find(t) for k in r.keys)
            s.seen.append(Seen(keys, "user", Text(t), "user message", where, at))
    if pending:
        s.messages.append(pending)
    if not known:
        raise SessionError(f"{path} does not look like a Claude Code session: it has no user or assistant records.")
    for i, m in enumerate(s.messages, 1):
        m.name = f"final message {i}"
    return s


def _attachment(s: Session, a: dict, where: str, at: int) -> None:
    f = a.get("content")
    f = f.get("file") if isinstance(f, dict) else None
    if a.get("type") == "file" and isinstance(f, dict) and isinstance(f.get("content"), str):
        name = str(f.get("filePath") or a.get("filename") or "")
        lines = _lines(f)
        s.seen.append(
            Seen(
                frozenset({path_key(name)}),
                "opened",
                Text(f["content"]),
                "attached file",
                where,
                at,
                not a.get("truncated") and (not lines or lines[1] >= lines[2]),
                lines=lines,
            )
        )


def _lines(f: dict) -> tuple[int, int, int] | None:
    a, n, total = f.get("startLine"), f.get("numLines"), f.get("totalLines")
    return (a, a + n - 1, total) if all(isinstance(x, int) for x in (a, n, total)) else None


def _self_written(s: Session, keys: frozenset[str]) -> bool:
    return any(overlap(frozenset({k}), keys) for k in s.wrote)


def _wrote(s: Session, path: str, at: int) -> None:
    s.wrote.setdefault(path_key(path), at)


def _result(s: Session, name: str, given: dict, b: dict, extra: dict, where: str, at: int) -> None:
    text = _text(b.get("content"))
    failed = bool(b.get("is_error"))
    add = s.seen.append
    if name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = given.get("file_path") or given.get("notebook_path")
        if isinstance(path, str) and not failed:
            _document(s, name, given, path, extra, at)
        return
    if name == "Read":
        path = str(given.get("file_path", ""))
        keys = frozenset({path_key(path)})
        if failed:
            add(Seen(keys, "failed", Text(""), name, where, at, note=" ".join(text.split())[:120]))
        elif not _self_written(s, keys):
            f = extra.get("file") if isinstance(extra.get("file"), dict) else {}
            lines = _lines(f)
            body = _no_reminders(text)
            body = re.sub(r"(?m)^[^\S\n]{0,12}\d+(?:\t|\u2192)", "", body)
            whole = (
                lines[0] <= 1 and lines[1] >= lines[2] if lines else not (given.get("offset") or given.get("limit") or given.get("pages") or CUT.search(text))
            )
            add(Seen(keys, "opened", Text(body), name, where, at, whole, lines=lines, readable=bool(body.strip())))
        return
    if name == "WebFetch":
        url = str(given.get("url", ""))
        keys = url_keys(url)
        code = extra.get("code")
        if m := re.search(r"REDIRECT DETECTED.*?Redirect URL:\s*(\S+)", text[:9000], re.S):
            s.aliases.append((keys, url_keys(m[1])))
            add(Seen(keys, "failed", Text(""), name, where, at, note=f"it redirects to {m[1]}"))
        elif failed or isinstance(code, int) and code >= 400:
            add(Seen(keys, "failed", Text(""), name, where, at, note=" ".join(text.split())[:120]))
        elif wall := no_page(text):
            add(Seen(keys, "failed", Text(""), name, where, at, note=wall))
        else:
            if m := re.search(r"\[WebFetch note: this answer is from (\S+?)\]", text):
                keys |= url_keys(m[1])
            whole = not CUT.search(text) and not given.get("offset")
            add(Seen(keys, "opened", Text(re.sub(r"\[WebFetch note:[^\[\]]*\]", "", text)), name, where, at, whole, by_model=True, readable=bool(text.strip())))
            _mentions(s, text, keys, f"a link inside {url}", where, at)
        return
    if name in ("Agent", "Task", "SendMessage", "TaskOutput"):
        _mentions(s, text, frozenset(), "a subagent's report", where, at)
        return
    if name == "Bash":
        _shell(s, str(given.get("command", "")), text, failed, where, at)
        return
    if name in ("Grep", "Glob"):
        if name == "Grep" and not failed:
            _grep(s, given, text, extra, where, at)
        return
    if BROWSE.search(name) and (url := next((u for u in _strings(given) if re.match(r"https?://", u)), None)):
        s.pages[where.rpartition(":")[0]] = url_keys(url)
        add(
            Seen(
                url_keys(url), "failed" if failed else "opened", Text(""), name, where, at, readable=False, note=" ".join(text.split())[:120] if failed else ""
            )
        )
        return
    if PAGE_TEXT.search(name) and (page := s.pages.get(where.rpartition(":")[0])):
        if wall := no_page(text):
            add(Seen(page, "failed", Text(""), name, where, at, note=wall))
        elif not failed and text.strip():
            add(Seen(page, "opened", Text(text), name, where, at))
            _mentions(s, text, page, "a link on an opened page", where, at)
        return
    # Any other tool: an input that is nothing but a reference opens it. References in the answer are only mentions.
    asked: frozenset[str] = frozenset()
    searching = "search" in name.rpartition("__")[2].lower()  # the tool, not a server called bio-research
    if not searching:
        for key, v in given.items():
            for t in _strings(v):
                refs = find(t.strip())
                if len(refs) == 1 and refs[0].start == 0 and refs[0].end >= len(t.strip()) - 1:
                    asked |= refs[0].keys
                elif re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", t.strip()) and "arxiv" in f"{name} {key}".lower():
                    asked |= {f"arxiv:{t.strip().partition('v')[0]}"}
                elif re.fullmatch(r"\d{4,9}", t.strip()) and re.search(r"pmid|pubmed", f"{name} {key}", re.I):
                    asked |= {f"pmid:{t.strip()}"}
    wall = "" if failed or not asked else no_page(text)
    failed = failed or bool(wall)
    if asked:
        add(
            Seen(
                asked,
                "failed" if failed else "opened",
                Text("" if failed else text),
                name,
                where,
                at,
                not CUT.search(text),
                readable=bool(text.strip()),
                note=wall or (" ".join(text.split())[:120] if failed else ""),
            )
        )
    if not failed:
        _mentions(s, text, asked, "a search result" if searching else f"the result of {name or 'a tool'}", where, at)


def _mentions(s: Session, text: str, besides: frozenset[str], how: str, where: str, at: int) -> None:
    """References that appear in a result without having been opened. Each keeps the text around it."""
    refs = [r for r in find(text, paths=False) if not r.keys & besides]
    if not refs:
        return
    if how == "a search result" and "Links: [" in text:  # the summary below the links belongs to all of them
        s.seen.append(Seen(frozenset(k for r in refs for k in r.keys), "mentioned", Text(text), how, where, at))
        return
    for r in refs[:400]:
        s.seen.append(Seen(r.keys, "mentioned", Text(text[max(0, r.start - 600) : r.end + 600]), how, where, at))


def _document(s: Session, name: str, given: dict, path: str, extra: dict, at: int) -> None:
    key = path_key(path)
    _wrote(s, path, at)
    if not path.lower().endswith(DOCS):
        return
    old = s.files.get(key)
    if name == "Write":
        text = str(given.get("content", ""))
    else:
        text = old.text if old else ""
        for e in given["edits"] if isinstance(given.get("edits"), list) else [given]:
            a, b = str(e.get("old_string", "")), str(e.get("new_string", ""))
            if a and a in text:
                text = text.replace(a, b) if e.get("replace_all") else text.replace(a, b, 1)
            else:  # the file existed before the session: only the new part is the agent's
                text += ("\n\n" if text else "") + b
    s.files[key] = Written(path, text, at, s.turns)


def _no_heredocs(command: str) -> str:
    """Drop the bodies of here-documents. Line by line, since one expression for it takes very long on unclosed ones."""
    out: list[str] = []
    end = ""
    for line in command.split("\n"):
        if end:
            end = "" if line.strip() == end else end
            continue
        if m := re.search(r"<<-?[ \t]{0,9}(['\"]?)(\w{1,60})\1", line):
            end = m[2]
            line = line[: m.start()] + line[m.end() :]
        out.append(line)
    return "\n".join(out)


def _split(command: str) -> list[list[str]]:
    """Commands of a shell line as word lists. An unreadable line gives nothing."""
    command = _no_heredocs(command)
    command = re.sub(r"[^\s;&|<>\"']{2000,}", "x", command)  # encoded data; shlex is slow on very long words
    command = re.sub(r"(?<!\S)2>>?[ \t]?[^\s;&|<>()]+", " ", command)  # where error messages go says nothing about the text
    if len(command) > 100_000:
        return []
    try:
        lex = shlex.shlex(command.replace("\\\n", " ").replace("\n", " ; "), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        words = list(lex)
    except ValueError:
        return []
    out: list[list[str]] = [[]]
    for w in words:
        if w and set(w) <= set(";&|()"):
            out.append([w] if "|" in w and w != "||" else [])
        else:
            out[-1].append(w)
    return [c for c in out if c]


def _own_part(text: str, name: str) -> str:
    """What one file gave to an output that names its files: "a.txt:line" of grep, "==> a.txt <==" of head and tail."""
    lines = text.split("\n")
    if own := [line[len(name) + 1 :] for line in lines if line.startswith(name + ":")]:
        return "\n".join(own)
    if (title := f"==> {name} <==") in lines:
        rest = lines[lines.index(title) + 1 :]
        return "\n".join(rest[: next((i for i, line in enumerate(rest) if re.fullmatch(r"==> .* <==", line)), len(rest))])
    return ""


def _shell(s: Session, command: str, text: str, failed: bool, where: str, at: int) -> None:
    cmds = _split(command)
    single = len(cmds) == 1
    before = len(s.seen)
    for c in cmds:
        piped = c[0] == "|"
        c = c[1:] if piped else c
        while c and re.match(r"\w+=", c[0]):
            c = c[1:]
        while len(c) > 1 and c[0] in ("sudo", "command", "time", "timeout"):
            skip = 1 if c[0] != "timeout" else next((i + 1 for i, w in enumerate(c) if re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", w)), 1)
            c = c[skip:]
        if not c:
            continue
        to = [c[i + 1] for i, w in enumerate(c[:-1]) if w in (">", ">>")]
        prog = Path(c[0]).name
        for t in (to if prog not in FETCHERS else []) + ([w for w in c[1:] if not w.startswith("-")] if prog == "tee" else []):
            if t != "/dev/null":
                _wrote(s, t, at)
        whole = single and not CUT.search(text)
        if prog in FETCHERS:
            shown = any(re.fullmatch(r"-[a-zA-Z]*[oO]", a) and b == "-" for a, b in zip(c, c[1:], strict=False))  # wget -O -
            saved = (
                bool(to)
                or not shown
                and any(re.fullmatch(r"-[a-zA-Z]*[oOI]|--output|--head|--remote-name", w) for w in c)
                or prog == "wget"
                and not shown
                and "-O-" not in c
                and "-qO-" not in c
            )
            files = to + [
                c[i + 1]
                for i, w in enumerate(c[:-1])
                if re.fullmatch(r"-[a-zA-Z]*o|--output|-O|--output-document", w) and not c[i + 1].startswith(("-", "http"))
            ]
            for w in c[1:]:
                if re.match(r"https?://", w):
                    keys = url_keys(w)
                    if saved and not failed:  # reading the saved file later is reading the page
                        s.aliases += [(keys, frozenset({path_key(x)})) for x in files or [w.rstrip("/").rpartition("/")[2]] if x != "/dev/null"]
                    if failed or not text.strip() or saved:
                        s.seen.append(
                            Seen(
                                keys,
                                "failed",
                                Text(""),
                                "Bash",
                                where,
                                at,
                                note="saved or requested, but its text did not reach the session" if not failed else " ".join(text.split())[:120],
                            )
                        )
                    elif wall := no_page(text):
                        s.seen.append(Seen(keys, "failed", Text(""), "Bash", where, at, note=wall))
                    else:
                        s.seen.append(Seen(keys, "opened", Text(text), "Bash", where, at, whole, shared=True))
        elif prog in READERS and not to and not piped:
            args = c[1:]
            if prog in ("grep", "rg", "sed", "awk", "jq") and (pattern := next((i for i, w in enumerate(args) if not w.startswith("-")), None)) is not None:
                del args[pattern]  # what to look for is not a file
            files = [
                w
                for w in args
                if not w.startswith("-")
                and re.search(r"[\w)]\.\w{1,8}$", w)
                and not re.search(r"\s", w.strip())
                or "/" in w
                and not w.startswith("-")
                and not re.search(r"[\s*|()]", w)
            ]
            for w in files:
                keys = frozenset({path_key(w)})
                if failed and prog not in ("grep", "rg"):
                    if len(files) == 1 or re.search(re.escape(w) + r":? No such file", text):
                        s.seen.append(Seen(keys, "failed", Text(""), "Bash", where, at, note=" ".join(text.split())[:120]))
                        continue
                if text.strip() and not _self_written(s, keys):
                    own = _own_part(text, w) if len(files) > 1 else ""
                    s.seen.append(
                        Seen(keys, "opened", Text(own or text), "Bash", where, at, whole and prog in ("cat", "nl", "bat", "pdftotext", "type"), shared=not own)
                    )
    printed = [x for x in s.seen[before:] if x.level == "opened"]
    if len({x.keys for x in printed}) < 2:
        for x in printed:
            x.shared = False
    if not failed:
        _mentions(s, text, frozenset(k for x in s.seen if x.at == at for k in x.keys), "command output", where, at)


def _grep(s: Session, given: dict, text: str, extra: dict, where: str, at: int) -> None:
    if (extra.get("mode") or given.get("output_mode") or "files_with_matches") != "content":
        return
    groups: dict[str, list[str]] = {}
    for line in text.splitlines():
        if m := re.match(r"((?:[A-Za-z]:)?[^:\n]*\.\w{1,8})[:-]\d+[:-](.*)", line):
            groups.setdefault(m[1], []).append(m[2])
        elif isinstance(given.get("path"), str) and Path(given["path"]).suffix:
            groups.setdefault(given["path"], []).append(re.sub(r"^\d+[:-]", "", line))
    for path, lines in groups.items():
        keys = frozenset({path_key(path)})
        if not _self_written(s, keys):
            s.seen.append(Seen(keys, "opened", Text("\n".join(lines)), "Grep", where, at))
